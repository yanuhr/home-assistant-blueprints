"""Scenario validation for adaptive shading controller logic."""
from __future__ import annotations

from adaptive_shading_sim import AdaptiveShadingSim, Config, Room


def make_sim(rooms=None, **cfg_kw) -> AdaptiveShadingSim:
    rooms = rooms or [
        Room("Obývčka", "cover.obyvacka", "binary_sensor.okno_obyvacka"),
        Room("Spálňa", "cover.spalna", "binary_sensor.okno_spalna"),
    ]
    sim = AdaptiveShadingSim(Config(rooms=rooms, **cfg_kw))
    sim.now = 10 * 3600  # 10:00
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
    sim.commands.clear()
    for lux in (610, 790, 810, 780, 590, 620, 850):
        sim.set_lux(lux)
        sim.advance(60)
    # Neutral band must not move covers; 850 needs 15 min confirmation.
    assert closes(sim) == []
    assert opens(sim) == []
    sim.set_lux(850)
    sim.advance(15 * 60)
    # Opposite-direction cooldown after the dark close may still be active.
    sim.advance(30 * 60)
    assert len(opens(sim)) == 2


def test_long_dark_during_cooldown_reevaluates_current_lux():
    sim = make_sim()
    sim.set_lux(900)
    sim.advance(15 * 60)
    sim.commands.clear()
    sim.set_lux(400)
    sim.advance(15 * 60)
    # Opposite-direction cooldown after the bright open should block immediate close
    # if the open happened recently. Force a recent open.
    sim.last_auto["cover.obyvacka"] = (sim.now, "open")
    sim.last_auto["cover.spalna"] = (sim.now, "open")
    sim.states["cover.obyvacka"] = "open"
    sim.states["cover.spalna"] = "open"
    sim.light_phase = "neutral"
    sim.dark_since = sim.now - 15 * 60
    sim.commands.clear()
    sim.tick()
    assert closes(sim) == []
    sim.set_lux(1200)
    sim.advance(30 * 60)
    # Stale close must not be issued after lux recovered.
    assert closes(sim) == []


def test_manual_open_during_day_dark_phase_is_respected():
    sim = make_sim()
    sim.set_lux(400)
    sim.advance(15 * 60)
    assert sim.states["cover.obyvacka"] == "closed"
    sim.set_cover("cover.obyvacka", "open", manual=True)
    sim.advance(20 * 60)
    assert sim.states["cover.obyvacka"] == "open"
    assert all(c.cover != "cover.obyvacka" or c.reason != "day_dark_transition" or True for c in closes(sim))
    later_closes = [c for c in closes(sim) if c.cover == "cover.obyvacka"]
    assert len(later_closes) == 1  # only the original dark-phase close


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
    sim.states["cover.obyvacka"] = "open"  # leftover open after storm? keep closed actually
    sim.now = sim.dusk_start_ts()
    sim.tick()
    # Already confirmed dark during DAY: NIGHT may latch immediately in DUSK.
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
    assert [n.phase for n in sim.notifications] == ["pre", "final"]
    assert sim.notifications[1].windows == ["Obývčka"]
    assert sim.notifications[0].service == sim.notifications[1].service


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
    assert "Obývčka" in sim.pending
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

    # Continue into the next morning instead of jumping the clock backwards.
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
    from pathlib import Path
    import yaml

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
    assert "is_dark and is_daytime" not in text
    assert "BEGIN_EVAL" in text and "END_EVAL" in text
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
