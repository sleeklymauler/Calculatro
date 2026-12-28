-- Calculatro: exports live Balatro game state to a file in the save directory
-- (%AppData%\Balatro, in the folder core.lua's data_dir names) for the Python
-- companion app, and shows the odds it writes back in a panel above the deck.

-- This module is what the game's hooks call (see lovely.toml). The rest are its
-- parts, each requiring the ones it needs: core (shared table), json, tracked,
-- builder, snapshot, search, worker, files, log, app, widgets, uibox, anim, controller, odds, editor,
-- memory, cores, settings, panel, observe, hint. Every one must be registered in lovely.toml, under calculatro.<name>:
-- other mods share package.preload, and some of them have a json too.

local Calculatro = require('calculatro.core')
local guard = require('calculatro.log').guard
require('calculatro.files')
require('calculatro.search')
require('calculatro.app')
require('calculatro.settings')
require('calculatro.panel')
require('calculatro.observe')
require('calculatro.hint')

function Calculatro.update(dt)
    dt = dt or 0
    if not Calculatro.launched then
        Calculatro.launched = true
        guard('data folder', Calculatro.create_data_dir)  -- before the app starts
        guard('settings', Calculatro.load_settings)  -- before the file thread starts
        Calculatro.start_app()
    end
    Calculatro.clock = Calculatro.clock + dt
    Calculatro.elapsed = Calculatro.elapsed + dt
    Calculatro.odds_elapsed = Calculatro.odds_elapsed + dt
    guard('round', Calculatro.check_round)
    guard('hand order', Calculatro.track_hand)  -- every frame: snapshots' throttle would miss events
    guard('search', Calculatro.check_search)  -- before the snapshot, which sends its request
    guard('file thread', Calculatro.check_worker)
    if Calculatro.elapsed >= Calculatro.interval then
        Calculatro.elapsed = 0
        guard('snapshot', Calculatro.write_snapshot)
        guard('unseen pool check', Calculatro.check_unseen)
    end
    if Calculatro.odds_elapsed >= Calculatro.odds_interval then
        Calculatro.odds_elapsed = 0
        guard('reading odds', Calculatro.read_odds)
    end
    guard('checking on the app', Calculatro.check_app)
    guard('gamepad', Calculatro.check_gamepad)  -- before the panel, which it may show or hide
    guard('panel', Calculatro.refresh_panel)
    guard('hint', Calculatro.refresh_hint)
end

function Calculatro.key_press(key)
    guard('hotkey', Calculatro.key_pressed, key)
end

return Calculatro
