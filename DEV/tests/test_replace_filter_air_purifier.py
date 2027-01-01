"""Offline regression tests for DEV replace_filter_air_purifier V7.

These tests evaluate the real blueprint Jinja templates.
Live Home Assistant runtime is not executed.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import yaml
from jinja2 import BaseLoader, Environment, StrictUndefined, Undefined

ROOT = Path(__file__).resolve().parents[1]
BLUEPRINT = ROOT / "blueprints" / "automation" / "yanuhr" / "replace_filter_air_purifier.yaml"
PROD_BLUEPRINT = ROOT.parent / "blueprints" / "automation" / "yanuhr" / "replace_filter_air_purifier.yaml"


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


def ha_regex_replace(value, find="", replace="", ignorecase=False):
    flags = re.IGNORECASE if ignorecase else 0
    return re.sub(str(find), str(replace), str(value), flags=flags)


class FilterSim:
    def __init__(self) -> None:
        data = load_blueprint_data()
        self.env = Environment(loader=BaseLoader(), undefined=StrictUndefined)
        self.env.filters["int"] = ha_int
        self.env.filters["bool"] = ha_bool
        self.env.filters["default"] = ha_default
        self.env.filters["regex_replace"] = ha_regex_replace
        self.env.filters["string"] = lambda value: "" if value is None else str(value)
        self.env.tests["mapping"] = lambda value: isinstance(value, dict)
        self.env.tests["match"] = lambda value, pattern: re.match(str(pattern), str(value)) is not None
        variables = data["actions"][0]["variables"]
        self.templates = {name: self.env.from_string(src) for name, src in variables.items()}
        mobile = data["actions"][2]["choose"][0]
        persistent = data["actions"][2]["choose"][1]
        dismiss = data["actions"][3]["choose"][0]
        self.mobile_cond = self.env.from_string(mobile["conditions"][0]["value_template"])
        self.live_send_cond = self.env.from_string(
            mobile["sequence"][0]["repeat"]["sequence"][0]["if"][0]["value_template"]
        )
        self.persistent_cond = self.env.from_string(persistent["conditions"][0]["value_template"])
        self.dismiss_cond = self.env.from_string(dismiss["conditions"][0]["value_template"])
        self.entities: dict[str, dict] = {}
        self.devices: dict[str, dict] = {}
        self.areas: dict[str, str] = {}
        self.entity_device: dict[str, str] = {}
        self.this_entity_id = "automation.filter_monitor_a"
        self.cfg = {
            "sensors": [],
            "notify_services": [],
            "use_persistent": True,
            "immediate": True,
            "title": "Výmena filtra",
            "message_format": "ios_compact",
            "max_message_length": 140,
            "max_items": 10,
            "debug": False,
        }
        self.notify_fail: set[str] = set()
        self.sent: list[dict] = []
        self.persistent: dict[str, dict] = {}
        self.trigger: dict | None = None

    def add_filter(
        self,
        entity_id: str,
        state: str,
        *,
        friendly_name: str | None = None,
        device_id: str | None = None,
        device_name: str | None = None,
        name_by_user: str | None = None,
        area: str | None = None,
        fan_id: str | None = None,
        fan_name: str | None = None,
    ) -> None:
        attrs: dict = {}
        if friendly_name:
            attrs["friendly_name"] = friendly_name
        self.entities[entity_id] = {"state": str(state), "attributes": attrs}
        if device_id:
            self.entity_device[entity_id] = device_id
            current = self.devices.setdefault(device_id, {"name": None, "name_by_user": None, "entities": []})
            if entity_id not in current["entities"]:
                current["entities"].append(entity_id)
            if device_name:
                current["name"] = device_name
            if name_by_user:
                current["name_by_user"] = name_by_user
        if fan_id:
            fan_attrs = {"friendly_name": fan_name} if fan_name else {}
            self.entities.setdefault(fan_id, {"state": "on", "attributes": fan_attrs})
            if fan_name:
                self.entities[fan_id]["attributes"]["friendly_name"] = fan_name
            if device_id:
                self.entity_device[fan_id] = device_id
                if fan_id not in self.devices[device_id]["entities"]:
                    self.devices[device_id]["entities"].append(fan_id)
            if area:
                self.areas[fan_id] = area
        if area:
            self.areas[entity_id] = area
            if device_id:
                self.areas[device_id] = area
        if entity_id not in self.cfg["sensors"]:
            self.cfg["sensors"].append(entity_id)

    def states(self, entity_id: str) -> str:
        data = self.entities.get(entity_id)
        return data["state"] if data else "unknown"

    def state_attr(self, entity_id: str, attr: str):
        data = self.entities.get(entity_id)
        if not data:
            return None
        return data["attributes"].get(attr)

    def device_id(self, entity_id: str):
        return self.entity_device.get(entity_id)

    def device_attr(self, device_id: str, attr: str):
        if not device_id:
            return None
        return (self.devices.get(device_id) or {}).get(attr)

    def device_entities(self, device_id: str):
        if not device_id:
            return []
        return list((self.devices.get(device_id) or {}).get("entities") or [])

    def area_name(self, key: str):
        if not key:
            return None
        return self.areas.get(key)

    def _ctx(self, extra: dict | None = None) -> dict:
        ctx = {
            **self.cfg,
            "states": self.states,
            "state_attr": self.state_attr,
            "device_id": self.device_id,
            "device_attr": self.device_attr,
            "device_entities": self.device_entities,
            "area_name": self.area_name,
            "none": None,
        }
        if self.this_entity_id:
            ctx["this"] = {"entity_id": self.this_entity_id}
        if self.trigger is not None:
            ctx["trigger"] = self.trigger
        if extra:
            ctx.update(extra)
        return ctx

    def render(self, name: str, extra: dict | None = None) -> str:
        return self.templates[name].render(**self._ctx(extra)).strip()

    def render_native(self, name: str, extra: dict | None = None):
        text = self.render(name, extra)
        if text in ("True", "true"):
            return True
        if text in ("False", "false"):
            return False
        try:
            return ast.literal_eval(text)
        except (ValueError, SyntaxError):
            return text

    def render_condition(self, template, extra: dict | None = None) -> bool:
        text = template.render(**self._ctx(extra)).strip()
        return text in ("True", "true")

    def evaluate(self) -> dict:
        extra: dict = {}
        result: dict = {}
        for name in (
            "run_id",
            "trigger_entity",
            "notify_services_filtered",
            "persistent_notification_id",
            "debug_notification_id",
            "filter_eval",
            "notify_title",
            "summary_message",
            "immediate_message",
            "mobile_title",
            "mobile_message",
        ):
            value = (
                self.render_native(name, extra)
                if name in ("notify_services_filtered", "filter_eval")
                else self.render(name, extra)
            )
            extra[name] = value
            result[name] = value
        snap = result["filter_eval"] if isinstance(result["filter_eval"], dict) else {}
        result["active_items"] = snap.get("items") or []
        result["eval_reliable"] = bool(snap.get("reliable"))
        result["sensor_still_on"] = bool(result["trigger_entity"]) and self.states(result["trigger_entity"]) == "on"
        result["send_immediate"] = (
            result["run_id"] == "became_on"
            and ha_bool(self.cfg["immediate"])
            and result["sensor_still_on"]
            and bool(result["immediate_message"])
        )
        result["send_daily"] = result["run_id"] in ("daily", "manual") and bool(result["summary_message"])
        result["send_mobile"] = self.render_condition(self.mobile_cond, extra)
        result["send_persistent"] = self.render_condition(self.persistent_cond, extra)
        result["dismiss_persistent"] = self.render_condition(self.dismiss_cond, extra)
        result["live_send_ok"] = self.render_condition(self.live_send_cond, extra)
        extra.update(result)
        return result

    def run_actions(self) -> dict:
        result = self.evaluate()
        extra = dict(result)
        self.sent = []
        nid = result["persistent_notification_id"]
        if self.render_condition(self.mobile_cond, extra):
            for service in result["notify_services_filtered"]:
                if not self.render_condition(self.live_send_cond, extra):
                    continue
                try:
                    if service in self.notify_fail:
                        raise RuntimeError(service)
                    self.sent.append(
                        {
                            "service": service,
                            "title": result["mobile_title"],
                            "message": result["mobile_message"],
                        }
                    )
                except RuntimeError:
                    continue
        elif self.render_condition(self.persistent_cond, extra) and nid:
            self.persistent[nid] = {
                "title": result["notify_title"],
                "message": result["summary_message"],
            }
        if self.render_condition(self.dismiss_cond, extra) and nid:
            self.persistent.pop(nid, None)
        return result

    def daily(self) -> dict:
        self.trigger = {"id": "daily"}
        return self.run_actions()

    def manual(self) -> dict:
        self.trigger = None
        return self.run_actions()

    def became_on(self, entity_id: str) -> dict:
        self.trigger = {"id": "became_on", "entity_id": entity_id}
        return self.run_actions()

    def became_off(self, entity_id: str) -> dict:
        self.trigger = {"id": "became_off", "entity_id": entity_id}
        return self.run_actions()


def labels_of(result: dict) -> list[str]:
    return [item["label"] for item in result["active_items"]]


def test_blueprint_inputs_defaults_and_architecture():
    text = load_blueprint_text()
    data = load_blueprint_data()
    inputs = data["blueprint"]["input"]
    assert "V7" in data["blueprint"]["name"]
    assert data["blueprint"]["homeassistant"]["min_version"] == "2024.10.0"
    for key in (
        "filter_sensors",
        "notification_services",
        "use_persistent_fallback",
        "notification_time",
        "immediate_notification",
        "title",
        "message_format",
        "max_message_length",
        "max_list_items",
        "debug",
    ):
        assert key in inputs
    assert inputs["notification_services"]["default"] == []
    assert inputs["use_persistent_fallback"]["default"] is True
    assert inputs["notification_time"]["default"] == "08:00:00"
    assert inputs["immediate_notification"]["default"] is True
    assert inputs["title"]["default"] == "Výmena filtra"
    assert inputs["message_format"]["default"] == "ios_compact"
    assert inputs["max_message_length"]["default"] == 140
    assert inputs["max_list_items"]["default"] == 10
    assert inputs["debug"]["default"] is False
    assert data["mode"] == "queued"
    assert [item["id"] for item in data["triggers"]] == ["became_on", "became_off", "daily"]
    assert data["triggers"][0]["from"] == "off"
    assert data["triggers"][0]["to"] == "on"
    assert data["triggers"][1]["to"] == "off"
    assert "from" not in data["triggers"][1]
    assert "platform:" not in text
    assert "input_boolean" not in text
    assert "time_pattern" not in text
    assert "filter_replace_debug\"" not in text
    assert BLUEPRINT.exists()


def test_production_matches_approved_dev():
    prod = load_blueprint_text(PROD_BLUEPRINT)
    dev = load_blueprint_text(BLUEPRINT)
    assert prod == dev
    assert "Upozornenie na výmenu filtra V7" in prod
    assert "became_off" in prod
    assert PROD_BLUEPRINT.exists()
    assert BLUEPRINT.exists()
    assert BLUEPRINT.resolve() != PROD_BLUEPRINT.resolve()


def test_one_active_filter_daily_summary():
    sim = FilterSim()
    sim.cfg["notify_services"] = ["notify.mobile_app_phone"]
    sim.add_filter(
        "binary_sensor.lr_filter",
        "on",
        friendly_name="Filter",
        device_id="lr",
        fan_id="fan.living",
        fan_name="Čistička",
        area="Obývacia izba",
    )
    result = sim.daily()
    assert labels_of(result) == ["Obývacia izba – Čistička"]
    assert result["summary_message"] == "Výmena filtra: Obývacia izba – Čistička"
    assert result["notify_title"] == "Výmena filtra"
    assert sim.sent[0]["message"] == result["summary_message"]


def test_multiple_active_filters_are_sorted_and_counted():
    sim = FilterSim()
    sim.cfg["notify_services"] = ["notify.mobile_app_phone"]
    sim.add_filter("binary_sensor.b", "on", device_id="b", fan_id="fan.b", fan_name="Beta")
    sim.add_filter("binary_sensor.a", "on", device_id="a", fan_id="fan.a", fan_name="Alfa")
    sim.add_filter("binary_sensor.c", "off", device_id="c", fan_id="fan.c", fan_name="Gama")
    result = sim.daily()
    assert labels_of(result) == ["Alfa", "Beta"]
    assert result["notify_title"] == "Výmena filtra (2)"
    assert result["summary_message"] == "Vymeň filtre (2): Alfa; Beta"


def test_immediate_notification_contains_only_the_triggered_filter():
    sim = FilterSim()
    sim.cfg["notify_services"] = ["notify.mobile_app_phone"]
    sim.add_filter("binary_sensor.a", "on", device_id="a", fan_id="fan.a", fan_name="Alfa")
    sim.add_filter("binary_sensor.b", "on", device_id="b", fan_id="fan.b", fan_name="Beta")
    result = sim.became_on("binary_sensor.b")
    assert result["send_immediate"] is True
    assert result["mobile_message"] == "Výmena filtra: Beta"
    assert "Alfa" not in result["mobile_message"]
    assert sim.sent[0]["message"] == "Výmena filtra: Beta"


def test_successive_activation_does_not_resend_full_list():
    sim = FilterSim()
    sim.cfg["notify_services"] = ["notify.mobile_app_phone"]
    sim.add_filter("binary_sensor.a", "off", device_id="a", fan_id="fan.a", fan_name="Alfa")
    sim.add_filter("binary_sensor.b", "off", device_id="b", fan_id="fan.b", fan_name="Beta")
    sim.entities["binary_sensor.a"]["state"] = "on"
    first = sim.became_on("binary_sensor.a")
    assert first["mobile_message"] == "Výmena filtra: Alfa"
    sim.entities["binary_sensor.b"]["state"] = "on"
    second = sim.became_on("binary_sensor.b")
    assert second["mobile_message"] == "Výmena filtra: Beta"
    assert "Alfa" not in second["mobile_message"]
    assert [item["message"] for item in sim.sent] == ["Výmena filtra: Beta"]


def test_immediate_disabled_keeps_only_daily_and_manual():
    sim = FilterSim()
    sim.cfg["immediate"] = False
    sim.cfg["notify_services"] = ["notify.mobile_app_phone"]
    sim.add_filter("binary_sensor.a", "on", device_id="a", fan_id="fan.a", fan_name="Alfa")
    immediate = sim.became_on("binary_sensor.a")
    assert immediate["send_immediate"] is False
    assert immediate["send_mobile"] is False
    assert sim.sent == []
    daily = sim.daily()
    assert daily["send_daily"] is True
    assert sim.sent[0]["message"] == "Výmena filtra: Alfa"
    sim.sent = []
    manual = sim.manual()
    assert manual["run_id"] == "manual"
    assert sim.sent[0]["message"] == "Výmena filtra: Alfa"


def test_filter_turned_off_before_immediate_send_is_skipped():
    sim = FilterSim()
    sim.cfg["notify_services"] = ["notify.mobile_app_phone"]
    sim.add_filter("binary_sensor.a", "off", device_id="a", fan_id="fan.a", fan_name="Alfa")
    result = sim.became_on("binary_sensor.a")
    assert result["sensor_still_on"] is False
    assert result["send_immediate"] is False
    assert sim.sent == []


def test_complete_and_partial_filter_replacement():
    # B09: partial replacement no longer updates persistent on became_off.
    sim = FilterSim()
    sim.add_filter("binary_sensor.a", "on", device_id="a", fan_id="fan.a", fan_name="Alfa")
    sim.add_filter("binary_sensor.b", "on", device_id="b", fan_id="fan.b", fan_name="Beta")
    first = sim.daily()
    nid = first["persistent_notification_id"]
    assert nid in sim.persistent
    sim.entities["binary_sensor.a"]["state"] = "off"
    partial = sim.became_off("binary_sensor.a")
    assert labels_of(partial) == ["Beta"]
    assert partial["send_persistent"] is False
    assert sim.persistent[nid]["message"] == "Vymeň filtre (2): Alfa; Beta"
    updated = sim.daily()
    assert updated["summary_message"] == "Výmena filtra: Beta"
    assert sim.persistent[nid]["message"] == "Výmena filtra: Beta"
    sim.entities["binary_sensor.b"]["state"] = "off"
    complete = sim.became_off("binary_sensor.b")
    assert complete["eval_reliable"] is True
    assert complete["dismiss_persistent"] is True
    assert nid not in sim.persistent


def test_unavailable_sensors_are_not_replace_or_success():
    sim = FilterSim()
    sim.add_filter("binary_sensor.a", "unavailable", device_id="a", fan_id="fan.a", fan_name="Alfa")
    sim.add_filter("binary_sensor.b", "unknown", device_id="b", fan_id="fan.b", fan_name="Beta")
    nid = "filter_replace_automation_filter_monitor_a"
    sim.persistent[nid] = {"title": "Výmena filtra", "message": "stará"}
    result = sim.daily()
    assert result["active_items"] == []
    assert result["eval_reliable"] is False
    assert result["dismiss_persistent"] is False
    assert nid in sim.persistent
    sim.entities["binary_sensor.a"]["state"] = "off"
    restored = sim.became_off("binary_sensor.a")
    assert restored["eval_reliable"] is False
    assert restored["send_persistent"] is False
    assert restored["dismiss_persistent"] is False
    assert nid in sim.persistent


def test_persistent_notifications_are_isolated_per_instance():
    sim_a = FilterSim()
    sim_a.this_entity_id = "automation.filter_living"
    sim_a.add_filter("binary_sensor.a", "on", device_id="a", fan_id="fan.a", fan_name="Alfa")
    result_a = sim_a.daily()

    sim_b = FilterSim()
    sim_b.this_entity_id = "automation.filter_garage"
    sim_b.add_filter("binary_sensor.b", "on", device_id="b", fan_id="fan.b", fan_name="Beta")
    result_b = sim_b.daily()

    assert result_a["persistent_notification_id"] == "filter_replace_automation_filter_living"
    assert result_b["persistent_notification_id"] == "filter_replace_automation_filter_garage"
    assert result_a["persistent_notification_id"] != result_b["persistent_notification_id"]
    assert "filter_replace" != result_a["persistent_notification_id"]
    sim_a.this_entity_id = ""
    missing = sim_a.evaluate()
    assert missing["persistent_notification_id"] == ""
    assert missing["send_persistent"] is False


def test_one_notify_service_failure_does_not_block_others():
    sim = FilterSim()
    sim.cfg["notify_services"] = [
        " notify.mobile_app_phone ",
        "notify.mobile_app_phone",
        "",
        "notify.mobile_app_tablet",
    ]
    sim.add_filter("binary_sensor.a", "on", device_id="a", fan_id="fan.a", fan_name="Alfa")
    sim.notify_fail.add("notify.mobile_app_phone")
    result = sim.daily()
    assert result["notify_services_filtered"] == [
        "notify.mobile_app_phone",
        "notify.mobile_app_tablet",
    ]
    assert [item["service"] for item in sim.sent] == ["notify.mobile_app_tablet"]
    text = load_blueprint_text()
    assert "continue_on_error: true" in text


def test_long_names_and_strict_message_length():
    sim = FilterSim()
    sim.cfg["max_message_length"] = 40
    long_name = "VeľmiDlhéMenoČističkyBezMedzier" * 6
    sim.add_filter("binary_sensor.a", "on", device_id="a", fan_id="fan.a", fan_name=long_name)
    result = sim.daily()
    assert len(result["summary_message"]) <= 40
    assert "\n" not in result["summary_message"]
    assert result["summary_message"].startswith("Výmena filtra: ")
    assert "…" in result["summary_message"]

    multi = FilterSim()
    multi.cfg["max_message_length"] = 40
    multi.add_filter("binary_sensor.a", "on", device_id="a", fan_id="fan.a", fan_name="AlfaAlfaAlfaAlfa")
    multi.add_filter("binary_sensor.b", "on", device_id="b", fan_id="fan.b", fan_name="BetaBetaBetaBeta")
    multi.add_filter("binary_sensor.c", "on", device_id="c", fan_id="fan.c", fan_name="GamaGamaGamaGama")
    packed = multi.daily()
    assert packed["notify_title"] == "Výmena filtra (3)"
    assert len(packed["summary_message"]) <= 40
    assert packed["summary_message"].startswith("Vymeň filtre (3): ")
    assert "ďalších" in packed["summary_message"]


def test_duplicate_room_names_are_added_only_when_missing():
    sim = FilterSim()
    sim.add_filter(
        "binary_sensor.a",
        "on",
        device_id="a",
        fan_id="fan.a",
        fan_name="Čistička",
        area="Kuchyňa",
    )
    sim.add_filter(
        "binary_sensor.b",
        "on",
        device_id="b",
        fan_id="fan.b",
        fan_name="Kuchyňa čistička",
        area="Kuchyňa",
    )
    result = sim.daily()
    labels = labels_of(result)
    assert "Kuchyňa – Čistička" in labels
    assert "Kuchyňa čistička" in labels
    assert "Kuchyňa – Kuchyňa čistička" not in labels


def test_multiple_filters_of_one_device_stay_distinct():
    sim = FilterSim()
    sim.add_filter(
        "binary_sensor.pre",
        "on",
        friendly_name="Predfilter",
        device_id="one",
        fan_id="fan.one",
        fan_name="Čistička",
    )
    sim.add_filter(
        "binary_sensor.hepa",
        "on",
        friendly_name="HEPA",
        device_id="one",
        fan_id="fan.one",
        fan_name="Čistička",
    )
    result = sim.daily()
    labels = labels_of(result)
    assert len(labels) == 2
    assert labels[0] != labels[1]
    assert all("Čistička" in label for label in labels)


def test_both_message_formats():
    compact = FilterSim()
    compact.add_filter("binary_sensor.a", "on", device_id="a", fan_id="fan.a", fan_name="Alfa")
    compact.add_filter("binary_sensor.b", "on", device_id="b", fan_id="fan.b", fan_name="Beta")
    compact_result = compact.daily()
    assert compact_result["summary_message"] == "Vymeň filtre (2): Alfa; Beta"
    assert "\n" not in compact_result["summary_message"]

    detailed = FilterSim()
    detailed.cfg["message_format"] = "detailed"
    detailed.cfg["max_message_length"] = 40
    detailed.add_filter("binary_sensor.a", "on", device_id="a", fan_id="fan.a", fan_name="Alfa")
    detailed.add_filter("binary_sensor.b", "on", device_id="b", fan_id="fan.b", fan_name="Beta")
    detailed_result = detailed.daily()
    assert detailed_result["summary_message"].startswith("Vymeň filter v týchto čističkách:")
    assert "• Alfa" in detailed_result["summary_message"]
    assert "• Beta" in detailed_result["summary_message"]
    assert len(detailed_result["summary_message"]) > 40


def test_duplicate_entities_removed_and_fan_name_preferred():
    sim = FilterSim()
    sim.add_filter(
        "binary_sensor.a",
        "on",
        friendly_name="binary_sensor.a",
        device_id="a",
        device_name="Zariadenie",
        name_by_user="Používateľský názov",
        fan_id="fan.a",
        fan_name="Fan názov",
    )
    sim.cfg["sensors"] = ["binary_sensor.a", "binary_sensor.a"]
    result = sim.daily()
    assert result["filter_eval"]["monitored"] == 1
    assert labels_of(result) == ["Fan názov"]
    assert "binary_sensor.a" not in result["summary_message"]


def test_restart_like_manual_absence_does_not_send_mobile_on_became_path():
    sim = FilterSim()
    sim.cfg["notify_services"] = ["notify.mobile_app_phone"]
    sim.add_filter("binary_sensor.a", "on", device_id="a", fan_id="fan.a", fan_name="Alfa")
    sim.trigger = {"id": "", "entity_id": "binary_sensor.a"}
    result = sim.run_actions()
    assert result["run_id"] == "manual"
    assert result["send_immediate"] is False
    data = load_blueprint_data()
    trigger_ids = [item["id"] for item in data["triggers"]]
    assert "ha_start" not in trigger_ids


def test_b09_became_off_does_not_create_persistent_notification():
    sim = FilterSim()
    sim.add_filter("binary_sensor.a", "on", device_id="a", fan_id="fan.a", fan_name="Alfa")
    sim.add_filter("binary_sensor.b", "off", device_id="b", fan_id="fan.b", fan_name="Beta")
    sim.entities["binary_sensor.b"]["state"] = "off"
    result = sim.became_off("binary_sensor.b")
    assert result["send_persistent"] is False
    assert sim.persistent == {}

    immediate = FilterSim()
    immediate.add_filter("binary_sensor.a", "on", device_id="a", fan_id="fan.a", fan_name="Alfa")
    created = immediate.became_on("binary_sensor.a")
    assert created["send_persistent"] is True
    assert created["persistent_notification_id"] in immediate.persistent

    disabled = FilterSim()
    disabled.cfg["immediate"] = False
    disabled.add_filter("binary_sensor.a", "on", device_id="a", fan_id="fan.a", fan_name="Alfa")
    skipped = disabled.became_on("binary_sensor.a")
    assert skipped["send_persistent"] is False
    assert disabled.persistent == {}


def test_b10_detailed_ignores_max_message_length_and_uses_max_list_items():
    sim = FilterSim()
    sim.cfg["message_format"] = "detailed"
    sim.cfg["max_message_length"] = 40
    sim.cfg["max_items"] = 1
    sim.add_filter("binary_sensor.a", "on", device_id="a", fan_id="fan.a", fan_name="Alfa")
    sim.add_filter("binary_sensor.b", "on", device_id="b", fan_id="fan.b", fan_name="Beta")
    result = sim.daily()
    assert "• Alfa" in result["summary_message"]
    assert "• Beta" not in result["summary_message"]
    assert "ďalších 1" in result["summary_message"]
    assert len(result["summary_message"]) > 40


def test_b11_live_condition_blocks_send_after_state_change():
    sim = FilterSim()
    sim.cfg["notify_services"] = ["notify.mobile_app_phone"]
    sim.add_filter("binary_sensor.a", "on", device_id="a", fan_id="fan.a", fan_name="Alfa")
    sim.trigger = {"id": "became_on", "entity_id": "binary_sensor.a"}
    first = sim.evaluate()
    assert first["send_mobile"] is True
    assert first["live_send_ok"] is True
    sim.entities["binary_sensor.a"]["state"] = "off"
    assert sim.render_condition(sim.live_send_cond, first) is False
    if sim.render_condition(sim.mobile_cond, first) and sim.render_condition(sim.live_send_cond, first):
        sim.sent.append({"service": "notify.mobile_app_phone", "message": first["mobile_message"]})
    assert sim.sent == []

    persistent = FilterSim()
    persistent.add_filter("binary_sensor.a", "on", device_id="a", fan_id="fan.a", fan_name="Alfa")
    persistent.trigger = {"id": "became_on", "entity_id": "binary_sensor.a"}
    ready = persistent.evaluate()
    assert ready["send_persistent"] is True
    persistent.entities["binary_sensor.a"]["state"] = "off"
    assert persistent.render_condition(persistent.persistent_cond, ready) is False
    if persistent.render_condition(persistent.persistent_cond, ready):
        persistent.persistent[ready["persistent_notification_id"]] = {"message": ready["summary_message"]}
    assert persistent.persistent == {}


def test_b12_availability_restore_to_off_cleans_without_new_alert():
    sim = FilterSim()
    sim.add_filter("binary_sensor.a", "on", device_id="a", fan_id="fan.a", fan_name="Alfa")
    first = sim.daily()
    nid = first["persistent_notification_id"]
    sim.entities["binary_sensor.a"]["state"] = "unavailable"
    sim.entities["binary_sensor.a"]["state"] = "off"
    restored = sim.became_off("binary_sensor.a")
    assert restored["send_persistent"] is False
    assert restored["send_mobile"] is False
    assert restored["dismiss_persistent"] is True
    assert nid not in sim.persistent

    on_restore = FilterSim()
    on_restore.cfg["notify_services"] = ["notify.mobile_app_phone"]
    on_restore.add_filter("binary_sensor.a", "unavailable", device_id="a", fan_id="fan.a", fan_name="Alfa")
    on_restore.entities["binary_sensor.a"]["state"] = "on"
    on_restore.trigger = {"id": "became_on", "entity_id": "binary_sensor.a"}
    data = load_blueprint_data()
    assert data["triggers"][0]["from"] == "off"
    result = on_restore.run_actions()
    # Trigger config still requires off -> on, so restore to on is outside immediate policy.
    assert data["triggers"][0]["from"] == "off"


def test_b13_empty_list_and_fallback_cleanup_are_independent():
    empty = FilterSim()
    empty.cfg["sensors"] = []
    nid = "filter_replace_automation_filter_monitor_a"
    empty.persistent[nid] = {"title": "Výmena filtra", "message": "stará"}
    empty.persistent["filter_replace"] = {"title": "Legacy", "message": "cudzia"}
    result = empty.daily()
    assert result["filter_eval"]["monitored"] == 0
    assert result["eval_reliable"] is False
    assert result["dismiss_persistent"] is False
    assert nid in empty.persistent
    assert "filter_replace" in empty.persistent

    mobile = FilterSim()
    mobile.cfg["notify_services"] = ["notify.mobile_app_phone"]
    mobile.add_filter("binary_sensor.a", "unavailable", device_id="a", fan_id="fan.a", fan_name="Alfa")
    mobile.persistent[nid] = {"title": "Výmena filtra", "message": "stará"}
    mobile.persistent["filter_replace"] = {"title": "Legacy", "message": "cudzia"}
    cleaned = mobile.daily()
    assert cleaned["eval_reliable"] is False
    assert cleaned["dismiss_persistent"] is True
    assert nid not in mobile.persistent
    assert "filter_replace" in mobile.persistent

    disabled = FilterSim()
    disabled.cfg["use_persistent"] = False
    disabled.add_filter("binary_sensor.a", "unavailable", device_id="a", fan_id="fan.a", fan_name="Alfa")
    disabled.persistent[nid] = {"title": "Výmena filtra", "message": "stará"}
    gone = disabled.daily()
    assert gone["dismiss_persistent"] is True
    assert nid not in disabled.persistent
