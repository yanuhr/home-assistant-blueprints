"""Evaluate the real presence-based_light_control V10.3 YAML Jinja templates."""
from __future__ import annotations

import ast
import re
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


class Clock:
    def __init__(self, ts: float):
        self._ts = float(ts)

    def timestamp(self) -> float:
        return self._ts

    def strftime(self, fmt: str) -> str:
        return datetime.fromtimestamp(self._ts).strftime(fmt)


class ControllerSim:
    """Carry runtime variables across eval cycles against the real Jinja template."""

    def __init__(self, eval_tpl: str, on_cond: str, off_cond: str):
        self.ts = datetime(2026, 6, 15, 12, 0, 0).timestamp()
        self.entities: dict[str, str] = {
            "binary_sensor.z1": "off",
            "binary_sensor.pir": "off",
            "binary_sensor.iz": "off",
            "cover.win": "closed",
            "light.target": "off",
        }
        self.cfg = {
            "pir_configured": True,
            "interference_configured": False,
            "cover_configured": True,
            "strict_antighost_recovery": True,
            "main_zone_watchdog_enabled": False,
            "manual_override_enabled": False,
            "vypinacie_oneskorenie": 5,
            "pir_confirmation_window": 30,
            "pir_retention_seconds": 5,
            "interference_timeout": 10,
            "return_window_seconds": 60,
            "sensor_uncertainty_timeout": 600,
            "main_zone_watchdog_timeout": 60,
            "cmd_ack_seconds": 8,
            "cmd_retry_seconds": 5,
            "cmd_retry_limit": 3,
            "return_confirm_seconds": 5,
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
        self.tpl = self.env.from_string(eval_tpl)
        on_src = on_cond.strip()
        off_src = off_cond.strip()
        if not on_src.lstrip().startswith("{{"):
            on_src = "{{ " + on_src + " }}"
        if not off_src.lstrip().startswith("{{"):
            off_src = "{{ " + off_src + " }}"
        self.on_cond = self.env.from_string(on_src)
        self.off_cond = self.env.from_string(off_src)
        self.commands: list[str] = []
        self.rejected_commands: list[str] = []

    @staticmethod
    def base_rt() -> dict:
        return {
            "occ_state": "VACANT",
            "pir_seen_on": False,
            "pir_confirm_until": 0,
            "pir_confirm_consumed": False,
            "pir_confirm_origin": "",
            "last_pir_motion_ts": 0,
            "vacancy_pir_until": 0,
            "vacancy_deadline": 0,
            "interference_deadline": 0,
            "watchdog_deadline": 0,
            "uncertainty_deadline": 0,
            "return_until": 0,
            "return_fp2_since": 0,
            "return_armed": False,
            "pir_hold_ok": False,
            "startup_fp2_since": 0,
            "startup_recovery_done": False,
            "watchdog_paused": False,
            "cmd_fail_count": 0,
            "prev_time_allowed": "",
            "pending_light_off_deadline": 0,
            "pending_cmd": "",
            "pending_ack_until": 0,
            "pending_cmd_reason": "",
            "obsolete_cmd": "",
            "obsolete_until": 0,
            "last_cmd_attempt_ts": 0,
            "last_cmd_dir": "",
            "auth_until": 0,
            "cover_off_priority": False,
            "invalidation_reason": "",
            "manual_suppress": False,
            "initialized": False,
            "prev_z1": "",
            "prev_iz": "",
            "prev_pir": "",
            "prev_cover": "",
            "prev_light": "",
        }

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
        ctx = {
            **self.cfg,
            **self.rt,
            "now": lambda: Clock(self.ts),
            "states": self.states,
            "namespace": JinjaNamespace,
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

    def _action_ctx(self) -> dict:
        return {
            **self.cfg,
            **self.rt,
            "dispatch_light": self.rt.get("_dispatch", ""),
            "action_reason": self.rt.get("_reason", ""),
            "cover_off_priority": self.rt.get("cover_off_priority", False),
            "now": lambda: Clock(self.ts),
            "states": self.states,
            "is_state": self.is_state,
            "none": None,
        }

    def _apply(self, ev: dict, apply_dispatch: bool, ack_light: bool):
        keys = [
            "occ_state",
            "pir_seen_on",
            "pir_confirm_until",
            "pir_confirm_consumed",
            "pir_confirm_origin",
            "last_pir_motion_ts",
            "vacancy_pir_until",
            "vacancy_deadline",
            "interference_deadline",
            "watchdog_deadline",
            "uncertainty_deadline",
            "return_until",
            "return_fp2_since",
            "return_armed",
            "pir_hold_ok",
            "startup_fp2_since",
            "startup_recovery_done",
            "watchdog_paused",
            "cmd_fail_count",
            "prev_time_allowed",
            "pending_light_off_deadline",
            "pending_cmd",
            "pending_ack_until",
            "pending_cmd_reason",
            "obsolete_cmd",
            "obsolete_until",
            "last_cmd_attempt_ts",
            "last_cmd_dir",
            "auth_until",
            "cover_off_priority",
            "invalidation_reason",
            "manual_suppress",
            "initialized",
            "diag_block_reason",
            "pir_age_s",
            "pir_episode_eligible",
            "main_retain",
            "pir_retention_active",
            "interference_retain",
            "dropout_eligible",
            "vac_remain_s",
            "auth_remain_s",
            "diag_debug",
            "diag_occ",
            "reject_ghost",
            "wait_s",
        ]
        for key in keys:
            if key in ev:
                self.rt[key] = ev[key]
        self.rt["prev_z1"] = ev["z1_raw"]
        self.rt["prev_iz"] = ev["iz_raw"]
        self.rt["prev_pir"] = ev["pir_raw"]
        self.rt["prev_cover"] = ev["cover_raw"]
        self.rt["prev_light"] = ev["light_raw"]
        self.rt["_desired"] = ev.get("desired", "")
        self.rt["_dispatch"] = ev.get("dispatch", "")
        self.rt["_reason"] = ev.get("reason", "")
        if apply_dispatch and ev.get("dispatch") in ("on", "off"):
            light = self.entities.get(self.cfg["target_light_id"], "unknown")
            allowed = self.action_on_ok() if ev["dispatch"] == "on" else self.action_off_ok()
            if not allowed:
                self.rejected_commands.append(ev["dispatch"])
            elif light in ("on", "off") and light != ev["dispatch"]:
                self.rt["pending_cmd"] = ev["dispatch"]
                self.rt["pending_ack_until"] = self.ts + float(self.cfg["cmd_ack_seconds"])
                self.rt["pending_cmd_reason"] = ev.get("reason", "")
                self.rt["last_cmd_attempt_ts"] = self.ts
                self.rt["last_cmd_dir"] = ev["dispatch"]
                self.commands.append(ev["dispatch"])
                if ack_light:
                    self.entities[self.cfg["target_light_id"]] = ev["dispatch"]


def load_templates() -> dict:
    text = load_blueprint_text()
    return {
        "eval": extract_eval_template(text),
        "on": extract_action_condition(text, "Zapnúť svetlo"),
        "off": extract_action_condition(text, "Vypnúť svetlo"),
        "text": text,
    }


def occupy(sim: ControllerSim, *, ack_light: bool = True) -> dict:
    sim.entities["binary_sensor.z1"] = "off"
    sim.entities["binary_sensor.pir"] = "off"
    sim.run(apply_dispatch=True, ack_light=ack_light)
    sim.entities["binary_sensor.pir"] = "on"
    sim.ts += 1
    sim.run(apply_dispatch=True, ack_light=ack_light)
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 1
    ev = sim.run(apply_dispatch=True, ack_light=ack_light)
    assert sim.rt["occ_state"] == "OCCUPIED"
    if ack_light and sim.cfg["cover_configured"] and sim.entities.get("cover.win") in ("closed", "closing"):
        sim.ts += 1
        ev = sim.run(apply_dispatch=True, ack_light=True)
    return ev


def leave_until_vacant(sim: ControllerSim, *, keep_pir_on: bool) -> dict:
    sim.entities["binary_sensor.z1"] = "off"
    if not keep_pir_on:
        sim.entities["binary_sensor.pir"] = "off"
    sim.ts += 1
    ev = sim.run()
    guard = 0
    while sim.rt["occ_state"] != "VACANT" and guard < 40:
        sim.ts += 1
        ev = sim.run()
        guard += 1
    assert sim.rt["occ_state"] == "VACANT"
    return ev
