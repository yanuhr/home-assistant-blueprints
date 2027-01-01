"""Offline regression tests for the DEV humidity dehumidifier blueprint.

These tests evaluate the real blueprint Jinja templates.
Live Home Assistant runtime is not executed.
"""
from __future__ import annotations

import math
from pathlib import Path

import yaml
from jinja2 import BaseLoader, Environment, StrictUndefined, Undefined

ROOT = Path(__file__).resolve().parents[1]
BLUEPRINT = ROOT / "blueprints" / "automation" / "yanuhr" / "humidity_dehumidifier.yaml"
PROD_BLUEPRINT = ROOT.parent / "blueprints" / "automation" / "yanuhr" / "humidity_dehumidifier.yaml"

SENSOR = "sensor.humidity"
SWITCH = "switch.dehumidifier"


class Loader(yaml.SafeLoader):
    pass


Loader.add_constructor("!input", lambda loader, node: loader.construct_scalar(node))


def load_blueprint_text(path: Path = BLUEPRINT) -> str:
    return path.read_text(encoding="utf-8")


def load_blueprint_data(path: Path = BLUEPRINT) -> dict:
    return yaml.load(load_blueprint_text(path), Loader=Loader)


def ha_float(value, default=0):
    if isinstance(value, Undefined):
        value = None
    try:
        if value is None or value == "":
            raise ValueError("empty")
        result = float(value)
        if not math.isfinite(result):
            raise ValueError("non-finite")
        return result
    except (TypeError, ValueError):
        try:
            return float(default)
        except (TypeError, ValueError):
            return default


def ha_is_number(value) -> bool:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return False
    return math.isfinite(result)


class StateObj:
    def __init__(self, entity_id: str, state: str):
        self.entity_id = entity_id
        self.state = state

    def __str__(self) -> str:
        return self.state


class HumiditySim:
    def __init__(self) -> None:
        data = load_blueprint_data()
        self.env = Environment(loader=BaseLoader(), undefined=StrictUndefined)
        self.env.filters["float"] = ha_float
        self.env.tests["number"] = ha_is_number
        self.desired_tpl = self.env.from_string(data["actions"][0]["variables"]["desired_action"])
        turn_on = data["actions"][1]["choose"][0]["conditions"]
        turn_off = data["actions"][1]["choose"][1]["conditions"]
        self.turn_on_desired_tpl = self.env.from_string(turn_on[0]["value_template"])
        self.turn_on_live_tpl = self.env.from_string(turn_on[1]["value_template"])
        self.turn_off_desired_tpl = self.env.from_string(turn_off[0]["value_template"])
        self.turn_off_live_tpl = self.env.from_string(turn_off[1]["value_template"])
        self.entities = {SENSOR: "45", SWITCH: "off"}
        self.cfg = {
            "humidity_sensor": SENSOR,
            "dehumidifier_switch": SWITCH,
            "humidity_high": 50,
            "humidity_low": 40,
        }
        self.commands: list[str] = []
        self.device_delay = False
        self.service_fail = False
        self.last_desired = "none"
        self.last_trigger = self._trigger("ha_start")

    def _trigger(self, trigger_id: str, from_state: str | None = None, to_state: str | None = None) -> dict:
        trigger = {"id": trigger_id, "platform": "state"}
        if from_state is not None:
            trigger["from_state"] = StateObj(SENSOR, from_state)
        else:
            trigger["from_state"] = None
        if to_state is not None:
            trigger["to_state"] = StateObj(SENSOR, to_state)
        return trigger

    def states(self, entity_id: str) -> str:
        return self.entities.get(entity_id, "unknown")

    def _ctx(self, extra: dict | None = None) -> dict:
        ctx = dict(self.cfg)
        ctx.update(
            {
                "states": self.states,
                "is_number": ha_is_number,
                "trigger": self.last_trigger,
                "desired_action": self.last_desired,
            }
        )
        if extra:
            ctx.update(extra)
        return ctx

    def evaluate(self, trigger_id: str, from_state: str | None = None) -> str:
        self.last_trigger = self._trigger(trigger_id, from_state, self.entities[SENSOR])
        rendered = self.desired_tpl.render(**self._ctx()).strip()
        self.last_desired = rendered
        return rendered

    def live_turn_on_ok(self) -> bool:
        desired = self.turn_on_desired_tpl.render(**self._ctx()).strip()
        live = self.turn_on_live_tpl.render(**self._ctx()).strip()
        return desired == "True" and live == "True"

    def live_turn_off_ok(self) -> bool:
        desired = self.turn_off_desired_tpl.render(**self._ctx()).strip()
        live = self.turn_off_live_tpl.render(**self._ctx()).strip()
        return desired == "True" and live == "True"

    def commit(self) -> str | None:
        if self.live_turn_on_ok():
            return self._send("turn_on")
        if self.live_turn_off_ok():
            return self._send("turn_off")
        return None

    def _send(self, action: str) -> str:
        self.commands.append(action)
        if self.service_fail:
            return action
        if not self.device_delay:
            self.entities[SWITCH] = "on" if action == "turn_on" else "off"
        return action

    def run(self, trigger_id: str, from_state: str | None = None) -> str | None:
        self.evaluate(trigger_id, from_state)
        return self.commit()

    def humidity_changed(self, value: str) -> str | None:
        previous = self.entities[SENSOR]
        self.entities[SENSOR] = value
        return self.run("humidity_changed", previous)

    def restart(self) -> str | None:
        return self.run("ha_start")

    def reload(self) -> str | None:
        return self.run("automation_reloaded")

    def restore_switch(self, value: str = "off") -> str | None:
        self.entities[SWITCH] = value
        return self.run("dehumidifier_available")


def test_blueprint_inputs_defaults_and_architecture():
    text = load_blueprint_text()
    data = load_blueprint_data()
    inputs = data["blueprint"]["input"]
    assert data["blueprint"]["homeassistant"]["min_version"] == "2024.10.0"
    for key in ("humidity_sensor", "dehumidifier_switch", "humidity_high", "humidity_low"):
        assert key in inputs
    assert inputs["humidity_high"]["default"] == 50
    assert inputs["humidity_low"]["default"] == 40
    assert data["mode"] == "queued"
    assert data["max"] == 25
    trigger_ids = [item["id"] for item in data["triggers"]]
    assert trigger_ids == [
        "humidity_changed",
        "ha_start",
        "automation_reloaded",
        "dehumidifier_available",
    ]
    humidity_trigger = data["triggers"][0]
    assert humidity_trigger["trigger"] == "state"
    assert "to" in humidity_trigger
    assert humidity_trigger["to"] is None
    assert "numeric_state" not in text
    assert "input_boolean" not in text
    assert "input_number" not in text
    assert "script." not in text
    assert "time_pattern" not in text
    assert BLUEPRINT.exists()


def test_production_blueprint_unchanged():
    prod = load_blueprint_text(PROD_BLUEPRINT)
    assert "numeric_state" in prod
    assert "mode: single" in prod
    assert PROD_BLUEPRINT.exists()
    assert BLUEPRINT.resolve() != PROD_BLUEPRINT.resolve()


def test_turn_on_above_high_threshold():
    sim = HumiditySim()
    sim.entities[SWITCH] = "off"
    assert sim.humidity_changed("51") == "turn_on"
    assert sim.entities[SWITCH] == "on"
    assert sim.commands == ["turn_on"]


def test_turn_off_below_low_threshold():
    sim = HumiditySim()
    sim.entities[SENSOR] = "45"
    sim.entities[SWITCH] = "on"
    assert sim.humidity_changed("39") == "turn_off"
    assert sim.entities[SWITCH] == "off"
    assert sim.commands == ["turn_off"]


def test_exact_boundary_values_keep_current_state():
    sim = HumiditySim()
    sim.entities[SWITCH] = "off"
    assert sim.humidity_changed("50") is None
    assert sim.entities[SWITCH] == "off"
    sim.entities[SWITCH] = "on"
    sim.entities[SENSOR] = "45"
    assert sim.humidity_changed("40") is None
    assert sim.entities[SWITCH] == "on"
    assert sim.commands == []


def test_hysteresis_neutral_band_keeps_state():
    sim = HumiditySim()
    sim.entities[SWITCH] = "off"
    assert sim.humidity_changed("51") == "turn_on"
    assert sim.humidity_changed("49") is None
    assert sim.entities[SWITCH] == "on"
    assert sim.humidity_changed("45") is None
    assert sim.entities[SWITCH] == "on"
    assert sim.humidity_changed("39") == "turn_off"
    assert sim.humidity_changed("45") is None
    assert sim.entities[SWITCH] == "off"
    assert sim.commands == ["turn_on", "turn_off"]


def test_manual_off_is_respected_until_next_crossing():
    sim = HumiditySim()
    sim.entities[SENSOR] = "60"
    sim.entities[SWITCH] = "on"
    sim.entities[SWITCH] = "off"
    assert sim.humidity_changed("61") is None
    assert sim.entities[SWITCH] == "off"
    assert sim.humidity_changed("49") is None
    assert sim.humidity_changed("51") == "turn_on"
    assert sim.commands == ["turn_on"]


def test_manual_on_is_respected_until_next_crossing():
    sim = HumiditySim()
    sim.entities[SENSOR] = "30"
    sim.entities[SWITCH] = "off"
    sim.entities[SWITCH] = "on"
    assert sim.humidity_changed("29") is None
    assert sim.entities[SWITCH] == "on"
    assert sim.humidity_changed("41") is None
    assert sim.humidity_changed("39") == "turn_off"
    assert sim.commands == ["turn_off"]


def test_restart_high_low_and_neutral_humidity():
    high = HumiditySim()
    high.entities[SENSOR] = "62"
    high.entities[SWITCH] = "off"
    assert high.restart() == "turn_on"
    assert high.commands == ["turn_on"]

    low = HumiditySim()
    low.entities[SENSOR] = "28"
    low.entities[SWITCH] = "on"
    assert low.restart() == "turn_off"
    assert low.commands == ["turn_off"]

    high_on = HumiditySim()
    high_on.entities[SENSOR] = "62"
    high_on.entities[SWITCH] = "on"
    assert high_on.restart() is None

    low_off = HumiditySim()
    low_off.entities[SENSOR] = "28"
    low_off.entities[SWITCH] = "off"
    assert low_off.restart() is None

    neutral_off = HumiditySim()
    neutral_off.entities[SENSOR] = "45"
    neutral_off.entities[SWITCH] = "off"
    assert neutral_off.restart() is None

    neutral_on = HumiditySim()
    neutral_on.entities[SENSOR] = "45"
    neutral_on.entities[SWITCH] = "on"
    assert neutral_on.restart() is None
    assert high_on.commands == []
    assert low_off.commands == []
    assert neutral_off.commands == []
    assert neutral_on.commands == []


def test_reload_reevaluates_current_state():
    sim = HumiditySim()
    sim.entities[SENSOR] = "70"
    sim.entities[SWITCH] = "off"
    assert sim.reload() == "turn_on"
    assert sim.commands == ["turn_on"]


def test_delayed_entity_init_then_availability_restore():
    sim = HumiditySim()
    sim.entities[SENSOR] = "unavailable"
    sim.entities[SWITCH] = "unavailable"
    assert sim.restart() is None
    sim.entities[SENSOR] = "65"
    assert sim.run("humidity_changed", "unavailable") is None
    assert sim.commands == []
    assert sim.entities[SWITCH] == "unavailable"
    assert sim.restore_switch("off") == "turn_on"
    assert sim.commands == ["turn_on"]


def test_humidity_availability_restore_reevaluates():
    sim = HumiditySim()
    sim.entities[SENSOR] = "unavailable"
    sim.entities[SWITCH] = "off"
    assert sim.humidity_changed("58") == "turn_on"
    assert sim.commands == ["turn_on"]


def test_unavailable_entities_do_not_act():
    sim = HumiditySim()
    sim.entities[SENSOR] = "70"
    sim.entities[SWITCH] = "unavailable"
    assert sim.run("humidity_changed", "40") is None
    sim.entities[SENSOR] = "unavailable"
    sim.entities[SWITCH] = "off"
    assert sim.humidity_changed("unavailable") is None
    assert sim.commands == []


def test_invalid_values_and_configuration_do_not_act():
    for value in ("nan", "NaN", "inf", "-inf", "infinity", "abc", "", "-1", "101", "unknown"):
        sim = HumiditySim()
        sim.entities[SWITCH] = "off"
        sim.entities[SENSOR] = "45"
        assert sim.humidity_changed(value) is None
        assert sim.commands == []

    sim = HumiditySim()
    sim.cfg["humidity_low"] = 50
    sim.cfg["humidity_high"] = 50
    sim.entities[SWITCH] = "off"
    assert sim.humidity_changed("80") is None
    assert sim.restart() is None

    inverted = HumiditySim()
    inverted.cfg["humidity_low"] = 60
    inverted.cfg["humidity_high"] = 40
    inverted.entities[SWITCH] = "on"
    inverted.entities[SENSOR] = "20"
    assert inverted.restart() is None
    assert inverted.commands == []


def test_redundant_commands_are_not_sent():
    sim = HumiditySim()
    sim.entities[SENSOR] = "45"
    sim.entities[SWITCH] = "on"
    assert sim.humidity_changed("60") is None
    assert sim.entities[SWITCH] == "on"
    sim.entities[SWITCH] = "off"
    sim.entities[SENSOR] = "45"
    assert sim.humidity_changed("20") is None
    assert sim.entities[SWITCH] == "off"
    assert sim.commands == []


def test_state_change_between_condition_and_command_blocks_action():
    sim = HumiditySim()
    sim.entities[SWITCH] = "off"
    sim.entities[SENSOR] = "45"
    previous = sim.entities[SENSOR]
    sim.entities[SENSOR] = "55"
    assert sim.evaluate("humidity_changed", previous) == "turn_on"
    sim.entities[SENSOR] = "30"
    assert sim.commit() is None
    assert sim.commands == []
    assert sim.entities[SWITCH] == "off"

    sim.entities[SENSOR] = "45"
    sim.entities[SWITCH] = "on"
    previous = sim.entities[SENSOR]
    sim.entities[SENSOR] = "20"
    assert sim.evaluate("humidity_changed", previous) == "turn_off"
    sim.entities[SWITCH] = "off"
    assert sim.commit() is None
    assert sim.commands == []


def test_rapid_humidity_changes_use_latest_live_state():
    sim = HumiditySim()
    sim.entities[SWITCH] = "off"
    assert sim.humidity_changed("55") == "turn_on"
    assert sim.humidity_changed("30") == "turn_off"
    assert sim.commands == ["turn_on", "turn_off"]
    assert sim.entities[SWITCH] == "off"


def test_delayed_or_failed_device_response_does_not_retry_unbounded():
    delayed = HumiditySim()
    delayed.device_delay = True
    delayed.entities[SWITCH] = "off"
    assert delayed.humidity_changed("55") == "turn_on"
    assert delayed.entities[SWITCH] == "off"
    assert delayed.humidity_changed("56") is None
    assert delayed.commands == ["turn_on"]

    failed = HumiditySim()
    failed.service_fail = True
    failed.entities[SWITCH] = "off"
    assert failed.humidity_changed("55") == "turn_on"
    assert failed.entities[SWITCH] == "off"
    assert failed.humidity_changed("57") is None
    assert failed.commands == ["turn_on"]
    failed.service_fail = False
    assert failed.humidity_changed("49") is None
    assert failed.humidity_changed("51") == "turn_on"
    assert failed.commands == ["turn_on", "turn_on"]
