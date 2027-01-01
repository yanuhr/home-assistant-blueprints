"""Evaluate the real presence-based_light_control V11 YAML Jinja templates."""
from __future__ import annotations

import ast
from datetime import datetime
from pathlib import Path

import yaml
from jinja2 import BaseLoader, Environment, StrictUndefined
from jinja2.runtime import Namespace as JinjaNamespace

ROOT = Path(__file__).resolve().parents[1]
BLUEPRINT = ROOT / "blueprints" / "automation" / "yanuhr" / "presence-based_light_control.yaml"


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


def extract_wait_template(text: str | None = None) -> str:
    text = text if text is not None else load_blueprint_text()
    idx = text.index('alias: "Čakanie na zmenu stavu / deadline"')
    chunk = text[idx:]
    start = chunk.index("wait_template: >-")
    rest = chunk[start + len("wait_template: >-") :]
    lines_out = []
    for line in rest.splitlines():
        if lines_out and line.lstrip().startswith("timeout:"):
            break
        lines_out.append(line)
    while lines_out and not lines_out[-1].strip():
        lines_out.pop()
    indents = [len(line) - len(line.lstrip(" ")) for line in lines_out if line.strip()]
    mi = min(indents) if indents else 0
    return "\n".join(line[mi:] if len(line) >= mi else line for line in lines_out)


def extract_action_condition(text: str, alias: str) -> str:
    idx = text.index(f'alias: "{alias}"')
    chunk = text[idx:]
    start = chunk.index("value_template: >-")
    rest = chunk[start + len("value_template: >-") :]
    lines_out = []
    for line in rest.splitlines():
        if lines_out and line.lstrip().startswith("then:"):
            break
        lines_out.append(line)
    while lines_out and not lines_out[-1].strip():
        lines_out.pop()
    indents = [len(line) - len(line.lstrip(" ")) for line in lines_out if line.strip()]
    mi = min(indents) if indents else 0
    return "\n".join(line[mi:] if len(line) >= mi else line for line in lines_out)


def load_blueprint_text() -> str:
    return BLUEPRINT.read_text(encoding="utf-8")


def load_blueprint_data(text: str | None = None) -> dict:
    return yaml.load(text if text is not None else load_blueprint_text(), Loader=Loader)


def ha_float(value, default=0):
    try:
        if value is None or value == "":
            return float(default)
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def ha_bool(value):
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, (int, float)):
        return value != 0
    return str(value).lower() in ("true", "1", "yes", "on")


def ha_default(value, default="", boolean=False):
    if boolean:
        return default if value in (False, None, "", []) else value
    return default if value in (None, "") else value


def ha_as_timestamp(value, default=0):
    if value is None or value == "":
        return float(default)
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, datetime):
        return value.timestamp()
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


class Clock:
    def __init__(self, ts: float):
        self._ts = float(ts)

    def timestamp(self) -> float:
        return self._ts

    def strftime(self, fmt: str) -> str:
        return datetime.fromtimestamp(self._ts).strftime(fmt)


class StateObj:
    def __init__(self, state: str, last_changed: float):
        self.state = state
        self.last_changed = last_changed

    def __str__(self) -> str:
        return self.state


class StateMap:
    def __init__(self, sim: "ControllerSim"):
        self.sim = sim

    def __call__(self, entity_id: str) -> str:
        return self.sim.entities.get(entity_id, "unknown")

    def __getitem__(self, entity_id: str):
        if entity_id not in self.sim.entities:
            return None
        return StateObj(
            self.sim.entities.get(entity_id, "unknown"),
            self.sim.changed.get(entity_id, 0.0),
        )


class EntityDict(dict):
    def __init__(self, sim_ref, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._sim_ref = sim_ref

    def __setitem__(self, key, value):
        sim = self._sim_ref()
        if sim is not None and self.get(key) != value:
            sim.changed[key] = sim.ts
        super().__setitem__(key, value)

    def update(self, *args, **kwargs):
        data = dict(*args, **kwargs)
        for key, value in data.items():
            self[key] = value


class ControllerSim:
    """Carry runtime variables across eval cycles against the real Jinja template."""

    def __init__(self, eval_tpl: str, on_cond: str, off_cond: str, wait_tpl: str = ""):
        self.ts = datetime(2026, 6, 15, 12, 0, 0).timestamp()
        self.changed = {
            "binary_sensor.z1": self.ts,
            "binary_sensor.pir": self.ts,
            "binary_sensor.iz": self.ts,
            "cover.win": self.ts,
            "light.target": self.ts,
        }
        self.entities = EntityDict(
            lambda: self,
            {
                "binary_sensor.z1": "off",
                "binary_sensor.pir": "off",
                "binary_sensor.iz": "off",
                "cover.win": "closed",
                "light.target": "off",
            },
        )
        self.cfg = {
            "pir_configured": True,
            "interference_configured": False,
            "cover_configured": True,
            "main_zone_watchdog_enabled": False,
            "manual_override_enabled": False,
            "vypinacie_oneskorenie": 5,
            "pir_confirmation_window": 30,
            "pir_retention_seconds": 5,
            "interference_timeout": 10,
            "sensor_uncertainty_timeout": 600,
            "main_zone_watchdog_timeout": 60,
            "cmd_retry_seconds": 5,
            "cmd_retry_limit": 3,
            "startup_confirm_seconds": 8,
            "idle_wait_seconds": 15,
            "allow_time_start": "00:00:00",
            "allow_time_end": "00:00:00",
            "zone1_sensor_id": "binary_sensor.z1",
            "pir_sensor_id": "binary_sensor.pir",
            "interference_zone_sensor_id": "binary_sensor.iz",
            "window_cover_id": "cover.win",
            "target_light_id": "light.target",
            "debug_mode": False,
        }
        self.rt = self.base_rt()
        self.env = Environment(loader=BaseLoader(), undefined=StrictUndefined)
        self.env.filters["float"] = ha_float
        self.env.filters["bool"] = ha_bool
        self.env.filters["default"] = ha_default
        self.env.filters["as_timestamp"] = ha_as_timestamp
        self.tpl = self.env.from_string(eval_tpl)
        on_src = on_cond.strip()
        off_src = off_cond.strip()
        if not on_src.lstrip().startswith("{{"):
            on_src = "{{ " + on_src + " }}"
        if not off_src.lstrip().startswith("{{"):
            off_src = "{{ " + off_src + " }}"
        self.on_cond = self.env.from_string(on_src)
        self.off_cond = self.env.from_string(off_src)
        wait_src = wait_tpl.strip()
        if wait_src and not wait_src.lstrip().startswith("{{"):
            wait_src = "{{ " + wait_src + " }}"
        self.wait_tpl = self.env.from_string(wait_src) if wait_src else None
        self.commands: list[str] = []
        self.rejected_commands: list[str] = []

    @staticmethod
    def base_rt() -> dict:
        return {
            "occ_state": "VACANT",
            "vacancy_deadline": 0,
            "last_pir_motion_ts": 0,
            "entry_pir_ts": 0,
            "watchdog_deadline": 0,
            "uncertainty_deadline": 0,
            "startup_until": 0,
            "startup_fp2_since": 0,
            "vacancy_needs_pir": False,
            "watchdog_paused": False,
            "manual_suppress": False,
            "initialized": False,
            "last_cmd_dir": "",
            "last_cmd_ts": 0,
            "cmd_fail_count": 0,
            "last_desired": "",
            "prev_z1": "",
            "prev_iz": "",
            "prev_pir": "",
            "prev_cover": "",
            "prev_light": "",
            "prev_pir_changed": 0,
            "prev_z1_changed": 0,
            "prev_iz_changed": 0,
        }

    def set_state(self, entity_id: str, state: str) -> None:
        if self.entities.get(entity_id) != state:
            self.changed[entity_id] = self.ts
        self.entities[entity_id] = state

    def states(self, entity_id: str) -> str:
        return self.entities.get(entity_id, "unknown")

    def is_state(self, entity_id: str, st: str) -> bool:
        return self.states(entity_id) == st

    def restart(self) -> None:
        self.rt = self.base_rt()
        self.commands.clear()
        self.rejected_commands.clear()

    def advance_wait(self, apply_dispatch: bool = True, ack_light: bool = True) -> dict:
        wait_s = float(self.rt.get("wait_s") or self.cfg["idle_wait_seconds"])
        self.ts += max(wait_s, 0.25)
        return self.run(apply_dispatch=apply_dispatch, ack_light=ack_light)

    def run(self, apply_dispatch: bool = True, ack_light: bool = True) -> dict:
        state_map = StateMap(self)
        ctx = {
            **self.cfg,
            **self.rt,
            "now": lambda: Clock(self.ts),
            "states": state_map,
            "namespace": JinjaNamespace,
            "as_timestamp": ha_as_timestamp,
            "none": None,
        }
        rendered = self.tpl.render(**ctx).strip()
        ev = ast.literal_eval(rendered)
        self._apply(ev, apply_dispatch, ack_light)
        return ev

    def action_on_ok(self) -> bool:
        return self.on_cond.render(**self._action_ctx()).strip().lower() in ("true", "1", "yes")

    def action_off_ok(self) -> bool:
        return self.off_cond.render(**self._action_ctx()).strip().lower() in ("true", "1", "yes")

    def wait_triggered(self) -> bool:
        if self.wait_tpl is None:
            raise RuntimeError("wait_template was not loaded")
        rendered = self.wait_tpl.render(**self._wait_ctx()).strip().lower()
        return rendered in ("true", "1", "yes")

    def _action_ctx(self) -> dict:
        return {
            **self.cfg,
            **self.rt,
            "dispatch_light": self.rt.get("_dispatch", ""),
            "desired_light": self.rt.get("_desired", ""),
            "action_reason": self.rt.get("_reason", ""),
            "now": lambda: Clock(self.ts),
            "states": StateMap(self),
            "is_state": self.is_state,
            "as_timestamp": ha_as_timestamp,
            "none": None,
        }

    def _wait_ctx(self) -> dict:
        return {
            **self.cfg,
            **self.rt,
            "states": StateMap(self),
            "as_timestamp": ha_as_timestamp,
            "none": None,
        }

    def _apply(self, ev: dict, apply_dispatch: bool, ack_light: bool):
        for key, value in ev.items():
            if key not in (
                "z1_raw",
                "iz_raw",
                "pir_raw",
                "cover_raw",
                "light_raw",
                "z1_changed",
                "pir_changed",
                "iz_changed",
            ):
                self.rt[key] = value
        self.rt["prev_z1"] = ev["z1_raw"]
        self.rt["prev_iz"] = ev["iz_raw"]
        self.rt["prev_pir"] = ev["pir_raw"]
        self.rt["prev_cover"] = ev["cover_raw"]
        self.rt["prev_light"] = ev["light_raw"]
        self.rt["prev_z1_changed"] = ev.get("z1_changed", 0)
        self.rt["prev_pir_changed"] = ev.get("pir_changed", 0)
        self.rt["prev_iz_changed"] = ev.get("iz_changed", 0)
        self.rt["_desired"] = ev.get("desired", "")
        self.rt["_dispatch"] = ev.get("dispatch", "")
        self.rt["_reason"] = ev.get("reason", "")
        self.rt["wait_s"] = ev.get("wait_s", 15)
        if apply_dispatch and ev.get("dispatch") in ("on", "off"):
            light = self.entities.get(self.cfg["target_light_id"], "unknown")
            allowed = self.action_on_ok() if ev["dispatch"] == "on" else self.action_off_ok()
            if not allowed:
                self.rejected_commands.append(ev["dispatch"])
            elif light in ("on", "off") and light != ev["dispatch"]:
                self.rt["last_cmd_dir"] = ev["dispatch"]
                self.rt["last_cmd_ts"] = self.ts
                self.commands.append(ev["dispatch"])
                if ack_light:
                    self.set_state(self.cfg["target_light_id"], ev["dispatch"])


def load_templates() -> dict:
    text = load_blueprint_text()
    return {
        "eval": extract_eval_template(text),
        "on": extract_action_condition(text, "Zapnúť svetlo"),
        "off": extract_action_condition(text, "Vypnúť svetlo"),
        "wait": extract_wait_template(text),
        "text": text,
    }


def occupy(sim: ControllerSim, *, ack_light: bool = True) -> dict:
    sim.set_state("binary_sensor.z1", "off")
    sim.set_state("binary_sensor.pir", "off")
    sim.run(apply_dispatch=True, ack_light=ack_light)
    sim.set_state("binary_sensor.pir", "on")
    sim.ts += 1
    sim.run(apply_dispatch=True, ack_light=ack_light)
    sim.set_state("binary_sensor.z1", "on")
    sim.ts += 1
    ev = sim.run(apply_dispatch=True, ack_light=ack_light)
    assert sim.rt["occ_state"] == "OCCUPIED"
    if ack_light and sim.cfg["cover_configured"] and sim.entities.get("cover.win") in ("closed", "closing"):
        sim.ts += 1
        ev = sim.run(apply_dispatch=True, ack_light=True)
    return ev


def leave_until_vacant(sim: ControllerSim, *, keep_pir_on: bool) -> dict:
    sim.set_state("binary_sensor.z1", "off")
    if not keep_pir_on:
        sim.set_state("binary_sensor.pir", "off")
    sim.ts += 1
    ev = sim.run()
    guard = 0
    while sim.rt["occ_state"] != "VACANT" and guard < 40:
        sim.ts += 1
        ev = sim.run()
        guard += 1
    assert sim.rt["occ_state"] == "VACANT"
    return ev
