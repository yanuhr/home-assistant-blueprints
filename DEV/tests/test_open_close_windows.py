"""Regression tests for DEV window open/close monitoring.

Templates are rendered with Home Assistant Core 2026.12.0.
These tests do not deliver notifications to a phone.
"""
from __future__ import annotations

import asyncio
import logging
import subprocess
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace

import yaml
from homeassistant import loader
from homeassistant.bootstrap import async_from_config_dict
from homeassistant.core import HomeAssistant
from homeassistant.helpers.template import Template

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
BLUEPRINT = ROOT / "blueprints" / "automation" / "yanuhr" / "open_close_windows.yaml"
PROD_WINDOWS = REPO / "blueprints" / "automation" / "yanuhr" / "open_close_windows.yaml"

WINDOW = "binary_sensor.kitchen_window"
WINDOW_B = "binary_sensor.bedroom_window"
NOTIFY = "notify.mobile_app_phone"

_HA_LOCK = threading.Lock()
_HA_HASS: HomeAssistant | None = None


class Loader(yaml.SafeLoader):
    pass


Loader.add_constructor("!input", lambda loader, node: loader.construct_scalar(node))


def load_blueprint_data() -> dict:
    return yaml.load(BLUEPRINT.read_text(encoding="utf-8"), Loader=Loader)


def _start_hass() -> HomeAssistant:
    ready = threading.Event()
    holder: dict[str, HomeAssistant] = {}

    def runner() -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        async def boot() -> HomeAssistant:
            config_dir = tempfile.mkdtemp(prefix="ha-windows-tests-")
            raw = HomeAssistant(config_dir)
            loader.async_setup(raw)
            hass = await async_from_config_dict(
                {"homeassistant": {"name": "Windows tests", "time_zone": "UTC"}},
                raw,
            )
            if hass is None:
                raise RuntimeError("Home Assistant 2026.12.0 bootstrap failed")
            return hass

        holder["hass"] = loop.run_until_complete(boot())
        ready.set()
        loop.run_forever()

    thread = threading.Thread(target=runner, name="ha-windows-renderer", daemon=True)
    thread.start()
    if not ready.wait(timeout=60):
        raise RuntimeError("Home Assistant 2026.12.0 renderer did not start")
    return holder["hass"]


def ha_hass() -> HomeAssistant:
    global _HA_HASS
    with _HA_LOCK:
        if _HA_HASS is None:
            logging.getLogger("homeassistant").setLevel(logging.WARNING)
            _HA_HASS = _start_hass()
        return _HA_HASS


def ha_render(template: str, variables: dict, parse_result: bool = True):
    hass = ha_hass()
    compiled = Template(str(template), hass)

    async def _render():
        return compiled.async_render(variables, parse_result=parse_result)

    return asyncio.run_coroutine_threadsafe(_render(), hass.loop).result(timeout=15)


def set_ha_state(entity_id: str, state: str, friendly_name: str | None = None, attributes: dict | None = None):
    hass = ha_hass()
    current = hass.states.get(entity_id)
    attrs = dict(current.attributes) if current is not None and attributes is None else dict(attributes or {})
    if friendly_name is not None:
        attrs["friendly_name"] = friendly_name
    if attributes == {}:
        attrs.pop("friendly_name", None)

    async def _set():
        hass.states.async_set(entity_id, state, attrs)
        await hass.async_block_till_done()

    asyncio.run_coroutine_threadsafe(_set(), hass.loop).result(timeout=10)


class WindowSim:
    def __init__(self, sensors=None, services=None):
        self.data = load_blueprint_data()
        self.sensors = list(sensors or [WINDOW, WINDOW_B])
        self.services = services if services is not None else [NOTIFY]
        self.states: dict[str, str] = {}
        self.sent: list[dict] = []
        self.failed: list[str] = []
        self.notify_fail: set[str] = set()
        for sensor in self.sensors:
            self.states[sensor] = "off"
            set_ha_state(sensor, "off", friendly_name=sensor.split(".", 1)[1].replace("_", " ").title())

    def context(self, extra: dict | None = None) -> dict:
        data = {
            "window_sensors": self.sensors,
            "notification_services": self.services,
        }
        if extra:
            data.update(extra)
        return data

    def render(self, template, extra=None, parse_result=True):
        if not isinstance(template, str):
            return template
        if "{{" not in template and "{%" not in template:
            return template
        return ha_render(template, self.context(extra), parse_result=parse_result)

    def condition(self, template, extra=None) -> bool:
        return str(self.render(template, extra, parse_result=False)).strip().lower() == "true"

    def trigger_for(self, entity_id: str, from_state: str | None, to_state: str):
        trigger_id = None
        for trig in self.data["triggers"]:
            entities = trig["entity_id"]
            if isinstance(entities, str):
                entities = [entities]
            # !input is stored as the input name in this test loader.
            watched = self.sensors if entities == ["window_sensors"] or entities == "window_sensors" else entities
            if entity_id in watched and from_state == trig.get("from") and to_state == trig.get("to"):
                trigger_id = trig.get("id")
                break
        if trigger_id is None:
            return None
        return SimpleNamespace(
            id=trigger_id,
            platform="state",
            entity_id=entity_id,
            from_state=None if from_state is None else SimpleNamespace(state=from_state),
            to_state=SimpleNamespace(state=to_state),
        )

    def conditions_pass(self, trigger) -> bool:
        extra = {"trigger": trigger} if trigger is not None else {}
        for condition in self.data.get("conditions") or []:
            template = condition.get("value_template")
            if template and not self.condition(template, extra):
                return False
        return True

    def fire(self, entity_id: str, from_state: str | None, to_state: str, attributes: dict | None = None) -> dict:
        self.states[entity_id] = to_state
        set_ha_state(entity_id, to_state, attributes=attributes)
        trigger = self.trigger_for(entity_id, from_state, to_state)
        if trigger is None or not self.conditions_pass(trigger):
            return {"stopped": "trigger", "sent": [], "vars": {}}
        return self.execute(trigger)

    def execute(self, trigger, skip_conditions=False) -> dict:
        run_vars = {"trigger": trigger} if trigger is not None else {}
        stopped = None
        run_sent: list[dict] = []
        ctx = dict(run_vars)
        for key, value in (self.data.get("variables") or {}).items():
            resolved = self.services if value == "notification_services" else value
            run_vars[key] = resolved
            ctx[key] = resolved

        def run_steps(steps):
            nonlocal stopped
            for step in steps or []:
                if stopped:
                    return
                if "variables" in step:
                    for key, template in step["variables"].items():
                        run_vars[key] = self.render(template, ctx)
                        ctx[key] = run_vars[key]
                    continue
                if "if" in step:
                    if self.condition(step["if"][0]["value_template"], ctx):
                        run_steps(step.get("then") or [])
                    continue
                if "stop" in step:
                    stopped = step["stop"]
                    return
                if "repeat" in step:
                    items = self.render(step["repeat"]["for_each"], ctx)
                    if isinstance(items, str):
                        items = [items]
                    action = step["repeat"]["sequence"][0]
                    for item in items or []:
                        item_ctx = {**ctx, "repeat": {"item": item}}
                        service = self.render(action["action"], item_ctx)
                        payload = {
                            "service": service,
                            "title": self.render(action["data"]["title"], item_ctx),
                            "message": self.render(action["data"]["message"], item_ctx),
                            "continue_on_error": bool(action.get("continue_on_error")),
                        }
                        if service in self.notify_fail:
                            self.failed.append(service)
                            if not payload["continue_on_error"]:
                                break
                            continue
                        self.sent.append(payload)
                        run_sent.append(payload)

        if not skip_conditions and self.data.get("conditions") and (trigger is None or not self.conditions_pass(trigger)):
            stopped = "condition"
        else:
            run_steps(self.data["actions"])
        return {"stopped": stopped, "sent": run_sent, "vars": dict(run_vars)}


def messages(result: dict) -> list[str]:
    return [item["message"] for item in result["sent"]]


def test_blueprint_structure_and_input_ids():
    data = load_blueprint_data()
    text = BLUEPRINT.read_text(encoding="utf-8")
    assert data["blueprint"]["homeassistant"]["min_version"] == "2026.12.0"
    assert set(data["blueprint"]["input"]) == {"window_sensors", "notification_services"}
    selector = data["blueprint"]["input"]["window_sensors"]["selector"]["entity"]
    assert selector["multiple"] is True
    assert selector["filter"] == [{"domain": "binary_sensor", "device_class": "window"}]
    assert data["mode"] == "queued"
    assert data["max"] == 20
    assert data["triggers"][0]["from"] == "off" and data["triggers"][0]["to"] == "on"
    assert data["triggers"][1]["from"] == "on" and data["triggers"][1]["to"] == "off"
    assert "platform:" not in text
    assert "service:" not in text
    assert "input_boolean" not in text
    assert "delay:" not in text


def test_open_and_close_notify_immediately_from_the_event():
    sim = WindowSim(sensors=[WINDOW])
    set_ha_state(WINDOW, "off", friendly_name="Kuchynské okno")
    opened = sim.fire(WINDOW, "off", "on")
    assert messages(opened) == ["Kuchynské okno: Otvorené"]
    set_ha_state(WINDOW, "on", friendly_name="Kuchynské okno")
    closed = sim.fire(WINDOW, "on", "off")
    assert messages(closed) == ["Kuchynské okno: Zatvorené"]


def test_notification_uses_trigger_event_not_later_sensor_state():
    sim = WindowSim(sensors=[WINDOW])
    set_ha_state(WINDOW, "off", friendly_name="Kuchynské okno")
    trigger = sim.trigger_for(WINDOW, "off", "on")
    set_ha_state(WINDOW, "off", friendly_name="Kuchynské okno")
    result = sim.execute(trigger)
    assert messages(result) == ["Kuchynské okno: Otvorené"]


def test_missing_friendly_name_falls_back_to_entity_id():
    sim = WindowSim(sensors=[WINDOW])
    set_ha_state(WINDOW, "off", attributes={})
    opened = sim.fire(WINDOW, "off", "on", attributes={})
    assert messages(opened) == [f"{WINDOW}: Otvorené"]


def test_notification_services_are_normalized_and_one_failure_does_not_stop_others():
    sim = WindowSim(sensors=[WINDOW], services=[" notify.one ", "notify.one", "", "notify.two"])
    set_ha_state(WINDOW, "off", friendly_name="Kuchynské okno")
    sim.notify_fail.add("notify.one")
    result = sim.fire(WINDOW, "off", "on")
    assert result["vars"]["notify_services"] == ["notify.one", "notify.two"]
    assert sim.failed == ["notify.one"]
    assert [item["service"] for item in result["sent"]] == ["notify.two"]
    assert result["sent"][0]["continue_on_error"] is True


def test_manual_run_without_trigger_sends_nothing():
    sim = WindowSim(sensors=[WINDOW])
    set_ha_state(WINDOW, "on", friendly_name="Kuchynské okno")
    manual = sim.execute(None, skip_conditions=True)
    skipped = sim.execute(SimpleNamespace(platform=None), skip_conditions=True)
    missing_id = sim.execute(
        SimpleNamespace(platform="state", entity_id=WINDOW, to_state=SimpleNamespace(state="on")),
        skip_conditions=True,
    )
    assert manual["sent"] == []
    assert skipped["sent"] == []
    assert missing_id["sent"] == []
    assert manual["stopped"]
    assert skipped["stopped"]
    assert missing_id["stopped"]
    assert sim.sent == []


def test_startup_unavailable_restore_and_attribute_changes_do_not_notify():
    sim = WindowSim(sensors=[WINDOW])
    assert sim.fire(WINDOW, None, "on")["sent"] == []
    assert sim.fire(WINDOW, "unavailable", "on")["sent"] == []
    assert sim.fire(WINDOW, "on", "unavailable")["sent"] == []
    assert sim.fire(WINDOW, "unavailable", "off")["sent"] == []
    assert sim.fire(WINDOW, "off", "off", attributes={"battery": 40})["sent"] == []
    assert sim.sent == []


def test_concurrent_window_events_each_notify():
    sim = WindowSim()
    set_ha_state(WINDOW, "off", friendly_name="Kuchynské okno")
    set_ha_state(WINDOW_B, "off", friendly_name="Spálňové okno")
    first = sim.fire(WINDOW, "off", "on")
    second = sim.fire(WINDOW_B, "off", "on")
    third = sim.fire(WINDOW, "on", "off")
    assert messages(first) == ["Kuchynské okno: Otvorené"]
    assert messages(second) == ["Spálňové okno: Otvorené"]
    assert messages(third) == ["Kuchynské okno: Zatvorené"]
    assert [item["message"] for item in sim.sent] == [
        "Kuchynské okno: Otvorené",
        "Spálňové okno: Otvorené",
        "Kuchynské okno: Zatvorené",
    ]


def test_empty_notification_services_send_nothing():
    sim = WindowSim(sensors=[WINDOW], services=["", "  "])
    set_ha_state(WINDOW, "off", friendly_name="Kuchynské okno")
    result = sim.fire(WINDOW, "off", "on")
    assert result["sent"] == []
    assert result["stopped"]


def test_production_windows_blueprint_matches_dev():
    assert PROD_WINDOWS.read_bytes() == BLUEPRINT.read_bytes()
    prod_blob = subprocess.check_output(["git", "hash-object", str(PROD_WINDOWS)], cwd=REPO, text=True).strip()
    dev_blob = subprocess.check_output(["git", "hash-object", str(BLUEPRINT)], cwd=REPO, text=True).strip()
    assert prod_blob == dev_blob
