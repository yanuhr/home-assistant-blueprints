"""Offline regression tests for DEV Door & Lock Monitor V1.0.

These tests load the real blueprint YAML and evaluate its triggers,
templates, conditions and notification actions.
Live Home Assistant runtime is not executed.
"""
from __future__ import annotations

import subprocess
from datetime import datetime, timezone
from pathlib import Path

import yaml
from jinja2 import BaseLoader, Environment, StrictUndefined, Undefined

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
BLUEPRINT = ROOT / "blueprints" / "automation" / "yanuhr" / "door_lock_monitor.yaml"
PROD_LOCKS = REPO / "blueprints" / "automation" / "yanuhr" / "door_locks.yaml"
PROD_DOORS = REPO / "blueprints" / "automation" / "yanuhr" / "open_close_doors.yaml"

DOOR = "binary_sensor.garden_gate"
LOCK = "lock.garden_gate"
NAME = "Záhradná brána"
NOTIFY = "notify.mobile_app_phone"
T0 = 1_767_225_600.0  # 2026-01-01 00:00:00 UTC


class Loader(yaml.SafeLoader):
    pass


Loader.add_constructor("!input", lambda loader, node: loader.construct_scalar(node))


def load_blueprint_text(path: Path = BLUEPRINT) -> str:
    return path.read_text(encoding="utf-8")


def load_blueprint_data(path: Path = BLUEPRINT) -> dict:
    return yaml.load(load_blueprint_text(path), Loader=Loader)


def ha_int(value, default=0):
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return int(default)


def ha_float(value, default=0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def ha_bool(value, default=False):
    if isinstance(value, bool):
        return value
    if value is None:
        return bool(default)
    if isinstance(value, (int, float)):
        return value != 0
    text = str(value).strip().lower()
    if text in ("true", "1", "yes", "on"):
        return True
    if text in ("false", "0", "no", "off", ""):
        return False
    return bool(default)


def ha_default(value, default="", boolean=False):
    if isinstance(value, Undefined):
        return default
    if boolean:
        return default if value in (False, None, "", []) else value
    return default if value in (None, "") else value


class StateObj:
    def __init__(self, entity_id: str, state: str, last_changed: float, attributes: dict | None = None):
        self.entity_id = entity_id
        self.state = state
        self.last_changed = last_changed
        self.attributes = attributes or {}

    def __str__(self) -> str:
        return self.state


class TriggerState:
    def __init__(self, entity_id: str, state: str, last_changed: float, attributes: dict | None = None):
        self.entity_id = entity_id
        self.state = state
        self.last_changed = last_changed
        self.attributes = attributes or {}


class Trigger:
    def __init__(
        self,
        trigger_id: str | None,
        entity_id: str | None = None,
        from_state: TriggerState | None = None,
        to_state: TriggerState | None = None,
    ):
        self.id = trigger_id
        self.entity_id = entity_id
        self.from_state = from_state
        self.to_state = to_state
        self.platform = "state" if trigger_id else None


class MonitorSim:
    def __init__(self, **cfg):
        self.data = load_blueprint_data()
        self.env = Environment(loader=BaseLoader(), undefined=StrictUndefined)
        self.env.filters["int"] = ha_int
        self.env.filters["float"] = ha_float
        self.env.filters["bool"] = ha_bool
        self.env.filters["default"] = ha_default
        self.env.filters["string"] = lambda value: "" if value is None else str(value)
        self.env.tests["mapping"] = lambda value: isinstance(value, dict)
        self.cfg = {
            "door_name": NAME,
            "door_sensor": DOOR,
            "lock_entity": [LOCK],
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
        self.set_state(DOOR, "off", T0 - 3600)
        if self.lock_id:
            self.set_state(LOCK, "locked", T0 - 3600)

    @property
    def lock_id(self) -> str:
        raw = self.cfg["lock_entity"]
        if isinstance(raw, str):
            return raw.strip()
        if isinstance(raw, list) and raw:
            return str(raw[0]).strip()
        return ""

    def decision_run(
        self,
        trigger_id: str,
        entity_id: str,
        from_state: str,
        to_state: str,
        trigger_ts: float,
        now_ts: float,
    ) -> dict:
        self.now_ts = now_ts
        return self.execute(
            Trigger(
                trigger_id,
                entity_id,
                TriggerState(entity_id, from_state, trigger_ts - 1),
                TriggerState(entity_id, to_state, trigger_ts),
            )
        )

    def set_state(self, entity_id: str, state: str, last_changed: float | None = None, attributes: dict | None = None):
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

    def as_timestamp(self, value, default=0):
        if value is None:
            return default
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, datetime):
            return value.timestamp()
        if hasattr(value, "timestamp") and callable(value.timestamp):
            return float(value.timestamp())
        try:
            return float(value)
        except (TypeError, ValueError):
            return default

    def now(self):
        return datetime.fromtimestamp(self.now_ts, tz=timezone.utc)

    def render(self, template: str, extra: dict | None = None):
        run_vars = extra.get("run_vars") if extra and "run_vars" in extra else self.vars
        context = {
            **self.cfg,
            "door_name": self.cfg["door_name"],
            "door_sensor": self.cfg["door_sensor"],
            "lock_entity": self.cfg["lock_entity"],
            "notify_services": self.cfg["notify_services"],
            "group_seconds": self.cfg["group_seconds"],
            "passage_minutes": self.cfg["passage_minutes"],
            "notify_unavailable": self.cfg["notify_unavailable"],
            "unavailable_seconds": self.cfg["unavailable_seconds"],
            **run_vars,
            "states": self._states_map(),
            "now": self.now,
            "as_timestamp": self.as_timestamp,
            "trigger": extra.get("trigger") if extra and "trigger" in extra else run_vars.get("trigger"),
        }
        if extra:
            context.update(extra)
        rendered = self.env.from_string(str(template)).render(**context)
        text = rendered.strip()
        if text in ("True", "False"):
            return text == "True"
        if text.startswith("[") or text.startswith("{"):
            try:
                return yaml.safe_load(text)
            except yaml.YAMLError:
                return text
        return text

    def resolve_entities(self, raw):
        if raw == "door_sensor":
            raw = self.cfg["door_sensor"]
        elif raw == "lock_entity":
            raw = self.cfg["lock_entity"]
        if raw in (None, "", [], "none"):
            return []
        if isinstance(raw, str):
            return [raw]
        return [str(item) for item in raw if str(item).strip()]

    def _as_list(self, value):
        if value is None:
            return None
        if isinstance(value, list):
            return [str(item) for item in value]
        return [str(value)]

    def match_triggers(self, entity_id: str, from_state: str, to_state: str, held_for: float = 0) -> list[str]:
        matched = []
        if from_state == to_state:
            return matched
        for trig in self.data["triggers"]:
            entities = self.resolve_entities(trig.get("entity_id"))
            if entity_id not in entities:
                continue
            from_ok = self._as_list(trig.get("from"))
            to_ok = self._as_list(trig.get("to"))
            not_from = self._as_list(trig.get("not_from"))
            not_to = self._as_list(trig.get("not_to"))
            if from_ok is not None and str(from_state) not in from_ok:
                continue
            if to_ok is not None and str(to_state) not in to_ok:
                continue
            if not_from is not None and str(from_state) in not_from:
                continue
            if not_to is not None and str(to_state) in not_to:
                continue
            duration = trig.get("for")
            if duration:
                seconds = duration.get("seconds", 0)
                if seconds == "unavailable_seconds":
                    seconds = self.cfg["unavailable_seconds"]
                if held_for < float(seconds):
                    continue
            matched.append(trig["id"])
        return matched

    def fire(
        self,
        entity_id: str,
        from_state: str,
        to_state: str,
        *,
        at: float | None = None,
        held_for: float = 0,
        attributes: dict | None = None,
        during_delay=None,
    ) -> list[dict]:
        if at is not None:
            self.now_ts = at
        previous = self.entities.get(entity_id)
        from_changed = previous.last_changed if previous is not None else self.now_ts - held_for
        self.set_state(entity_id, to_state, self.now_ts, attributes)
        ids = self.match_triggers(entity_id, from_state, to_state, held_for=held_for)
        results = []
        for trigger_id in ids:
            results.append(
                self.execute(
                    Trigger(
                        trigger_id,
                        entity_id,
                        TriggerState(entity_id, from_state, from_changed),
                        TriggerState(entity_id, to_state, self.now_ts),
                    ),
                    during_delay=during_delay,
                )
            )
        return results

    def execute(self, trigger: Trigger | None, during_delay=None) -> dict:
        run_vars = {"trigger": trigger}
        stopped = None
        delayed = None
        start_sent = len(self.sent)
        ctx = {"trigger": trigger, "run_vars": run_vars}
        for step in self.data["actions"]:
            if "variables" in step:
                for key, template in step["variables"].items():
                    run_vars[key] = self.render(template, ctx)
                continue
            if "if" in step:
                condition = step["if"][0]["value_template"]
                if self.render(condition, ctx):
                    then = step.get("then") or []
                    if then and "stop" in then[0]:
                        stopped = then[0]["stop"]
                        break
                    if then and "delay" in then[0]:
                        seconds = float(self.render(then[0]["delay"]["seconds"], ctx))
                        delayed = seconds
                        self.now_ts += seconds
                        if during_delay:
                            during_delay(self)
                    continue
            if "repeat" in step:
                items = self.render(step["repeat"]["for_each"], ctx)
                if isinstance(items, str):
                    items = [items]
                for item in items:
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
        self.vars = dict(run_vars)
        self.stopped = stopped
        self.delayed = delayed
        return {
            "stopped": stopped,
            "delayed": delayed,
            "sent": self.sent[start_sent:],
            "vars": dict(run_vars),
        }


def messages(results: list[dict]) -> list[str]:
    out = []
    for result in results:
        out.extend(item["message"] for item in result["sent"])
    return out


def test_blueprint_structure_and_optional_lock():
    data = load_blueprint_data()
    text = load_blueprint_text()
    assert data["blueprint"]["name"] == "Door & Lock Monitor V1.0"
    assert data["mode"] == "parallel"
    assert data["blueprint"]["input"]["lock_entity"]["default"] == []
    assert data["blueprint"]["input"]["lock_entity"]["selector"]["entity"]["multiple"] is False
    assert data["blueprint"]["input"]["group_seconds"]["default"] == 10
    assert data["blueprint"]["input"]["passage_minutes"]["default"] == 5
    assert data["blueprint"]["input"]["unavailable_seconds"]["default"] == 120
    door_filter = data["blueprint"]["input"]["door_sensor"]["selector"]["entity"]["filter"]
    assert door_filter == [{"domain": "binary_sensor"}]
    lock_triggers = [trig for trig in data["triggers"] if trig.get("entity_id") == "lock_entity"]
    assert lock_triggers
    assert all(trig.get("entity_id") == "lock_entity" for trig in lock_triggers)
    assert "homeassistant" not in {trig.get("trigger") for trig in data["triggers"]}
    assert "time_pattern" not in text
    assert "lock.lock" not in text
    assert "lock.unlock" not in text
    assert "input_boolean" not in text
    assert "rekalibr" not in text.lower()
    notify = data["actions"][-1]["repeat"]["sequence"][0]
    assert notify["continue_on_error"] is True


def test_standalone_gate_open_and_close():
    sim = MonitorSim(lock_entity=[], door_name="Záhradná brána")
    opened = sim.fire(DOOR, "off", "on", at=T0)
    assert messages(opened) == ["Záhradná brána: otvorené."]
    assert opened[0]["delayed"] is None
    closed = sim.fire(DOOR, "on", "off", at=T0 + 5)
    assert messages(closed) == ["Záhradná brána: zatvorené."]


def test_garage_close_message_and_no_lock_grouping():
    sim = MonitorSim(lock_entity=[], door_name="Garážová brána")
    sim.set_state(DOOR, "on", T0 - 10)
    closed = sim.fire(DOOR, "on", "off", at=T0)
    assert messages(closed) == ["Garážová brána: zatvorené."]
    assert closed[0]["delayed"] is None


def test_attribute_only_door_change_is_ignored():
    sim = MonitorSim(lock_entity=[])
    sim.set_state(DOOR, "off", T0 - 20, {"battery": 90})
    matched = sim.match_triggers(DOOR, "off", "off")
    assert matched == []
    sim.set_state(DOOR, "off", None, {"battery": 80})
    assert sim.sent == []


def test_lock_state_combinations():
    cases = [
        ("off", "locked", "Záhradná brána: zatvorené a zamknuté."),
        ("off", "unlocked", "Záhradná brána: zatvorené, ale odomknuté."),
        ("on", "unlocked", "Záhradná brána: otvorené a odomknuté."),
        ("on", "locked", "Záhradná brána: otvorené, ale zámok je zamknutý."),
    ]
    for door, lock, expected in cases:
        sim = MonitorSim()
        trigger_id = "door_open" if door == "on" else "lock_locked" if lock == "locked" else "lock_unlocked"
        if door == "on" and lock == "locked":
            trigger_id = "door_open"
        sim.set_state(DOOR, door, T0)
        sim.set_state(LOCK, lock, T0 - 400 if trigger_id == "door_open" else T0)
        result = sim.execute(
            Trigger(trigger_id, DOOR if trigger_id.startswith("door") else LOCK, TriggerState(DOOR, "off", T0), TriggerState(DOOR, door, T0))
        )
        assert result["sent"][0]["message"] == expected


def test_unknown_or_unavailable_is_not_treated_as_closed_or_locked():
    sim = MonitorSim()
    sim.set_state(DOOR, "on", T0)
    sim.set_state(LOCK, "unavailable", T0)
    result = sim.execute(Trigger("door_open", DOOR, TriggerState(DOOR, "off", T0), TriggerState(DOOR, "on", T0)))
    assert result["sent"][0]["message"] == "Záhradná brána: otvorené."
    assert "zamknut" not in result["sent"][0]["message"]

    sim = MonitorSim()
    sim.set_state(DOOR, "unknown", T0)
    sim.set_state(LOCK, "unlocked", T0)
    result = sim.execute(Trigger("lock_unlocked", LOCK, TriggerState(LOCK, "locked", T0), TriggerState(LOCK, "unlocked", T0)))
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
    assert unlock[0]["delayed"] == 10
    opened = sim.decision_run("door_open", DOOR, "off", "on", T0 + 3, T0 + 13)
    assert opened["sent"][0]["message"] == "Záhradná brána: otvorené a odomknuté."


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
    assert sim.entities[LOCK].last_changed == T0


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
    expiry_ids = sim.match_triggers(LOCK, "unlocked", "unlocked")
    assert expiry_ids == []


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
    sim = MonitorSim(passage_minutes=0)
    sim.fire(LOCK, "locked", "unlocked", at=T0)
    opened = sim.fire(DOOR, "off", "on", at=T0 + 20)
    assert messages(opened) == ["Záhradná brána: otvorené a odomknuté."]


def test_ignored_lock_states_and_attribute_changes():
    sim = MonitorSim()
    for state in ("locking", "unlocking", "open", "opening", "unknown"):
        assert sim.match_triggers(LOCK, "locked", state) == []
        assert sim.match_triggers(LOCK, state, "locked") == (["lock_locked"] if state != "unknown" else [])
    assert sim.match_triggers(LOCK, "unavailable", "unlocked") == ["lock_restored"]
    assert sim.match_triggers(LOCK, "unknown", "unlocked") == []
    assert sim.match_triggers(LOCK, "open", "unlocked") == []
    assert sim.match_triggers(LOCK, "opening", "unlocked") == []
    sim.set_state(LOCK, "locked", T0 - 10, {"battery": 40})
    assert sim.match_triggers(LOCK, "locked", "locked") == []


def test_unlocking_to_unlocked_is_a_real_unlock_trigger():
    sim = MonitorSim()
    assert sim.match_triggers(LOCK, "unlocking", "unlocked") == ["lock_unlocked"]


def test_jam_is_immediate_and_not_suppressed():
    sim = MonitorSim()
    sim.set_state(LOCK, "unlocked", T0)
    jammed = sim.fire(LOCK, "unlocked", "jammed", at=T0 + 30)
    assert jammed[0]["delayed"] is None
    assert messages(jammed) == ["Záhradná brána: zámok je zaseknutý."]
    assert "rekalibr" not in messages(jammed)[0].lower()


def test_jam_during_grouping_is_not_lost_or_repeated():
    sim = MonitorSim()

    def during_delay(current: MonitorSim):
        current.now_ts = T0 + 2
        jammed = current.fire(LOCK, "unlocked", "jammed", at=T0 + 2)
        assert messages(jammed) == ["Záhradná brána: zámok je zaseknutý."]

    unlock = sim.fire(LOCK, "locked", "unlocked", at=T0, during_delay=during_delay)
    assert unlock[0]["stopped"]
    assert [item["message"] for item in sim.sent] == ["Záhradná brána: zámok je zaseknutý."]


def test_mismatch_open_and_locked_is_priority():
    sim = MonitorSim()
    sim.set_state(LOCK, "locked", T0 - 30)
    opened = sim.fire(DOOR, "off", "on", at=T0)
    assert messages(opened) == ["Záhradná brána: otvorené, ale zámok je zamknutý."]


def test_short_unavailability_is_ignored():
    sim = MonitorSim()
    assert sim.match_triggers(DOOR, "off", "unavailable", held_for=30) == []
    assert sim.match_triggers(LOCK, "locked", "unavailable", held_for=30) == []
    sim.set_state(DOOR, "unavailable", T0)
    restored = sim.fire(DOOR, "unavailable", "off", at=T0 + 30)
    assert messages(restored) == []


def test_confirmed_unavailability_and_recovery():
    sim = MonitorSim()
    sim.set_state(DOOR, "unavailable", T0)
    sim.now_ts = T0 + 120
    unavailable = sim.execute(
        Trigger(
            "door_unavailable",
            DOOR,
            TriggerState(DOOR, "off", T0),
            TriggerState(DOOR, "unavailable", T0),
        )
    )
    assert unavailable["sent"][0]["message"] == "Záhradná brána: senzor dverí je nedostupný."
    restored = sim.fire(DOOR, "unavailable", "off", at=T0 + 150)
    assert messages(restored) == ["Záhradná brána: dostupnosť senzora dverí bola obnovená."]
    assert "zatvoren" not in messages(restored)[0]
    assert "otvoren" not in messages(restored)[0]


def test_unavailable_alerts_can_be_disabled():
    sim = MonitorSim(notify_unavailable=False)
    unavailable = sim.fire(LOCK, "locked", "unavailable", at=T0 + 120, held_for=120)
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
    assert sim.match_triggers(DOOR, "on", "on") == []
    assert sim.match_triggers(LOCK, "unlocked", "unlocked") == []
    result = sim.execute(Trigger(None))
    assert result["sent"] == []
    assert result["stopped"]


def test_manual_run_without_trigger_is_safe():
    sim = MonitorSim()
    result = sim.execute(Trigger(None))
    assert result["sent"] == []
    assert result["vars"]["run_id"] == "manual"


def test_rapid_related_events_keep_only_resulting_notification():
    sim = MonitorSim()

    def during_delay(current: MonitorSim):
        current.set_state(DOOR, "on", T0 + 1)

    first = sim.fire(LOCK, "locked", "unlocked", at=T0, during_delay=during_delay)
    second = sim.decision_run("door_open", DOOR, "off", "on", T0 + 1, T0 + 11)
    assert messages(first) == ["Záhradná brána: otvorené a odomknuté."]
    assert second["sent"][0]["message"] == "Záhradná brána: otvorené a odomknuté."


def test_notification_services_are_normalized_and_one_failure_does_not_stop_others():
    sim = MonitorSim(notify_services=[" notify.one ", "notify.one", "", "notify.two"])
    sim.notify_fail.add("notify.one")
    result = sim.fire(DOOR, "off", "on", at=T0)
    assert result[0]["vars"]["notify_services_filtered"] == ["notify.one", "notify.two"]
    assert sim.failed == ["notify.one"]
    assert [item["service"] for item in result[0]["sent"]] == ["notify.two"]
    assert result[0]["sent"][0]["continue_on_error"] is True


def test_empty_optional_lock_triggers_are_valid_and_inert():
    sim = MonitorSim(lock_entity=[])
    data = load_blueprint_data()
    lock_triggers = [trig for trig in data["triggers"] if trig.get("entity_id") == "lock_entity"]
    assert lock_triggers
    assert sim.resolve_entities("lock_entity") == []
    assert sim.match_triggers(LOCK, "locked", "unlocked") == []
    opened = sim.fire(DOOR, "off", "on", at=T0)
    assert messages(opened) == ["Záhradná brána: otvorené."]


def test_group_window_can_be_disabled():
    sim = MonitorSim(group_seconds=0)
    unlocked = sim.fire(LOCK, "locked", "unlocked", at=T0)
    assert unlocked[0]["delayed"] is None
    assert messages(unlocked) == ["Záhradná brána: zatvorené, ale odomknuté."]


def test_b01_unlock_open_close_keeps_initial_notification():
    sim = MonitorSim()
    sim.set_state(LOCK, "unlocked", T0)
    sim.set_state(DOOR, "on", T0 + 8)
    unlock = sim.decision_run("lock_unlocked", LOCK, "locked", "unlocked", T0, T0 + 10)
    sim.set_state(DOOR, "off", T0 + 16)
    opened = sim.decision_run("door_open", DOOR, "off", "on", T0 + 8, T0 + 18)
    closed = sim.decision_run("door_close", DOOR, "on", "off", T0 + 16, T0 + 26)
    assert unlock["sent"][0]["message"] == "Záhradná brána: otvorené a odomknuté."
    assert opened["sent"][0]["message"] == "Záhradná brána: zatvorené, ale odomknuté."
    assert closed["sent"] == []
    assert unlock["sent"][0]["message"] in [item["message"] for item in sim.sent]


def test_b01_suppressed_door_event_does_not_cancel_unlock():
    sim = MonitorSim()
    sim.set_state(LOCK, "unlocked", T0)
    sim.set_state(DOOR, "off", T0 + 16)
    unlock = sim.decision_run("lock_unlocked", LOCK, "locked", "unlocked", T0, T0 + 10)
    closed = sim.decision_run("door_close", DOOR, "on", "off", T0 + 16, T0 + 26)
    assert unlock["sent"][0]["message"] == "Záhradná brána: zatvorené, ale odomknuté."
    assert closed["sent"] == []


def test_b02_ignored_lock_open_does_not_cancel_door_notification():
    sim = MonitorSim()
    sim.set_state(DOOR, "on", T0)
    sim.set_state(LOCK, "open", T0 + 4)
    opened = sim.decision_run("door_open", DOOR, "off", "on", T0, T0 + 10)
    assert opened["sent"][0]["message"] == "Záhradná brána: otvorené."
    assert "zamknut" not in opened["sent"][0]["message"]
    assert "odomknut" not in opened["sent"][0]["message"]


def test_b02_short_unavailability_does_not_cancel_door_notification():
    sim = MonitorSim()
    sim.set_state(DOOR, "on", T0)
    sim.set_state(LOCK, "unavailable", T0 + 3)
    opened = sim.decision_run("door_open", DOOR, "off", "on", T0, T0 + 10)
    assert opened["sent"][0]["message"] == "Záhradná brána: otvorené."

    sim = MonitorSim()
    sim.set_state(LOCK, "locked", T0 - 30)
    sim.set_state(DOOR, "on", T0)
    sim.set_state(LOCK, "unavailable", T0 + 2)
    sim.set_state(LOCK, "locked", T0 + 6)
    opened = sim.decision_run("door_open", DOOR, "off", "on", T0, T0 + 10)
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
    opened = sim.decision_run("door_open", DOOR, "off", "on", T0, T0 + 10)
    assert opened["sent"][0]["message"] == "Záhradná brána: otvorené a odomknuté."

    sim = MonitorSim()
    sim.set_state(LOCK, "unlocked", T0)
    sim.set_state(DOOR, "off", T0 + 20)
    opened = sim.decision_run("door_open", DOOR, "off", "on", T0 + 12, T0 + 22)
    assert opened["sent"] == []


def test_b03_return_from_open_is_not_a_new_unlock():
    sim = MonitorSim()
    assert sim.match_triggers(LOCK, "open", "unlocked") == []
    assert sim.match_triggers(LOCK, "opening", "unlocked") == []
    assert sim.match_triggers(LOCK, "unlocking", "unlocked") == ["lock_unlocked"]
    assert "last_changed" in load_blueprint_text()


def test_b04_jammed_lock_does_not_block_door_or_unavailable_notifications():
    sim = MonitorSim()
    sim.set_state(LOCK, "jammed", T0)
    sim.set_state(DOOR, "on", T0 + 5)
    opened = sim.decision_run("door_open", DOOR, "off", "on", T0 + 5, T0 + 15)
    assert opened["sent"][0]["message"] == "Záhradná brána: otvorené."
    assert "zamknut" not in opened["sent"][0]["message"]
    assert "odomknut" not in opened["sent"][0]["message"]

    unavailable = sim.execute(
        Trigger(
            "door_unavailable",
            DOOR,
            TriggerState(DOOR, "on", T0 + 20),
            TriggerState(DOOR, "unavailable", T0 + 20),
        )
    )
    assert unavailable["sent"][0]["message"] == "Záhradná brána: senzor dverí je nedostupný."


def test_b05_first_registration_without_from_state_is_ignored():
    sim = MonitorSim()
    result = sim.execute(
        Trigger("lock_locked", LOCK, None, TriggerState(LOCK, "locked", T0))
    )
    assert result["sent"] == []
    assert result["stopped"]


def test_b05_second_lock_does_not_notify_about_the_first():
    sim = MonitorSim(lock_entity=LOCK)
    sim.set_state("lock.other", "unlocked", T0)
    result = sim.execute(
        Trigger(
            "lock_unlocked",
            "lock.other",
            TriggerState("lock.other", "locked", T0),
            TriggerState("lock.other", "unlocked", T0),
        )
    )
    assert result["sent"] == []
    assert result["stopped"]


def test_b05_restore_duration_uses_event_timestamps_not_delayed_now():
    sim = MonitorSim()
    sim.set_state(DOOR, "off", T0 + 30)
    sim.now_ts = T0 + 400
    restored = sim.execute(
        Trigger(
            "door_restored",
            DOOR,
            TriggerState(DOOR, "unavailable", T0),
            TriggerState(DOOR, "off", T0 + 30),
        )
    )
    assert restored["sent"] == []
    assert restored["stopped"]


def test_b05_concurrent_unlock_and_open_are_deterministic():
    sim = MonitorSim()
    sim.set_state(LOCK, "unlocked", T0)
    sim.set_state(DOOR, "on", T0)
    unlock = sim.decision_run("lock_unlocked", LOCK, "locked", "unlocked", T0, T0 + 10)
    opened = sim.decision_run("door_open", DOOR, "off", "on", T0, T0 + 10)
    assert unlock["sent"][0]["message"] == "Záhradná brána: otvorené a odomknuté."
    assert opened["sent"][0]["message"] == "Záhradná brána: otvorené a odomknuté."
    text = load_blueprint_text()
    assert "+ 0.01" not in text
    assert "trigger.to_state.last_changed" in text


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
    assert sim.match_triggers(LOCK, "open", "unlocked") == []


def test_b08_door_unavailable_after_open_keeps_recorded_event():
    sim = MonitorSim()
    sim.set_state(LOCK, "locked", T0 - 40)

    def during_delay(current: MonitorSim):
        current.set_state(DOOR, "unavailable", T0 + 4)

    opened = sim.fire(DOOR, "off", "on", at=T0, during_delay=during_delay)
    assert messages(opened) == ["Záhradná brána: zaznamenané otvorenie."]
    assert "zamknut" not in messages(opened)[0]


def test_b09_standalone_door_uses_trigger_event_not_later_state():
    sim = MonitorSim(lock_entity=[])
    sim.set_state(DOOR, "off", T0 + 1)
    result = sim.execute(
        Trigger("door_open", DOOR, TriggerState(DOOR, "off", T0), TriggerState(DOOR, "on", T0))
    )
    assert result["sent"][0]["message"] == "Záhradná brána: otvorené."
    sim.set_state(DOOR, "on", T0 + 3)
    closed = sim.execute(
        Trigger("door_close", DOOR, TriggerState(DOOR, "on", T0 + 2), TriggerState(DOOR, "off", T0 + 2))
    )
    assert closed["sent"][0]["message"] == "Záhradná brána: zatvorené."


def test_group_seconds_zero_does_not_suppress_same_timestamp_door_event():
    sim = MonitorSim(group_seconds=0)
    sim.set_state(LOCK, "unlocked", T0)
    sim.set_state(DOOR, "on", T0)
    opened = sim.decision_run("door_open", DOOR, "off", "on", T0, T0)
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
    doors = subprocess.check_output(["git", "rev-parse", "HEAD:blueprints/automation/yanuhr/open_close_doors.yaml"], cwd=REPO, text=True).strip()
    assert locks == "611644be505adc59cb8aac82430539453ba1b481"
    assert doors == "23dcb36a22e514c3d24506334a5335e4957908cf"
    worktree_locks = subprocess.check_output(["git", "hash-object", str(PROD_LOCKS)], cwd=REPO, text=True).strip()
    assert worktree_locks == locks
    locks_diff = subprocess.check_output(
        ["git", "diff", "HEAD", "--", "blueprints/automation/yanuhr/door_locks.yaml"],
        cwd=REPO,
    )
    assert locks_diff == b""
    prod_doors = subprocess.check_output(
        ["git", "show", "HEAD:blueprints/automation/yanuhr/open_close_doors.yaml"],
        cwd=REPO,
    )
    assert prod_doors
    assert PROD_LOCKS.read_text(encoding="utf-8")
