"""Offline regression tests for Battery Monitor V6.1.

These tests evaluate the real blueprint Jinja templates.
Live Home Assistant runtime is not executed.
"""
from __future__ import annotations

from pathlib import Path

from battery_jinja import (
    BLUEPRINT,
    PROD_BLUEPRINT,
    BatterySim,
    load_blueprint_data,
    load_blueprint_text,
)


def make_sim(**cfg) -> BatterySim:
    sim = BatterySim()
    sim.cfg.update(cfg)
    return sim


def labels_of(result: dict) -> list[str]:
    items = result["low_labels"]
    assert isinstance(items, list)
    return [item["label"] for item in items]


def test_blueprint_inputs_defaults_and_simplicity():
    text = load_blueprint_text()
    data = load_blueprint_data(text)
    inputs = data["blueprint"]["input"]
    assert data["blueprint"]["name"].startswith("Battery Monitor v6")
    assert "v6.1" in data["blueprint"]["name"]
    assert data["blueprint"]["homeassistant"]["min_version"] == "2024.10.0"
    for key in (
        "battery_sensors",
        "threshold",
        "notification_time",
        "notification_services",
        "use_persistent_fallback",
        "max_message_length",
    ):
        assert key in inputs
    assert inputs["monitoring_mode"]["default"] == "manual"
    assert inputs["battery_sensors"]["default"] == []
    assert inputs["excluded_battery_sensors"]["default"] == []
    assert inputs["threshold"]["default"] == 20
    assert inputs["notification_time"]["default"] == "08:00:00"
    assert inputs["notification_services"]["default"] == []
    assert inputs["use_persistent_fallback"]["default"] is True
    assert inputs["max_message_length"]["default"] == 180
    battery_selector = inputs["battery_sensors"]["selector"]["entity"]
    excluded_selector = inputs["excluded_battery_sensors"]["selector"]["entity"]
    assert battery_selector["multiple"] is True
    assert excluded_selector["multiple"] is True
    assert battery_selector["filter"][0]["domain"] == "sensor"
    assert battery_selector["filter"][0]["device_class"] == "battery"
    assert excluded_selector["filter"][0]["device_class"] == "battery"
    assert data["mode"] == "single"
    assert data["triggers"][0]["trigger"] == "time"
    assert "input_text" not in text
    assert "input_boolean" not in text
    assert "history" not in text.lower()
    assert BLUEPRINT.exists()


def test_production_matches_approved_dev():
    prod = PROD_BLUEPRINT.read_text(encoding="utf-8")
    dev = BLUEPRINT.read_text(encoding="utf-8")
    assert prod == dev
    assert "Battery Monitor v6.1" in prod
    assert "monitoring_mode" in prod
    assert "notification_id: battery_low" not in prod
    assert Path(PROD_BLUEPRINT).exists()
    assert Path(BLUEPRINT).exists()


def test_manual_mode_backward_compatible_selected_sensors_only():
    sim = make_sim(
        monitoring_mode="manual",
        sensors=["sensor.door_battery"],
        notify_services=["notify.mobile_app_phone"],
    )
    sim.add_sensor("sensor.door_battery", 12, friendly_name="Dvere", device_id="d1", device_name="Dvere")
    sim.add_sensor("sensor.other_battery", 5, friendly_name="Iný", device_id="d2", device_name="Iný")
    result = sim.run_actions()
    assert result["eval_reliable"] is True
    assert labels_of(result) == ["Dvere"]
    assert result["message_text"] == "Dvere (12%)"
    assert result["notify_title"] == "Slabá batéria"
    assert result["send_mobile"] is True
    assert [item["service"] for item in sim.sent] == ["notify.mobile_app_phone"]


def test_automatic_discovery_finds_percentage_battery_sensors():
    sim = make_sim(monitoring_mode="automatic", sensors=[], notify_services=["notify.mobile_app_phone"])
    sim.add_sensor("sensor.lock_battery", 9, friendly_name="Zámok", device_id="lock", device_name="Zámok")
    sim.add_sensor("sensor.lock_voltage", 2.8, device_class="voltage", unit="V", friendly_name="Zámok napätie")
    sim.add_sensor("sensor.temp", 21, device_class="temperature", unit="°C", friendly_name="Teplota")
    result = sim.evaluate()
    assert result["battery_eval"]["monitored"] == 1
    assert labels_of(result) == ["Zámok"]
    assert "napätie" not in result["message_text"].lower()
    assert "(9%)" in result["message_text"]


def test_automatic_exclusion_and_new_device_included():
    sim = make_sim(
        monitoring_mode="automatic",
        excluded_sensors=["sensor.skip_battery"],
        notify_services=["notify.mobile_app_phone"],
    )
    sim.add_sensor("sensor.keep_battery", 11, friendly_name="Ponechaný", device_id="k", device_name="Ponechaný")
    sim.add_sensor("sensor.skip_battery", 4, friendly_name="Vylúčený", device_id="s", device_name="Vylúčený")
    first = sim.evaluate()
    assert labels_of(first) == ["Ponechaný"]

    sim.add_sensor("sensor.new_battery", 7, friendly_name="Nový", device_id="n", device_name="Nový")
    second = sim.evaluate()
    assert labels_of(second) == ["Nový", "Ponechaný"]
    assert second["notify_title"] == "Slabé batérie (2)"


def test_zero_threshold_and_above_limit():
    sim = make_sim(monitoring_mode="manual", sensors=["sensor.a", "sensor.b", "sensor.c"], threshold=20)
    sim.add_sensor("sensor.a", 0, friendly_name="Nula", device_id="a", device_name="Nula")
    sim.add_sensor("sensor.b", 20, friendly_name="Limit", device_id="b", device_name="Limit")
    sim.add_sensor("sensor.c", 21, friendly_name="Nad", device_id="c", device_name="Nad")
    result = sim.evaluate()
    assert [item["pct"] for item in result["low_labels"]] == [0, 20]
    assert labels_of(result) == ["Nula", "Limit"]
    assert result["eval_reliable"] is True


def test_unknown_unavailable_and_invalid_are_ignored_not_empty():
    sim = make_sim(
        monitoring_mode="manual",
        sensors=["sensor.ok", "sensor.unk", "sensor.unav", "sensor.bad", "sensor.high"],
        notify_services=["notify.mobile_app_phone"],
    )
    sim.add_sensor("sensor.ok", 50, friendly_name="OK", device_id="ok", device_name="OK")
    sim.add_sensor("sensor.unk", "unknown", friendly_name="Unknown")
    sim.add_sensor("sensor.unav", "unavailable", friendly_name="Unavailable")
    sim.add_sensor("sensor.bad", "abc", friendly_name="Bad")
    sim.add_sensor("sensor.high", 140, friendly_name="High")
    result = sim.run_actions()
    assert result["low_labels"] == []
    assert result["message_text"] == ""
    assert result["eval_reliable"] is False
    assert result["send_summary"] is False
    assert result["dismiss_persistent"] is False
    assert sim.sent == []


def test_unavailable_is_not_treated_as_empty_battery():
    sim = make_sim(monitoring_mode="manual", sensors=["sensor.dead"])
    sim.add_sensor("sensor.dead", "unavailable", friendly_name="Mŕtvy")
    result = sim.evaluate()
    assert result["low_labels"] == []
    assert result["eval_reliable"] is False
    assert "0%" not in result["message_text"]


def test_duplicate_entities_are_removed_before_evaluation():
    sim = make_sim(
        monitoring_mode="manual",
        sensors=["sensor.door", "sensor.door", "sensor.door"],
    )
    sim.add_sensor("sensor.door", 8, friendly_name="Dvere", device_id="d", device_name="Dvere")
    result = sim.evaluate()
    assert len(result["low_labels"]) == 1
    assert result["battery_eval"]["monitored"] == 1
    assert result["notify_title"] == "Slabá batéria"


def test_multiple_batteries_of_one_device_stay_separate():
    sim = make_sim(monitoring_mode="manual", sensors=["sensor.remote_main", "sensor.remote_spare"])
    sim.add_sensor(
        "sensor.remote_main",
        6,
        friendly_name="Ovládač Batéria 1",
        device_id="remote",
        device_name="Ovládač",
    )
    sim.add_sensor(
        "sensor.remote_spare",
        18,
        friendly_name="Ovládač Batéria 2",
        device_id="remote",
        device_name="Ovládač",
    )
    result = sim.evaluate()
    assert len(result["low_labels"]) == 2
    labels = labels_of(result)
    assert labels[0] != labels[1]
    assert all("Ovládač" in label for label in labels)
    assert result["low_labels"][0]["pct"] == 6
    assert result["low_labels"][1]["pct"] == 18


def test_sort_by_actual_percentage_then_name():
    sim = make_sim(
        monitoring_mode="manual",
        sensors=["sensor.c", "sensor.a", "sensor.b", "sensor.d"],
    )
    sim.add_sensor("sensor.c", 10.6, friendly_name="Cecko", device_id="c", device_name="Cecko")
    sim.add_sensor("sensor.a", 10.4, friendly_name="Alfa", device_id="a", device_name="Alfa")
    sim.add_sensor("sensor.b", 3, friendly_name="Bravo", device_id="b", device_name="Bravo")
    sim.add_sensor("sensor.d", 10.4, friendly_name="Delta", device_id="d", device_name="Delta")
    result = sim.evaluate()
    assert [item["lvl"] for item in result["low_labels"]] == [3, 10.4, 10.4, 10.6]
    assert labels_of(result) == ["Bravo", "Alfa", "Delta", "Cecko"]
    assert result["message_text"].startswith("Bravo (3%)")
    assert result["notify_title"] == "Slabé batérie (4)"


def test_compact_name_prefers_device_and_adds_room_once():
    sim = make_sim(monitoring_mode="manual", sensors=["sensor.lock", "sensor.kitchen_named"])
    sim.add_sensor(
        "sensor.lock",
        14,
        friendly_name="sensor.lock",
        device_id="lock",
        name_by_user="Zámok",
        device_name="Yale Lock",
        area="Vchod",
    )
    sim.add_sensor(
        "sensor.kitchen_named",
        15,
        friendly_name="Kuchyňa senzor",
        device_id="kit",
        device_name="Kuchyňa senzor",
        area="Kuchyňa",
    )
    result = sim.evaluate()
    labels = labels_of(result)
    assert "Vchod – Zámok" in labels
    assert "Kuchyňa senzor" in labels
    assert "Kuchyňa – Kuchyňa senzor" not in labels


def test_extreme_long_name_keeps_percentage_and_limit():
    sim = make_sim(
        monitoring_mode="manual",
        sensors=["sensor.long"],
        max_message_length=40,
    )
    long_name = "VeľmiDlhéMenoZariadeniaBezMedzier" * 8
    sim.add_sensor("sensor.long", 5, friendly_name=long_name, device_id="long", device_name=long_name)
    result = sim.evaluate()
    assert len(result["message_text"]) <= 40
    assert "(5%)" in result["message_text"]
    assert "\n" not in result["message_text"]


def test_hidden_item_count_when_message_exceeds_limit():
    sim = make_sim(
        monitoring_mode="manual",
        sensors=["sensor.a", "sensor.b", "sensor.c", "sensor.d"],
        max_message_length=40,
    )
    sim.add_sensor("sensor.a", 4, friendly_name="Alfa", device_id="a", device_name="Alfa")
    sim.add_sensor("sensor.b", 8, friendly_name="Beta", device_id="b", device_name="Beta")
    sim.add_sensor("sensor.c", 12, friendly_name="Gama", device_id="c", device_name="Gama")
    sim.add_sensor("sensor.d", 16, friendly_name="Delta", device_id="d", device_name="Delta")
    result = sim.evaluate()
    assert result["notify_title"] == "Slabé batérie (4)"
    assert len(result["message_text"]) <= 40
    assert result["message_text"].startswith("Alfa (4%)")
    assert "+3 ďalších" in result["message_text"] or "+2 ďalších" in result["message_text"]
    shown = 1
    if "Beta" in result["message_text"]:
        shown += 1
    if "Gama" in result["message_text"]:
        shown += 1
    if "Delta" in result["message_text"]:
        shown += 1
    hidden = 4 - shown
    assert f"+{hidden} ďalších" in result["message_text"]


def test_no_weak_batteries_sends_nothing_and_dismisses_own_persistent():
    sim = make_sim(monitoring_mode="manual", sensors=["sensor.full"], notify_services=[])
    sim.add_sensor("sensor.full", 90, friendly_name="Plná", device_id="f", device_name="Plná")
    sim.persistent["battery_monitor_automation_battery_monitor_a"] = {
        "title": "Slabá batéria",
        "message": "stará",
    }
    result = sim.run_actions()
    assert result["message_text"] == ""
    assert result["send_summary"] is False
    assert result["send_mobile"] is False
    assert result["dismiss_persistent"] is True
    assert sim.sent == []
    assert sim.persistent == {}


def test_unreliable_empty_result_does_not_dismiss_or_claim_ok():
    sim = make_sim(monitoring_mode="manual", sensors=["sensor.unk"])
    sim.add_sensor("sensor.unk", "unknown", friendly_name="Neznámy")
    nid = "battery_monitor_automation_battery_monitor_a"
    sim.persistent[nid] = {"title": "Slabá batéria", "message": "stará"}
    result = sim.run_actions()
    assert result["message_text"] == ""
    assert result["eval_reliable"] is False
    assert result["dismiss_persistent"] is False
    assert nid in sim.persistent


def test_persistent_notification_ids_are_per_instance():
    sim_a = make_sim(monitoring_mode="manual", sensors=["sensor.a"])
    sim_a.this_entity_id = "automation.battery_monitor_living"
    sim_a.add_sensor("sensor.a", 9, friendly_name="A", device_id="a", device_name="A")
    result_a = sim_a.run_actions()

    sim_b = make_sim(monitoring_mode="manual", sensors=["sensor.b"])
    sim_b.this_entity_id = "automation.battery_monitor_garage"
    sim_b.add_sensor("sensor.b", 8, friendly_name="B", device_id="b", device_name="B")
    result_b = sim_b.run_actions()

    assert result_a["persistent_notification_id"] != result_b["persistent_notification_id"]
    assert result_a["persistent_notification_id"] == "battery_monitor_automation_battery_monitor_living"
    assert result_b["persistent_notification_id"] == "battery_monitor_automation_battery_monitor_garage"
    assert result_a["send_persistent"] is True
    assert "battery_low" not in result_a["persistent_notification_id"]
    assert sim_a.persistent[result_a["persistent_notification_id"]]["message"] == "A (9%)"
    assert sim_b.persistent[result_b["persistent_notification_id"]]["message"] == "B (8%)"


def test_repeat_check_updates_same_persistent_notification():
    sim = make_sim(monitoring_mode="manual", sensors=["sensor.a"])
    sim.add_sensor("sensor.a", 11, friendly_name="A", device_id="a", device_name="A")
    first = sim.run_actions()
    nid = first["persistent_notification_id"]
    sim.entities["sensor.a"]["state"] = "6"
    second = sim.run_actions()
    assert second["persistent_notification_id"] == nid
    assert list(sim.persistent) == [nid]
    assert sim.persistent[nid]["message"] == "A (6%)"


def test_notify_services_normalized_and_one_failure_does_not_block_others():
    sim = make_sim(
        monitoring_mode="manual",
        sensors=["sensor.a"],
        notify_services=[
            " notify.mobile_app_phone ",
            "notify.mobile_app_phone",
            "",
            "notify.mobile_app_tablet",
        ],
    )
    sim.add_sensor("sensor.a", 10, friendly_name="A", device_id="a", device_name="A")
    sim.notify_fail.add("notify.mobile_app_phone")
    result = sim.run_actions()
    assert result["notify_services_filtered"] == [
        "notify.mobile_app_phone",
        "notify.mobile_app_tablet",
    ]
    assert [item["service"] for item in sim.sent] == ["notify.mobile_app_tablet"]
    text = load_blueprint_text()
    assert "continue_on_error: true" in text
    data = load_blueprint_data(text)
    repeat_action = data["actions"][1]["choose"][0]["sequence"][0]["choose"][0]["sequence"][0]["repeat"]
    notify_action = repeat_action["sequence"][0]
    assert notify_action["continue_on_error"] is True
    assert notify_action["action"] == "{{ repeat.item }}"


def test_yaml_size_is_compact():
    text = load_blueprint_text()
    lines = text.count("\n") + (0 if text.endswith("\n") else 1)
    assert 250 <= lines <= 420
    assert len(text) < 16000


def test_b01_nan_infinity_negative_and_non_numeric_are_unreliable():
    own_id = "battery_monitor_automation_battery_monitor_a"
    for state in ("nan", "NaN", "inf", "-inf", "infinity", "-3", "abc"):
        sim = make_sim(
            monitoring_mode="manual",
            sensors=["sensor.ok", "sensor.bad"],
            notify_services=[],
        )
        sim.add_sensor("sensor.ok", 80, friendly_name="OK", device_id="ok", device_name="OK")
        sim.add_sensor("sensor.bad", state, friendly_name="Bad")
        sim.persistent[own_id] = {"title": "Slabá batéria", "message": "stará"}
        result = sim.run_actions()
        assert result["low_labels"] == []
        assert result["message_text"] == ""
        assert result["eval_reliable"] is False
        assert result["send_summary"] is False
        assert result["dismiss_persistent"] is False
        assert own_id in sim.persistent
        assert sim.sent == []


def test_b02_empty_automatic_discovery_is_not_all_ok():
    sim = make_sim(monitoring_mode="automatic", sensors=[], notify_services=[])
    sim.add_sensor("sensor.lock_voltage", 2.8, device_class="voltage", unit="V", friendly_name="Napätie")
    sim.add_sensor("sensor.temp", 21, device_class="temperature", unit="°C", friendly_name="Teplota")
    own_id = "battery_monitor_automation_battery_monitor_a"
    sim.persistent[own_id] = {"title": "Slabá batéria", "message": "stará"}
    result = sim.run_actions()
    assert result["battery_eval"]["monitored"] == 0
    assert result["eval_reliable"] is False
    assert result["message_text"] == ""
    assert result["send_summary"] is False
    assert result["dismiss_persistent"] is False
    assert sim.sent == []
    assert own_id in sim.persistent


def test_b03_cleanup_stale_persistent_without_shared_or_legacy_ids():
    own_id = "battery_monitor_automation_battery_monitor_a"
    other_id = "battery_monitor_automation_battery_monitor_b"

    mobile = make_sim(
        monitoring_mode="manual",
        sensors=["sensor.a"],
        notify_services=["notify.mobile_app_phone"],
    )
    mobile.add_sensor("sensor.a", 9, friendly_name="A", device_id="a", device_name="A")
    mobile.persistent[own_id] = {"title": "Slabá batéria", "message": "stará"}
    mobile.persistent[other_id] = {"title": "Slabá batéria", "message": "iná"}
    mobile.persistent["battery_low"] = {"title": "Legacy", "message": "legacy"}
    mobile_result = mobile.run_actions()
    assert mobile_result["send_mobile"] is True
    assert mobile_result["dismiss_persistent"] is True
    assert own_id not in mobile.persistent
    assert other_id in mobile.persistent
    assert "battery_low" in mobile.persistent

    fallback_off = make_sim(
        monitoring_mode="manual",
        sensors=["sensor.a"],
        notify_services=[],
        use_persistent_fallback=False,
    )
    fallback_off.add_sensor("sensor.a", 9, friendly_name="A", device_id="a", device_name="A")
    fallback_off.persistent[own_id] = {"title": "Slabá batéria", "message": "stará"}
    fallback_off.persistent["battery_low"] = {"title": "Legacy", "message": "legacy"}
    off_result = fallback_off.run_actions()
    assert off_result["send_persistent"] is False
    assert off_result["dismiss_persistent"] is True
    assert own_id not in fallback_off.persistent
    assert "battery_low" in fallback_off.persistent

    missing = make_sim(monitoring_mode="manual", sensors=["sensor.a"])
    missing.this_entity_id = None
    missing.add_sensor("sensor.a", 9, friendly_name="A", device_id="a", device_name="A")
    missing.persistent["battery_monitor_unknown"] = {"title": "Shared", "message": "shared"}
    missing.persistent["battery_low"] = {"title": "Legacy", "message": "legacy"}
    missing_result = missing.run_actions()
    assert missing_result["persistent_notification_id"] == ""
    assert missing_result["send_persistent"] is False
    assert missing_result["dismiss_persistent"] is False
    assert "battery_monitor_unknown" not in missing.persistent or missing.persistent["battery_monitor_unknown"]["message"] == "shared"
    assert "battery_low" in missing.persistent
    assert "battery_monitor_unknown" in missing.persistent


def test_b04_room_name_must_be_a_separate_token():
    sim = make_sim(monitoring_mode="manual", sensors=["sensor.switch", "sensor.kitchen"])
    sim.add_sensor(
        "sensor.switch",
        11,
        friendly_name="Switch",
        device_id="sw",
        device_name="Switch",
        area="IT",
    )
    sim.add_sensor(
        "sensor.kitchen",
        12,
        friendly_name="Kuchyňa senzor",
        device_id="kit",
        device_name="Kuchyňa senzor",
        area="Kuchyňa",
    )
    result = sim.evaluate()
    labels = labels_of(result)
    assert "IT – Switch" in labels
    assert "Switch" not in labels
    assert "Kuchyňa senzor" in labels
    assert "Kuchyňa – Kuchyňa senzor" not in labels


def test_b05_automatic_discovery_handles_missing_attributes():
    sim = make_sim(monitoring_mode="automatic", sensors=[], notify_services=["notify.mobile_app_phone"])
    sim.add_sensor("sensor.lock_battery", 9, friendly_name="Zámok", device_id="lock", device_name="Zámok")
    sim.add_sensor("sensor.plain", 40, device_class=None, unit=None, friendly_name="Plain")
    sim.add_sensor("sensor.no_unit", 8, device_class="battery", unit=None, friendly_name="Bez jednotky")
    sim.add_sensor("sensor.no_class", 7, device_class=None, unit="%", friendly_name="Bez triedy")
    sim.entities["sensor.empty_attrs"] = {"state": "5", "attributes": {}}
    result = sim.evaluate()
    assert result["battery_eval"]["monitored"] == 1
    assert labels_of(result) == ["Zámok"]
    assert result["message_text"] == "Zámok (9%)"
    assert result["eval_reliable"] is True
