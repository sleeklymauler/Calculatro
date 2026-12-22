"""The settings: the gear's page in the panel, the settings file, and what each setting turns on."""

import json

import pytest

import calculatro.__main__ as cli
from calculatro import overlay, process
from calculatro.paths import DATA_DIR, LOG_FILE, ODDS_FILE, SETTINGS_FILE, data_dir
from hand_driver import Game
from panel_driver import TEXTS, answer, click, find, panel_texts, read_state

pytest.importorskip("lupa")


def settings_file(save_dir):
    return data_dir(save_dir) / SETTINGS_FILE


def saved(save_dir) -> dict:
    return json.loads(settings_file(save_dir).read_text(encoding="utf-8"))


def open_settings(lua, tmp_path):
    rt, mod = lua
    mod.update(1.0)
    answer(lua, tmp_path)
    mod.update(0.1)
    assert click(lua, "calculatro_settings")
    return rt, mod


def test_gear_opens_the_settings_in_place_of_the_odds_until_done(lua, tmp_path):
    with_memory(lua, 16 * GB)
    rt, mod = open_settings(lua, tmp_path)
    assert mod.settings_open and mod.editor is None
    assert panel_texts(rt) == ["CALCULATRO@light", "Done@light", "Settings@muted",
                               "Face-down hints@light", "Off@light",
                               "Memory limit@light", "<@light", "2 GB@light", ">@light",
                               "Cores used@light", "<@light", "Auto@light", ">@light",
                               "Check for updates@light", "On@light"]
    assert rt.eval("BOXES[#BOXES].config.can_collide")
    # New odds and snapshots don't rebuild it under the cursor.
    boxes = rt.eval("#BOXES")
    rt.execute("G.hand.cards[1].highlighted = true")
    mod.update(3.0)
    assert rt.eval("#BOXES") == boxes
    assert click(lua, "calculatro_done")
    assert not mod.settings_open and "Hands@muted" in panel_texts(rt)


def test_gear_works_with_nothing_tracked(lua):
    rt, mod = lua
    mod.update(1.0)
    assert panel_texts(rt)[2] == "[settings]"
    assert click(lua, "calculatro_settings")
    assert "Face-down hints@light" in panel_texts(rt)


def test_settings_close_with_the_panel(lua, tmp_path):
    rt, mod = open_settings(lua, tmp_path)
    mod.key_press("c")
    mod.update(0.1)
    mod.key_press("c")
    mod.update(0.1)
    assert not mod.settings_open and "Hands@muted" in panel_texts(rt)


def test_toggle_turns_a_setting_on_and_off_and_saves_it(lua, tmp_path):
    rt, mod = open_settings(lua, tmp_path)
    toggle = "calculatro_setting_face_down"
    assert not mod.settings.face_down and find(rt, toggle).config.colour == "l_black"
    assert not (settings_file(tmp_path)).exists()  # nothing saved until something changes

    assert click(lua, toggle)
    assert mod.settings.face_down
    assert panel_texts(rt)[4] == "On@light" and find(rt, toggle).config.colour == "blue"
    assert saved(tmp_path) == {"face_down": True, "memory_gb": 2, "cores": 0, "update_check": True}

    assert click(lua, toggle)
    assert not mod.settings.face_down and panel_texts(rt)[4] == "Off@light"
    assert saved(tmp_path) == {"face_down": False, "memory_gb": 2, "cores": 0, "update_check": True}


def test_setting_name_explains_it_when_hovered(lua, tmp_path):
    rt, mod = open_settings(lua, tmp_path)
    cell = find(rt, "calculatro_setting_name_face_down")
    assert cell.config.collideable
    rt.execute("UIElement = {hover = function(self) end}")
    rt.eval("require('calculatro.uibox')").hover_popups(cell)
    cell.hover(cell)
    lines = [t.split("@")[0] for t in rt.execute(TEXTS)(cell.config.h_popup).values()]
    assert lines[0] == "Face-down hints" and len(lines) > 2
    assert all(line.isascii() for line in lines)  # the game's font has nothing else


def test_settings_are_read_as_the_mod_starts(lua, tmp_path):
    rt, mod = lua
    (settings_file(tmp_path)).write_text('{"face_down": true}', encoding="utf-8")
    mod.update(1.0)
    assert mod.settings.face_down


@pytest.mark.parametrize("content", ["", "not json", "[1, 2]", '{"face_down": "yes"}', '{"other": true}'])
def test_unreadable_or_unknown_settings_keep_the_defaults(lua, tmp_path, content):
    rt, mod = lua
    (settings_file(tmp_path)).write_text(content, encoding="utf-8")
    mod.update(1.0)
    assert mod.settings.face_down is False
    assert not (data_dir(tmp_path) / LOG_FILE).exists()  # not an error


# --- Memory -------------------------------------------------------------------

GB = 2**30


def with_memory(lua, installed: int | None):
    """The mod as if the computer had `installed` bytes of memory (None: it can't tell)."""
    rt, mod = lua
    mod.installed_memory = rt.eval(f"function() return {'nil' if installed is None else installed} end")
    return rt, mod


def choices(mod) -> list[int]:
    return list(mod.memory_choices().values())


@pytest.mark.parametrize(("installed", "offered"), [
    (64 * GB, [1, 2, 4, 8]), (16 * GB, [1, 2, 4, 8]), (15 * GB, [1, 2, 4]), (8 * GB, [1, 2, 4]),
    (4 * GB, [1, 2]), (2 * GB, [1]), (GB, [1]), (None, [1, 2]),
])
def test_memory_offers_up_to_half_the_computers(lua, installed, offered):
    _, mod = with_memory(lua, installed)
    assert choices(mod) == offered


@pytest.mark.parametrize(("saved", "applies"), [(2, 2), (8, 4), (4, 4), (3, 2), (0.5, 1), (-1, 1)])
def test_memory_applies_the_largest_choice_up_to_the_saved_one(lua, saved, applies):
    _, mod = with_memory(lua, 8 * GB)
    mod.settings.memory_gb = saved
    assert mod.memory_gb() == applies
    assert mod.settings.memory_gb == saved  # kept for a computer with more


@pytest.mark.parametrize("installed", [2 * GB, 3 * GB, 4 * GB, 6 * GB, 8 * GB, 15 * GB, 16 * GB, 64 * GB])
def test_mod_and_app_agree_on_the_memory_limit(lua, installed):
    # memory.lua's copy of process.memory_limit: the app keeps every limit the panel
    # offers, and cuts each one it doesn't. (Under 2 GB the panel still offers 1 GB,
    # and the app keeps half the computer's.)
    _, mod = with_memory(lua, installed)
    offered = choices(mod)
    for gb in (1, 2, 4, 8):  # memory.lua's CHOICES
        assert (process.memory_limit(gb, installed) == gb * GB) == (gb in offered), gb
    for saved in (1, 2, 3, 4, 8, 16):
        mod.settings.memory_gb = saved
        assert process.memory_limit(mod.memory_gb(), installed) == mod.memory_gb() * GB


def test_mod_and_app_agree_on_the_default_memory_limit(lua):
    # The setting's default, and the most offered when the computer's memory is unknown.
    _, mod = with_memory(lua, None)
    assert mod.settings.memory_gb * GB == process.MEMORY_LIMIT
    assert max(choices(mod)) * GB == process.MEMORY_LIMIT


def test_installed_memory_is_read_in_the_game(lua, request):
    _, mod = lua
    if "luajit" not in request.node.name:
        assert mod.installed_memory() is None  # no FFI: offers up to the default
        assert choices(mod) == [1, 2]
        return
    assert mod.installed_memory() >= GB
    assert mod.installed_memory() == mod.installed_memory()  # read once


def test_memory_cycle_steps_through_the_choices_and_saves(lua, tmp_path):
    with_memory(lua, 16 * GB)
    rt, mod = open_settings(lua, tmp_path)
    shown = lambda: panel_texts(rt)[7].split("@")[0]  # between the cycle's arrows
    assert shown() == "2 GB"
    assert click(lua, "calculatro_setting_memory_gb_next")
    assert mod.settings.memory_gb == 4 and shown() == "4 GB"
    assert saved(tmp_path) == {"face_down": False, "memory_gb": 4, "cores": 0, "update_check": True}
    assert click(lua, "calculatro_setting_memory_gb_next")
    assert click(lua, "calculatro_setting_memory_gb_next")  # wraps around
    assert mod.settings.memory_gb == 1 and shown() == "1 GB"
    assert click(lua, "calculatro_setting_memory_gb_prev")
    assert mod.settings.memory_gb == 8 and shown() == "8 GB"


def test_memory_cycle_steps_from_what_it_shows(lua, tmp_path):
    """A saved 8 GB shows as 4 on a computer with 8, and steps on from there."""
    _, mod = with_memory(lua, 8 * GB)
    mod.settings.memory_gb = 8
    rt, mod = open_settings(lua, tmp_path)
    assert click(lua, "calculatro_setting_memory_gb_prev")
    assert mod.settings.memory_gb == 2


def test_memory_cycle_is_inert_with_one_choice(lua, tmp_path):
    with_memory(lua, 2 * GB)
    rt, mod = open_settings(lua, tmp_path)
    assert find(rt, "calculatro_setting_memory_gb_next").config.button is None
    assert not click(lua, "calculatro_setting_memory_gb_next")
    assert mod.settings.memory_gb == 2 and mod.memory_gb() == 1


def test_memory_explains_its_limit_when_hovered(lua, tmp_path):
    with_memory(lua, 16 * GB)
    rt, mod = open_settings(lua, tmp_path)
    cell = find(rt, "calculatro_setting_name_memory_gb")
    rt.execute("UIElement = {hover = function(self) end}")
    rt.eval("require('calculatro.uibox')").hover_popups(cell)
    cell.hover(cell)
    lines = [t.split("@")[0] for t in rt.execute(TEXTS)(cell.config.h_popup).values()]
    assert lines[0] == "Memory limit" and "Up to half your memory (16 GB here)." in lines
    assert all(line.isascii() for line in lines)


def test_memory_setting_is_read_as_the_mod_starts(lua, tmp_path):
    rt, mod = lua
    (settings_file(tmp_path)).write_text('{"memory_gb": 8}', encoding="utf-8")
    mod.update(1.0)
    assert mod.settings.memory_gb == 8


# --- Cores --------------------------------------------------------------------

def with_cores(lua, count: int | None):
    """The mod as if the computer had `count` logical cores (None: the game's engine can't say)."""
    rt, mod = lua
    rt.execute(f"PROCESSORS = {'nil' if count is None else count}")
    return rt, mod


@pytest.mark.parametrize(("count", "offered"), [
    (32, list(range(9))), (16, list(range(9))), (9, list(range(9))), (8, list(range(8))), (4, [0, 1, 2, 3]),
    (2, [0, 1]), (1, [0, 1]), (None, [0, 1]),
])
def test_cores_offers_auto_and_up_to_all_but_one_of_the_computers(lua, count, offered):
    _, mod = with_cores(lua, count)
    assert list(mod.cores_choices().values()) == offered


def test_cores_are_counted_by_the_games_engine(lua):
    rt, mod = with_cores(lua, 6)
    assert mod.processor_count() == 6
    rt.execute("love.system = nil")  # an engine without it
    assert mod.processor_count() is None and list(mod.cores_choices().values()) == [0, 1]


@pytest.mark.parametrize(("saved", "applies"), [(0, 0), (1, 1), (3, 3), (8, 3), (2.5, 2), (-1, 0)])
def test_cores_applies_the_largest_choice_up_to_the_saved_one(lua, saved, applies):
    _, mod = with_cores(lua, 4)
    mod.settings.cores = saved
    assert mod.cores() == applies
    assert mod.settings.cores == saved  # kept for a computer with more


@pytest.mark.parametrize("count", [1, 2, 4, 8, 9, 16, 64])
def test_mod_and_app_agree_on_the_cores(lua, count):
    """cores.lua's copy of process.cores_used: the app uses every number the panel offers, on a computer whose
    cores the game may all use."""
    _, mod = with_cores(lua, count)
    offered = list(mod.cores_choices().values())
    assert offered[0] == 0 and max(offered) <= process.CORES_MOST
    for cores in offered[1:]:
        assert process.cores_used(cores, process.GB, count) == cores
    if count > 1:
        assert process.cores_used(max(offered) + 1, process.GB, count) == max(offered)


def test_cores_cycle_steps_through_the_choices_and_saves(lua, tmp_path):
    with_cores(lua, 4)
    rt, mod = open_settings(lua, tmp_path)
    shown = lambda: panel_texts(rt)[11].split("@")[0]  # between the cycle's arrows
    assert shown() == "Auto"
    assert click(lua, "calculatro_setting_cores_next")
    assert mod.settings.cores == 1 and shown() == "1"
    assert saved(tmp_path) == {"face_down": False, "memory_gb": 2, "cores": 1, "update_check": True}
    assert click(lua, "calculatro_setting_cores_prev")
    assert click(lua, "calculatro_setting_cores_prev")  # wraps around
    assert mod.settings.cores == 3 and shown() == "3"
    assert click(lua, "calculatro_setting_cores_next")
    assert mod.settings.cores == 0 and shown() == "Auto"


@pytest.mark.parametrize(("count", "says"), [
    (16, "Auto: 4 here, from your cores and memory."), (8, "Auto: 2 here, from your cores and memory."),
    (4, "Auto: 1 here, from your cores and memory."), (None, "Auto: chosen from your cores and memory."),
])
def test_cores_explains_itself_when_hovered(lua, tmp_path, count, says):
    with_cores(lua, count)
    rt, mod = open_settings(lua, tmp_path)
    cell = find(rt, "calculatro_setting_name_cores")
    rt.execute("UIElement = {hover = function(self) end}")
    rt.eval("require('calculatro.uibox')").hover_popups(cell)
    cell.hover(cell)
    lines = [t.split("@")[0] for t in rt.execute(TEXTS)(cell.config.h_popup).values()]
    assert lines[0] == "Cores used" and says in lines
    assert all(line.isascii() for line in lines)


@pytest.mark.parametrize("count", [1, 2, 4, 7, 8, 12, 16, 64])
@pytest.mark.parametrize("gb", [1, 2, 4, 8])
def test_mod_and_app_agree_on_what_auto_uses(lua, count, gb):
    """cores.lua's copy of process.auto_cores, for the popup, on a computer whose cores the game may all use."""
    rt, mod = with_cores(lua, count)
    rt.execute(f"local C = require('calculatro.core'); C.memory_gb = function() return {gb} end")
    assert mod.auto_cores() == process.auto_cores(count, gb * process.GB)


def test_cores_setting_is_read_as_the_mod_starts(lua, tmp_path):
    rt, mod = lua
    (settings_file(tmp_path)).write_text('{"cores": 4}', encoding="utf-8")
    mod.update(1.0)
    assert mod.settings.cores == 4 and mod.settings.memory_gb == 2


def test_face_down_hint_needs_the_setting(lua):
    game = Game(lua)
    game.mod.settings.face_down = False
    down = game.card("8C", "back")
    game.deal([game.card("9S"), down, game.card("7H")], [game.card("8H"), game.card("2D")])
    game.hover(down)
    assert game.hint() is None
    # Turned on while hovering it: the hand's order was watched all along.
    game.mod.settings.face_down = True
    game.frame()
    assert game.hint() is not None
    game.mod.settings.face_down = False
    game.frame()
    assert game.hint() is None


# --- On the file thread -------------------------------------------------------

def test_settings_are_saved_on_the_file_thread(threaded, tmp_path):
    rt, mod = threaded
    mod.write_snapshot()  # starts the thread
    filesystem = rt.eval("love.filesystem")
    real = filesystem.write
    filesystem.write = rt.eval("function() error('write on the game thread') end")
    mod.set_setting("face_down", True)
    filesystem.write = real
    assert not (settings_file(tmp_path)).exists()  # only handed over

    rt.eval("RUN_THREAD")()
    mod.check_worker()
    assert saved(tmp_path) == {"face_down": True, "memory_gb": 2, "cores": 0, "update_check": True}
    # The snapshot handed over with them was written too.
    assert mod.state_id is not None


def test_settings_that_cannot_be_saved_are_reported(threaded, tmp_path):
    rt, mod = threaded
    mod.write_snapshot()
    rt.eval("RUN_THREAD")()
    mod.check_worker()
    real = rt.eval("love.filesystem").write
    rt.eval("love.filesystem").write = rt.eval(
        f"function(name, ...) if name == '{DATA_DIR}/{SETTINGS_FILE}.tmp' then return false, 'locked' end end")
    mod.set_setting("face_down", True)
    rt.eval("RUN_THREAD")()
    mod.check_worker()
    rt.eval("love.filesystem").write = real
    assert mod.settings.face_down  # still on for this session
    assert "could not save the settings: locked" in (data_dir(tmp_path) / LOG_FILE).read_text(encoding="utf-8")


def test_settings_the_thread_never_got_to_are_saved_once_it_stops(threaded, tmp_path):
    rt, mod = threaded
    mod.write_snapshot()
    rt.eval("RUN_THREAD")()
    mod.check_worker()
    mod.set_setting("face_down", True)
    rt.execute("THREAD_RUNNING = false")
    mod.check_worker()
    assert saved(tmp_path)["face_down"] is True and mod.saving is None


def test_settings_the_thread_wrote_are_not_written_again(threaded, tmp_path):
    rt, mod = threaded
    mod.write_snapshot()
    mod.set_setting("face_down", True)
    rt.eval("RUN_THREAD")()
    mod.check_worker()
    assert mod.saving is None
    settings_file(tmp_path).unlink()
    rt.execute("THREAD_RUNNING = false")
    mod.check_worker()
    assert not settings_file(tmp_path).exists()


@pytest.mark.parametrize("on_thread", [True, False])
def test_a_settings_write_cut_short_keeps_the_old_file(threaded, tmp_path, on_thread):
    rt, mod = threaded
    if on_thread:
        mod.write_snapshot()
    else:
        mod.worker = False
    settings_file(tmp_path).write_text('{"update_check": false}', encoding="utf-8")
    rt.execute("""local write = love.filesystem.write
                  love.filesystem.write = function(name, text)
                    if name:find('settings') then write(name, text:sub(1, 5)); return false, 'cut short' end
                    return write(name, text)
                  end""")
    mod.set_setting("face_down", True)
    if on_thread:
        rt.eval("RUN_THREAD")()
        mod.check_worker()
    assert saved(tmp_path) == {"update_check": False}


# "Check for updates": the app puts a newer release on the odds (release.UpdateCheck), and the gear shows it.

def answer_with_release(lua, tmp_path, version="9.9.9"):
    """Answer the mod's latest state as the app does once it has found a newer release."""
    rt, mod = lua
    state = read_state(tmp_path)
    payload = cli.calculate(state, *cli.tracked(state))
    if version is not None:
        payload[overlay.UPDATE] = version
    assert overlay.write(data_dir(tmp_path) / ODDS_FILE, payload)
    mod.update(0.2)


def test_the_snapshot_says_whether_to_check_for_updates(lua, tmp_path):
    rt, mod = lua
    answer(lua, tmp_path)
    assert read_state(tmp_path).update_check  # on by default
    mod.set_setting("update_check", False)
    mod.write_snapshot()
    assert not read_state(tmp_path).update_check


def test_gear_has_a_dot_and_a_popup_while_a_newer_release_is_out(lua, tmp_path):
    rt, mod = lua
    mod.update(1.0)
    answer(lua, tmp_path)
    mod.update(0.2)
    assert "[update]" not in panel_texts(rt)
    answer_with_release(lua, tmp_path)
    texts = panel_texts(rt)
    assert texts[texts.index("[settings]") + 1] == "[update]"
    gear = find(rt, "calculatro_settings")
    rt.execute("UIElement = {hover = function(self) end}")
    rt.eval("require('calculatro.uibox')").hover_popups(gear)
    gear.hover(gear)
    lines = [t.split("@")[0] for t in rt.execute(TEXTS)(gear.config.h_popup).values()]
    assert lines[0] == "Calculatro v9.9.9 is out" and all(line.isascii() for line in lines)
    assert gear.config.button  # still opens the settings

    # It stays until the app stops sending it: once the game runs the updated app, which has nothing newer.
    mod.update(5.0)
    assert "[update]" in panel_texts(rt)
    answer_with_release(lua, tmp_path, None)
    assert "[update]" not in panel_texts(rt)


def test_setting_off_hides_the_dot_at_once(lua, tmp_path):
    rt, mod = lua
    mod.update(1.0)
    answer(lua, tmp_path)
    answer_with_release(lua, tmp_path)
    assert "[update]" in panel_texts(rt)
    mod.set_setting("update_check", False)
    mod.update(0.01)
    assert "[update]" not in panel_texts(rt)


@pytest.mark.parametrize("version", ["9.9", "9.9.9-rc1", "<b>9.9.9", 999])
def test_anything_but_a_version_shows_nothing(lua, tmp_path, version):
    rt, mod = lua
    mod.update(1.0)
    answer(lua, tmp_path)
    answer_with_release(lua, tmp_path, version)
    assert "[update]" not in panel_texts(rt)


def test_settings_page_offers_to_open_the_newer_release(lua, tmp_path):
    rt, mod = lua
    rt.execute("OPENED = {}; love.system.openURL = function(url) OPENED[#OPENED + 1] = url end")
    mod.update(1.0)
    answer(lua, tmp_path)
    answer_with_release(lua, tmp_path, "1.2.3")
    assert click(lua, "calculatro_settings")
    texts = panel_texts(rt)
    assert texts[-4:] == ["Check for updates@light", "On@light", "v1.2.3 is out@gold", "Open@light"]
    assert click(lua, "calculatro_open_release")
    assert list(rt.eval("OPENED").values()) == ["https://github.com/sleeklymauler/Calculatro/releases/latest"]
    assert mod.settings_open  # the page stays

    assert click(lua, "calculatro_setting_update_check")
    assert not mod.settings.update_check
    assert panel_texts(rt)[-2:] == ["Check for updates@light", "Off@light"]
    assert find(rt, "calculatro_open_release") is None
    assert saved(tmp_path)["update_check"] is False
