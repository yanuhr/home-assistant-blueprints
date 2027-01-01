"""Evaluate the real Battery Monitor V6.1 YAML Jinja templates."""
from __future__ import annotations

import ast
import re
from pathlib import Path

import yaml
from jinja2 import BaseLoader, Environment, StrictUndefined, Undefined

ROOT = Path(__file__).resolve().parents[1]
BLUEPRINT = ROOT / "blueprints" / "automation" / "yanuhr" / "battery_life.yaml"
PROD_BLUEPRINT = ROOT.parent / "blueprints" / "automation" / "yanuhr" / "battery_life.yaml"


class Loader(yaml.SafeLoader):
    pass


Loader.add_constructor("!input", lambda loader, node: loader.construct_scalar(node))


def load_blueprint_text() -> str:
    return BLUEPRINT.read_text(encoding="utf-8")


def load_blueprint_data(text: str | None = None) -> dict:
    return yaml.load(text if text is not None else load_blueprint_text(), Loader=Loader)


def ha_float(value, default=0):
    if isinstance(value, Undefined):
        value = None
    try:
        if value is None or value == "":
            raise ValueError("empty")
        return float(value)
    except (TypeError, ValueError):
        if default is None or isinstance(default, Undefined):
            return None
        try:
            return float(default)
        except (TypeError, ValueError):
            return default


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


class StateObj:
    def __init__(self, entity_id: str, state: str, attributes: dict):
        self.entity_id = entity_id
        self.state = state
        self.attributes = attributes
        self.device_class = attributes.get("device_class")
        self.unit_of_measurement = attributes.get("unit_of_measurement")

    def __str__(self) -> str:
        return self.state


class States:
    def __init__(self, sim: "BatterySim"):
        self.sim = sim
        self.sensor: list[StateObj] = []

    def refresh(self) -> None:
        self.sensor = [
            StateObj(eid, data["state"], data["attributes"])
            for eid, data in self.sim.entities.items()
            if eid.startswith("sensor.")
        ]

    def __call__(self, entity_id: str) -> str:
        data = self.sim.entities.get(entity_id)
        return data["state"] if data else "unknown"


class BatterySim:
    def __init__(self, templates: dict[str, str] | None = None):
        loaded = templates or load_templates()
        self.entities: dict[str, dict] = {}
        self.devices: dict[str, dict] = {}
        self.areas: dict[str, str] = {}
        self.entity_device: dict[str, str] = {}
        self.this_entity_id = "automation.battery_monitor_a"
        self.cfg = {
            "monitoring_mode": "manual",
            "threshold": 20,
            "sensors": [],
            "excluded_sensors": [],
            "notify_services": [],
            "use_persistent_fallback": True,
            "max_message_length": 180,
        }
        self.env = Environment(loader=BaseLoader(), undefined=StrictUndefined)
        self.env.filters["float"] = ha_float
        self.env.filters["int"] = ha_int
        self.env.filters["bool"] = ha_bool
        self.env.filters["default"] = ha_default
        self.env.filters["regex_replace"] = ha_regex_replace
        self.env.filters["string"] = lambda value: "" if value is None else str(value)
        self.env.globals["dict"] = dict
        self.templates = {
            name: self.env.from_string(src)
            for name, src in loaded.items()
            if name not in ("text", "data")
        }
        self.states = States(self)
        self.notify_fail: set[str] = set()
        self.sent: list[dict] = []
        self.persistent: dict[str, dict] = {}

    def add_sensor(
        self,
        entity_id: str,
        state,
        *,
        device_class: str = "battery",
        unit: str = "%",
        friendly_name: str | None = None,
        device_id: str | None = None,
        device_name: str | None = None,
        name_by_user: str | None = None,
        area: str | None = None,
    ) -> None:
        attrs: dict = {}
        if device_class is not None:
            attrs["device_class"] = device_class
        if unit is not None:
            attrs["unit_of_measurement"] = unit
        if friendly_name:
            attrs["friendly_name"] = friendly_name
        self.entities[entity_id] = {"state": str(state), "attributes": attrs}
        if device_id:
            self.entity_device[entity_id] = device_id
            current = self.devices.setdefault(device_id, {"name": None, "name_by_user": None})
            if device_name:
                current["name"] = device_name
            if name_by_user:
                current["name_by_user"] = name_by_user
        if area:
            self.areas[entity_id] = area
            if device_id:
                self.areas[device_id] = area
        self.states.refresh()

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
        dev = self.devices.get(device_id) or {}
        return dev.get(attr)

    def area_name(self, key: str):
        if not key:
            return None
        return self.areas.get(key)

    def _ctx(self, extra: dict | None = None) -> dict:
        self.states.refresh()
        ctx = {
            **self.cfg,
            "states": self.states,
            "state_attr": self.state_attr,
            "device_id": self.device_id,
            "device_attr": self.device_attr,
            "area_name": self.area_name,
            "none": None,
        }
        if self.this_entity_id:
            ctx["this"] = {"entity_id": self.this_entity_id}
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

    def evaluate(self) -> dict:
        notify_services_filtered = self.render_native("notify_services_filtered")
        persistent_notification_id = self.render("persistent_notification_id")
        battery_eval = self.render_native("battery_eval")
        extra = {
            "notify_services_filtered": notify_services_filtered,
            "persistent_notification_id": persistent_notification_id,
            "battery_eval": battery_eval,
        }
        low_labels = self.render_native("low_labels", extra)
        extra["low_labels"] = low_labels
        eval_reliable = self.render_native("eval_reliable", extra)
        extra["eval_reliable"] = eval_reliable
        notify_title = self.render("notify_title", extra)
        extra["notify_title"] = notify_title
        message_text = self.render("message_text", extra)
        extra["message_text"] = message_text
        send_summary = self.render("send_summary", extra).lower() in ("true", "1", "yes")
        send_mobile = self.render("send_mobile", extra).lower() in ("true", "1", "yes")
        send_persistent = self.render("send_persistent", extra).lower() in ("true", "1", "yes")
        dismiss_persistent = self.render("dismiss_persistent", extra).lower() in ("true", "1", "yes")
        return {
            "notify_services_filtered": notify_services_filtered,
            "persistent_notification_id": persistent_notification_id,
            "battery_eval": battery_eval,
            "low_labels": low_labels,
            "eval_reliable": eval_reliable,
            "notify_title": notify_title,
            "message_text": message_text,
            "send_summary": send_summary,
            "send_mobile": send_mobile,
            "send_persistent": send_persistent,
            "dismiss_persistent": dismiss_persistent,
        }

    def run_actions(self) -> dict:
        result = self.evaluate()
        self.sent = []
        nid = result["persistent_notification_id"]
        if result["send_summary"]:
            if result["send_mobile"]:
                for service in result["notify_services_filtered"]:
                    try:
                        if service in self.notify_fail:
                            raise RuntimeError(service)
                        self.sent.append(
                            {
                                "service": service,
                                "title": result["notify_title"],
                                "message": result["message_text"],
                            }
                        )
                    except RuntimeError:
                        continue
            elif result["send_persistent"] and nid:
                self.persistent[nid] = {
                    "title": result["notify_title"],
                    "message": result["message_text"],
                }
        if result["dismiss_persistent"] and nid:
            self.persistent.pop(nid, None)
        return result


def load_templates() -> dict:
    text = load_blueprint_text()
    data = load_blueprint_data(text)
    variables = data["actions"][0]["variables"]
    choose = data["actions"][1]["choose"]
    mobile_choose = choose[0]["sequence"][0]["choose"]
    dismiss_choose = data["actions"][2]["choose"]
    return {
        "notify_services_filtered": variables["notify_services_filtered"],
        "persistent_notification_id": variables["persistent_notification_id"],
        "battery_eval": variables["battery_eval"],
        "low_labels": variables["low_labels"],
        "eval_reliable": variables["eval_reliable"],
        "notify_title": variables["notify_title"],
        "message_text": variables["message_text"],
        "send_summary": choose[0]["conditions"][0]["value_template"],
        "send_mobile": mobile_choose[0]["conditions"][0]["value_template"],
        "send_persistent": mobile_choose[1]["conditions"][0]["value_template"],
        "dismiss_persistent": dismiss_choose[0]["conditions"][0]["value_template"],
        "text": text,
        "data": data,
    }
