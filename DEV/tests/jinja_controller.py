"""Evaluate the real adaptive_shading YAML Jinja scan with HA-like native types."""
from __future__ import annotations

import ast
import json
from datetime import datetime, timedelta
from pathlib import Path

import yaml
from jinja2 import Environment, BaseLoader, StrictUndefined


ROOT = Path(__file__).resolve().parents[1]
BLUEPRINT = ROOT / "blueprints" / "automation" / "yanuhr" / "adaptive_shading.yaml"


class Loader(yaml.SafeLoader):
    pass


Loader.add_constructor("!input", lambda loader, node: loader.construct_scalar(node))


def extract_eval_template(text: str | None = None) -> str:
    text = text if text is not None else BLUEPRINT.read_text(encoding="utf-8")
    start = text.index("{# BEGIN_EVAL #}") + len("{# BEGIN_EVAL #}")
    end = text.index("{# END_EVAL #}")
    block = text[start:end]
    lines = block.splitlines()
    indents = [len(line) - len(line.lstrip(" ")) for line in lines if line.strip()]
    mi = min(indents) if indents else 0
    return "\n".join(line[mi:] if len(line) >= mi else line for line in lines)


class StateObj:
    def __init__(self, entity_id: str, state: str, last_changed: float):
        self.entity_id = entity_id
        self.state = state
        self.last_changed = datetime.fromtimestamp(last_changed)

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
        self.tpl = Environment(loader=BaseLoader(), undefined=StrictUndefined).from_string(
            extract_eval_template()
        )
        self.env_filters()
        self.ts = 10 * 3600.0
        self.sunset = datetime.fromtimestamp(self.ts).replace(hour=18, minute=0, second=0)
        self.entities: dict[str, str] = {"sensor.lux": "1200", "sun.sun": "above_horizon"}
        self.changed: dict[str, float] = {}
        self.rooms = rooms
        self.notify_list = notify or ["notify.phone"]
        for room in rooms:
            self.entities.setdefault(room["cover"], "open")
            if room.get("window_sensor"):
                self.entities.setdefault(room["window_sensor"], "off")
        self.vars = self.base_vars()

    def env_filters(self) -> None:
        env = self.tpl.environment
        env.filters["from_json"] = lambda value: json.loads(value) if isinstance(value, str) else value
        env.filters["to_json"] = lambda value: json.dumps(value, ensure_ascii=False)
        env.tests["mapping"] = lambda value: isinstance(value, dict)
        env.tests["iterable"] = lambda value: hasattr(value, "__iter__")
        env.tests["string"] = lambda value: isinstance(value, str)

    def base_vars(self) -> dict:
        return {
            "op_mode": "DAY",
            "light_phase": "neutral",
            "dark_since": 0,
            "bright_since": 0,
            "notify_since": 0,
            "night_dark_since": 0,
            "pending": [],
            "done": [],
            "hold": [],
            "pre_sent": [],
            "fin_sent": [],
            "pre_sent_at": 0,
            "night_close_started": False,
            "final_due_at": 0,
            "last_auto": {},
            "prev_covers": {},
            "pending_closed": {},
            "deferred": {},
            "issued": {},
            "evening_safe": False,
            "cycle_id": datetime.fromtimestamp(self.ts).strftime("%Y-%m-%d"),
            "allow_commands": True,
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
        if isinstance(value, datetime):
            return value.timestamp()
        if isinstance(value, StateObj):
            return value.last_changed.timestamp()
        return float(value)

    def is_number(self, value) -> bool:
        try:
            float(value)
            return value not in ("unknown", "unavailable", "", None)
        except (TypeError, ValueError):
            return False

    def scan(self) -> dict:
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
        rendered = self.tpl.render(**ctx).strip()
        result = ast.literal_eval(rendered)
        # Mimic HA native types: keep dict/list objects for the next scan.
        for key in (
            "op_mode",
            "light_phase",
            "dark_since",
            "bright_since",
            "notify_since",
            "night_dark_since",
            "pending",
            "done",
            "hold",
            "pre_sent",
            "fin_sent",
            "pre_sent_at",
            "night_close_started",
            "final_due_at",
            "last_auto",
            "prev_covers",
            "pending_closed",
            "deferred",
            "issued",
            "evening_safe",
            "cycle_id",
        ):
            self.vars[key] = result[key]
        self.vars["allow_commands"] = True
        return result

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
