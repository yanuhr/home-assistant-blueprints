"""Offline validation for adaptive shading V2.1.

These tests are offline / syntactic. Live Home Assistant runtime is not executed.
"""
from __future__ import annotations

from pathlib import Path

import yaml

from adaptive_shading_sim import AdaptiveShadingSim, Config, Room
from jinja_controller import BLUEPRINT, JinjaController, extract_eval_template


ROOMS = [
    {"name": "Obývčka", "cover": "cover.obyvacka", "window_sensor": "binary_sensor.okno_obyvacka"},
    {"name": "Spálňa", "cover": "cover.spalna", "window_sensor": "binary_sensor.okno_spalna"},
]


def make_sim(rooms=None, **cfg_kw) -> AdaptiveShadingSim:
    rooms = rooms or [
        Room("Obývčka", "cover.obyvacka", "binary_sensor.okno_obyvacka"),
        Room("Spálňa", "cover.spalna", "binary_sensor.okno_spalna"),
    ]
    sim = AdaptiveShadingSim(Config(rooms=rooms, **cfg_kw))
    sim.now = 10 * 3600
    sim.sunset_ts = 18 * 3600
    sim.set_lux(1200)
    sim.start_controller()
    sim.commands.clear()
    sim.notifications.clear()
    return sim


def closes(sim):
    return [c for c in sim.commands if c.action == "close"]


def opens(sim):
    return [c for c in sim.commands if c.action == "open"]


def test_short_cloud_does_not_close():
    sim = make_sim()
    sim.set_lux(400)
    sim.advance(5 * 60)
    sim.set_lux(1200)
    sim.advance(60)
    assert closes(sim) == []
    assert sim.states["cover.obyvacka"] == "open"


def test_hysteresis_and_repeated_threshold_crossings():
    sim = make_sim()
    sim.set_lux(590)
    sim.advance(15 * 60)
    assert len(closes(sim)) == 2
    assert sim.light_phase == "dark"
    sim.commands.clear()
    for lux in (610, 790, 810, 780, 590, 620, 850):
        sim.set_lux(lux)
        sim.advance(60)
    assert sim.light_phase == "dark"
    assert closes(sim) == []
    assert opens(sim) == []
    sim.set_lux(850)
    sim.advance(15 * 60)
    sim.advance(30 * 60)
    assert len(opens(sim)) == 2


def test_long_dark_during_cooldown_reevaluates_current_lux():
    sim = make_sim()
    sim.set_lux(900)
    sim.advance(15 * 60)
    sim.commands.clear()
    sim.set_lux(400)
    sim.advance(15 * 60)
    sim.last_auto["cover.obyvacka"] = (sim.now, "open")
    sim.last_auto["cover.spalna"] = (sim.now, "open")
    sim.states["cover.obyvacka"] = "open"
    sim.states["cover.spalna"] = "open"
    sim.issued.clear()
    sim.hold.update({"cover.obyvacka", "cover.spalna"})
    sim.light_phase = "neutral"
    sim.dark_since = sim.now - 15 * 60
    sim.commands.clear()
    sim.tick()
    assert closes(sim) == []
    sim.set_lux(1200)
    sim.advance(30 * 60)
    assert closes(sim) == []


def test_manual_open_during_day_dark_phase_is_respected():
    sim = make_sim()
    sim.set_lux(400)
    sim.advance(15 * 60)
    assert sim.states["cover.obyvacka"] == "closed"
    sim.set_cover("cover.obyvacka", "open", manual=True)
    sim.set_lux(700)
    sim.advance(60)
    sim.set_lux(400)
    sim.advance(20 * 60)
    assert sim.states["cover.obyvacka"] == "open"
    later_closes = [c for c in closes(sim) if c.cover == "cover.obyvacka"]
    assert len(later_closes) == 1


def test_daytime_window_close_does_not_close_cover():
    sim = make_sim()
    sim.set_window("binary_sensor.okno_obyvacka", "on")
    sim.set_lux(400)
    sim.advance(15 * 60)
    assert sim.states["cover.obyvacka"] == "open"
    assert sim.states["cover.spalna"] == "closed"
    sim.set_window("binary_sensor.okno_obyvacka", "off")
    sim.advance(60)
    assert sim.states["cover.obyvacka"] == "open"


def test_noon_storm_does_not_activate_night():
    sim = make_sim()
    sim.set_lux(200)
    sim.advance(20 * 60)
    assert sim.op_mode == "DAY"
    assert sim.states["cover.obyvacka"] == "closed"


def test_enter_dusk_when_already_dark_activates_night_after_confirm():
    sim = make_sim()
    sim.set_lux(300)
    sim.advance(20 * 60)
    sim.now = sim.dusk_start_ts()
    sim.tick()
    assert sim.op_mode in {"DUSK", "NIGHT"}
    sim.advance(15 * 60)
    assert sim.op_mode == "NIGHT"


def test_long_summer_evening_does_not_close_early():
    sim = make_sim()
    sim.now = sim.dusk_start_ts() + 60
    sim.set_lux(1500)
    sim.tick()
    sim.advance(90 * 60)
    assert sim.op_mode == "DUSK"
    assert closes(sim) == []
    assert sim.states["cover.obyvacka"] == "open"


def test_sudden_drop_notification_order_and_gap():
    sim = make_sim()
    sim.set_window("binary_sensor.okno_obyvacka", "on")
    sim.now = sim.dusk_start_ts() + 60
    sim.tick()
    sim.set_lux(100)
    sim.advance(3 * 60)
    assert [n.phase for n in sim.notifications] == ["pre"]
    sim.advance(12 * 60)
    assert sim.op_mode == "NIGHT"
    sim.advance(60)
    assert [n.phase for n in sim.notifications] == ["pre", "final"]
    assert sim.notifications[1].windows == ["Obývčka"]


def test_all_windows_closed_between_notifications_skips_final():
    sim = make_sim()
    sim.set_window("binary_sensor.okno_obyvacka", "on")
    sim.now = sim.dusk_start_ts() + 60
    sim.tick()
    sim.set_lux(100)
    sim.advance(3 * 60)
    assert sim.notifications[0].phase == "pre"
    sim.set_window("binary_sensor.okno_obyvacka", "off")
    sim.advance(20 * 60)
    assert [n.phase for n in sim.notifications] == ["pre"]
    assert sim.states["cover.obyvacka"] == "closed"


def test_multiple_open_windows_listed_in_final_notification():
    sim = make_sim()
    sim.set_window("binary_sensor.okno_obyvacka", "on")
    sim.set_window("binary_sensor.okno_spalna", "on")
    sim.now = sim.dusk_start_ts() + 60
    sim.tick()
    sim.set_lux(100)
    sim.advance(20 * 60)
    finals = [n for n in sim.notifications if n.phase == "final"]
    assert len(finals) == 1
    assert set(finals[0].windows) == {"Obývčka", "Spálňa"}


def test_window_reopen_during_settle_cancels_close():
    sim = make_sim()
    sim.set_window("binary_sensor.okno_obyvacka", "on")
    sim.now = sim.dusk_start_ts() + 60
    sim.set_lux(100)
    sim.tick()
    sim.advance(16 * 60)
    assert sim.op_mode == "NIGHT"
    assert "cover.obyvacka" in sim.pending
    sim.set_window("binary_sensor.okno_obyvacka", "off")
    sim.advance(10)
    sim.set_window("binary_sensor.okno_obyvacka", "on")
    sim.advance(40)
    assert sim.states["cover.obyvacka"] == "open"


def test_simultaneous_window_closes_are_independent():
    sim = make_sim()
    sim.set_window("binary_sensor.okno_obyvacka", "on")
    sim.set_window("binary_sensor.okno_spalna", "on")
    sim.now = sim.dusk_start_ts() + 60
    sim.set_lux(100)
    sim.tick()
    sim.advance(16 * 60)
    sim.set_window("binary_sensor.okno_obyvacka", "off")
    sim.set_window("binary_sensor.okno_spalna", "off")
    sim.advance(30)
    assert sim.states["cover.obyvacka"] == "closed"
    assert sim.states["cover.spalna"] == "closed"


def test_manual_open_after_successful_night_close_is_not_repeated():
    sim = make_sim()
    sim.now = sim.dusk_start_ts() + 60
    sim.set_lux(100)
    sim.tick()
    sim.advance(16 * 60)
    assert sim.states["cover.obyvacka"] == "closed"
    sim.set_cover("cover.obyvacka", "open", manual=True)
    sim.set_window("binary_sensor.okno_obyvacka", "on")
    sim.advance(60)
    sim.set_window("binary_sensor.okno_obyvacka", "off")
    sim.advance(40)
    assert sim.states["cover.obyvacka"] == "open"


def test_invalid_lux_is_not_treated_as_darkness():
    sim = make_sim()
    sim.set_lux("unavailable")
    sim.advance(20 * 60)
    assert closes(sim) == []
    sim.set_lux("unknown")
    sim.advance(20 * 60)
    assert closes(sim) == []
    sim.set_lux("not-a-number")
    sim.advance(20 * 60)
    assert closes(sim) == []


def test_unavailable_window_is_not_treated_as_closed():
    sim = make_sim()
    sim.set_window("binary_sensor.okno_obyvacka", "unavailable")
    sim.set_lux(400)
    sim.advance(15 * 60)
    assert sim.states["cover.obyvacka"] == "open"
    sim.now = sim.dusk_start_ts() + 60
    sim.tick()
    sim.advance(16 * 60)
    assert sim.op_mode == "NIGHT"
    assert sim.states["cover.obyvacka"] == "open"


def test_restart_day_dusk_night_and_morning_restore():
    sim = make_sim()
    snap = sim.snapshot()
    sim.start_controller(restore=snap)
    assert sim.op_mode == "DAY"
    assert closes(sim) == []

    sim.now = sim.dusk_start_ts() + 120
    sim.set_lux(1400)
    sim.tick()
    assert sim.op_mode == "DUSK"
    snap = sim.snapshot()
    sim.start_controller(restore=snap)
    assert sim.op_mode == "DUSK"
    assert closes(sim) == []

    sim.set_lux(100)
    sim.advance(16 * 60)
    assert sim.op_mode == "NIGHT"
    snap = sim.snapshot()
    sim.start_controller(restore=snap)
    assert sim.op_mode == "NIGHT"
    sim.set_lux(2000)
    sim.advance(20 * 60)
    assert opens(sim) == []

    overnight = (24 * 3600 - sim.now) + 7.5 * 3600
    sim.advance(overnight)
    sim.set_lux(1200)
    sim.advance(15 * 60)
    assert sim.op_mode == "DAY"
    assert sim.states["cover.obyvacka"] == "open"


def test_no_notification_without_open_windows():
    sim = make_sim()
    sim.now = sim.dusk_start_ts() + 60
    sim.set_lux(100)
    sim.tick()
    sim.advance(20 * 60)
    assert sim.notifications == []
    assert sim.op_mode == "NIGHT"


def test_blueprint_keeps_legacy_inputs_and_drops_sunset_block():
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
    assert "before: sunset" not in text
    assert "BEGIN_EVAL" in text and "END_EVAL" in text
    assert "from_json" not in extract_eval_template() or "last_auto is mapping" in text
    assert inputs["day_section"]["input"]["lux_close_threshold"]["default"] == 600
    assert inputs["day_section"]["input"]["lux_open_threshold"]["default"] == 800


def test_dusk_mode_change_ignores_day_cooldown():
    sim = make_sim()
    sim.last_auto["cover.obyvacka"] = (sim.dusk_start_ts(), "open")
    sim.last_auto["cover.spalna"] = (sim.dusk_start_ts(), "open")
    sim.now = sim.dusk_start_ts() + 60
    sim.set_lux(100)
    sim.tick()
    sim.advance(16 * 60)
    assert sim.op_mode == "NIGHT"
    assert sim.states["cover.obyvacka"] == "closed"


def test_b01_jinja_native_types_survive_repeated_scans():
    ctl = JinjaController(ROOMS)
    first = ctl.scan()
    assert isinstance(first["last_auto"], dict)
    assert isinstance(ctl.vars["last_auto"], dict)
    second = ctl.scan()
    third = ctl.scan()
    assert second["op_mode"] == "DAY"
    assert third["commands"] == []
    ctl.vars["last_auto"] = '{"cover.obyvacka": {"ts": 1, "dir": "open"}}'
    fourth = ctl.scan()
    assert isinstance(fourth["last_auto"], dict)


def test_b02_independent_room_cooldowns_and_open_window():
    sim = make_sim()
    sim.set_window("binary_sensor.okno_obyvacka", "on")
    sim.last_auto["cover.spalna"] = (sim.now, "open")
    sim.set_lux(400)
    sim.advance(15 * 60)
    assert sim.states["cover.obyvacka"] == "open"
    assert "cover.spalna" in sim.deferred
    sim.advance(30 * 60)
    assert sim.states["cover.spalna"] == "closed"
    assert sim.states["cover.obyvacka"] == "open"
    assert all(c.cover != "cover.obyvacka" for c in closes(sim))


def test_b03_short_window_reopen_between_scans_uses_last_changed():
    sim = make_sim()
    sim.set_window("binary_sensor.okno_obyvacka", "on")
    sim.now = sim.dusk_start_ts() + 60
    sim.set_lux(100)
    sim.tick()
    sim.advance(16 * 60)
    sim.set_window("binary_sensor.okno_obyvacka", "off")
    sim.now += 20
    sim.set_window("binary_sensor.okno_obyvacka", "on")
    sim.now += 2
    sim.set_window("binary_sensor.okno_obyvacka", "off")
    sim.tick()
    sim.advance(20)
    assert sim.states["cover.obyvacka"] == "open"
    sim.advance(15)
    assert sim.states["cover.obyvacka"] == "closed"


def test_b04_restart_without_helper_does_not_infer_pending_or_night_from_covers():
    sim = make_sim()
    sim.now = sim.dusk_start_ts() + 60
    sim.states["cover.obyvacka"] = "closed"
    sim.states["cover.spalna"] = "open"
    sim.set_window("binary_sensor.okno_spalna", "on")
    sim.set_lux(100)
    sim.start_controller()
    assert sim.op_mode == "DUSK"
    assert sim.pending == set()
    sim.set_cover("cover.obyvacka", "open", manual=True)
    sim.advance(20 * 60)
    assert sim.states["cover.obyvacka"] == "open"
    assert sim.states["cover.spalna"] == "open"


def test_b04_stale_helper_after_long_outage_is_rejected():
    sim = make_sim()
    raw = '{"v":2,"c":"cycle--3","m":"NIGHT","ph":"dark","P":[],"D":[],"H":[],"pre":[],"fin":[],"pt":0,"ns":1,"fd":0}'
    sim.start_controller(helper_raw=raw)
    assert sim.op_mode == "DAY"
    assert sim.evening_safe is False


def test_b04_corrupt_helper_is_rejected():
    sim = make_sim()
    sim.start_controller(helper_raw="{not-json")
    assert sim.parse_helper("{not-json") is None
    sim.start_controller(helper_raw='{"v":1,"m":"NIGHT"}')
    assert sim.op_mode == "DAY"


def test_b04_morning_reset_from_dusk_and_midnight():
    sim = make_sim()
    sim.now = sim.dusk_start_ts() + 60
    sim.set_lux(1500)
    sim.tick()
    assert sim.op_mode == "DUSK"
    overnight = (24 * 3600 - sim.now) + 7.5 * 3600
    sim.advance(overnight)
    assert sim.clock_hms() >= "07:30:00"
    assert sim.op_mode == "DAY"


def test_b05_neutral_band_keeps_phase_and_manual_hold():
    sim = make_sim()
    sim.set_lux(400)
    sim.advance(15 * 60)
    sim.set_cover("cover.obyvacka", "open", manual=True)
    sim.set_lux(700)
    sim.advance(5 * 60)
    assert sim.light_phase == "dark"
    assert "cover.obyvacka" in sim.hold
    sim.set_lux(400)
    sim.advance(15 * 60)
    assert sim.states["cover.obyvacka"] == "open"


def test_b05_unknown_cover_recovery_is_not_manual():
    sim = make_sim()
    sim.set_cover("cover.obyvacka", "unavailable")
    sim.tick()
    sim.set_cover("cover.obyvacka", "open")
    sim.tick()
    assert "cover.obyvacka" not in sim.hold


def test_b06_pre_notification_precedes_night_when_already_dark():
    sim = make_sim(dark_confirm_s=60, dusk_notify_confirm_s=180)
    sim.set_window("binary_sensor.okno_obyvacka", "on")
    sim.set_lux(100)
    sim.advance(5 * 60)
    sim.now = sim.dusk_start_ts()
    sim.tick()
    sim.advance(60)
    assert sim.op_mode == "DUSK"
    assert sim.notifications == []
    sim.advance(3 * 60)
    assert [n.phase for n in sim.notifications] == ["pre"]
    sim.advance(60)
    assert sim.op_mode == "NIGHT"


def test_b07_closing_is_not_done_and_failed_move_retries_bounded():
    sim = make_sim()
    sim.cover_delay["cover.obyvacka"] = "closed"
    sim.set_lux(400)
    sim.dark_since = sim.now - 15 * 60
    sim.tick()
    assert sim.states["cover.obyvacka"] == "closing"
    assert "cover.obyvacka" not in sim.done
    sim.advance(20)
    assert sim.states["cover.obyvacka"] == "closed"
    assert "cover.obyvacka" in sim.done
    sim.cover_delay.clear()
    sim.cover_fail.add("cover.spalna")
    sim.states["cover.spalna"] = "open"
    sim._issue(sim.cfg.rooms[1], "close", "day_dark_transition")
    retries_before = len([c for c in sim.commands if c.reason == "bounded_retry"])
    sim.advance(50)
    retries_after = len([c for c in sim.commands if c.reason == "bounded_retry"])
    assert retries_after - retries_before <= 2


def test_b08_persist_uses_cover_ids_and_capacity():
    sim = make_sim()
    sim.pending.add("cover.obyvacka")
    blob = sim.persist_state()
    assert "cover.obyvacka" in blob
    assert "Obývčka" not in blob
    sim.cfg.helper_max = 20
    assert sim.persist_state() == ""
    sim.cfg.helper_max = 255
    assert sim.parse_helper('{"v":2,"c":"cycle-0","m":"DAY"}')["m"] == "DAY"


def test_b09_dusk_open_respects_cooldown():
    sim = make_sim()
    sim.now = sim.dusk_start_ts() + 30
    sim.states["cover.obyvacka"] = "closed"
    sim.states["cover.spalna"] = "closed"
    sim.last_auto["cover.obyvacka"] = (sim.now, "close")
    sim.last_auto["cover.spalna"] = (sim.now, "close")
    sim.set_lux(1500)
    sim.tick()
    sim.advance(15 * 60)
    assert opens(sim) == []
    sim.advance(20 * 60)
    assert len(opens(sim)) == 2


def test_b10_one_cover_failure_does_not_block_other_room():
    sim = make_sim()
    sim.cover_fail.add("cover.obyvacka")
    sim.set_lux(400)
    sim.advance(15 * 60)
    assert sim.states["cover.spalna"] == "closed"
    assert sim.states["cover.obyvacka"] == "open"


def test_b10_unavailable_sun_does_not_enter_dusk():
    sim = make_sim()
    sim.sun_available = False
    sim.now = 17 * 3600
    sim.tick()
    assert sim.op_mode == "DAY"


def test_notify_service_failure_does_not_block_other_service():
    sim = make_sim(notification_services=["notify.phone", "notify.tablet"])
    sim.notify_fail.add("notify.phone")
    sim.set_window("binary_sensor.okno_obyvacka", "on")
    sim.now = sim.dusk_start_ts() + 60
    sim.tick()
    sim.set_lux(100)
    sim.advance(3 * 60)
    phases = {(n.service, n.success) for n in sim.notifications if n.phase == "pre"}
    assert ("notify.phone", False) in phases
    assert ("notify.tablet", True) in phases


def test_jinja_scan_template_renders():
    ctl = JinjaController(ROOMS)
    result = ctl.scan()
    assert "commands" in result
    assert BLUEPRINT.exists()
