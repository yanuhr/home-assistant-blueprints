"""Practical offline validation for adaptive shading V3.2.

These tests evaluate the real blueprint Jinja templates.
Live Home Assistant runtime is not executed.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import yaml

from jinja_controller import (
    BLUEPRINT,
    JinjaController,
    extract_eval_template,
    load_blueprint_data,
    load_blueprint_text,
)


ROOMS = [
    {"name": "Obývčka", "cover": "cover.obyvacka", "window_sensor": "binary_sensor.okno_obyvacka"},
    {"name": "Spálňa", "cover": "cover.spalna", "window_sensor": "binary_sensor.okno_spalna"},
]


def make_ctl(**kwargs) -> JinjaController:
    ctl = JinjaController(ROOMS, **kwargs)
    ctl.step()
    ctl.commands.clear()
    ctl.notifications.clear()
    return ctl


def closes(ctl):
    return [c for c in ctl.commands if c["action"] == "close"]


def opens(ctl):
    return [c for c in ctl.commands if c["action"] == "open"]


def enter_evening(ctl, lux=100):
    ctl.ts = datetime(2026, 6, 1, 16, 5, 0).timestamp()
    ctl.set_lux(lux)
    ctl.step()


def test_blueprint_keeps_legacy_inputs_and_has_no_helpers():
    class Loader(yaml.SafeLoader):
        pass

    Loader.add_constructor("!input", lambda loader, node: loader.construct_scalar(node))
    path = Path(__file__).resolve().parents[1] / "blueprints" / "automation" / "yanuhr" / "adaptive_shading.yaml"
    text = path.read_text(encoding="utf-8")
    data = yaml.load(text, Loader=Loader)
    inputs = data["blueprint"]["input"]
    for key in ("lux_sensor", "morning_trigger_time", "notification_services", "room_config"):
        assert key in inputs
    assert data["mode"] == "single"
    assert "state_helper" not in text
    assert "input_text" not in text
    assert "BEGIN_EVAL" in text and "BEGIN_BOOT" in text
    assert "from_json" not in extract_eval_template()
    assert inputs["day_section"]["input"]["lux_close_threshold"]["default"] == 600
    assert inputs["day_section"]["input"]["lux_open_threshold"]["default"] == 800
    assert BLUEPRINT.exists()
    room_selector = inputs["room_config"]["selector"]["object"]
    assert room_selector["multiple"] is True
    assert room_selector["label_field"] == "name"
    assert room_selector["description_field"] == "cover"
    fields = room_selector["fields"]
    assert list(fields) == ["name", "cover", "window_sensor"]
    assert fields["name"]["required"] is True
    assert fields["name"]["selector"]["text"] == {}
    assert fields["cover"]["required"] is True
    assert fields["cover"]["selector"]["entity"]["domain"] == "cover"
    assert fields["cover"]["selector"]["entity"]["multiple"] is False
    assert fields["window_sensor"]["required"] is False
    assert fields["window_sensor"]["selector"]["entity"]["domain"] == "binary_sensor"
    assert fields["window_sensor"]["selector"]["entity"]["multiple"] is False
    assert data["blueprint"]["homeassistant"]["min_version"] == "2025.7.0"


def test_short_cloud_does_not_close():
    ctl = make_ctl()
    ctl.set_lux(400)
    ctl.advance(5 * 60)
    ctl.set_lux(1200)
    ctl.advance(60)
    assert closes(ctl) == []
    assert ctl.states("cover.obyvacka") == "open"


def test_stable_dark_closes_once():
    ctl = make_ctl()
    ctl.set_lux(400)
    ctl.advance(15 * 60)
    assert len(closes(ctl)) == 2
    ctl.advance(10 * 60)
    assert len(closes(ctl)) == 2
    assert ctl.vars["light_phase"] == "DARK"


def test_neutral_band_keeps_phase():
    ctl = make_ctl()
    ctl.set_lux(400)
    ctl.advance(15 * 60)
    ctl.set_lux(700)
    ctl.advance(5 * 60)
    assert ctl.vars["light_phase"] == "DARK"
    assert opens(ctl) == []


def test_opposite_move_respects_shared_cooldown():
    ctl = make_ctl()
    ctl.set_lux(400)
    ctl.advance(15 * 60)
    assert ctl.states("cover.obyvacka") == "closed"
    ctl.set_lux(1200)
    ctl.advance(15 * 60)
    assert opens(ctl) == []
    ctl.advance(20 * 60)
    assert len(opens(ctl)) == 2


def test_manual_open_during_day_dark_is_left_alone():
    ctl = make_ctl()
    ctl.set_lux(400)
    ctl.advance(15 * 60)
    ctl.set_state("cover.obyvacka", "open")
    ctl.advance(10 * 60)
    assert ctl.states("cover.obyvacka") == "open"
    assert [c for c in closes(ctl) if c["cover"] == "cover.obyvacka"][-1]["cover"] == "cover.obyvacka"
    assert len([c for c in closes(ctl) if c["cover"] == "cover.obyvacka"]) == 1


def test_daytime_window_close_does_not_close_cover():
    ctl = make_ctl()
    ctl.set_state("binary_sensor.okno_obyvacka", "on")
    ctl.set_lux(400)
    ctl.advance(15 * 60)
    assert ctl.states("cover.obyvacka") == "open"
    assert ctl.states("cover.spalna") == "closed"
    ctl.set_state("binary_sensor.okno_obyvacka", "off")
    ctl.advance(60)
    assert ctl.states("cover.obyvacka") == "open"


def test_evening_brightening_before_night_can_open():
    ctl = make_ctl()
    ctl.set_lux(400)
    ctl.advance(15 * 60)
    assert ctl.states("cover.obyvacka") == "closed"
    enter_evening(ctl, lux=1500)
    assert ctl.vars["op_mode"] == "ADAPTIVE"
    ctl.advance(15 * 60)
    ctl.advance(30 * 60)
    assert ctl.vars["op_mode"] == "ADAPTIVE"
    assert len(opens(ctl)) == 2


def test_pre_and_final_notifications():
    ctl = make_ctl()
    ctl.set_state("binary_sensor.okno_obyvacka", "on")
    enter_evening(ctl, lux=100)
    ctl.advance(3 * 60)
    assert [n["phase"] for n in ctl.notifications] == ["pre"]
    ctl.advance(12 * 60)
    assert ctl.vars["op_mode"] == "NIGHT"
    ctl.advance(5 * 60)
    assert [n["phase"] for n in ctl.notifications] == ["pre", "final"]
    assert ctl.notifications[1]["windows"] == ["Obývčka"]


def test_multiple_open_windows_in_final_notification():
    ctl = make_ctl()
    ctl.set_state("binary_sensor.okno_obyvacka", "on")
    ctl.set_state("binary_sensor.okno_spalna", "on")
    enter_evening(ctl, lux=100)
    ctl.advance(20 * 60)
    finals = [n for n in ctl.notifications if n["phase"] == "final"]
    assert len(finals) == 1
    assert set(finals[0]["windows"]) == {"Obývčka", "Spálňa"}


def test_no_notification_when_windows_closed():
    ctl = make_ctl()
    enter_evening(ctl, lux=100)
    ctl.advance(20 * 60)
    assert ctl.notifications == []
    assert ctl.vars["op_mode"] == "NIGHT"
    assert ctl.states("cover.obyvacka") == "closed"


def test_pending_cover_closes_after_window_settle():
    ctl = make_ctl()
    ctl.set_state("binary_sensor.okno_obyvacka", "on")
    enter_evening(ctl, lux=100)
    ctl.advance(16 * 60)
    assert "cover.obyvacka" in ctl.vars["pending"]
    ctl.set_state("binary_sensor.okno_obyvacka", "off")
    ctl.advance(20)
    assert ctl.states("cover.obyvacka") == "open"
    ctl.advance(15)
    assert ctl.states("cover.obyvacka") == "closed"
    before = len([c for c in closes(ctl) if c["cover"] == "cover.obyvacka"])
    ctl.advance(30)
    after = len([c for c in closes(ctl) if c["cover"] == "cover.obyvacka"])
    assert after == before


def test_manual_open_in_night_is_not_reclosed():
    ctl = make_ctl()
    enter_evening(ctl, lux=100)
    ctl.advance(16 * 60)
    assert ctl.states("cover.obyvacka") == "closed"
    ctl.set_state("cover.obyvacka", "open")
    ctl.advance(5 * 60)
    assert ctl.states("cover.obyvacka") == "open"
    assert opens(ctl) == []


def test_night_does_not_open_on_brightening():
    ctl = make_ctl()
    enter_evening(ctl, lux=100)
    ctl.advance(16 * 60)
    ctl.set_lux(2000)
    ctl.advance(20 * 60)
    assert ctl.vars["op_mode"] == "NIGHT"
    assert opens(ctl) == []


def test_restart_during_day_does_not_force_covers():
    ctl = make_ctl()
    ctl.set_state("cover.obyvacka", "closed")
    ctl.set_state("cover.spalna", "closed")
    ctl.boot()
    ctl.step()
    assert ctl.vars["op_mode"] == "ADAPTIVE"
    assert ctl.vars["light_phase"] == "BRIGHT"
    assert closes(ctl) == []
    assert opens(ctl) == []
    ctl.advance(60)
    assert opens(ctl) == []


def test_restart_during_evening_dark_skips_forced_close():
    ctl = JinjaController(ROOMS)
    ctl.ts = datetime(2026, 6, 1, 21, 0, 0).timestamp()
    ctl.set_lux(80)
    ctl.set_state("cover.obyvacka", "open")
    ctl.set_state("cover.spalna", "closed")
    ctl.boot()
    ctl.advance(16 * 60)
    assert ctl.vars["op_mode"] == "NIGHT"
    assert ctl.states("cover.obyvacka") == "open"
    assert ctl.states("cover.spalna") == "closed"


def test_restart_evening_open_window_can_become_pending():
    ctl = JinjaController(ROOMS)
    ctl.ts = datetime(2026, 6, 1, 21, 0, 0).timestamp()
    ctl.set_lux(80)
    ctl.set_state("binary_sensor.okno_obyvacka", "on")
    ctl.boot()
    ctl.step()
    assert "cover.obyvacka" in ctl.vars["pending"]
    ctl.set_state("binary_sensor.okno_obyvacka", "off")
    ctl.advance(16 * 60)
    ctl.advance(30)
    assert ctl.states("cover.obyvacka") == "closed"


def test_morning_restores_adaptive_control():
    ctl = make_ctl()
    enter_evening(ctl, lux=100)
    ctl.advance(16 * 60)
    assert ctl.vars["op_mode"] == "NIGHT"
    ctl.ts = datetime(2026, 6, 2, 7, 30, 0).timestamp()
    ctl.set_lux(1200)
    ctl.step()
    assert ctl.vars["op_mode"] == "ADAPTIVE"
    ctl.advance(15 * 60)
    assert ctl.states("cover.obyvacka") == "open"


def test_unavailable_lux_is_not_darkness():
    ctl = make_ctl()
    ctl.set_lux("unavailable")
    ctl.advance(20 * 60)
    assert closes(ctl) == []


def test_unavailable_window_is_not_treated_as_closed():
    ctl = make_ctl()
    ctl.set_state("binary_sensor.okno_obyvacka", "unavailable")
    ctl.set_lux(400)
    ctl.advance(15 * 60)
    assert ctl.states("cover.obyvacka") == "open"


def test_one_cover_failure_does_not_block_other_room():
    ctl = make_ctl()
    ctl.cover_fail.add("cover.obyvacka")
    ctl.set_lux(400)
    ctl.advance(15 * 60)
    assert ctl.states("cover.spalna") == "closed"
    assert ctl.states("cover.obyvacka") == "open"


def test_notify_failure_does_not_block_other_service_or_close():
    ctl = make_ctl(notify=["notify.phone", "notify.tablet"])
    ctl.notify_fail.add("notify.phone")
    ctl.set_state("binary_sensor.okno_obyvacka", "on")
    enter_evening(ctl, lux=100)
    ctl.advance(3 * 60)
    phases = {(n["service"], n["success"]) for n in ctl.notifications if n["phase"] == "pre"}
    assert ("notify.phone", False) in phases
    assert ("notify.tablet", True) in phases
    ctl.advance(16 * 60)
    assert ctl.states("cover.spalna") == "closed"


def test_sun_outage_does_not_leave_night():
    ctl = make_ctl()
    enter_evening(ctl, lux=100)
    ctl.advance(16 * 60)
    assert ctl.vars["op_mode"] == "NIGHT"
    ctl.ts = datetime(2026, 6, 1, 20, 0, 0).timestamp()
    ctl.sun_available = False
    ctl.step()
    assert ctl.vars["op_mode"] == "NIGHT"
    assert opens(ctl) == []


def test_window_opens_between_plan_and_issue():
    ctl = make_ctl()
    cmd = {
        "cover": "cover.obyvacka",
        "action": "close",
        "window_sensor": "binary_sensor.okno_obyvacka",
        "require_window_closed": True,
        "check_settle": False,
    }
    assert ctl.command_gate(cmd)["close_ok"] is True
    ctl.set_state("binary_sensor.okno_obyvacka", "on")
    assert ctl.command_gate(cmd)["close_ok"] is False


def test_jinja_native_types_survive_repeated_scans():
    ctl = make_ctl()
    first = ctl.scan()
    second = ctl.scan()
    assert isinstance(first["pending"], list)
    assert isinstance(second["pending"], list)
    assert second["commands"] == []


def test_two_evening_cycles_without_restart():
    ctl = make_ctl()
    ctl.set_state("binary_sensor.okno_obyvacka", "on")
    enter_evening(ctl, lux=100)
    ctl.advance(20 * 60)
    assert [n["phase"] for n in ctl.notifications] == ["pre", "final"]
    ctl.ts = datetime(2026, 6, 2, 7, 30, 0).timestamp()
    ctl.set_lux(1200)
    ctl.set_state("binary_sensor.okno_obyvacka", "off")
    ctl.set_state("cover.obyvacka", "closed")
    ctl.set_state("cover.spalna", "closed")
    ctl.step()
    assert ctl.vars["op_mode"] == "ADAPTIVE"
    assert ctl.vars["pre_sent"] is False
    ctl.advance(15 * 60)
    ctl.notifications.clear()
    ctl.set_state("binary_sensor.okno_obyvacka", "on")
    ctl.ts = datetime(2026, 6, 2, 16, 5, 0).timestamp()
    ctl.set_lux(100)
    ctl.step()
    ctl.advance(20 * 60)
    assert [n["phase"] for n in ctl.notifications] == ["pre", "final"]


def test_window_opens_when_evening_dark_confirms():
    ctl = make_ctl()
    enter_evening(ctl, lux=100)
    ctl.advance(14 * 60)
    assert ctl.vars["op_mode"] == "ADAPTIVE"
    assert closes(ctl) == []
    ctl.set_state("binary_sensor.okno_obyvacka", "on")
    ctl.advance(2 * 60)
    assert ctl.vars["op_mode"] == "NIGHT"
    assert ctl.states("cover.obyvacka") == "open"
    assert ctl.states("cover.spalna") == "closed"
    assert "cover.obyvacka" in ctl.vars["pending"]


def test_restart_dark_then_bright_then_evening_dark_closes():
    ctl = JinjaController(ROOMS)
    ctl.ts = datetime(2026, 6, 1, 16, 10, 0).timestamp()
    ctl.set_lux(80)
    ctl.set_state("cover.obyvacka", "open")
    ctl.set_state("cover.spalna", "open")
    ctl.boot()
    ctl.step()
    ctl.set_lux(1500)
    ctl.advance(15 * 60)
    assert ctl.vars["op_mode"] == "ADAPTIVE"
    assert ctl.vars["skip_restart_close"] is False
    ctl.set_lux(80)
    ctl.advance(15 * 60)
    assert ctl.vars["op_mode"] == "NIGHT"
    assert ctl.states("cover.obyvacka") == "closed"
    assert ctl.states("cover.spalna") == "closed"


def test_start_with_temporarily_unavailable_sun():
    ctl = JinjaController(ROOMS)
    ctl.ts = datetime(2026, 6, 1, 17, 0, 0).timestamp()
    ctl.sun_available = False
    ctl.set_lux(1200)
    ctl.boot()
    ctl.step()
    assert ctl.vars["boot_pending"] is True
    assert ctl.vars["op_mode"] == "ADAPTIVE"
    assert closes(ctl) == []
    ctl.sun_available = True
    ctl.step()
    assert ctl.vars["boot_pending"] is False
    assert ctl.vars["op_mode"] == "ADAPTIVE"
    assert closes(ctl) == []


def test_manual_open_before_final_notification_is_not_listed_as_blocked():
    ctl = make_ctl()
    ctl.set_state("binary_sensor.okno_obyvacka", "on")
    enter_evening(ctl, lux=100)
    ctl.advance(16 * 60)
    assert ctl.vars["op_mode"] == "NIGHT"
    ctl.set_state("cover.spalna", "open")
    ctl.advance(6 * 60)
    finals = [n for n in ctl.notifications if n["phase"] == "final"]
    assert len(finals) == 1
    assert finals[0]["windows"] == ["Obývčka"]
    assert "Spálňa" not in finals[0]["windows"]


def test_entering_evening_window_without_phase_change_does_not_open():
    ctl = make_ctl()
    ctl.set_state("cover.obyvacka", "closed")
    ctl.set_state("cover.spalna", "closed")
    enter_evening(ctl, lux=1500)
    ctl.advance(20 * 60)
    assert ctl.vars["op_mode"] == "ADAPTIVE"
    assert opens(ctl) == []
    assert ctl.states("cover.obyvacka") == "closed"


def test_pending_cover_closes_only_once():
    ctl = make_ctl()
    ctl.set_state("binary_sensor.okno_obyvacka", "on")
    enter_evening(ctl, lux=100)
    ctl.advance(16 * 60)
    ctl.set_state("binary_sensor.okno_obyvacka", "off")
    ctl.advance(35)
    first = [c for c in closes(ctl) if c["cover"] == "cover.obyvacka"]
    assert len(first) == 1
    ctl.advance(40)
    second = [c for c in closes(ctl) if c["cover"] == "cover.obyvacka"]
    assert len(second) == 1
    assert "cover.obyvacka" not in ctl.vars["pending"]


def test_pending_remains_if_window_opens_before_close_is_issued():
    ctl = make_ctl()
    ctl.set_state("binary_sensor.okno_obyvacka", "on")
    enter_evening(ctl, lux=100)
    ctl.advance(16 * 60)
    ctl.set_state("binary_sensor.okno_obyvacka", "off")
    ctl.ts += 30
    result = ctl.scan()
    planned = [c for c in result["commands"] if c["cover"] == "cover.obyvacka" and c["action"] == "close"]
    assert planned
    assert "cover.obyvacka" in ctl.vars["pending"]
    ctl.set_state("binary_sensor.okno_obyvacka", "on")
    ctl.execute(result)
    assert ctl.states("cover.obyvacka") == "open"
    assert "cover.obyvacka" in ctl.vars["pending"]
    assert [c for c in closes(ctl) if c["cover"] == "cover.obyvacka"] == []


def test_jinja_boot_templates():
    ctl = JinjaController(ROOMS)
    ctl.ts = datetime(2026, 6, 1, 2, 0, 0).timestamp()
    boot = ctl.boot()
    assert boot["op_mode"] == "NIGHT"
    ctl.ts = datetime(2026, 6, 1, 10, 0, 0).timestamp()
    boot = ctl.boot()
    assert boot["op_mode"] == "ADAPTIVE"
    text = load_blueprint_text()
    assert "BEGIN_CLOSE_OK" in text and "BEGIN_OPEN_OK" in text


def test_legacy_room_config_list_is_compatible_with_selector():
    data = load_blueprint_data()
    fields = data["blueprint"]["input"]["room_config"]["selector"]["object"]["fields"]
    legacy_rooms = [
        {"name": "Obývčka", "cover": "cover.obyvacka", "window_sensor": "binary_sensor.okno_obyvacka"},
        {"name": "Spálňa", "cover": "cover.spalna", "window_sensor": "binary_sensor.okno_spalna"},
    ]
    for room in legacy_rooms:
        assert set(room) <= set(fields)
        assert room["name"] and room["cover"]
    ctl = JinjaController(legacy_rooms)
    ctl.step()
    ctl.commands.clear()
    ctl.set_lux(400)
    ctl.advance(16 * 60)
    assert ctl.states("cover.obyvacka") == "closed"
    assert ctl.states("cover.spalna") == "closed"
    assert ctl.rooms == legacy_rooms


def test_optional_window_sensor_omitted_empty_and_null():
    cases = [
        [{"name": "Izba", "cover": "cover.obyvacka"}],
        [{"name": "Izba", "cover": "cover.obyvacka", "window_sensor": ""}],
        [{"name": "Izba", "cover": "cover.obyvacka", "window_sensor": None}],
    ]
    for rooms in cases:
        ctl = JinjaController(rooms)
        assert ctl.rooms == [{"name": "Izba", "cover": "cover.obyvacka", "window_sensor": ""}]
        ctl.step()
        ctl.commands.clear()
        ctl.set_lux(400)
        ctl.advance(16 * 60)
        assert ctl.states("cover.obyvacka") == "closed"
        close_cmds = [c for c in closes(ctl) if c["cover"] == "cover.obyvacka"]
        assert close_cmds
        assert close_cmds[0]["window_sensor"] == ""
        assert close_cmds[0]["require_window_closed"] is False

        ctl = JinjaController(rooms)
        ctl.step()
        ctl.commands.clear()
        enter_evening(ctl, lux=100)
        ctl.advance(16 * 60)
        assert ctl.vars["op_mode"] == "NIGHT"
        assert ctl.states("cover.obyvacka") == "closed"
        assert ctl.vars["pending"] == []
