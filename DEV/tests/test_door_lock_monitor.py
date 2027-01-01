"""Regression tests for DEV Door & Lock Monitor V2.0.

These tests load the real blueprint YAML and evaluate its event trigger,
conditions, templates and notification actions with the Home Assistant
2026.12.0 template renderer. They do not start a full Home Assistant UI.
"""
from __future__ import annotations

import asyncio
import logging
import subprocess
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import yaml
from homeassistant import loader
from homeassistant.bootstrap import async_from_config_dict
from homeassistant.core import Event, HomeAssistant, State
from homeassistant.helpers.template import Template

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
BLUEPRINT = ROOT / "blueprints" / "automation" / "yanuhr" / "door_lock_monitor.yaml"
PROD_MONITOR = REPO / "blueprints" / "automation" / "yanuhr" / "door_lock_monitor.yaml"
PROD_LOCKS = REPO / "blueprints" / "automation" / "yanuhr" / "door_locks.yaml"

DOOR = "binary_sensor.garden_gate"
LOCK = "lock.garden_gate"
NAME = "Záhradná brána"
DOOR_B = "binary_sensor.front_door"
LOCK_B = "lock.front_door"
NAME_B = "Vchodové dvere"
GATE = "binary_sensor.garage_gate"
GATE_NAME = "Garážová brána"
NOTIFY = "notify.mobile_app_phone"
T0 = 1_767_225_600.0  # 2026-01-01 00:00:00 UTC

_HA_LOCK = threading.Lock()
_HA_HASS: HomeAssistant | None = None


class Loader(yaml.SafeLoader):
    pass


Loader.add_constructor("!input", lambda loader, node: loader.construct_scalar(node))


def load_blueprint_text(path: Path = BLUEPRINT) -> str:
    return path.read_text(encoding="utf-8")


def load_blueprint_data(path: Path = BLUEPRINT) -> dict:
    return yaml.load(load_blueprint_text(path), Loader=Loader)


def _start_hass() -> HomeAssistant:
    ready = threading.Event()
    holder: dict[str, HomeAssistant] = {}

    def runner() -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        async def boot() -> HomeAssistant:
            config_dir = tempfile.mkdtemp(prefix="ha-dlm-tests-")
            raw = HomeAssistant(config_dir)
            loader.async_setup(raw)
            hass = await async_from_config_dict(
                {"homeassistant": {"name": "DLM tests", "time_zone": "UTC"}},
                raw,
            )
            if hass is None:
                raise RuntimeError("Home Assistant 2026.12.0 bootstrap failed")
            return hass

        holder["hass"] = loop.run_until_complete(boot())
        ready.set()
        loop.run_forever()

    thread = threading.Thread(target=runner, name="ha-dlm-renderer", daemon=True)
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


def as_datetime(value) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return datetime.fromtimestamp(float(value), tz=timezone.utc)


class StateObj:
    def __init__(self, entity_id: str, state: str, last_changed, attributes: dict | None = None):
        self.entity_id = entity_id
        self.state = state
        self.last_changed = as_datetime(last_changed)
        self.attributes = attributes or {}

    def __str__(self) -> str:
        return self.state


class EventTrigger:
    def __init__(self, entity_id: str | None, old_state, new_state, event=None):
        self.id = "state_changed"
        self.platform = "event"
        self.entity_id = entity_id
        self.from_state = old_state
        self.to_state = new_state
        self.event = event or SimpleNamespace(
            event_type="state_changed",
            data={
                "entity_id": entity_id,
                "old_state": old_state,
                "new_state": new_state,
            },
        )


def pair(name=NAME, door=DOOR, lock=LOCK):
    item = {"name": name, "door_sensor": door}
    if lock is not None:
        item["lock_entity"] = lock
    return item


class MonitorSim:
    def __init__(self, **cfg):
        self.data = load_blueprint_data()
        self.cfg = {
            "door_config": [pair()],
            "notify_services": [NOTIFY],
            "group_seconds": 10,
            "passage_minutes": 5,
            "notify_unavailable": True,
            "unavailable_seconds": 120,
        }
        self.cfg.update(cfg)
        self.now_ts = T0
        self.entities: dict[str, StateObj] = {}
        self.sent: list[dict] = []
        self.failed: list[str] = []
        self.notify_fail: set[str] = set()
        self.stopped: str | None = None
        self.delayed: float | None = None
        self.vars: dict = {}
        for item in self.cfg["door_config"] or []:
            if not isinstance(item, dict):
                continue
            sensor = str(item.get("door_sensor") or "").strip()
            if sensor:
                self.set_state(sensor, "off", T0 - 3600)
            lock = item.get("lock_entity")
            if isinstance(lock, str) and lock.strip() and lock.strip() not in ("none", "None", "null"):
                self.set_state(lock.strip(), "locked", T0 - 3600)

    def _base_context(self, extra: dict | None = None) -> dict:
        context = {
            "door_config": self.cfg["door_config"],
            "notify_services": self.cfg["notify_services"],
            "group_seconds": self.cfg["group_seconds"],
            "passage_minutes": self.cfg["passage_minutes"],
            "notify_unavailable": self.cfg["notify_unavailable"],
            "unavailable_seconds": self.cfg["unavailable_seconds"],
            "states": self._states_map(),
            "now": self.now,
        }
        if extra:
            context.update(extra)
        return context

    def set_state(self, entity_id: str, state: str, last_changed=None, attributes: dict | None = None):
        previous = self.entities.get(entity_id)
        changed = self.now_ts if last_changed is None else last_changed
        if previous is not None and previous.state == state and last_changed is None:
            changed = previous.last_changed
        attrs = attributes if attributes is not None else (previous.attributes if previous else {})
        self.entities[entity_id] = StateObj(entity_id, state, changed, attrs)

    def _states_map(self):
        sim = self

        class States:
            def __getitem__(self, entity_id):
                return sim.entities.get(entity_id)

            def __call__(self, entity_id):
                obj = sim.entities.get(entity_id)
                return "unknown" if obj is None else obj.state

        return States()

    def now(self):
        return datetime.fromtimestamp(self.now_ts, tz=timezone.utc)

    def render(self, template, extra: dict | None = None, parse_result: bool = True):
        if not isinstance(template, str):
            return template
        if "{{" not in template and "{%" not in template:
            return template
        return ha_render(template, self._base_context(extra), parse_result=parse_result)

    def render_condition(self, template, extra: dict | None = None) -> bool:
        rendered = self.render(template, extra, parse_result=False)
        return str(rendered).strip().lower() == "true"

    def event_trigger(self, entity_id: str, from_state: str | None, to_state: str, from_changed: float, to_changed: float):
        old = None if from_state is None else StateObj(entity_id, from_state, from_changed)
        new = StateObj(entity_id, to_state, to_changed)
        return EventTrigger(entity_id, old, new)

    def conditions_pass(self, trigger) -> bool:
        context = self._base_context({"trigger": trigger} if trigger is not None else {})
        assert "watched_entities" not in context
        for condition in self.data.get("conditions") or []:
            template = condition.get("value_template")
            if template is None:
                continue
            if not self.render_condition(template, context):
                return False
        return True

    def trigger_matches(self, trigger: EventTrigger) -> bool:
        for trig in self.data["triggers"]:
            if trig.get("trigger") == "event" and trig.get("event_type") == "state_changed":
                event_data = trig.get("event_data")
                if not event_data:
                    return True
                if event_data.get("entity_id") == trigger.event.data["entity_id"]:
                    return True
        return False

    def fire(
        self,
        entity_id: str,
        from_state: str,
        to_state: str,
        *,
        at: float | None = None,
        attributes: dict | None = None,
        during_delay=None,
        old_state=True,
    ) -> list[dict]:
        if at is not None:
            self.now_ts = at
        previous = self.entities.get(entity_id)
        from_changed = previous.last_changed.timestamp() if previous is not None else self.now_ts
        if old_state and from_state is not None:
            self.entities[entity_id] = StateObj(
                entity_id,
                from_state,
                from_changed,
                previous.attributes if previous is not None else {},
            )
        self.set_state(entity_id, to_state, self.now_ts, attributes)
        trigger = self.event_trigger(
            entity_id,
            None if not old_state else from_state,
            to_state,
            from_changed,
            self.now_ts,
        )
        if not self.trigger_matches(trigger) or not self.conditions_pass(trigger):
            return []
        return [self.execute(trigger, during_delay=during_delay)]

    def decision_run(self, entity_id: str, from_state: str, to_state: str, trigger_ts: float, now_ts: float) -> dict:
        self.now_ts = now_ts
        trigger = self.event_trigger(entity_id, from_state, to_state, trigger_ts - 1, trigger_ts)
        if not self.conditions_pass(trigger):
            return {"stopped": "condition", "delayed": None, "sent": [], "vars": {}}
        return self.execute(trigger)

    def execute(self, trigger, during_delay=None) -> dict:
        run_vars = {"trigger": trigger} if trigger is not None else {}
        stopped = None
        delayed = None
        run_sent: list[dict] = []
        ctx = dict(run_vars)

        def add_wait(seconds: float) -> None:
            nonlocal delayed
            delayed = seconds if delayed is None else delayed + seconds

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
                    condition = step["if"][0]["value_template"]
                    if self.render_condition(condition, ctx):
                        run_steps(step.get("then") or [])
                    elif step.get("else"):
                        run_steps(step.get("else") or [])
                    continue
                if "delay" in step:
                    seconds = float(self.render(step["delay"]["seconds"], ctx))
                    add_wait(seconds)
                    self.now_ts += seconds
                    if during_delay:
                        during_delay(self)
                    continue
                if "wait_template" in step:
                    timeout_raw = step.get("timeout", 0)
                    timeout = float(self.render(timeout_raw, ctx) if isinstance(timeout_raw, str) else (timeout_raw or 0))
                    start = self.now_ts
                    completed = self.render_condition(step["wait_template"], ctx)
                    if not completed:
                        if during_delay:
                            during_delay(self)
                        completed = self.render_condition(step["wait_template"], ctx)
                        if not completed:
                            self.now_ts = start + timeout
                    add_wait(self.now_ts - start)
                    run_vars["wait"] = {
                        "completed": completed,
                        "remaining": max(0.0, timeout - (self.now_ts - start)),
                    }
                    ctx["wait"] = run_vars["wait"]
                    continue
                if "stop" in step:
                    stopped = step["stop"]
                    return
                if "repeat" in step:
                    items = self.render(step["repeat"]["for_each"], ctx)
                    if isinstance(items, str):
                        items = [items]
                    for item in items or []:
                        action = step["repeat"]["sequence"][0]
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

        input_values = {
            "door_config": self.cfg["door_config"],
            "notification_services": self.cfg["notify_services"],
            "group_seconds": self.cfg["group_seconds"],
            "passage_minutes": self.cfg["passage_minutes"],
            "notify_unavailable": self.cfg["notify_unavailable"],
            "unavailable_seconds": self.cfg["unavailable_seconds"],
        }
        for key, value in (self.data.get("variables") or {}).items():
            run_vars[key] = input_values.get(value, value)
            ctx[key] = run_vars[key]
        if trigger is None or getattr(trigger, "event", None) is None or not self.conditions_pass(trigger):
            if not self.conditions_pass(trigger):
                stopped = "condition"
            else:
                run_steps(self.data["actions"])
        else:
            run_steps(self.data["actions"])
        self.vars = dict(run_vars)
        self.stopped = stopped
        self.delayed = delayed
        return {
            "stopped": stopped,
            "delayed": delayed,
            "sent": run_sent,
            "vars": dict(run_vars),
        }


def messages(results: list[dict]) -> list[str]:
    out = []
    for result in results:
        out.extend(item["message"] for item in result["sent"])
    return out


def only(results: list[dict]) -> dict:
    assert results, "udalosť mala spustiť beh automatizácie"
    return results[0]


def test_blueprint_structure_and_optional_lock():
    data = load_blueprint_data()
    text = load_blueprint_text()
    assert data["blueprint"]["name"] == "Door & Lock Monitor V2.0"
    assert data["blueprint"]["homeassistant"]["min_version"] == "2026.12.0"
    assert data["mode"] == "parallel"
    assert data["max"] == 20
    door_config = data["blueprint"]["input"]["door_config"]["selector"]["object"]
    assert door_config["multiple"] is True
    assert door_config["label_field"] == "name"
    assert door_config["description_field"] == "door_sensor"
    assert door_config["fields"]["door_sensor"]["selector"]["entity"]["filter"] == [{"domain": "binary_sensor"}]
    assert door_config["fields"]["lock_entity"]["required"] is False
    assert "device_class" not in str(door_config["fields"]["door_sensor"]["selector"])
    assert data["blueprint"]["input"]["group_seconds"]["default"] == 10
    assert data["blueprint"]["input"]["passage_minutes"]["default"] == 5
    assert data["blueprint"]["input"]["unavailable_seconds"]["default"] == 120
    assert data["blueprint"]["input"]["notify_unavailable"]["default"] is False
    assert data["triggers"] == [{"trigger": "event", "event_type": "state_changed", "id": "state_changed"}]
    assert "trigger_variables" not in data
    assert "watched_entities" not in text
    assert "from_state_obj" not in text
    assert "to_state_obj" not in text
    assert "event_data:" not in text
    assert "wait_template:" in text
    assert "door_config" in data["conditions"][0]["value_template"]
    assert "door.opened" not in text
    assert "lock.locked" not in text
    assert "time_pattern" not in text
    assert "lock.lock" not in text
    assert "lock.unlock" not in text
    assert "input_boolean" not in text
    notify = data["actions"][-1]["repeat"]["sequence"][0]
    assert notify["continue_on_error"] is True
    sim = MonitorSim()
    trigger = sim.event_trigger(DOOR, "off", "on", T0 - 10, T0)
    context = sim._base_context({"trigger": trigger})
    assert "watched_entities" not in context
    assert sim.conditions_pass(trigger)


def test_standalone_gate_open_and_close():
    sim = MonitorSim(door_config=[pair(lock=None)])
    opened = sim.fire(DOOR, "off", "on", at=T0)
    assert messages(opened) == ["Záhradná brána: otvorené."]
    assert only(opened)["delayed"] is None
    closed = sim.fire(DOOR, "on", "off", at=T0 + 5)
    assert messages(closed) == ["Záhradná brána: zatvorené."]


def test_garage_close_message_and_no_lock_grouping():
    sim = MonitorSim(door_config=[pair(name="Garážová brána", lock="")])
    sim.set_state(DOOR, "on", T0 - 10)
    closed = sim.fire(DOOR, "on", "off", at=T0)
    assert messages(closed) == ["Garážová brána: zatvorené."]
    assert only(closed)["delayed"] is None


def test_attribute_only_door_change_is_ignored():
    sim = MonitorSim(door_config=[pair(lock=None)])
    sim.set_state(DOOR, "off", T0 - 20, {"battery": 90})
    ignored = sim.fire(DOOR, "off", "off", at=T0, attributes={"battery": 80})
    assert ignored == []
    assert sim.sent == []


def test_lock_state_combinations():
    cases = [
        ("off", "locked", "door_close", "Záhradná brána: zatvorené a zamknuté."),
        ("off", "unlocked", "lock_unlocked", "Záhradná brána: zatvorené, ale odomknuté."),
        ("on", "unlocked", "door_open", "Záhradná brána: otvorené a odomknuté."),
        ("on", "locked", "door_open", "Záhradná brána: otvorené, ale zámok je zamknutý."),
    ]
    for door, lock, _kind, expected in cases:
        sim = MonitorSim()
        sim.set_state(DOOR, door, T0)
        sim.set_state(LOCK, lock, T0 - 400 if door == "on" else T0)
        if door == "on" and lock == "locked":
            result = sim.decision_run(DOOR, "off", "on", T0, T0 + 10)
        elif door == "on":
            result = sim.decision_run(DOOR, "off", "on", T0, T0 + 10)
        elif lock == "locked":
            sim.set_state(DOOR, "off", T0)
            result = sim.decision_run(LOCK, "unlocked", "locked", T0, T0 + 10)
        else:
            result = sim.decision_run(LOCK, "locked", "unlocked", T0, T0 + 10)
        assert result["sent"][0]["message"] == expected


def test_unknown_or_unavailable_is_not_treated_as_closed_or_locked():
    sim = MonitorSim()
    sim.set_state(DOOR, "on", T0)
    sim.set_state(LOCK, "unavailable", T0)
    result = sim.decision_run(DOOR, "off", "on", T0, T0 + 10)
    assert result["sent"][0]["message"] == "Záhradná brána: otvorené."
    assert "zamknut" not in result["sent"][0]["message"]

    sim = MonitorSim()
    sim.set_state(DOOR, "unknown", T0)
    sim.set_state(LOCK, "unlocked", T0)
    result = sim.decision_run(LOCK, "locked", "unlocked", T0, T0 + 10)
    assert result["sent"][0]["message"] == "Záhradná brána: odomknuté."
    assert "zatvoren" not in result["sent"][0]["message"]


def test_unlock_then_open_is_grouped():
    sim = MonitorSim()
    sim.set_state(LOCK, "locked", T0 - 30)
    sim.set_state(DOOR, "off", T0 - 30)

    def during_delay(current: MonitorSim):
        current.now_ts = T0 + 3
        current.set_state(DOOR, "on", T0 + 3)

    unlock = sim.fire(LOCK, "locked", "unlocked", at=T0, during_delay=during_delay)
    assert messages(unlock) == ["Záhradná brána: otvorené a odomknuté."]
    assert only(unlock)["delayed"] == 10
    opened = sim.decision_run(DOOR, "off", "on", T0 + 3, T0 + 13)
    assert opened["sent"] == []
    assert [item["message"] for item in sim.sent] == ["Záhradná brána: otvorené a odomknuté."]


def test_close_then_lock_is_grouped():
    sim = MonitorSim()
    sim.set_state(DOOR, "on", T0 - 20)
    sim.set_state(LOCK, "unlocked", T0 - 400)

    def during_delay(current: MonitorSim):
        current.now_ts = T0 + 4
        current.set_state(LOCK, "locked", T0 + 4)

    closed = sim.fire(DOOR, "on", "off", at=T0, during_delay=during_delay)
    assert messages(closed) == []
    locked = sim.fire(LOCK, "unlocked", "locked", at=T0 + 4)
    assert messages(locked) == ["Záhradná brána: zatvorené a zamknuté."]


def test_standalone_unlock_and_lock():
    sim = MonitorSim()
    unlocked = sim.fire(LOCK, "locked", "unlocked", at=T0)
    assert messages(unlocked) == ["Záhradná brána: zatvorené, ale odomknuté."]
    locked = sim.fire(LOCK, "unlocked", "locked", at=T0 + 20)
    assert messages(locked) == ["Záhradná brána: zatvorené a zamknuté."]


def test_passage_window_suppresses_ordinary_door_events():
    sim = MonitorSim()
    sim.fire(LOCK, "locked", "unlocked", at=T0)
    sim.set_state(DOOR, "on", T0 + 2)
    closed = sim.fire(DOOR, "on", "off", at=T0 + 60)
    opened = sim.fire(DOOR, "off", "on", at=T0 + 120)
    closed_again = sim.fire(DOOR, "on", "off", at=T0 + 180)
    assert messages(closed) == []
    assert messages(opened) == []
    assert messages(closed_again) == []
    assert sim.entities[LOCK].last_changed.timestamp() == T0


def test_passage_window_does_not_extend_and_expires_without_notification():
    sim = MonitorSim()
    sim.set_state(LOCK, "unlocked", T0)
    sim.set_state(DOOR, "off", T0 + 10)
    before = sim.fire(DOOR, "off", "on", at=T0 + 240)
    assert messages(before) == []
    after_open = sim.fire(DOOR, "off", "on", at=T0 + 360)
    after_close = sim.fire(DOOR, "on", "off", at=T0 + 480)
    assert messages(after_open) == ["Záhradná brána: otvorené a odomknuté."]
    assert messages(after_close) == ["Záhradná brána: zatvorené, ale odomknuté."]
    assert sim.fire(LOCK, "unlocked", "unlocked", at=T0 + 500) == []


def test_locking_ends_passage_window():
    sim = MonitorSim()
    sim.set_state(LOCK, "unlocked", T0)
    sim.set_state(DOOR, "on", T0 + 5)
    locked = sim.fire(LOCK, "unlocked", "locked", at=T0 + 90)
    assert messages(locked) == ["Záhradná brána: otvorené, ale zámok je zamknutý."]
    sim.set_state(DOOR, "on", T0 + 100)
    closed = sim.fire(DOOR, "on", "off", at=T0 + 110)
    assert messages(closed) == ["Záhradná brána: zatvorené a zamknuté."]


def test_new_unlock_starts_new_passage_window():
    sim = MonitorSim()
    sim.set_state(LOCK, "unlocked", T0)
    sim.fire(LOCK, "unlocked", "locked", at=T0 + 40)
    sim.set_state(DOOR, "off", T0 + 40)
    sim.fire(LOCK, "locked", "unlocked", at=T0 + 50)
    suppressed = sim.fire(DOOR, "off", "on", at=T0 + 80)
    assert messages(suppressed) == []


def test_disabled_passage_window_notifies_door_events():
    sim = MonitorSim(group_seconds=0, passage_minutes=0)
    sim.fire(LOCK, "locked", "unlocked", at=T0)
    opened = sim.fire(DOOR, "off", "on", at=T0 + 20)
    assert messages(opened) == ["Záhradná brána: otvorené a odomknuté."]


def test_ignored_lock_states_and_attribute_changes():
    sim = MonitorSim()
    for state in ("locking", "unlocking", "open", "opening", "unknown"):
        assert messages(sim.fire(LOCK, "locked", state, at=T0)) == []
    locked_from_open = sim.fire(LOCK, "open", "locked", at=T0 + 1)
    assert messages(locked_from_open) == ["Záhradná brána: zatvorené a zamknuté."]
    sim.set_state(LOCK, "locked", T0 - 10, {"battery": 40})
    assert sim.fire(LOCK, "locked", "locked", at=T0 + 2, attributes={"battery": 30}) == []


def test_unlocking_to_unlocked_is_a_real_unlock_trigger():
    sim = MonitorSim()
    unlocked = sim.fire(LOCK, "unlocking", "unlocked", at=T0)
    assert messages(unlocked) == ["Záhradná brána: zatvorené, ale odomknuté."]


def test_jam_is_immediate_and_not_suppressed():
    sim = MonitorSim()
    sim.set_state(LOCK, "unlocked", T0)
    jammed = sim.fire(LOCK, "unlocked", "jammed", at=T0 + 30)
    assert only(jammed)["delayed"] is None
    assert messages(jammed) == ["Záhradná brána: zámok je zaseknutý."]


def test_jam_during_grouping_is_not_lost_or_repeated():
    sim = MonitorSim()

    def during_delay(current: MonitorSim):
        current.now_ts = T0 + 2
        jammed = current.fire(LOCK, "unlocked", "jammed", at=T0 + 2)
        assert messages(jammed) == ["Záhradná brána: zámok je zaseknutý."]

    unlock = sim.fire(LOCK, "locked", "unlocked", at=T0, during_delay=during_delay)
    assert only(unlock)["stopped"]
    assert [item["message"] for item in sim.sent] == ["Záhradná brána: zámok je zaseknutý."]


def test_mismatch_open_and_locked_is_priority():
    sim = MonitorSim()
    sim.set_state(LOCK, "locked", T0 - 30)
    opened = sim.fire(DOOR, "off", "on", at=T0)
    assert messages(opened) == ["Záhradná brána: otvorené, ale zámok je zamknutý."]


def test_short_unavailability_is_ignored():
    sim = MonitorSim()

    def recover(current: MonitorSim):
        current.set_state(DOOR, "off", T0 + 30)

    unavailable = sim.fire(DOOR, "off", "unavailable", at=T0, during_delay=recover)
    assert messages(unavailable) == []
    assert only(unavailable)["delayed"] < 120
    restored = sim.fire(DOOR, "unavailable", "off", at=T0 + 30)
    assert messages(restored) == []


def test_confirmed_unavailability_and_recovery():
    sim = MonitorSim()
    unavailable = sim.fire(DOOR, "off", "unavailable", at=T0)
    assert only(unavailable)["delayed"] == 120
    assert messages(unavailable) == ["Záhradná brána: senzor dverí je nedostupný."]
    restored = sim.fire(DOOR, "unavailable", "off", at=T0 + 150)
    assert messages(restored) == ["Záhradná brána: dostupnosť senzora dverí bola obnovená."]
    assert "zatvoren" not in messages(restored)[0]
    assert "otvoren" not in messages(restored)[0]


def test_unavailable_alerts_can_be_disabled():
    sim = MonitorSim(notify_unavailable=False)
    unavailable = sim.fire(LOCK, "locked", "unavailable", at=T0)
    restored = sim.fire(LOCK, "unavailable", "locked", at=T0 + 150)
    assert messages(unavailable) == []
    assert messages(restored) == []


def test_one_unavailable_entity_does_not_block_the_other():
    sim = MonitorSim()
    sim.set_state(DOOR, "unavailable", T0)
    locked = sim.fire(LOCK, "unlocked", "locked", at=T0 + 5)
    assert messages(locked) == ["Záhradná brána: zamknuté."]


def test_restart_with_unlocked_door_does_not_notify_motion():
    sim = MonitorSim()
    sim.set_state(DOOR, "on", T0)
    sim.set_state(LOCK, "unlocked", T0)
    assert sim.fire(DOOR, "on", "on", at=T0) == []
    result = sim.execute(None)
    assert result["sent"] == []
    assert result["stopped"]


def test_manual_run_without_trigger_is_safe():
    sim = MonitorSim()
    result = sim.execute(None)
    assert result["sent"] == []
    assert result["stopped"]


def test_rapid_related_events_keep_only_resulting_notification():
    sim = MonitorSim()

    def during_delay(current: MonitorSim):
        current.set_state(DOOR, "on", T0 + 1)

    first = sim.fire(LOCK, "locked", "unlocked", at=T0, during_delay=during_delay)
    second = sim.decision_run(DOOR, "off", "on", T0 + 1, T0 + 11)
    assert messages(first) == ["Záhradná brána: otvorené a odomknuté."]
    assert second["sent"] == []


def test_notification_services_are_normalized_and_one_failure_does_not_stop_others():
    sim = MonitorSim(notify_services=[" notify.one ", "notify.one", "", "notify.two"])
    sim.notify_fail.add("notify.one")
    result = sim.fire(DOOR, "off", "on", at=T0)
    assert only(result)["vars"]["notify_services_filtered"] == ["notify.one", "notify.two"]
    assert sim.failed == ["notify.one"]
    assert [item["service"] for item in only(result)["sent"]] == ["notify.two"]
    assert only(result)["sent"][0]["continue_on_error"] is True


def test_empty_optional_lock_triggers_are_valid_and_inert():
    sim = MonitorSim(door_config=[pair(lock=None)])
    assert sim.fire(LOCK, "locked", "unlocked", at=T0) == []
    opened = sim.fire(DOOR, "off", "on", at=T0)
    assert messages(opened) == ["Záhradná brána: otvorené."]


def test_group_window_can_be_disabled():
    sim = MonitorSim(group_seconds=0)
    unlocked = sim.fire(LOCK, "locked", "unlocked", at=T0)
    assert only(unlocked)["delayed"] is None
    assert messages(unlocked) == ["Záhradná brána: zatvorené, ale odomknuté."]


def test_b01_unlock_open_close_keeps_initial_notification():
    sim = MonitorSim()
    sim.set_state(LOCK, "unlocked", T0)
    sim.set_state(DOOR, "on", T0 + 8)
    unlock = sim.decision_run(LOCK, "locked", "unlocked", T0, T0 + 10)
    sim.set_state(DOOR, "off", T0 + 16)
    opened = sim.decision_run(DOOR, "off", "on", T0 + 8, T0 + 18)
    closed = sim.decision_run(DOOR, "on", "off", T0 + 16, T0 + 26)
    assert unlock["sent"][0]["message"] == "Záhradná brána: otvorené a odomknuté."
    assert opened["sent"] == []
    assert closed["sent"] == []
    assert [item["message"] for item in sim.sent] == ["Záhradná brána: otvorené a odomknuté."]


def test_b01_suppressed_door_event_does_not_cancel_unlock():
    sim = MonitorSim()
    sim.set_state(LOCK, "unlocked", T0)
    sim.set_state(DOOR, "off", T0 + 16)
    unlock = sim.decision_run(LOCK, "locked", "unlocked", T0, T0 + 10)
    closed = sim.decision_run(DOOR, "on", "off", T0 + 16, T0 + 26)
    assert unlock["sent"][0]["message"] == "Záhradná brána: zatvorené, ale odomknuté."
    assert closed["sent"] == []


def test_b02_ignored_lock_open_does_not_cancel_door_notification():
    sim = MonitorSim()
    sim.set_state(DOOR, "on", T0)
    sim.set_state(LOCK, "open", T0 + 4)
    opened = sim.decision_run(DOOR, "off", "on", T0, T0 + 10)
    assert opened["sent"][0]["message"] == "Záhradná brána: otvorené."
    assert "zamknut" not in opened["sent"][0]["message"]
    assert "odomknut" not in opened["sent"][0]["message"]


def test_b02_short_unavailability_does_not_cancel_door_notification():
    sim = MonitorSim()
    sim.set_state(DOOR, "on", T0)
    sim.set_state(LOCK, "unavailable", T0 + 3)
    opened = sim.decision_run(DOOR, "off", "on", T0, T0 + 10)
    assert opened["sent"][0]["message"] == "Záhradná brána: otvorené."

    sim = MonitorSim()
    sim.set_state(LOCK, "locked", T0 - 30)
    sim.set_state(DOOR, "on", T0)
    sim.set_state(LOCK, "unavailable", T0 + 2)
    sim.set_state(LOCK, "locked", T0 + 6)
    opened = sim.decision_run(DOOR, "off", "on", T0, T0 + 10)
    assert opened["sent"][0]["message"] == "Záhradná brána: otvorené, ale zámok je zamknutý."


def test_b02_recovered_short_unavailability_does_not_cancel_door_event():
    sim = MonitorSim()
    sim.set_state(LOCK, "locked", T0 - 40)

    def during_delay(current: MonitorSim):
        current.set_state(LOCK, "unavailable", T0 + 2)
        current.set_state(LOCK, "locked", T0 + 6)

    opened = sim.fire(DOOR, "off", "on", at=T0, during_delay=during_delay)
    assert messages(opened) == ["Záhradná brána: otvorené, ale zámok je zamknutý."]


def test_b02_later_suppressed_door_event_does_not_replace_earlier_one():
    sim = MonitorSim()
    sim.set_state(LOCK, "unlocked", T0 - 400)
    sim.set_state(DOOR, "on", T0)
    opened = sim.decision_run(DOOR, "off", "on", T0, T0 + 10)
    assert opened["sent"][0]["message"] == "Záhradná brána: otvorené a odomknuté."

    sim = MonitorSim()
    sim.set_state(LOCK, "unlocked", T0)
    sim.set_state(DOOR, "off", T0 + 20)
    opened = sim.decision_run(DOOR, "off", "on", T0 + 12, T0 + 22)
    assert opened["sent"] == []


def test_b03_return_from_open_is_not_a_new_unlock():
    sim = MonitorSim()
    assert messages(sim.fire(LOCK, "open", "unlocked", at=T0)) == []
    assert messages(sim.fire(LOCK, "opening", "unlocked", at=T0 + 1)) == []
    assert messages(sim.fire(LOCK, "unlocking", "unlocked", at=T0 + 2)) == ["Záhradná brána: zatvorené, ale odomknuté."]
    assert "last_changed" in load_blueprint_text()


def test_b04_jammed_lock_does_not_block_door_or_unavailable_notifications():
    sim = MonitorSim()
    sim.set_state(LOCK, "jammed", T0)
    sim.set_state(DOOR, "on", T0 + 5)
    opened = sim.decision_run(DOOR, "off", "on", T0 + 5, T0 + 15)
    assert opened["sent"][0]["message"] == "Záhradná brána: otvorené."
    assert "zamknut" not in opened["sent"][0]["message"]
    assert "odomknut" not in opened["sent"][0]["message"]

    unavailable = sim.fire(DOOR, "on", "unavailable", at=T0 + 20)
    assert messages(unavailable) == ["Záhradná brána: senzor dverí je nedostupný."]


def test_b05_first_registration_without_from_state_is_ignored():
    sim = MonitorSim()
    result = sim.fire(LOCK, "locked", "locked", at=T0, old_state=False)
    assert result == []
    assert sim.sent == []


def test_b05_second_lock_does_not_notify_about_the_first():
    sim = MonitorSim()
    sim.set_state("lock.other", "unlocked", T0)
    result = sim.fire("lock.other", "locked", "unlocked", at=T0)
    assert result == []
    assert sim.sent == []


def test_b05_restore_duration_uses_event_timestamps_not_delayed_now():
    sim = MonitorSim()
    sim.set_state(DOOR, "unavailable", T0)
    restored = sim.fire(DOOR, "unavailable", "off", at=T0 + 30)
    sim.now_ts = T0 + 400
    assert messages(restored) == []
    assert only(restored)["stopped"]


def test_b05_concurrent_unlock_and_open_are_deterministic():
    sim = MonitorSim()
    sim.set_state(LOCK, "unlocked", T0)
    sim.set_state(DOOR, "on", T0)
    unlock = sim.decision_run(LOCK, "locked", "unlocked", T0, T0 + 10)
    opened = sim.decision_run(DOOR, "off", "on", T0, T0 + 10)
    assert unlock["sent"][0]["message"] == "Záhradná brána: otvorené a odomknuté."
    assert opened["sent"] == []
    text = load_blueprint_text()
    assert "+ 0.01" not in text
    assert "trigger.event.data.new_state.last_changed" in text
    assert "to_state_obj" not in text


def test_b06_mismatch_after_lock_restore_is_not_suppressed():
    sim = MonitorSim(notify_unavailable=False)
    restored = sim.fire(LOCK, "unavailable", "locked", at=T0)
    opened = sim.fire(DOOR, "off", "on", at=T0 + 5)
    assert messages(restored) == []
    assert messages(opened) == ["Záhradná brána: otvorené, ale zámok je zamknutý."]


def test_b07_unlock_notification_survives_return_to_unlocked():
    sim = MonitorSim()

    def during_delay(current: MonitorSim):
        current.set_state(LOCK, "open", T0 + 3)
        current.set_state(LOCK, "unlocked", T0 + 5)
        current.set_state(DOOR, "on", T0 + 4)

    unlock = sim.fire(LOCK, "locked", "unlocked", at=T0, during_delay=during_delay)
    assert messages(unlock) == ["Záhradná brána: otvorené a odomknuté."]
    assert messages(sim.fire(LOCK, "open", "unlocked", at=T0 + 5)) == []


def test_b08_door_unavailable_after_open_keeps_recorded_event():
    sim = MonitorSim()
    sim.set_state(LOCK, "locked", T0 - 40)

    def during_delay(current: MonitorSim):
        current.set_state(DOOR, "unavailable", T0 + 4)

    opened = sim.fire(DOOR, "off", "on", at=T0, during_delay=during_delay)
    assert messages(opened) == ["Záhradná brána: zaznamenané otvorenie."]
    assert "zamknut" not in messages(opened)[0]


def test_b09_standalone_door_uses_trigger_event_not_later_state():
    sim = MonitorSim(door_config=[pair(lock=None)])
    sim.set_state(DOOR, "off", T0 + 1)
    result = sim.decision_run(DOOR, "off", "on", T0, T0)
    assert result["sent"][0]["message"] == "Záhradná brána: otvorené."
    sim.set_state(DOOR, "on", T0 + 3)
    closed = sim.decision_run(DOOR, "on", "off", T0 + 2, T0 + 2)
    assert closed["sent"][0]["message"] == "Záhradná brána: zatvorené."


def test_group_seconds_zero_does_not_suppress_same_timestamp_door_event():
    sim = MonitorSim(group_seconds=0, passage_minutes=0)
    sim.set_state(LOCK, "unlocked", T0)
    sim.set_state(DOOR, "on", T0)
    opened = sim.decision_run(DOOR, "off", "on", T0, T0)
    assert opened["vars"]["group_door"] is False
    assert opened["sent"][0]["message"] == "Záhradná brána: otvorené a odomknuté."


def test_door_open_after_unlock_restore_is_not_suppressed_by_last_changed():
    sim = MonitorSim(notify_unavailable=False, passage_minutes=0)
    restored = sim.fire(LOCK, "unavailable", "unlocked", at=T0)
    opened = sim.fire(DOOR, "off", "on", at=T0 + 5)
    assert messages(restored) == []
    assert messages(opened) == ["Záhradná brána: otvorené a odomknuté."]


def test_production_door_blueprints_remain_unchanged():
    locks = subprocess.check_output(["git", "rev-parse", "HEAD:blueprints/automation/yanuhr/door_locks.yaml"], cwd=REPO, text=True).strip()
    monitor = subprocess.check_output(["git", "rev-parse", "HEAD:blueprints/automation/yanuhr/door_lock_monitor.yaml"], cwd=REPO, text=True).strip()
    doors = subprocess.check_output(["git", "rev-parse", "HEAD:blueprints/automation/yanuhr/open_close_doors.yaml"], cwd=REPO, text=True).strip()
    assert locks == "611644be505adc59cb8aac82430539453ba1b481"
    assert monitor == "ed05a455ffc7b711306292913383a26be39b86d8"
    assert doors == "23dcb36a22e514c3d24506334a5335e4957908cf"
    worktree_locks = subprocess.check_output(["git", "hash-object", str(PROD_LOCKS)], cwd=REPO, text=True).strip()
    worktree_monitor = subprocess.check_output(["git", "hash-object", str(PROD_MONITOR)], cwd=REPO, text=True).strip()
    assert worktree_locks == locks
    assert worktree_monitor == monitor
    assert subprocess.check_output(["git", "diff", "HEAD", "--", "blueprints/automation/yanuhr/door_lock_monitor.yaml"], cwd=REPO) == b""
    assert subprocess.check_output(["git", "show", "HEAD:blueprints/automation/yanuhr/open_close_doors.yaml"], cwd=REPO)
    tag = subprocess.check_output(["git", "rev-parse", "door-lock-monitor-v1.0.1"], cwd=REPO, text=True).strip()
    assert tag.startswith("4f4148a7d5277bb0691295290b9f552f776bd80f") or subprocess.check_output(
        ["git", "rev-parse", "door-lock-monitor-v1.0.1^{commit}"], cwd=REPO, text=True
    ).strip() == "4f4148a7d5277bb0691295290b9f552f776bd80f"


def test_multiple_locked_doors_notify_independently():
    sim = MonitorSim(door_config=[pair(), pair(NAME_B, DOOR_B, LOCK_B)])
    first = sim.fire(DOOR, "off", "on", at=T0)
    second = sim.fire(LOCK_B, "locked", "unlocked", at=T0 + 2)
    assert messages(first) == ["Záhradná brána: otvorené, ale zámok je zamknutý."]
    assert messages(second) == ["Vchodové dvere: zatvorené, ale odomknuté."]


def test_mixed_locked_door_and_unlocked_gate():
    sim = MonitorSim(door_config=[pair(), pair(GATE_NAME, GATE, None)])
    gate = sim.fire(GATE, "off", "on", at=T0)
    door = sim.fire(DOOR, "off", "on", at=T0 + 1)
    assert messages(gate) == ["Garážová brána: otvorené."]
    assert only(gate)["delayed"] is None
    assert messages(door) == ["Záhradná brána: otvorené, ale zámok je zamknutý."]


def test_independent_passage_windows():
    sim = MonitorSim(door_config=[pair(), pair(NAME_B, DOOR_B, LOCK_B)])
    sim.fire(LOCK, "locked", "unlocked", at=T0)
    sim.set_state(DOOR, "on", T0 + 10)
    suppressed = sim.fire(DOOR, "off", "on", at=T0 + 20)
    other = sim.fire(DOOR_B, "off", "on", at=T0 + 20)
    assert messages(suppressed) == []
    assert messages(other) == ["Vchodové dvere: otvorené, ale zámok je zamknutý."]


def test_simultaneous_unlock_of_two_locks():
    sim = MonitorSim(door_config=[pair(), pair(NAME_B, DOOR_B, LOCK_B)], passage_minutes=0)
    first = sim.fire(LOCK, "locked", "unlocked", at=T0)
    second = sim.fire(LOCK_B, "locked", "unlocked", at=T0)
    assert messages(first) == ["Záhradná brána: zatvorené, ale odomknuté."]
    assert messages(second) == ["Vchodové dvere: zatvorené, ale odomknuté."]


def test_gate_open_during_other_door_passage():
    sim = MonitorSim(door_config=[pair(), pair(GATE_NAME, GATE, None)])
    sim.fire(LOCK, "locked", "unlocked", at=T0)
    gate = sim.fire(GATE, "off", "on", at=T0 + 30)
    door = sim.fire(DOOR, "off", "on", at=T0 + 40)
    assert messages(gate) == ["Garážová brána: otvorené."]
    assert messages(door) == []


def test_locking_one_door_during_other_pair_grouping():
    sim = MonitorSim(door_config=[pair(), pair(NAME_B, DOOR_B, LOCK_B)])

    def during_delay(current: MonitorSim):
        locked = current.fire(LOCK_B, "unlocked", "locked", at=T0 + 3)
        assert messages(locked) == ["Vchodové dvere: zatvorené a zamknuté."]

    sim.set_state(LOCK_B, "unlocked", T0 - 20)
    unlock = sim.fire(LOCK, "locked", "unlocked", at=T0, during_delay=during_delay)
    assert messages(unlock) == ["Záhradná brána: zatvorené, ale odomknuté."]


def test_jam_during_other_door_activity():
    sim = MonitorSim(door_config=[pair(), pair(NAME_B, DOOR_B, LOCK_B)])

    def during_delay(current: MonitorSim):
        jammed = current.fire(LOCK_B, "locked", "jammed", at=T0 + 2)
        assert messages(jammed) == ["Vchodové dvere: zámok je zaseknutý."]
        assert only(jammed)["delayed"] is None

    opened = sim.fire(DOOR, "off", "on", at=T0, during_delay=during_delay)
    assert messages(opened) == ["Záhradná brána: otvorené, ale zámok je zamknutý."]


def test_one_unavailable_entity_does_not_block_other_pairs():
    sim = MonitorSim(door_config=[pair(), pair(NAME_B, DOOR_B, LOCK_B)])

    def during_delay(current: MonitorSim):
        stamp = current.now_ts
        opened = current.fire(DOOR_B, "off", "on", at=T0 + 5)
        assert messages(opened) == ["Vchodové dvere: otvorené, ale zámok je zamknutý."]
        current.now_ts = stamp

    unavailable = sim.fire(DOOR, "off", "unavailable", at=T0, during_delay=during_delay)
    assert messages(unavailable) == ["Záhradná brána: senzor dverí je nedostupný."]


def test_repeated_short_availability_drops_do_not_notify():
    sim = MonitorSim()
    for offset in (0, 40, 80):
        def recover(current: MonitorSim, stamp=T0 + offset + 15):
            current.set_state(DOOR, "off", stamp)

        unavailable = sim.fire(DOOR, "off", "unavailable", at=T0 + offset, during_delay=recover)
        assert messages(unavailable) == []
        assert only(unavailable)["delayed"] < 120
        assert messages(sim.fire(DOOR, "unavailable", "off", at=T0 + offset + 15)) == []


def test_unconfigured_entities_and_attribute_changes_are_ignored():
    sim = MonitorSim()
    sim.set_state("binary_sensor.other", "off", T0 - 10)
    assert sim.fire("binary_sensor.other", "off", "on", at=T0) == []
    assert sim.fire(DOOR, "off", "off", at=T0 + 1, attributes={"friendly_name": "x"}) == []
    data = load_blueprint_data()
    assert "event_data" not in data["triggers"][0]


def test_omitted_empty_and_null_lock_are_standalone():
    for lock in (None, "", "null"):
        item = {"name": NAME, "door_sensor": DOOR}
        if lock is not None:
            item["lock_entity"] = lock
        sim = MonitorSim(door_config=[item])
        opened = sim.fire(DOOR, "off", "on", at=T0)
        assert messages(opened) == ["Záhradná brána: otvorené."]
        assert only(opened)["vars"]["lock_id"] == ""


def test_duplicate_sensor_or_lock_does_not_notify():
    sim = MonitorSim(door_config=[pair(), pair("Duplicitná brána", DOOR, None)])
    assert messages(sim.fire(DOOR, "off", "on", at=T0)) == []
    sim = MonitorSim(door_config=[pair(), pair(NAME_B, DOOR_B, LOCK)])
    assert messages(sim.fire(LOCK, "locked", "unlocked", at=T0)) == []
    opened = sim.fire(DOOR_B, "off", "on", at=T0 + 1)
    assert messages(opened) == ["Vchodové dvere: otvorené."]
    assert only(opened)["vars"]["lock_id"] == ""


def test_real_state_changed_event_payload_is_required():
    sim = MonitorSim(door_config=[pair(lock=None)])
    trigger = sim.event_trigger(DOOR, "off", "on", T0 - 10, T0)
    assert trigger.platform == "event"
    assert trigger.event.event_type == "state_changed"
    assert trigger.event.data["entity_id"] == DOOR
    assert trigger.event.data["old_state"].state == "off"
    assert trigger.event.data["new_state"].state == "on"
    assert sim.conditions_pass(trigger)
    result = sim.execute(trigger)
    assert result["vars"]["trigger_entity"] == DOOR
    assert result["sent"][0]["message"] == "Záhradná brána: otvorené."
    legacy = SimpleNamespace(id="door_open", platform="state", entity_id=DOOR, from_state=trigger.from_state, to_state=trigger.to_state)
    assert sim.conditions_pass(legacy) is False


def test_grouping_and_passage_can_both_be_disabled_for_multiple_doors():
    sim = MonitorSim(
        door_config=[pair(), pair(NAME_B, DOOR_B, LOCK_B)],
        group_seconds=0,
        passage_minutes=0,
    )
    unlocked = sim.fire(LOCK, "locked", "unlocked", at=T0)
    opened = sim.fire(DOOR, "off", "on", at=T0 + 1)
    other = sim.fire(LOCK_B, "locked", "unlocked", at=T0 + 2)
    assert only(unlocked)["delayed"] is None
    assert messages(unlocked) == ["Záhradná brána: zatvorené, ale odomknuté."]
    assert messages(opened) == ["Záhradná brána: otvorené a odomknuté."]
    assert messages(other) == ["Vchodové dvere: zatvorené, ale odomknuté."]


def test_global_condition_does_not_need_injected_trigger_variables():
    sim = MonitorSim()
    trigger = sim.event_trigger(DOOR, "off", "on", T0 - 10, T0)
    context = sim._base_context({"trigger": trigger})
    assert "watched_entities" not in context
    assert "trigger_variables" not in load_blueprint_data()
    assert sim.conditions_pass(trigger)
    foreign = sim.event_trigger("binary_sensor.other", "off", "on", T0 - 10, T0)
    assert sim.conditions_pass(foreign) is False


def test_ha_renderer_does_not_round_trip_state_objects():
    old = State(DOOR, "off")
    new = State(DOOR, "on")
    trigger = EventTrigger(DOOR, old, new)
    rendered = ha_render("{{ trigger.event.data.old_state }}", {"trigger": trigger})
    assert isinstance(rendered, str)
    assert not isinstance(rendered, State)
    entity = ha_render("{{ trigger.event.data.entity_id | string }}", {"trigger": trigger})
    previous = ha_render("{{ trigger.event.data.old_state.state | string }}", {"trigger": trigger})
    current = ha_render("{{ trigger.event.data.new_state.state | string }}", {"trigger": trigger})
    changed = ha_render("{{ as_timestamp(trigger.event.data.new_state.last_changed, 0) }}", {"trigger": trigger})
    assert entity == DOOR
    assert previous == "off"
    assert current == "on"
    assert isinstance(changed, (int, float))
    assert changed > 0


def test_ha_core_state_changed_payload_with_real_state_objects():
    hass = ha_hass()
    captured: dict = {}

    async def _capture():
        future = hass.loop.create_future()

        def _listener(event: Event) -> None:
            if (
                event.data.get("entity_id") == DOOR
                and event.data.get("old_state") is not None
                and not future.done()
            ):
                future.set_result(event)

        unsub = hass.bus.async_listen("state_changed", _listener)
        try:
            hass.states.async_set(DOOR, "off")
            await hass.async_block_till_done()
            hass.states.async_set(DOOR, "on")
            captured["event"] = await asyncio.wait_for(future, timeout=5)
        finally:
            unsub()

    asyncio.run_coroutine_threadsafe(_capture(), hass.loop).result(timeout=15)
    event = captured["event"]
    assert isinstance(event.data["old_state"], State)
    assert isinstance(event.data["new_state"], State)
    assert event.data["old_state"].state == "off"
    assert event.data["new_state"].state == "on"

    sim = MonitorSim(door_config=[pair(lock=None)], group_seconds=0, passage_minutes=0)
    sim.set_state(DOOR, "on", event.data["new_state"].last_changed.timestamp())
    trigger = EventTrigger(DOOR, event.data["old_state"], event.data["new_state"], event=event)
    context = sim._base_context({"trigger": trigger})
    assert "watched_entities" not in context
    assert sim.conditions_pass(trigger)
    result = sim.execute(trigger)
    assert result["vars"]["trigger_entity"] == DOOR
    assert result["vars"]["from_state"] == "off"
    assert result["vars"]["to_state"] == "on"
    assert isinstance(result["vars"]["trigger_entity"], str)
    assert isinstance(result["vars"]["from_state"], str)
    assert isinstance(result["vars"]["to_state"], str)
    assert isinstance(result["vars"]["trigger_ts"], (int, float))
    assert isinstance(result["vars"]["from_changed"], (int, float))
    assert "from_state_obj" not in result["vars"]
    assert "to_state_obj" not in result["vars"]
    assert "event_data" not in result["vars"]
    assert result["sent"][0]["message"] == "Záhradná brána: otvorené."


def test_repeated_confirmed_outage_after_short_drop_still_notifies():
    sim = MonitorSim()

    def recover(current: MonitorSim):
        current.set_state(DOOR, "off", T0 + 20)

    short = sim.fire(DOOR, "off", "unavailable", at=T0, during_delay=recover)
    assert messages(short) == []
    assert only(short)["delayed"] < 120
    assert messages(sim.fire(DOOR, "unavailable", "off", at=T0 + 20)) == []
    confirmed = sim.fire(DOOR, "off", "unavailable", at=T0 + 40)
    assert only(confirmed)["delayed"] == 120
    assert messages(confirmed) == ["Záhradná brána: senzor dverí je nedostupný."]
