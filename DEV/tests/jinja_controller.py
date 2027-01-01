"""Evaluate the real adaptive_shading V3 YAML Jinja templates."""
from __future__ import annotations

import ast
from datetime import datetime, timedelta
from pathlib import Path

import yaml
from jinja2 import BaseLoader, Environment, StrictUndefined


ROOT = Path(__file__).resolve().parents[1]
BLUEPRINT = ROOT / "blueprints" / "automation" / "yanuhr" / "adaptive_shading.yaml"


class Loader(yaml.SafeLoader):
    pass


Loader.add_constructor("!input", lambda loader, node: loader.construct_scalar(node))


def extract_marked(text: str, start: str, end: str) -> str:
    begin = text.index(start) + len(start)
    finish = text.index(end)
    block = text[begin:finish]
    lines = block.splitlines()
    indents = [len(line) - len(line.lstrip(" ")) for line in lines if line.strip()]
    mi = min(indents) if indents else 0
    return "\n".join(line[mi:] if len(line) >= mi else line for line in lines)


def extract_eval_template(text: str | None = None) -> str:
    text = text if text is not None else BLUEPRINT.read_text(encoding="utf-8")
    return extract_marked(text, "{# BEGIN_EVAL #}", "{# END_EVAL #}")


def load_blueprint_text() -> str:
    return BLUEPRINT.read_text(encoding="utf-8")


def load_blueprint_data(text: str | None = None) -> dict:
    return yaml.load(text if text is not None else load_blueprint_text(), Loader=Loader)


def extract_rooms_template(text: str | None = None) -> str:
    data = load_blueprint_data(text)
    return data["actions"][0]["variables"]["rooms"]


class StateObj:
    def __init__(self, entity_id: str, state: str, last_changed: float):
        self.entity_id = entity_id
        self.state = state
        self.last_changed = last_changed

    def __str__(self) -> str:
        return self.state


class Clock:
    def __init__(self, ts: float):
        self._ts = ts

    def timestamp(self) -> float:
        return self._ts

    def strftime(self, fmt: str) -> str:
        return datetime.fromtimestamp(self._ts).strftime(fmt)

    def date(self):
        return datetime.fromtimestamp(self._ts).date()

    def __sub__(self, other):
        if isinstance(other, timedelta):
            return Clock(self._ts - other.total_seconds())
        raise TypeError(other)

    def __ge__(self, other):
        if isinstance(other, datetime):
            return datetime.fromtimestamp(self._ts) >= other
        if isinstance(other, Clock):
            return self._ts >= other._ts
        return NotImplemented


class JinjaController:
    def __init__(self, rooms, notify=None):
        text = load_blueprint_text()
        env = Environment(loader=BaseLoader(), undefined=StrictUndefined)
        self.env = env
        env.tests["mapping"] = lambda value: isinstance(value, dict)
        env.tests["iterable"] = lambda value: hasattr(value, "__iter__")
        env.tests["string"] = lambda value: isinstance(value, str)
        self.tpl = env.from_string(extract_eval_template(text))
        self.rooms_tpl = env.from_string(extract_rooms_template(text))
        self.boot_cycle_tpl = env.from_string(extract_marked(text, "{# BEGIN_BOOT #}", "{# END_BOOT #}"))
        self.boot_mode_tpl = env.from_string(extract_marked(text, "{# BEGIN_MODE #}", "{# END_MODE #}"))
        self.win_ok_tpl = env.from_string(extract_marked(text, "{# BEGIN_WIN_OK #}", "{# END_WIN_OK #}"))
        self.settle_ok_tpl = env.from_string(extract_marked(text, "{# BEGIN_SETTLE_OK #}", "{# END_SETTLE_OK #}"))
        self.close_ok_tpl = env.from_string(extract_marked(text, "{# BEGIN_CLOSE_OK #}", "{# END_CLOSE_OK #}"))
        self.open_ok_tpl = env.from_string(extract_marked(text, "{# BEGIN_OPEN_OK #}", "{# END_OPEN_OK #}"))
        self.ts = datetime(2026, 6, 1, 10, 0, 0).timestamp()
        self.entities: dict[str, str] = {"sensor.lux": "1200", "sun.sun": "above_horizon"}
        self.changed: dict[str, float] = {}
        self.rooms = self.normalize_rooms(rooms)
        self.notify_list = notify if notify is not None else ["notify.phone"]
        self.sun_available = True
        self.cover_fail: set[str] = set()
        self.notify_fail: set[str] = set()
        self.commands: list[dict] = []
        self.notifications: list[dict] = []
        for room in self.rooms:
            self.entities.setdefault(room["cover"], "open")
            if room.get("window_sensor"):
                self.entities.setdefault(room["window_sensor"], "off")
        self.vars = self.base_vars()
        self.boot()

    def normalize_rooms(self, rooms_raw) -> list[dict]:
        rendered = self.rooms_tpl.render(rooms_raw=rooms_raw).strip()
        return ast.literal_eval(rendered)

    def base_vars(self) -> dict:
        return {
            "op_mode": "ADAPTIVE",
            "light_phase": "",
            "dark_since": 0,
            "bright_since": 0,
            "notify_since": 0,
            "last_move_at": 0,
            "last_move_dir": "",
            "pending": [],
            "pre_sent": False,
            "fin_sent": False,
            "pre_sent_at": 0,
            "night_at": 0,
            "skip_restart_close": False,
            "boot_pending": True,
            "need_confirm": False,
            "cycle_id": datetime.fromtimestamp(self.ts).strftime("%Y-%m-%d"),
            "lux_sensor_id": "sensor.lux",
            "morning_time": "07:30:00",
            "rooms": self.rooms,
            "notify_list": self.notify_list,
            "lux_close_n": 600,
            "lux_open_n": 800,
            "dusk_notify_lux": 800,
            "dark_confirm_s": 900,
            "bright_confirm_s": 900,
            "cooldown_s": 1800,
            "dusk_lead_s": 7200,
            "notify_confirm_s": 180,
            "notify_gap_s": 300,
            "window_settle_s": 30,
            "cover_settle_s": 60,
        }

    def states(self, entity_id: str) -> str:
        return self.entities.get(entity_id, "unknown")

    def state_attr(self, entity_id: str, attr: str):
        if entity_id == "sun.sun" and attr == "next_setting":
            if not self.sun_available:
                return None
            sunset = datetime.fromtimestamp(self.ts).replace(hour=18, minute=0, second=0)
            if datetime.fromtimestamp(self.ts) >= sunset:
                sunset = sunset + timedelta(days=1)
            return sunset.isoformat()
        return None

    def as_datetime(self, value):
        if isinstance(value, datetime):
            return value
        return datetime.fromisoformat(str(value))

    def as_local(self, value):
        return value

    def as_timestamp(self, value) -> float:
        if isinstance(value, StateObj):
            return float(value.last_changed)
        if isinstance(value, datetime):
            return value.timestamp()
        return float(value)

    def is_number(self, value) -> bool:
        try:
            float(value)
            return value not in ("unknown", "unavailable", "", None)
        except (TypeError, ValueError):
            return False

    def _ctx(self, extra: dict | None = None) -> dict:
        ctx = dict(self.vars)
        ctx.update(
            {
                "now": lambda: Clock(self.ts),
                "states": self._states_proxy(),
                "state_attr": self.state_attr,
                "as_datetime": self.as_datetime,
                "as_local": self.as_local,
                "as_timestamp": self.as_timestamp,
                "is_number": self.is_number,
                "timedelta": timedelta,
                "none": None,
            }
        )
        if extra:
            ctx.update(extra)
        return ctx

    def boot(self) -> dict:
        self.vars = self.base_vars()
        ctx = self._ctx()
        cycle_id = self.boot_cycle_tpl.render(**ctx).strip()
        mode = self.boot_mode_tpl.render(**ctx).strip()
        self.vars["cycle_id"] = cycle_id
        self.vars["op_mode"] = mode
        self.vars["skip_restart_close"] = mode == "NIGHT"
        self.vars["boot_pending"] = True
        self.commands.clear()
        self.notifications.clear()
        return {"cycle_id": cycle_id, "op_mode": mode}

    def scan(self) -> dict:
        rendered = self.tpl.render(**self._ctx()).strip()
        result = ast.literal_eval(rendered)
        for key in (
            "op_mode",
            "light_phase",
            "dark_since",
            "bright_since",
            "notify_since",
            "last_move_at",
            "last_move_dir",
            "pending",
            "pre_sent",
            "fin_sent",
            "pre_sent_at",
            "night_at",
            "skip_restart_close",
            "boot_pending",
            "need_confirm",
            "cycle_id",
        ):
            self.vars[key] = result[key]
        return result

    def command_gate(self, cmd: dict) -> dict:
        ctx = self._ctx({"cmd": cmd, "window_settle_s": self.vars["window_settle_s"]})
        win_ok = self.win_ok_tpl.render(**ctx).strip().lower() == "true"
        ctx["win_ok"] = win_ok
        settle_ok = self.settle_ok_tpl.render(**ctx).strip().lower() == "true"
        ctx["settle_ok"] = settle_ok
        close_ok = self.close_ok_tpl.render(**ctx).strip().lower() == "true"
        open_ok = self.open_ok_tpl.render(**ctx).strip().lower() == "true"
        return {"win_ok": win_ok, "settle_ok": settle_ok, "close_ok": close_ok, "open_ok": open_ok}

    def execute(self, result: dict) -> None:
        for cmd in result["commands"]:
            gate = self.command_gate(cmd)
            if cmd["action"] == "close" and gate["close_ok"]:
                self.commands.append(cmd)
                if cmd["cover"] not in self.cover_fail:
                    self.set_state(cmd["cover"], "closed")
                self.vars["pending"] = [cover for cover in self.vars["pending"] if cover != cmd["cover"]]
            elif cmd["action"] == "open" and gate["open_ok"]:
                self.commands.append(cmd)
                if cmd["cover"] not in self.cover_fail:
                    self.set_state(cmd["cover"], "open")

    def step(self) -> dict:
        result = self.scan()
        self.execute(result)
        if result["notify_pre"] and result["pre_windows"]:
            for service in self.notify_list:
                self.notifications.append(
                    {
                        "phase": "pre",
                        "service": service,
                        "windows": list(result["pre_windows"]),
                        "success": service not in self.notify_fail,
                    }
                )
            self.vars["pre_sent"] = True
            self.vars["pre_sent_at"] = self.ts
        if result["notify_final"] and result["fin_windows"] and not result["notify_pre"]:
            for service in self.notify_list:
                self.notifications.append(
                    {
                        "phase": "final",
                        "service": service,
                        "windows": list(result["fin_windows"]),
                        "success": service not in self.notify_fail,
                    }
                )
        return result

    def advance(self, seconds: float, step: float = 5.0) -> None:
        self.step()
        target = self.ts + seconds
        while self.ts < target:
            self.ts = min(self.ts + step, target)
            self.step()

    def _states_proxy(self):
        controller = self

        class Proxy(dict):
            def __call__(self, entity_id):
                return controller.states(entity_id)

            def __getitem__(self, entity_id):
                return StateObj(
                    entity_id,
                    controller.states(entity_id),
                    controller.changed.get(entity_id, controller.ts),
                )

        return Proxy()

    def set_state(self, entity_id: str, state: str) -> None:
        if self.entities.get(entity_id) != state:
            self.changed[entity_id] = self.ts
        self.entities[entity_id] = state

    def set_lux(self, value) -> None:
        self.set_state("sensor.lux", str(value))
