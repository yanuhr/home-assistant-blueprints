"""Offline regression suite for DEV presence-based_light_control V11.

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
    return ControllerSim(templates["eval"], templates["on"], templates["off"], templates["wait"])


def test_blueprint_is_v11_and_inputs_migrated():
    text = load_blueprint_text()
    assert "V11" in text.splitlines()[0]
    data = load_blueprint_data(text)
    inputs = data["blueprint"]["input"]
    assert "zone1_sensor" in inputs
    assert "pir_sensor" in inputs
    assert "target_light" in inputs
    assert "window_cover" in inputs
    assert "return_window_seconds" not in inputs.get("timing_section", {}).get("input", {})
    assert "strict_antighost_recovery" not in inputs.get("anti_ghost_section", {}).get("input", {})
    tpl = extract_eval_template(text)
    assert "PENDING_VACANCY" not in tpl
    assert "UNVERIFIED" not in tpl
    assert "return_until" not in tpl


def test_quick_entry_fp2_and_pir_on(sim):
    # New V11 case: FP2 ON + PIR ON occupies without requiring a fresh OFF→ON.
    sim.run()
    sim.entities["binary_sensor.pir"] = "on"
    sim.ts += 1
    sim.run()
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 1
    sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert sim.entities["light.target"] == "on"


def test_short_leave_return_with_continuous_pir_on(sim):
    occupy(sim)
    motion = float(sim.rt["last_pir_motion_ts"])
    sim.entities["binary_sensor.pir"] = "on"
    sim.ts += 40
    sim.run()
    leave_until_vacant(sim, keep_pir_on=True)
    assert sim.entities["light.target"] == "off"
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 1
    sim.run()
    # V11: returning person often keeps PIR ON. Current FP2 ON + PIR ON is enough;
    # waiting for a new OFF→ON or a 5 s confirm delayed real re-entry.
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert sim.entities["light.target"] == "on"
    assert float(sim.rt["last_pir_motion_ts"]) == pytest.approx(motion)


def test_short_leave_return_with_new_pir_pulse(sim):
    occupy(sim)
    leave_until_vacant(sim, keep_pir_on=False)
    sim.entities["binary_sensor.pir"] = "on"
    sim.ts += 1
    sim.run()
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 1
    sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert sim.entities["light.target"] == "on"


def test_false_fp2_with_pir_off_stays_vacant(sim):
    # V10.3 used a 60 s return window. V11 has no return window: after vacancy,
    # FP2 alone with PIR OFF must not light, even without waiting out a window.
    occupy(sim)
    leave_until_vacant(sim, keep_pir_on=False)
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 1
    sim.run()
    sim.ts += 6
    sim.run()
    assert sim.rt["occ_state"] != "OCCUPIED"
    assert sim.entities["light.target"] == "off"


def test_repeated_short_leave_return_with_held_pir(sim):
    # V10.3 blocked repeated returns without a new PIR pulse. A person walking
    # back in often keeps PIR ON; FP2 ON + PIR ON is occupancy evidence.
    occupy(sim)
    sim.entities["binary_sensor.pir"] = "on"
    sim.ts += 40
    sim.run()
    for _ in range(3):
        leave_until_vacant(sim, keep_pir_on=True)
        sim.entities["binary_sensor.z1"] = "on"
        sim.ts += 1
        sim.run()
        assert sim.rt["occ_state"] == "OCCUPIED"
        assert sim.entities["light.target"] == "on"
        sim.ts += 2
        sim.run()


def test_watchdog_vacancy_needs_pir_to_restore(sim):
    # Replaces V10.3 return-window-after-watchdog tests. Optional watchdog still
    # ends a ghost FP2 session; restore needs current PIR evidence, not FP2 alone.
    sim.cfg["main_zone_watchdog_enabled"] = True
    sim.cfg["main_zone_watchdog_timeout"] = 0.1
    occupy(sim)
    sim.entities["binary_sensor.pir"] = "off"
    sim.ts += 8
    guard = 0
    while sim.rt["occ_state"] != "VACANT" and guard < 40:
        sim.ts += 1
        sim.run()
        guard += 1
    assert sim.rt["occ_state"] == "VACANT"
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 1
    sim.run()
    assert sim.rt["occ_state"] != "OCCUPIED"
    sim.entities["binary_sensor.pir"] = "on"
    sim.ts += 1
    sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"


def test_restart_stationary_light_on(sim):
    occupy(sim)
    sim.entities["binary_sensor.pir"] = "off"
    sim.ts += 20
    sim.run()
    sim.restart()
    ev = sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert sim.entities["light.target"] == "on"
    assert ev["diag_occ"] == "init_occupied"
    assert float(sim.rt["last_pir_motion_ts"]) == 0


def test_restart_stationary_light_off_startup_fp2(sim):
    sim.entities.update(
        {
            "binary_sensor.z1": "on",
            "binary_sensor.pir": "off",
            "cover.win": "closed",
            "light.target": "off",
        }
    )
    ev = sim.run(apply_dispatch=False)
    assert sim.rt["occ_state"] != "OCCUPIED"
    assert ev["diag_occ"] == "init_startup_fp2"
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
    assert ev["diag_occ"] == "init_occupied"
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
    # B02: do not wait indefinitely for every sensor. Keep the light during bounded uncertainty.
    assert sim.rt["initialized"] is True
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
    # After watchdog vacancy, leftover session PIR recency must not re-light a
    # still-ON FP2 ghost. Restore waits for a current PIR signal.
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
    while sim.rt["occ_state"] != "VACANT" and guard < 20:
        sim.ts += 1
        sim.run()
        guard += 1
    assert sim.rt["occ_state"] == "VACANT"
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
    assert float(sim.rt["watchdog_deadline"]) > sim.ts
    sim.ts += 20
    guard = 0
    while sim.rt["occ_state"] == "OCCUPIED" and guard < 20:
        sim.ts += 1
        sim.run()
        guard += 1
    assert sim.rt["occ_state"] == "VACANT"


def test_short_fp2_dropout_recovers(sim):
    occupy(sim)
    motion = float(sim.rt["last_pir_motion_ts"])
    sim.ts += 20
    sim.run()
    sim.entities["binary_sensor.z1"] = "off"
    sim.ts += 2
    sim.run()
    # V11 keeps OCCUPIED during the single vacancy countdown. A short FP2 dropout
    # should not drop the session or require a new occupancy confirmation.
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert float(sim.rt["vacancy_deadline"]) > sim.ts
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 1
    ev = sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert float(sim.rt["vacancy_deadline"]) == 0
    assert float(sim.rt["last_pir_motion_ts"]) == pytest.approx(motion)


def test_cover_open_close_controls_light(sim):
    occupy(sim)
    sim.entities["cover.win"] = "opening"
    sim.ts += 1
    sim.run()
    assert sim.entities["light.target"] == "off"
    sim.entities["cover.win"] = "closing"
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
    assert sim.commands[-1:] == ["on"] or sim.rt["_dispatch"] == "on"
    sim.ts += 3
    sim.entities["light.target"] = "on"
    sim.run(ack_light=False)
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert sim.entities["light.target"] == "on"


def test_ordinary_vacancy_delay_not_increased(sim):
    occupy(sim)
    sim.entities["binary_sensor.z1"] = "off"
    sim.entities["binary_sensor.pir"] = "off"
    sim.ts += 1
    sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert float(sim.rt["vacancy_deadline"]) > sim.ts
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


def test_startup_delayed_fp2_keeps_light_on(sim):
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
    sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert sim.entities["light.target"] == "on"
    assert float(sim.rt["last_pir_motion_ts"]) == 0


def test_startup_align_timeout_applies_vacancy(sim):
    sim.entities.update(
        {
            "binary_sensor.z1": "off",
            "binary_sensor.pir": "on",
            "cover.win": "closed",
            "light.target": "on",
        }
    )
    sim.run()
    guard = 0
    while sim.entities["light.target"] == "on" and guard < 12:
        sim.advance_wait()
        guard += 1
    assert sim.rt["occ_state"] == "VACANT"
    assert sim.entities["light.target"] == "off"
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 2
    sim.run()
    # V10.3 stayed vacant until PIR toggled. After startup, live FP2 ON + PIR ON
    # is current occupancy evidence and should light for a still-present person.
    assert sim.rt["occ_state"] == "OCCUPIED"


def test_unavailable_interference_does_not_block_init(sim):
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


def test_open_cover_has_priority_during_init(sim):
    sim.entities.update(
        {
            "binary_sensor.z1": "unavailable",
            "binary_sensor.pir": "unavailable",
            "cover.win": "open",
            "light.target": "on",
        }
    )
    sim.run()
    assert sim.entities["light.target"] == "off"


def test_return_during_vacancy_countdown_keeps_session(sim):
    occupy(sim)
    sim.entities["binary_sensor.z1"] = "off"
    sim.entities["binary_sensor.pir"] = "off"
    sim.ts += 1
    sim.run()
    assert float(sim.rt["vacancy_deadline"]) > sim.ts
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 1
    sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert float(sim.rt["vacancy_deadline"]) == 0
    assert sim.entities["light.target"] == "on"


def test_time_window_reauthorizes_retry(sim):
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
    sim.run(ack_light=True)
    assert sim.entities["light.target"] == "on"


def test_interference_change_reauthorizes_retry(sim):
    sim.cfg["interference_configured"] = True
    occupy(sim, ack_light=False)
    sim.entities["light.target"] = "off"
    for _ in range(8):
        sim.ts += 8
        sim.run(ack_light=False)
    assert int(sim.rt["cmd_fail_count"]) >= 3
    sim.entities["binary_sensor.iz"] = "on"
    sim.run(ack_light=True)
    assert sim.entities["light.target"] == "on"


def test_pir_recovery_to_on_is_not_recorded_as_motion(sim):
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
    # Recovery is not a new motion timestamp, but current PIR ON + FP2 ON is
    # occupancy evidence. V10.3 treated recovery as breaking return continuity.
    assert float(sim.rt["last_pir_motion_ts"]) == pytest.approx(motion)
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert sim.entities["light.target"] == "on"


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


def test_recent_pir_can_confirm_delayed_fp2(sim):
    # New V11 case: PIR can pulse and settle before FP2 turns ON. A recent
    # vacancy-time PIR OFF→ON may still confirm delayed FP2.
    sim.run()
    sim.entities["binary_sensor.pir"] = "on"
    sim.ts += 1
    sim.run()
    sim.entities["binary_sensor.pir"] = "off"
    sim.ts += 2
    sim.run()
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 1
    sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert sim.entities["light.target"] == "on"


def test_pir_alone_does_not_occupy(sim):
    # PIR without FP2 is not enough to start a new occupancy session.
    sim.run()
    sim.entities["binary_sensor.pir"] = "on"
    sim.ts += 1
    sim.run()
    sim.ts += 10
    sim.run()
    assert sim.rt["occ_state"] != "OCCUPIED"
    assert sim.entities["light.target"] == "off"


def test_production_blueprint_untouched():
    prod = BLUEPRINT.parents[4] / "blueprints" / "automation" / "yanuhr" / "presence-based_light_control.yaml"
    text = prod.read_text(encoding="utf-8")
    assert "V10.1" in text.splitlines()[0]
    assert "return_window_seconds" not in text


def test_b01_unavailable_last_changed_does_not_spin_wait(sim):
    occupy(sim)
    sim.entities["binary_sensor.z1"] = "unavailable"
    sim.ts += 1
    ev = sim.run()
    assert ev["z1_changed"] == pytest.approx(sim.changed["binary_sensor.z1"])
    assert sim.wait_triggered() is False
    sim.entities["binary_sensor.pir"] = "unavailable"
    sim.ts += 1
    ev = sim.run()
    assert ev["pir_changed"] == pytest.approx(sim.changed["binary_sensor.pir"])
    assert sim.wait_triggered() is False
    sim.entities.pop("binary_sensor.z1")
    sim.ts += 1
    ev = sim.run()
    assert ev["z1_changed"] == 0
    assert sim.wait_triggered() is False


def test_b02_init_fp2_on_pir_unavailable_occupies_after_confirm(sim):
    sim.entities.update(
        {
            "binary_sensor.z1": "on",
            "binary_sensor.pir": "unavailable",
            "cover.win": "closed",
            "light.target": "off",
        }
    )
    ev = sim.run(apply_dispatch=False)
    assert sim.rt["initialized"] is True
    assert sim.rt["occ_state"] != "OCCUPIED"
    sim.ts += 60
    ev = sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert sim.entities["light.target"] == "on"
    sim.entities["binary_sensor.pir"] = "off"
    sim.ts += 1
    sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert float(sim.rt["startup_until"]) == 0


def test_b02_fp2_on_light_on_pir_unavailable_preserves_occupancy(sim):
    sim.entities.update(
        {
            "binary_sensor.z1": "on",
            "binary_sensor.pir": "unavailable",
            "cover.win": "closed",
            "light.target": "on",
        }
    )
    ev = sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert sim.entities["light.target"] == "on"
    assert ev["desired"] != "off"


def test_b02_open_cover_still_has_priority_with_partial_sensors(sim):
    sim.entities.update(
        {
            "binary_sensor.z1": "on",
            "binary_sensor.pir": "unavailable",
            "cover.win": "open",
            "light.target": "on",
        }
    )
    sim.run()
    sim.ts += 9
    sim.run()
    assert sim.entities["light.target"] == "off"


def test_b03_interference_cannot_hold_on_stale_pir_on(sim):
    sim.cfg["interference_configured"] = True
    occupy(sim)
    sim.entities["binary_sensor.pir"] = "on"
    sim.entities["binary_sensor.iz"] = "on"
    sim.ts += 40
    sim.run()
    sim.entities["binary_sensor.z1"] = "off"
    sim.ts += 1
    sim.run()
    guard = 0
    while sim.rt["occ_state"] != "VACANT" and guard < 40:
        sim.ts += 1
        sim.run()
        guard += 1
    assert sim.rt["occ_state"] == "VACANT"
    assert sim.entities["light.target"] == "off"
    sim.ts += 5
    sim.run()
    assert sim.rt["occ_state"] != "OCCUPIED"


def test_b04_entry_pir_cleared_when_occupancy_restored(sim):
    occupy(sim)
    sim.entities["binary_sensor.z1"] = "off"
    sim.entities["binary_sensor.pir"] = "off"
    sim.ts += 1
    sim.run()
    assert float(sim.rt["vacancy_deadline"]) > sim.ts
    sim.entities["binary_sensor.pir"] = "on"
    sim.ts += 1
    sim.run()
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 1
    sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert float(sim.rt["vacancy_deadline"]) == 0
    assert float(sim.rt["entry_pir_ts"]) == 0
    leave_until_vacant(sim, keep_pir_on=False)
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 1
    sim.run()
    sim.ts += 6
    sim.run()
    assert sim.rt["occ_state"] != "OCCUPIED"
    assert sim.entities["light.target"] == "off"


def test_b05_startup_fp2_confirm_requires_continuous_detection(sim):
    sim.entities.update(
        {
            "binary_sensor.z1": "on",
            "binary_sensor.pir": "off",
            "cover.win": "closed",
            "light.target": "off",
        }
    )
    sim.run(apply_dispatch=False)
    assert float(sim.rt["startup_fp2_since"]) > 0
    sim.ts += 3
    sim.entities["binary_sensor.z1"] = "off"
    sim.run(apply_dispatch=False)
    assert float(sim.rt["startup_fp2_since"]) == 0
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 1
    sim.run(apply_dispatch=False)
    assert sim.rt["occ_state"] != "OCCUPIED"
    sim.ts += 3
    sim.run(apply_dispatch=False)
    assert sim.rt["occ_state"] != "OCCUPIED"
    sim.ts += 6
    sim.run()
    assert sim.rt["occ_state"] != "OCCUPIED"
    assert float(sim.rt["startup_until"]) == 0


def test_b05_startup_exception_is_bounded_against_pulses(sim):
    sim.entities.update(
        {
            "binary_sensor.z1": "off",
            "binary_sensor.pir": "off",
            "cover.win": "closed",
            "light.target": "off",
        }
    )
    sim.run(apply_dispatch=False)
    for _ in range(4):
        sim.entities["binary_sensor.z1"] = "on"
        sim.ts += 1
        sim.run(apply_dispatch=False)
        sim.entities["binary_sensor.z1"] = "off"
        sim.ts += 1
        sim.run(apply_dispatch=False)
    sim.ts += 2
    sim.entities["binary_sensor.z1"] = "on"
    sim.run()
    sim.ts += 10
    sim.run()
    assert sim.rt["occ_state"] != "OCCUPIED"
    assert sim.entities["light.target"] == "off"


def test_b06_off_vacancy_blocked_if_presence_returns(sim):
    occupy(sim)
    leave_until_vacant(sim, keep_pir_on=False)
    sim.entities["light.target"] = "on"
    sim.ts += 5
    sim.run(apply_dispatch=False)
    assert sim.rt["_dispatch"] == "off"
    assert sim.action_off_ok() is True
    sim.entities["binary_sensor.z1"] = "on"
    sim.entities["binary_sensor.pir"] = "on"
    assert sim.action_off_ok() is False


def test_b06_off_cover_requires_current_cover_or_vacancy(sim):
    occupy(sim)
    sim.entities["cover.win"] = "open"
    sim.ts += 1
    sim.run(apply_dispatch=False)
    assert sim.rt["_reason"] == "cover_open"
    sim.entities["light.target"] = "on"
    sim.rt["_dispatch"] = "off"
    sim.rt["_desired"] = "off"
    assert sim.action_off_ok() is True
    sim.entities["cover.win"] = "closed"
    assert sim.action_off_ok() is False


def test_b06_on_blocked_if_interference_changes(sim):
    sim.cfg["interference_configured"] = True
    sim.entities.update(
        {
            "binary_sensor.z1": "off",
            "binary_sensor.pir": "off",
            "binary_sensor.iz": "off",
            "cover.win": "closed",
            "light.target": "off",
        }
    )
    sim.run()
    sim.entities["binary_sensor.pir"] = "on"
    sim.ts += 1
    sim.run()
    sim.entities["binary_sensor.iz"] = "on"
    sim.ts += 1
    ev = sim.run(apply_dispatch=False)
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert ev.get("dispatch") == "on" or sim.rt["_dispatch"] == "on"
    assert sim.action_on_ok() is True
    sim.entities["binary_sensor.iz"] = "off"
    assert sim.action_on_ok() is False


def test_b07_delayed_fp2_availability_confirms_from_stable_detection(sim):
    sim.entities.update(
        {
            "binary_sensor.z1": "unavailable",
            "binary_sensor.pir": "off",
            "cover.win": "closed",
            "light.target": "off",
        }
    )
    ev = sim.run(apply_dispatch=False)
    assert sim.rt["initialized"] is True
    assert sim.rt["occ_state"] != "OCCUPIED"
    assert ev["wait_s"] > 8

    sim.ts += 2
    sim.entities["binary_sensor.z1"] = "on"
    ev = sim.run(apply_dispatch=False)
    assert sim.rt["occ_state"] != "OCCUPIED"
    assert ev["wait_s"] <= 8.1
    assert ev["wait_s"] > 1
    sim.ts += 8
    ev = sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert sim.entities["light.target"] == "on"
    assert float(sim.rt["startup_until"]) == 0

    sim.restart()
    sim.entities.update(
        {
            "binary_sensor.z1": "unavailable",
            "binary_sensor.pir": "off",
            "cover.win": "closed",
            "light.target": "off",
        }
    )
    sim.run(apply_dispatch=False)
    sim.ts += 20
    sim.entities["binary_sensor.z1"] = "on"
    ev = sim.run(apply_dispatch=False)
    assert sim.rt["occ_state"] != "OCCUPIED"
    assert ev["wait_s"] <= 8.1
    sim.ts += 8
    sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert sim.entities["light.target"] == "on"


def test_b07_startup_exception_not_reused_after_init(sim):
    sim.entities.update(
        {
            "binary_sensor.z1": "unavailable",
            "binary_sensor.pir": "off",
            "cover.win": "closed",
            "light.target": "off",
        }
    )
    sim.run(apply_dispatch=False)
    sim.ts += 2
    sim.entities["binary_sensor.z1"] = "on"
    sim.run(apply_dispatch=False)
    sim.ts += 8
    sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"
    leave_until_vacant(sim, keep_pir_on=False)
    sim.entities["binary_sensor.z1"] = "on"
    sim.ts += 1
    sim.run()
    sim.ts += 10
    sim.run()
    assert sim.rt["occ_state"] != "OCCUPIED"
    assert sim.entities["light.target"] == "off"


def test_b08_uncertainty_timeout_does_not_reset_and_block_retry(sim):
    sim.entities.update(
        {
            "binary_sensor.z1": "unavailable",
            "binary_sensor.pir": "unavailable",
            "cover.win": "closed",
            "light.target": "on",
        }
    )
    sim.run()
    expired = float(sim.rt["uncertainty_deadline"])
    sim.ts = expired
    ev = sim.run(ack_light=False)
    assert sim.rt["occ_state"] == "VACANT"
    assert ev["desired"] == "off"
    assert ev.get("dispatch") == "off" or sim.rt["_dispatch"] == "off"
    first_deadline = float(sim.rt["uncertainty_deadline"])
    sim.ts += 5
    ev = sim.run(ack_light=False)
    assert float(sim.rt["uncertainty_deadline"]) == pytest.approx(first_deadline)
    assert ev["desired"] == "off"
    assert ev.get("dispatch") == "off" or sim.rt["_dispatch"] == "off"
    assert ev["wait_s"] <= 15


def test_b09_watchdog_zero_vacancy_delay_restores_on_pir(sim):
    sim.cfg["main_zone_watchdog_enabled"] = True
    sim.cfg["main_zone_watchdog_timeout"] = 0.1
    sim.cfg["vypinacie_oneskorenie"] = 0
    occupy(sim)
    sim.entities["binary_sensor.pir"] = "off"
    sim.ts += 8
    guard = 0
    while sim.rt["occ_state"] != "VACANT" and guard < 20:
        sim.ts += 1
        sim.run()
        guard += 1
    assert sim.rt["occ_state"] == "VACANT"
    assert sim.rt["vacancy_needs_pir"] is True
    sim.entities["binary_sensor.pir"] = "on"
    sim.ts += 1
    sim.run()
    assert sim.rt["occ_state"] == "OCCUPIED"
    assert sim.rt["vacancy_needs_pir"] is False
    assert sim.entities["light.target"] == "on"
