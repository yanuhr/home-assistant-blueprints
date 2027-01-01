"""Offline specification simulator for adaptive_shading V2.1.

Mirrors the scan-loop controller. This is not a Home Assistant runtime.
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
    notification_services: list[str] = field(default_factory=lambda: ["notify.phone"])
    helper_max: int = 255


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
        self.helper_raw = ""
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
        self.pending: set[str] = set()
        self.done: set[str] = set()
        self.hold: set[str] = set()
        self.pre_sent: set[str] = set()
        self.fin_sent: set[str] = set()
        self.pre_attempted: set[str] = set()
        self.fin_attempted: set[str] = set()
        self.pre_sent_at: float | None = None
        self.last_auto: dict[str, tuple[float, str]] = {}
        self.deferred: dict[str, dict] = {}
        self.issued: dict[str, dict] = {}
        self.night_close_started = False
        self.final_due_at: float | None = None
        self.evening_safe = False
        self.started = False
        self.persist_blob = ""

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

    def persist_state(self) -> str:
        blob = {
            "v": 2,
            "c": self.cycle_id,
            "m": self.op_mode,
            "ph": self.light_phase,
            "P": sorted(self.pending),
            "D": sorted(self.done),
            "H": sorted(self.hold),
            "pre": sorted(self.pre_sent),
            "fin": sorted(self.fin_sent),
            "pt": self.pre_sent_at or 0,
            "ns": 1 if self.night_close_started else 0,
            "fd": self.final_due_at or 0,
        }
        import json

        raw = json.dumps(blob, separators=(",", ":"), ensure_ascii=False)
        if len(raw) > self.cfg.helper_max:
            return ""
        return raw

    def parse_helper(self, raw: str) -> dict | None:
        import json

        if not raw or len(raw) > self.cfg.helper_max:
            return None
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return None
        if not isinstance(data, dict) or data.get("v") != 2:
            return None
        if data.get("m") not in {"DAY", "DUSK", "NIGHT"} or not data.get("c"):
            return None
        return data

    def start_controller(self, restore: dict | None = None, helper_raw: str | None = None) -> None:
        parsed = restore
        if helper_raw is not None:
            parsed = self.parse_helper(helper_raw)
        if parsed and parsed.get("c", parsed.get("cycle_id", self.current_cycle())) == self.current_cycle():
            self._restore(parsed)
            self.evening_safe = False
        else:
            self.op_mode = self.reconstruct_mode()
            self.light_phase = "neutral"
            self.hold.clear()
            self.pending.clear()
            self.done.clear()
            self.pre_sent.clear()
            self.fin_sent.clear()
            self.pre_sent_at = None
            self.night_close_started = False
            self.final_due_at = None
            self.evening_safe = self.op_mode in {"DUSK", "NIGHT"}
        self.cycle_id = self.current_cycle()
        self.prev_covers = {r.cover: self.states.get(r.cover, "unknown") for r in self.cfg.rooms}
        self.dark_since = None
        self.bright_since = None
        self.notify_since = None
        self.night_dark_since = None
        self.deferred.clear()
        self.issued.clear()
        self.started = True
        self.tick(issue_commands=False)

    def snapshot(self) -> dict:
        return {
            "v": 2,
            "c": self.cycle_id,
            "op_mode": self.op_mode,
            "light_phase": self.light_phase,
            "pending": set(self.pending),
            "done": set(self.done),
            "hold": set(self.hold),
            "pre_sent": set(self.pre_sent),
            "fin_sent": set(self.fin_sent),
            "pre_sent_at": self.pre_sent_at,
            "night_close_started": self.night_close_started,
            "last_auto": deepcopy(self.last_auto),
            "final_due_at": self.final_due_at,
        }

    def _restore(self, data: dict) -> None:
        self.op_mode = data.get("op_mode", data.get("m", "DAY"))
        self.light_phase = data.get("light_phase", data.get("ph", "neutral"))
        pending = data.get("pending", data.get("P", []))
        done = data.get("done", data.get("D", []))
        hold = data.get("hold", data.get("H", []))
        self.pending = set(pending)
        self.done = set(done)
        self.hold = set(hold)
        self.pre_sent = set(data.get("pre_sent", data.get("pre", [])))
        self.fin_sent = set(data.get("fin_sent", data.get("fin", [])))
        self.pre_sent_at = data.get("pre_sent_at", data.get("pt"))
        self.night_close_started = bool(data.get("night_close_started", data.get("ns", 0)))
        self.last_auto = deepcopy(data.get("last_auto", {}))
        self.final_due_at = data.get("final_due_at", data.get("fd") or None)
        self.cycle_id = data.get("c", data.get("cycle_id", self.current_cycle()))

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
                    if self.op_mode == "NIGHT":
                        self.pending.discard(room.cover)
                        self.done.add(room.cover)
            if current == "closed" and room.cover in self.pending:
                self.pending.discard(room.cover)
                self.done.add(room.cover)
            self.prev_covers[room.cover] = current

    def _update_timers(self) -> None:
        lux = self.lux_value()
        if lux is None:
            self.dark_since = None
            self.bright_since = None
            self.notify_since = None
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
        if not windows:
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
        if phase == "pre" and self.pre_sent and self.pre_sent_at is None:
            self.pre_sent_at = self.now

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

    def _issue(self, room: Room, action: str, reason: str, ignore_cooldown: bool = False) -> bool:
        if self.evening_safe:
            return False
        cover_state = self.states.get(room.cover, "unknown")
        if cover_state in INVALID:
            return False
        if action == "close":
            if not self._window_allows_close(room):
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
        self.issued[room.cover] = {"ts": self.now, "dir": action, "retries": 0}
        if room.cover in self.cover_fail:
            return False
        target = "closed" if action == "close" else "open"
        if room.cover in self.cover_delay or reason == "delay_motion":
            self.states[room.cover] = "closing" if action == "close" else "opening"
            self.cover_delay[room.cover] = target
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
                if item["dir"] == "close":
                    self.done.add(cover)
                    self.pending.discard(cover)
                finished.append(cover)
            elif state in INVALID:
                continue
            elif self.now - item["ts"] >= 45 and state not in {"opening", "closing"}:
                room = self._room(cover)
                phase_ok = (
                    item["dir"] == "close" and self.op_mode == "DAY" and self.light_phase == "dark"
                ) or (
                    item["dir"] == "open" and self.op_mode in {"DAY", "DUSK"} and self.light_phase == "bright"
                ) or (
                    item["dir"] == "close" and self.op_mode == "NIGHT"
                )
                if (
                    room
                    and phase_ok
                    and item.get("retries", 0) < 2
                    and cover not in self.hold
                    and not self.evening_safe
                ):
                    item["retries"] = item.get("retries", 0) + 1
                    self._issue(room, item["dir"], "bounded_retry", ignore_cooldown=True)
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
        self.night_close_started = True
        for room in self.cfg.rooms:
            cover = self.states.get(room.cover, "unknown")
            win = window_status(room.window_sensor, self.states)
            if cover_confirmed_closed(cover):
                self.done.add(room.cover)
                continue
            if win == "open":
                self.pending.add(room.cover)
                continue
            if win == "unavailable":
                continue
            self._issue(room, "close", "night_close", ignore_cooldown=True)
        settle_at = self.now + self.cfg.cover_settle_s
        if self.pre_sent_at is not None:
            settle_at = max(settle_at, self.pre_sent_at + self.cfg.notify_gap_s)
        self.final_due_at = settle_at

    def _process_pending_windows(self) -> None:
        if self.op_mode != "NIGHT" or self.evening_safe:
            return
        for room in self.cfg.rooms:
            if room.cover not in self.pending or room.cover in self.done:
                self.pending.discard(room.cover)
                continue
            status = window_status(room.window_sensor, self.states)
            if status != "closed":
                continue
            closed_for = self.now - self.last_changed.get(room.window_sensor, self.now)
            if closed_for < self.cfg.window_settle_s:
                continue
            cover = self.states.get(room.cover, "unknown")
            if cover == "closed":
                self.done.add(room.cover)
                self.pending.discard(room.cover)
                continue
            if room.cover in self.hold:
                self.pending.discard(room.cover)
                continue
            self._issue(room, "close", "pending_window_close", ignore_cooldown=True)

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
        if hms >= self.cfg.morning:
            self.cycle_id = cycle

        if hms >= self.cfg.morning and not dusk and self.op_mode in {"NIGHT", "DUSK"}:
            self.op_mode = "DAY"
            self.hold.clear()
            self.pending.clear()
            self.done.clear()
            self.pre_sent.clear()
            self.fin_sent.clear()
            self.pre_attempted.clear()
            self.fin_attempted.clear()
            self.pre_sent_at = None
            self.night_close_started = False
            self.final_due_at = None
            self.night_dark_since = None
            self.evening_safe = False
            self.deferred.clear()
            self.light_phase = "neutral"

        if self.op_mode == "DAY" and hms >= self.cfg.morning and dusk:
            self.op_mode = "DUSK"
            self.hold.clear()
            self.deferred.clear()
            if lux is not None and lux < self.cfg.lux_close:
                self.night_dark_since = self.now

        need_pre = bool(self._relevant_open_windows()) and bool(self.cfg.notification_services)
        if issue_commands and self.op_mode == "DUSK" and self._confirmed_notify() and not self.pre_sent and need_pre:
            self._send("pre", self._relevant_open_windows())

        pre_ready = (not need_pre) or bool(self.pre_sent)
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
            and self.op_mode == "NIGHT"
            and self.night_close_started
            and self.final_due_at is not None
            and self.now >= self.final_due_at
            and not self.fin_sent
        ):
            windows = self._relevant_open_windows()
            other = self._other_close_failures()
            if windows:
                self._send("final", windows, other)
            self.final_due_at = None

        if not issue_commands or lux is None:
            self._process_pending_windows()
            self.prev_covers = {r.cover: self.states.get(r.cover, "unknown") for r in self.cfg.rooms}
            return

        if not self.evening_safe and self.op_mode == "DAY":
            if self._confirmed_dark() and self.light_phase != "dark":
                self.light_phase = "dark"
                self.hold.clear()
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

        self._process_pending_windows()
        self.prev_covers = {r.cover: self.states.get(r.cover, "unknown") for r in self.cfg.rooms}
        blob = self.persist_state()
        if blob and blob != self.persist_blob:
            self.persist_blob = blob
            self.helper_raw = blob
