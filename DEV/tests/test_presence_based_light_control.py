"""Offline regression suite for DEV presence-based_light_control V10.3.

Evaluates the real blueprint Jinja templates. Live Home Assistant runtime is not executed.
"""
from __future__ import annotations

from datetime import datetime

import pytest

from presence_jinja_controller import (
    BLUEPRINT,
    ControllerSim,
    extract_eval_template,
    leave_until_vacant,
    load_blueprint_data,
    load_blueprint_text,
    load_templates,
    occupy,
)


@pytest.fixture(scope="module")
def templates():
    return load_templates()


@pytest.fixture
def sim(templates) -> ControllerSim:
    return ControllerSim(templates["eval"], templates["on"], templates["off"])


def test_blueprint_is_v103_and_eval_markers_present():
    text = load_blueprint_text()
    assert "V10.3" in text.splitlines()[0]
    assert "{# BEGIN_EVAL #}" in text
    assert "{# END_EVAL #}" in text
    data = load_blueprint_data(text)
    inputs = data["blueprint"]["input"]
    assert "return_window_seconds" in inputs["timing_section"]["input"]
    assert "zone1_sensor" in inputs
    assert "pir_sensor" in inputs
    assert "target_light" in inputs
    assert "window_cover" in inputs
    tpl = extract_eval_template(text)
    assert "return_until" in tpl
    assert "startup_fp2_since" in tpl
    assert "UNVERIFIED" not in tpl


def test_short_leave_return_with_continuous_pir_on(sim):
    occupy(sim)
    motion = float(sim.rt["last_pir_motion_ts"])
    sim.entities["binary_sensor.pir"] = "on"
    sim.ts += 40
    sim.run()
    leave_until_vacant(sim, keep_pir_on=True)
    assert sim.entities["light.target"] == "off"
    window_until = float(sim.rt["return_until"])
    assert window_until > sim.ts
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 1
    ev = sim.run()
    assert sim.rt["occ_state"] in ("VACANT", "PENDING_CONFIRMATION")
    assert sim.entities["light.target"] == "off"
    sim.ts += 5
    ev = sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert sim.entities["light.target"] == "on"
    assert float(sim.rt["last_pir_motion_ts"]) == pytest.approx(motion)
    assert ev.get("diag_debug") == "return_window_recovered" or sim.rt.get("diag_debug") == "return_window_recovered"


def test_short_leave_return_with_new_pir_pulse(sim):
    occupy(sim)
    leave_until_vacant(sim, keep_pir_on=False)
    assert sim.entities["light.target"] == "off"
    sim.entities["binary_sensor.pir"] = "on"
    sim.ts += 1
    sim.run()
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 1
    sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert sim.entities["light.target"] == "on"


def test_false_fp2_after_return_window_stays_vacant(sim):
    occupy(sim)
    sim.entities["binary_sensor.pir"] = "on"
    sim.ts += 40
    sim.run()
    leave_until_vacant(sim, keep_pir_on=True)
    vacant_motion = float(sim.rt["last_pir_motion_ts"])
    sim.ts = float(sim.rt["return_until"]) + 1
    sim.run()
    assert float(sim.rt["return_until"]) == 0
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 1
    sim.run()
    sim.ts += 6
    sim.run()
    assert sim.rt["occ_state"] != "OCCUPIED"
    assert sim.entities["light.target"] == "off"
    assert float(sim.rt["last_pir_motion_ts"]) == pytest.approx(vacant_motion)


def test_repeated_short_returns_do_not_extend_window(sim):
    occupy(sim)
    sim.entities["binary_sensor.pir"] = "on"
    sim.ts += 40
    sim.run()
    leave_until_vacant(sim, keep_pir_on=True)
    first_until = float(sim.rt["return_until"])
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 1
    sim.run()
    sim.entities["binary_sensor.z1"] = "off"
    sim.ts += 2
    sim.run()
    assert float(sim.rt["return_until"]) == pytest.approx(first_until)
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 1
    sim.run()
    assert float(sim.rt["return_until"]) == pytest.approx(first_until)
    sim.ts = first_until + 1
    sim.entities["binary_sensor.z1"] = "off"
    sim.run()
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 1
    sim.run()
    sim.ts += 6
    sim.run()
    assert sim.rt["occ_state"] != "OCCUPIED"
    assert sim.entities["light.target"] == "off"


def test_return_window_not_opened_after_watchdog(sim):
    sim.cfg["main_zone_watchdog_enabled"] = True
    sim.cfg["main_zone_watchdog_timeout"] = 0.1
    occupy(sim)
    sim.entities["binary_sensor.pir"] = "off"
    sim.ts += 8
    ev = sim.run()
    guard = 0
    while sim.rt["occ_state"] != "VACANT" and guard < 40:
        sim.ts += 1
        ev = sim.run()
        guard += 1
    assert sim.rt["occ_state"] == "VACANT"
    assert float(sim.rt["return_until"]) == 0
    sim.entities["binary_sensor.pir"] = "on"
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 1
    sim.run()
    sim.ts += 6
    sim.run()
    # Watchdog invalidation must not use the return-window exception.
    # A genuine OFF→ON after vacancy can still confirm normally.
    assert sim.rt["occ_state"] == "OCCUPIED"


def test_return_window_not_opened_after_watchdog_held_pir(sim):
    sim.cfg["main_zone_watchdog_enabled"] = True
    sim.cfg["main_zone_watchdog_timeout"] = 0.1
    occupy(sim)
    sim.entities["binary_sensor.pir"] = "off"
    sim.ts += 8
    guard = 0
    while sim.rt["occ_state"] == "OCCUPIED" and guard < 20:
        sim.ts += 1
        sim.run()
        guard += 1
    guard = 0
    while float(sim.rt.get("return_until") or 0) == 0 and sim.rt["occ_state"] != "VACANT" and guard < 20:
        sim.ts += 1
        sim.run()
        guard += 1
    # Catch the vacancy cycle before a persistent FP2 ghost moves to PENDING_CONFIRMATION.
    if sim.rt["occ_state"] != "VACANT":
        sim.ts += 1
        sim.run()
    assert float(sim.rt["return_until"]) == 0
    sim.entities["binary_sensor.z1"] = "off"
    sim.entities["binary_sensor.pir"] = "on"
    sim.ts += 1
    sim.run()
    motion = float(sim.rt["last_pir_motion_ts"])
    sim.ts += 35
    sim.run()
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 1
    sim.run()
    sim.ts += 6
    sim.run()
    assert float(sim.rt["return_until"]) == 0
    assert sim.rt["occ_state"] != "OCCUPIED"
    assert sim.entities["light.target"] == "off"
    assert float(sim.rt["last_pir_motion_ts"]) == pytest.approx(motion)


def test_restart_stationary_light_on(sim):
    occupy(sim)
    sim.entities["binary_sensor.pir"] = "off"
    sim.ts += 20
    sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert sim.entities["light.target"] == "on"
    sim.restart()
    ev = sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert sim.entities["light.target"] == "on"
    assert ev["diag_occ"] == "init_occupied_light_on"
    assert float(sim.rt["last_pir_motion_ts"]) == 0


def test_restart_stationary_light_off_startup_fp2(sim):
    occupy(sim)
    sim.entities["binary_sensor.pir"] = "off"
    sim.entities["light.target"] = "off"
    sim.ts += 20
    sim.run(apply_dispatch=False)
    sim.restart()
    ev = sim.run(apply_dispatch=False)
    assert sim.rt["occ_state"] == "PENDING_CONFIRMATION"
    assert ev["diag_occ"] == "init_startup_fp2_confirm"
    sim.ts += 4
    sim.run(apply_dispatch=False)
    assert sim.rt["occ_state"] != "OCCUPIED"
    sim.ts += 5
    ev = sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert sim.entities["light.target"] == "on"
    assert float(sim.rt["last_pir_motion_ts"]) == 0


def test_restart_both_on_occupies_immediately(sim):
    sim.entities.update(
        {
            "binary_sensor.z1": "on",
            "binary_sensor.pir": "on",
            "cover.win": "closed",
            "light.target": "off",
        }
    )
    ev = sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert ev["diag_occ"] == "init_occupied_both_on"
    assert float(sim.rt["last_pir_motion_ts"]) == 0
    assert sim.entities["light.target"] == "on"


def test_restart_unavailable_sensors_then_recovery(sim):
    sim.entities.update(
        {
            "binary_sensor.z1": "unavailable",
            "binary_sensor.pir": "unavailable",
            "cover.win": "closed",
            "light.target": "on",
        }
    )
    ev = sim.run()
    assert sim.rt["initialized"] is False
    assert ev["desired"] == ""
    assert sim.entities["light.target"] == "on"
    sim.entities["binary_sensor.z1"] = "on"
    sim.entities["binary_sensor.pir"] = "off"
    sim.ts += 2
    ev = sim.run()
    assert sim.rt["initialized"] is True
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert sim.entities["light.target"] == "on"


def test_restart_fp2_off_pir_off_vacant(sim):
    sim.entities.update(
        {
            "binary_sensor.z1": "off",
            "binary_sensor.pir": "off",
            "cover.win": "closed",
            "light.target": "off",
        }
    )
    sim.run()
    assert sim.rt["occ_state"] == "VACANT"
    assert sim.rt["initialized"] is True


def test_startup_exception_not_repeatable_in_normal_operation(sim):
    occupy(sim)
    leave_until_vacant(sim, keep_pir_on=False)
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 1
    sim.run()
    sim.ts += 10
    sim.run()
    assert sim.rt["occ_state"] != "OCCUPIED"
    assert sim.entities["light.target"] == "off"


def test_startup_respects_cover_and_time(sim):
    sim.entities.update(
        {
            "binary_sensor.z1": "on",
            "binary_sensor.pir": "off",
            "cover.win": "open",
            "light.target": "off",
        }
    )
    sim.run()
    sim.ts += 9
    sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert sim.entities["light.target"] == "off"

    sim.restart()
    sim.entities["cover.win"] = "closed"
    sim.cfg["allow_time_start"] = "22:00:00"
    sim.cfg["allow_time_end"] = "06:00:00"
    sim.ts = datetime(2026, 6, 15, 12, 0, 0).timestamp()
    sim.run()
    sim.ts += 9
    sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert sim.entities["light.target"] == "off"


def test_persistent_fp2_ghost_without_watchdog(sim):
    sim.run()
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 1
    sim.run()
    sim.ts += 30
    sim.run()
    assert sim.rt["occ_state"] != "OCCUPIED"
    assert sim.entities["light.target"] == "off"


def test_persistent_fp2_ghost_with_watchdog_after_real_session(sim):
    sim.cfg["main_zone_watchdog_enabled"] = True
    sim.cfg["main_zone_watchdog_timeout"] = 0.1
    occupy(sim)
    sim.entities["binary_sensor.pir"] = "off"
    sim.ts += 8
    guard = 0
    while sim.rt["occ_state"] == "OCCUPIED" and guard < 20:
        sim.ts += 1
        sim.run()
        guard += 1
    assert sim.rt["occ_state"] in ("PENDING_VACANCY", "VACANT")
    guard = 0
    while sim.rt["occ_state"] != "VACANT" and guard < 20:
        sim.ts += 1
        sim.run()
        guard += 1
    assert sim.rt["occ_state"] in ("VACANT", "PENDING_CONFIRMATION")
    assert sim.rt["occ_state"] != "OCCUPIED"
    assert sim.entities["light.target"] == "off"
    sim.ts += 20
    sim.run()
    assert sim.rt["occ_state"] != "OCCUPIED"
    assert sim.entities["light.target"] == "off"


def test_pir_outage_and_recovery_with_watchdog(sim):
    sim.cfg["main_zone_watchdog_enabled"] = True
    sim.cfg["main_zone_watchdog_timeout"] = 0.2
    occupy(sim)
    motion = float(sim.rt["last_pir_motion_ts"])
    sim.entities["binary_sensor.pir"] = "off"
    sim.ts += 2
    sim.run()
    sim.entities["binary_sensor.pir"] = "unavailable"
    sim.ts += 1
    ev = sim.run()
    assert sim.rt["watchdog_paused"] is True
    assert float(sim.rt["last_pir_motion_ts"]) == pytest.approx(motion)
    assert sim.rt["occ_state"] == "OCCUPIED"
    sim.ts += 30
    sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert sim.entities["light.target"] == "on"
    sim.entities["binary_sensor.pir"] = "off"
    sim.ts += 1
    ev = sim.run()
    assert sim.rt["watchdog_paused"] is False
    assert float(sim.rt["last_pir_motion_ts"]) == pytest.approx(motion)
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert sim.entities["light.target"] == "on"
    assert float(sim.rt["watchdog_deadline"]) > sim.ts
    sim.ts += 20
    guard = 0
    while sim.rt["occ_state"] == "OCCUPIED" and guard < 20:
        sim.ts += 1
        sim.run()
        guard += 1
    assert sim.rt["occ_state"] in ("PENDING_VACANCY", "VACANT")


def test_short_fp2_dropout_recovers(sim):
    occupy(sim)
    motion = float(sim.rt["last_pir_motion_ts"])
    sim.ts += 20
    sim.run()
    sim.entities["binary_sensor.z1"] = "off"
    sim.ts += 2
    sim.run()
    assert sim.rt["occ_state"] == "PENDING_VACANCY"
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 1
    ev = sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert float(sim.rt["last_pir_motion_ts"]) == pytest.approx(motion)
    assert (ev.get("diag_debug") or sim.rt.get("diag_debug")) == "dropout_recovered"


def test_cover_open_close_controls_light(sim):
    occupy(sim)
    assert sim.entities["light.target"] == "on"
    sim.entities["cover.win"] = "opening"
    sim.ts += 1
    sim.run()
    assert sim.entities["light.target"] == "off"
    sim.entities["cover.win"] = "open"
    sim.ts += 1
    sim.run()
    assert sim.entities["light.target"] == "off"
    sim.entities["cover.win"] = "closing"
    sim.ts += 1
    sim.run()
    assert sim.entities["light.target"] == "on"
    sim.entities["cover.win"] = "closed"
    sim.ts += 1
    sim.run()
    assert sim.entities["light.target"] == "on"
    assert sim.rt["occ_state"] == "OCCUPIED"


def test_allowed_time_interval_blocks_on(sim):
    sim.cfg["allow_time_start"] = "08:00:00"
    sim.cfg["allow_time_end"] = "09:00:00"
    sim.ts = datetime(2026, 6, 15, 12, 0, 0).timestamp()
    occupy(sim)
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert sim.entities["light.target"] == "off"
    sim.ts = datetime(2026, 6, 15, 8, 30, 0).timestamp()
    sim.run()
    assert sim.entities["light.target"] == "on"


def test_manual_override_suppresses_reon(sim):
    sim.cfg["manual_override_enabled"] = True
    occupy(sim)
    assert sim.entities["light.target"] == "on"
    sim.rt["pending_cmd"] = ""
    sim.rt["pending_ack_until"] = 0
    sim.entities["light.target"] = "off"
    sim.ts += 1
    sim.run()
    assert sim.rt["manual_suppress"] is True
    sim.ts += 5
    sim.run()
    assert sim.entities["light.target"] == "off"
    assert sim.rt["occ_state"] == "OCCUPIED"


def test_failed_light_command_retries_are_bounded(sim):
    occupy(sim, ack_light=False)
    sim.entities["light.target"] = "off"
    sim.commands.clear()
    ev = sim.run(ack_light=False)
    attempts = 1 if ev.get("dispatch") == "on" or sim.commands else 0
    for _ in range(12):
        sim.ts += 8
        ev = sim.run(ack_light=False)
        if ev.get("dispatch") == "on":
            attempts += 1
    assert attempts <= 4
    assert int(sim.rt["cmd_fail_count"]) >= 3
    sim.ts += 8
    ev = sim.run(ack_light=False)
    assert ev.get("dispatch") != "on"


def test_delayed_light_ack(sim):
    occupy(sim, ack_light=False)
    sim.entities["light.target"] = "off"
    sim.run(ack_light=False)
    assert sim.rt["pending_cmd"] == "on" or sim.rt["_dispatch"] == "on" or sim.commands[-1:] == ["on"]
    sim.ts += 3
    sim.entities["light.target"] = "on"
    ev = sim.run(ack_light=False)
    assert sim.rt["pending_cmd"] == ""
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert ev.get("diag_light") in ("light_ack_on", "") or sim.rt.get("diag_debug") is not None


def test_ordinary_vacancy_delay_not_increased(sim):
    occupy(sim)
    sim.entities["binary_sensor.z1"] = "off"
    sim.entities["binary_sensor.pir"] = "off"
    sim.ts += 1
    sim.run()
    assert sim.rt["occ_state"] == "PENDING_VACANCY"
    started = sim.ts
    guard = 0
    while sim.rt["occ_state"] != "VACANT" and guard < 20:
        sim.ts += 1
        sim.run()
        guard += 1
    assert sim.rt["occ_state"] == "VACANT"
    assert sim.ts - started <= 6
    assert sim.entities["light.target"] == "off"


def test_stationary_occupancy_without_periodic_pir(sim):
    occupy(sim)
    sim.entities["binary_sensor.pir"] = "off"
    sim.ts += 1800
    sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert sim.entities["light.target"] == "on"


def test_idle_wait_uses_dynamic_timeout(sim):
    occupy(sim)
    sim.entities["binary_sensor.pir"] = "off"
    sim.ts += 2
    ev = sim.run()
    assert ev["wait_s"] > 1
    assert ev["wait_s"] <= 15
    sim.entities["binary_sensor.z1"] = "off"
    sim.ts += 1
    ev = sim.run()
    assert ev["wait_s"] <= 5.1


def test_b06_startup_delayed_fp2_keeps_light_on(sim):
    sim.entities.update(
        {
            "binary_sensor.z1": "off",
            "binary_sensor.pir": "on",
            "cover.win": "closed",
            "light.target": "on",
        }
    )
    ev = sim.run()
    assert sim.entities["light.target"] == "on"
    assert ev["desired"] != "off"
    sim.ts += 2
    sim.entities["binary_sensor.z1"] = "on"
    ev = sim.run()
    guard = 0
    while sim.rt["occ_state"] != "OCCUPIED" and guard < 8:
        ev = sim.advance_wait()
        guard += 1
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert sim.entities["light.target"] == "on"
    assert float(sim.rt["last_pir_motion_ts"]) == 0


def test_b06_startup_align_timeout_applies_vacancy(sim):
    sim.entities.update(
        {
            "binary_sensor.z1": "off",
            "binary_sensor.pir": "on",
            "cover.win": "closed",
            "light.target": "on",
        }
    )
    sim.run()
    assert sim.entities["light.target"] == "on"
    guard = 0
    while sim.entities["light.target"] == "on" and guard < 12:
        sim.advance_wait()
        guard += 1
    assert sim.rt["occ_state"] == "VACANT"
    assert sim.entities["light.target"] == "off"
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 2
    sim.run()
    sim.advance_wait()
    assert sim.rt["occ_state"] != "OCCUPIED"


def test_b07_unavailable_interference_does_not_block_init(sim):
    sim.cfg["interference_configured"] = True
    sim.entities.update(
        {
            "binary_sensor.z1": "on",
            "binary_sensor.pir": "on",
            "binary_sensor.iz": "unavailable",
            "cover.win": "closed",
            "light.target": "off",
        }
    )
    ev = sim.run()
    assert sim.rt["initialized"] is True
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert ev["wait_s"] > 0.25
    sim.ts += 60
    ev = sim.run()
    assert sim.rt["initialized"] is True
    assert ev["wait_s"] != 0.25


def test_b07_open_cover_has_priority_during_init(sim):
    sim.entities.update(
        {
            "binary_sensor.z1": "unavailable",
            "binary_sensor.pir": "unavailable",
            "cover.win": "open",
            "light.target": "on",
        }
    )
    ev = sim.run()
    assert ev["desired"] == "off" or sim.entities["light.target"] == "off"
    assert sim.entities["light.target"] == "off"


def test_b08_return_confirm_can_finish_after_window_if_started_inside(sim):
    occupy(sim)
    sim.entities["binary_sensor.pir"] = "on"
    sim.ts += 40
    sim.run()
    leave_until_vacant(sim, keep_pir_on=True)
    window_until = float(sim.rt["return_until"])
    sim.ts = window_until - 2
    sim.entities["binary_sensor.z1"] = "on"
    sim.run()
    assert float(sim.rt["return_fp2_since"]) > 0
    sim.ts = window_until + 3.1
    ev = sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert sim.entities["light.target"] == "on"
    assert ev.get("diag_debug") == "return_window_recovered" or sim.rt.get("diag_debug") == "return_window_recovered"


def test_b08_interrupted_confirm_after_window_cannot_restart(sim):
    occupy(sim)
    sim.entities["binary_sensor.pir"] = "on"
    sim.ts += 40
    sim.run()
    leave_until_vacant(sim, keep_pir_on=True)
    window_until = float(sim.rt["return_until"])
    sim.ts = window_until - 2
    sim.entities["binary_sensor.z1"] = "on"
    sim.run()
    sim.ts = window_until + 1
    sim.entities["binary_sensor.z1"] = "off"
    sim.run()
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 1
    sim.run()
    sim.ts += 6
    sim.run()
    assert sim.rt["occ_state"] != "OCCUPIED"
    assert sim.entities["light.target"] == "off"


def test_b09_return_restore_does_not_reopen_window_without_new_pir(sim):
    occupy(sim)
    sim.entities["binary_sensor.pir"] = "on"
    sim.ts += 40
    sim.run()
    leave_until_vacant(sim, keep_pir_on=True)
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 1
    sim.run()
    sim.ts += 5
    sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"
    leave_until_vacant(sim, keep_pir_on=True)
    assert float(sim.rt["return_until"]) == 0
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 1
    sim.run()
    sim.ts += 6
    sim.run()
    assert sim.rt["occ_state"] != "OCCUPIED"
    assert sim.entities["light.target"] == "off"


def test_b09_new_pir_after_return_restore_rearms_window(sim):
    occupy(sim)
    sim.entities["binary_sensor.pir"] = "on"
    sim.ts += 40
    sim.run()
    leave_until_vacant(sim, keep_pir_on=True)
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 1
    sim.run()
    sim.ts += 5
    sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"
    sim.entities["binary_sensor.pir"] = "off"
    sim.ts += 1
    sim.run()
    sim.entities["binary_sensor.pir"] = "on"
    sim.ts += 1
    sim.run()
    assert sim.rt["return_armed"] is True
    leave_until_vacant(sim, keep_pir_on=True)
    assert float(sim.rt["return_until"]) > sim.ts
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 1
    sim.run()
    sim.ts += 5
    sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"


def test_b10_time_window_reauthorizes_retry(sim):
    sim.cfg["allow_time_start"] = "08:00:00"
    sim.cfg["allow_time_end"] = "13:00:00"
    sim.ts = datetime(2026, 6, 15, 12, 0, 0).timestamp()
    occupy(sim, ack_light=False)
    sim.entities["light.target"] = "off"
    for _ in range(8):
        sim.ts += 8
        sim.run(ack_light=False)
    assert int(sim.rt["cmd_fail_count"]) >= 3
    sim.ts = datetime(2026, 6, 15, 14, 0, 0).timestamp()
    sim.run(ack_light=False)
    sim.ts = datetime(2026, 6, 16, 8, 30, 0).timestamp()
    ev = sim.run(ack_light=True)
    assert ev.get("dispatch") == "on" or sim.entities["light.target"] == "on"
    assert sim.entities["light.target"] == "on"


def test_b10_interference_change_reauthorizes_retry(sim):
    sim.cfg["interference_configured"] = True
    occupy(sim, ack_light=False)
    sim.entities["light.target"] = "off"
    for _ in range(8):
        sim.ts += 8
        sim.run(ack_light=False)
    assert int(sim.rt["cmd_fail_count"]) >= 3
    sim.entities["binary_sensor.iz"] = "on"
    ev = sim.run(ack_light=True)
    assert ev.get("dispatch") == "on" or sim.entities["light.target"] == "on"
    assert sim.entities["light.target"] == "on"


def test_b11_pir_recovery_to_on_breaks_return_continuity(sim):
    occupy(sim)
    motion = float(sim.rt["last_pir_motion_ts"])
    sim.entities["binary_sensor.pir"] = "on"
    sim.ts += 40
    sim.run()
    leave_until_vacant(sim, keep_pir_on=True)
    sim.entities["binary_sensor.pir"] = "unavailable"
    sim.ts += 1
    sim.run()
    sim.entities["binary_sensor.pir"] = "on"
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 1
    sim.run()
    sim.ts += 6
    sim.run()
    assert sim.rt["occ_state"] != "OCCUPIED"
    assert sim.entities["light.target"] == "off"
    assert float(sim.rt["last_pir_motion_ts"]) == pytest.approx(motion)
    assert sim.rt["pir_hold_ok"] is False


def test_wait_timeout_drives_vacancy_and_startup(sim):
    occupy(sim)
    sim.entities["binary_sensor.z1"] = "off"
    sim.entities["binary_sensor.pir"] = "off"
    ev = sim.run()
    assert ev["wait_s"] <= 5.1
    guard = 0
    while sim.rt["occ_state"] != "VACANT" and guard < 10:
        sim.advance_wait()
        guard += 1
    assert sim.rt["occ_state"] == "VACANT"
    assert sim.entities["light.target"] == "off"

    sim.restart()
    sim.entities.update(
        {
            "binary_sensor.z1": "on",
            "binary_sensor.pir": "off",
            "light.target": "off",
            "cover.win": "closed",
        }
    )
    ev = sim.run(apply_dispatch=False)
    assert ev["wait_s"] <= 8.1
    guard = 0
    while sim.rt["occ_state"] != "OCCUPIED" and guard < 6:
        sim.advance_wait()
        guard += 1
    assert sim.rt["occ_state"] == "OCCUPIED"


def test_action_conditions_gate_simulated_commands(sim):
    occupy(sim)
    assert "on" in sim.commands
    sim.entities["cover.win"] = "open"
    sim.ts += 1
    sim.run()
    assert sim.entities["light.target"] == "off"
    assert "off" in sim.commands


def test_production_blueprint_untouched():
    prod = BLUEPRINT.parents[4] / "blueprints" / "automation" / "yanuhr" / "presence-based_light_control.yaml"
    text = prod.read_text(encoding="utf-8")
    assert "V10.1" in text.splitlines()[0]
    assert "return_window_seconds" not in text
