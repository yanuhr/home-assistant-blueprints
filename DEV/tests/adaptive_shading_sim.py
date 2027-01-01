"""Offline specification simulator for adaptive_shading V2.2.

Mirrors the scan-loop controller. This is not a Home Assistant runtime.
Internal state exists only for the current controller run.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any


INVALID = {"unknown", "unavailable", "none", "", None}


def parse_lux(raw: Any) -> float | None:
    if raw in INVALID:
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if value != value:
        return None
    return value


def window_status(sensor: str, states: dict[str, str]) -> str:
    if not sensor:
        return "none"
    raw = states.get(sensor, "unknown")
    if raw == "off":
        return "closed"
    if raw == "on":
        return "open"
    return "unavailable"


def cover_confirmed_closed(state: str) -> bool:
    return state == "closed"


def cover_is_open(state: str) -> bool:
    return state in {"open", "opening"}


@dataclass
class Room:
    name: str
    cover: str
    window_sensor: str = ""


@dataclass
class Config:
    rooms: list[Room]
    morning: str = "07:30:00"
    dusk_lead_s: int = 2 * 3600
    lux_close: float = 600
    lux_open: float = 800
    dark_confirm_s: int = 15 * 60
    bright_confirm_s: int = 15 * 60
    cooldown_s: int = 30 * 60
    dusk_notify_lux: float = 800
    dusk_notify_confirm_s: int = 3 * 60
    window_settle_s: int = 30
    notify_gap_s: int = 5 * 60
    cover_settle_s: int = 60
    retry_interval_s: int = 45
    max_evening_attempts: int = 3
    evening_timeout_s: int = 150
    notification_services: list[str] = field(default_factory=lambda: ["notify.phone"])


@dataclass
class Command:
    cover: str
    action: str
    room: str
    reason: str


@dataclass
class Notification:
    phase: str
    service: str
    windows: list[str]
    other_failures: list[str]
    success: bool = True


class AdaptiveShadingSim:
    def __init__(self, cfg: Config):
        if cfg.lux_close >= cfg.lux_open:
            cfg.lux_close = 600
            cfg.lux_open = 800
        self.cfg = cfg
        self.states: dict[str, str] = {}
        self.last_changed: dict[str, float] = {}
        self.now = 0.0
        self.sunset_ts = 18 * 3600.0
        self.commands: list[Command] = []
        self.notifications: list[Notification] = []
        self.notify_fail: set[str] = set()
        self.cover_fail: set[str] = set()
        self.cover_delay: dict[str, str] = {}
        self.sun_available = True
        self._init_state()
        for room in cfg.rooms:
            self.states.setdefault(room.cover, "open")
            self.last_changed.setdefault(room.cover, 0.0)
            if room.window_sensor:
                self.states.setdefault(room.window_sensor, "off")
                self.last_changed.setdefault(room.window_sensor, 0.0)
        self.states.setdefault("sensor.lux", "1200")
        self.prev_covers = {r.cover: self.states[r.cover] for r in cfg.rooms}

    def _init_state(self) -> None:
        self.op_mode = "DAY"
        self.light_phase = "neutral"
        self.cycle_id = ""
        self.dark_since: float | None = None
        self.bright_since: float | None = None
        self.notify_since: float | None = None
        self.night_dark_since: float | None = None
        self.evening_tasks: dict[str, dict] = {}
        self.hold: set[str] = set()
        self.pre_sent: set[str] = set()
        self.fin_sent: set[str] = set()
        self.pre_attempted: set[str] = set()
        self.fin_attempted: set[str] = set()
        self.pre_sent_at: float | None = None
        self.last_auto: dict[str, tuple[float, str]] = {}
        self.deferred: dict[str, dict] = {}
        self.issued: dict[str, dict] = {}
        self.night_started = False
        self.final_due_at: float | None = None
        self.evening_safe = False
        self.day_hold_auto = False
        self.started = False

    @property
    def pending(self) -> set[str]:
        return {cover for cover, task in self.evening_tasks.items() if task.get("st") == "pending"}

    @property
    def done(self) -> set[str]:
        return {cover for cover, task in self.evening_tasks.items() if task.get("st") == "done"}

    def day_base(self) -> float:
        return int(self.now // 86400) * 86400

    def dusk_start_ts(self) -> float:
        if not self.sun_available:
            return 10**12
        return self.day_base() + self.sunset_ts - self.cfg.dusk_lead_s

    def clock_hms(self) -> str:
        seconds = int(self.now) % 86400
        h, rem = divmod(seconds, 3600)
        m, s = divmod(rem, 60)
        return f"{h:02d}:{m:02d}:{s:02d}"

    def current_cycle(self) -> str:
        day = int(self.now // 86400)
        if self.clock_hms() < self.cfg.morning:
            day -= 1
        return f"cycle-{day}"

    def lux_value(self) -> float | None:
        return parse_lux(self.states.get("sensor.lux"))

    def reconstruct_mode(self) -> str:
        hms = self.clock_hms()
        if hms < self.cfg.morning:
            return "NIGHT"
        if self.sun_available and self.now >= self.dusk_start_ts():
            return "DUSK"
        return "DAY"

    def start_controller(self) -> None:
        self._init_state()
        self.op_mode = self.reconstruct_mode()
        self.light_phase = "neutral"
        self.evening_safe = self.op_mode in {"DUSK", "NIGHT"}
        self.day_hold_auto = self.op_mode == "DAY"
        self.cycle_id = self.current_cycle()
        self.prev_covers = {r.cover: self.states.get(r.cover, "unknown") for r in self.cfg.rooms}
        self.started = True
        self.tick(issue_commands=False)

    def set_lux(self, value: Any) -> None:
        self.states["sensor.lux"] = str(value) if value is not None else "unavailable"

    def set_cover(self, cover: str, state: str, manual: bool = False) -> None:
        if self.states.get(cover) != state:
            self.last_changed[cover] = self.now
        self.states[cover] = state
        if manual:
            self._detect_manual()

    def set_window(self, sensor: str, state: str) -> None:
        if self.states.get(sensor) != state:
            self.last_changed[sensor] = self.now
        self.states[sensor] = state

    def advance(self, seconds: float, step: float = 5.0) -> None:
        self.tick()
        target = self.now + seconds
        while self.now < target:
            self.now = min(self.now + step, target)
            self._apply_delayed_covers()
            self.tick()

    def _apply_delayed_covers(self) -> None:
        done = []
        for cover, target in self.cover_delay.items():
            issued = self.issued.get(cover)
            if issued and self.now - issued.get("ts", 0) < 15:
                continue
            self.states[cover] = target
            self.last_changed[cover] = self.now
            done.append(cover)
        for cover in done:
            self.cover_delay.pop(cover, None)

    def _room(self, cover: str) -> Room | None:
        for room in self.cfg.rooms:
            if room.cover == cover:
                return room
        return None

    def _task(self, cover: str) -> dict | None:
        return self.evening_tasks.get(cover)

    def _set_task(self, cover: str, status: str, attempts: int, issued_at: float) -> None:
        self.evening_tasks[cover] = {
            "st": status,
            "n": attempts,
            "at": issued_at,
            "c": self.cycle_id,
        }

    def _detect_manual(self) -> None:
        for room in self.cfg.rooms:
            current = self.states.get(room.cover, "unknown")
            previous = self.prev_covers.get(room.cover, current)
            if previous in INVALID:
                self.prev_covers[room.cover] = current
                continue
            issued = self.issued.get(room.cover)
            commanded_open = issued and issued.get("dir") == "open" and self.now - issued.get("ts", 0) <= 90
            if current != previous and cover_is_open(current) and not cover_is_open(previous):
                if not commanded_open:
                    self.hold.add(room.cover)
                    task = self._task(room.cover)
                    if self.op_mode == "NIGHT" and task and task.get("st") in {"pending", "issued"}:
                        self._set_task(room.cover, "done", task.get("n", 0), task.get("at", 0))
            if current == "closed":
                task = self._task(room.cover)
                if self.op_mode == "NIGHT" and task and task.get("st") in {"pending", "issued"}:
                    self._set_task(room.cover, "done", task.get("n", 0), task.get("at", 0))
            self.prev_covers[room.cover] = current

    def _update_timers(self) -> None:
        lux = self.lux_value()
        if lux is None:
            self.dark_since = None
            self.bright_since = None
            self.notify_since = None
            if self.op_mode != "NIGHT":
                self.night_dark_since = None
            return
        if lux < self.cfg.lux_close:
            if self.dark_since is None:
                self.dark_since = self.now
        else:
            self.dark_since = None
        if lux > self.cfg.lux_open:
            if self.bright_since is None:
                self.bright_since = self.now
        else:
            self.bright_since = None
        in_evening = self.op_mode in {"DUSK", "NIGHT"} or (
            self.clock_hms() >= self.cfg.morning and self.sun_available and self.now >= self.dusk_start_ts()
        )
        if in_evening and lux < self.cfg.dusk_notify_lux:
            if self.notify_since is None:
                self.notify_since = self.now
        else:
            self.notify_since = None
        if self.op_mode == "DUSK" and lux < self.cfg.lux_close:
            if self.night_dark_since is None:
                self.night_dark_since = self.now
        elif self.op_mode != "NIGHT":
            self.night_dark_since = None

    def _confirmed_dark(self) -> bool:
        return self.dark_since is not None and self.now - self.dark_since >= self.cfg.dark_confirm_s

    def _confirmed_bright(self) -> bool:
        return self.bright_since is not None and self.now - self.bright_since >= self.cfg.bright_confirm_s

    def _confirmed_notify(self) -> bool:
        return self.notify_since is not None and self.now - self.notify_since >= self.cfg.dusk_notify_confirm_s

    def _confirmed_night(self) -> bool:
        return self.night_dark_since is not None and self.now - self.night_dark_since >= self.cfg.dark_confirm_s

    def _relevant_open_windows(self) -> list[str]:
        names = []
        for room in self.cfg.rooms:
            if window_status(room.window_sensor, self.states) != "open":
                continue
            if cover_confirmed_closed(self.states.get(room.cover, "unknown")):
                continue
            names.append(room.name)
        return names

    def _other_close_failures(self) -> list[str]:
        names = []
        for room in self.cfg.rooms:
            cover = self.states.get(room.cover, "unknown")
            if cover_confirmed_closed(cover):
                continue
            win = window_status(room.window_sensor, self.states)
            if win == "open":
                continue
            names.append(room.name)
        return names

    def _send(self, phase: str, windows: list[str], other: list[str] | None = None) -> None:
        if not windows or self.evening_safe:
            return
        sent = self.pre_sent if phase == "pre" else self.fin_sent
        attempted = self.pre_attempted if phase == "pre" else self.fin_attempted
        for service in self.cfg.notification_services:
            if service in sent or service in attempted:
                continue
            attempted.add(service)
            ok = service not in self.notify_fail
            self.notifications.append(
                Notification(phase, service, list(windows), list(other or []), success=ok)
            )
            if ok:
                sent.add(service)
        if phase == "pre" and attempted and self.pre_sent_at is None:
            self.pre_sent_at = self.now
            if not self.pre_sent:
                self.pre_sent.update(attempted)

    def _cooldown_blocks(self, cover: str, direction: str) -> bool:
        last = self.last_auto.get(cover)
        if not last:
            return False
        last_ts, last_dir = last
        if last_dir == direction:
            return False
        return self.now - last_ts < self.cfg.cooldown_s

    def _window_allows_close(self, room: Room) -> bool:
        return window_status(room.window_sensor, self.states) in {"none", "closed"}

    def _window_settled(self, room: Room) -> bool:
        if not room.window_sensor:
            return True
        if window_status(room.window_sensor, self.states) != "closed":
            return False
        return self.now - self.last_changed.get(room.window_sensor, self.now) >= self.cfg.window_settle_s

    def _issue(self, room: Room, action: str, reason: str, ignore_cooldown: bool = False, check_settle: bool = False) -> bool:
        if self.evening_safe:
            return False
        if action == "open" and self.op_mode == "NIGHT":
            return False
        cover_state = self.states.get(room.cover, "unknown")
        if cover_state in INVALID:
            return False
        if action == "close":
            if not self._window_allows_close(room):
                return False
            if check_settle and not self._window_settled(room):
                return False
            if cover_state in {"closed", "closing"}:
                return False
        if action == "open" and cover_state in {"open", "opening"}:
            return False
        if not ignore_cooldown and self._cooldown_blocks(room.cover, action):
            last_ts = self.last_auto[room.cover][0]
            self.deferred[room.cover] = {
                "action": action,
                "retry_at": last_ts + self.cfg.cooldown_s,
                "reason": reason,
            }
            return False
        self.commands.append(Command(room.cover, action, room.name, reason))
        self.last_auto[room.cover] = (self.now, action)
        self.issued[room.cover] = {"ts": self.now, "dir": action}
        if room.cover in self.cover_fail:
            return False
        target = "closed" if action == "close" else "open"
        if room.cover in self.cover_delay:
            self.states[room.cover] = "closing" if action == "close" else "opening"
        else:
            self.states[room.cover] = target
            self.last_changed[room.cover] = self.now
            self.prev_covers[room.cover] = self.states[room.cover]
        self.deferred.pop(room.cover, None)
        return True

    def _confirm_issued(self) -> None:
        finished = []
        for cover, item in list(self.issued.items()):
            state = self.states.get(cover, "unknown")
            reached = (item["dir"] == "close" and state == "closed") or (item["dir"] == "open" and state == "open")
            if reached:
                finished.append(cover)
                task = self._task(cover)
                if item["dir"] == "close" and self.op_mode == "NIGHT" and task and task.get("st") in {"pending", "issued"}:
                    self._set_task(cover, "done", task.get("n", 0), task.get("at", 0))
            elif state in INVALID:
                continue
        for cover in finished:
            self.issued.pop(cover, None)

    def _retry_deferred(self) -> None:
        lux = self.lux_value()
        for cover, item in list(self.deferred.items()):
            if self.now < item["retry_at"]:
                continue
            room = self._room(cover)
            self.deferred.pop(cover, None)
            if not room or cover in self.hold or lux is None:
                continue
            action = item["action"]
            phase_ok = (
                action == "close"
                and self.op_mode == "DAY"
                and self.light_phase == "dark"
                and lux < self.cfg.lux_close
            ) or (
                action == "open"
                and self.op_mode in {"DAY", "DUSK"}
                and self.light_phase == "bright"
                and lux > self.cfg.lux_open
            )
            if phase_ok:
                self._issue(room, action, "cooldown_reeval_" + action)

    def _activate_night(self) -> None:
        self.op_mode = "NIGHT"
        self.hold.clear()
        self.deferred.clear()
        self.night_started = True
        self.evening_tasks.clear()
        for room in self.cfg.rooms:
            cover = self.states.get(room.cover, "unknown")
            win = window_status(room.window_sensor, self.states)
            if cover_confirmed_closed(cover):
                self._set_task(room.cover, "done", 0, self.now)
                continue
            if win in {"open", "unavailable"}:
                self._set_task(room.cover, "pending", 0, 0)
                continue
            if cover in INVALID:
                self._set_task(room.cover, "pending", 0, 0)
                continue
            self._set_task(room.cover, "issued", 1, self.now)
            self._issue(room, "close", "night_close", ignore_cooldown=True)
        settle_at = self.now + self.cfg.cover_settle_s
        if self.pre_sent_at is not None:
            settle_at = max(settle_at, self.pre_sent_at + self.cfg.notify_gap_s)
        self.final_due_at = settle_at

    def _process_evening_tasks(self) -> None:
        if self.op_mode != "NIGHT" or not self.night_started or self.evening_safe:
            return
        for room in self.cfg.rooms:
            cover = room.cover
            task = self._task(cover)
            if task is None or task.get("c") != self.cycle_id:
                win = window_status(room.window_sensor, self.states)
                state = self.states.get(cover, "unknown")
                if state == "closed":
                    self._set_task(cover, "done", 0, self.now)
                elif win != "closed" and room.window_sensor:
                    self._set_task(cover, "pending", 0, 0)
                else:
                    self._set_task(cover, "pending", 0, 0)
                task = self._task(cover)
            if cover in self.hold:
                continue
            state = self.states.get(cover, "unknown")
            if task.get("st") == "pending":
                if state == "closed":
                    self._set_task(cover, "done", task.get("n", 0), self.now)
                elif (
                    self._window_settled(room)
                    and state not in INVALID
                    and state != "closing"
                    and task.get("n", 0) < self.cfg.max_evening_attempts
                ):
                    self._set_task(cover, "issued", task.get("n", 0) + 1, self.now)
                    self._issue(room, "close", "pending_window_close", ignore_cooldown=True, check_settle=True)
                elif task.get("n", 0) >= self.cfg.max_evening_attempts:
                    self._set_task(cover, "failed", task.get("n", 0), task.get("at", 0))
            elif task.get("st") == "issued":
                if state == "closed":
                    self._set_task(cover, "done", task.get("n", 0), task.get("at", 0))
                elif room.window_sensor and window_status(room.window_sensor, self.states) != "closed":
                    self._set_task(cover, "pending", task.get("n", 0), task.get("at", 0))
                elif (
                    self._window_settled(room)
                    and state not in {"closing", *INVALID}
                    and self.now - task.get("at", 0) >= self.cfg.retry_interval_s
                ):
                    if task.get("n", 0) < self.cfg.max_evening_attempts:
                        self._set_task(cover, "issued", task.get("n", 0) + 1, self.now)
                        self._issue(room, "close", "evening_retry", ignore_cooldown=True, check_settle=bool(room.window_sensor))
                    else:
                        self._set_task(cover, "failed", task.get("n", 0), task.get("at", 0))

    def _evening_busy(self) -> bool:
        if self.op_mode != "NIGHT" or not self.night_started:
            return False
        for cover, task in self.evening_tasks.items():
            if task.get("st") != "issued":
                continue
            if self.states.get(cover) == "closed":
                continue
            if self.now - task.get("at", 0) < self.cfg.evening_timeout_s:
                return True
        return False

    def _init_day_phase(self) -> None:
        if not self.day_hold_auto or self.op_mode != "DAY" or self.light_phase != "neutral":
            return
        lux = self.lux_value()
        if lux is None:
            return
        if lux > self.cfg.lux_open:
            self.light_phase = "bright"
            self.day_hold_auto = False
        elif lux < self.cfg.lux_close:
            self.light_phase = "dark"
            self.day_hold_auto = False

    def tick(self, issue_commands: bool = True) -> None:
        if not self.started:
            self.start_controller()
            return

        self._detect_manual()
        self._confirm_issued()
        self._update_timers()

        hms = self.clock_hms()
        lux = self.lux_value()
        dusk = self.sun_available and self.now >= self.dusk_start_ts()
        cycle = self.current_cycle()

        if hms >= self.cfg.morning and cycle != self.cycle_id:
            self.cycle_id = cycle
            self.op_mode = "DAY"
            self.hold.clear()
            self.evening_tasks.clear()
            self.pre_sent.clear()
            self.fin_sent.clear()
            self.pre_attempted.clear()
            self.fin_attempted.clear()
            self.pre_sent_at = None
            self.night_started = False
            self.final_due_at = None
            self.night_dark_since = None
            self.evening_safe = False
            self.day_hold_auto = False
            self.deferred.clear()
            self.issued.clear()
            self.light_phase = "neutral"

        self._init_day_phase()

        if self.op_mode == "DAY" and hms >= self.cfg.morning and dusk:
            self.op_mode = "DUSK"
            self.hold.clear()
            self.day_hold_auto = False
            self.light_phase = "neutral"
            self.deferred.clear()
            if lux is not None and lux < self.cfg.lux_close:
                self.night_dark_since = self.now

        need_pre = bool(self._relevant_open_windows()) and bool(self.cfg.notification_services)
        notify_can_precede = self.cfg.dusk_notify_lux >= self.cfg.lux_close
        if (
            issue_commands
            and not self.evening_safe
            and self.op_mode == "DUSK"
            and self._confirmed_notify()
            and not self.pre_attempted
            and need_pre
        ):
            self._send("pre", self._relevant_open_windows())

        pre_ready = (
            (not need_pre)
            or bool(self.pre_attempted)
            or (self._confirmed_night() and not notify_can_precede)
            or (self._confirmed_night() and not self._confirmed_notify() and self.notify_since is None)
        )
        if (
            issue_commands
            and not self.evening_safe
            and self.op_mode == "DUSK"
            and self._confirmed_night()
            and pre_ready
        ):
            self._activate_night()

        if (
            issue_commands
            and not self.evening_safe
            and self.op_mode == "NIGHT"
            and self.night_started
            and self.final_due_at is not None
            and self.now >= self.final_due_at
            and not self.fin_attempted
            and not self._evening_busy()
        ):
            windows = self._relevant_open_windows()
            other = self._other_close_failures()
            if windows:
                self._send("final", windows, other)
            self.final_due_at = None

        if not issue_commands or lux is None:
            self._process_evening_tasks()
            self._confirm_issued()
            self.prev_covers = {r.cover: self.states.get(r.cover, "unknown") for r in self.cfg.rooms}
            return

        if not self.evening_safe and self.op_mode == "DAY":
            if self._confirmed_dark() and self.light_phase != "dark":
                self.light_phase = "dark"
                self.hold.clear()
                self.day_hold_auto = False
                self.deferred.clear()
                for room in self.cfg.rooms:
                    if room.cover in self.hold:
                        continue
                    if not self._window_allows_close(room):
                        continue
                    self._issue(room, "close", "day_dark_transition")
            elif self._confirmed_bright() and self.light_phase != "bright":
                self.light_phase = "bright"
                self.hold.clear()
                self.day_hold_auto = False
                self.deferred.clear()
                for room in self.cfg.rooms:
                    self._issue(room, "open", "day_bright_transition")

        if (
            not self.evening_safe
            and self.op_mode == "DUSK"
            and self._confirmed_bright()
            and self.light_phase != "bright"
        ):
            self.light_phase = "bright"
            self.hold.clear()
            for room in self.cfg.rooms:
                self._issue(room, "open", "dusk_bright_transition")

        if not self.evening_safe and self.op_mode in {"DAY", "DUSK"}:
            self._retry_deferred()

        self._process_evening_tasks()
        self._confirm_issued()
        self.prev_covers = {r.cover: self.states.get(r.cover, "unknown") for r in self.cfg.rooms}
