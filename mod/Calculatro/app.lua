local Calculatro = require('calculatro.core')
local files = require('calculatro.files')
local log = require('calculatro.log')

local save_path, windows, wide = files.save_path, files.windows, files.wide
local report, guard = log.report, log.guard

---------------------------------------------------------------------------
-- Starting the app
---------------------------------------------------------------------------
local function holds_mod(folder)
    local toml = love.filesystem.read(folder .. '/lovely.toml')
    return toml and toml:find('name = "calculatro.core"', 1, true)
        and not love.filesystem.getInfo(folder .. '/.lovelyignore')  -- Lovely skips these
end

-- The mod's folder, relative to the save directory, or nil. Lovely loads a mod
-- from a folder of any name but doesn't tell it which, so it's the one holding
-- this mod's lovely.toml. With several copies, Lovely loads them all and there's
-- no telling which is running, so Calculatro is preferred and the player told.
function Calculatro.mod_folder()
    local found = {}
    for _, name in ipairs(love.filesystem.getDirectoryItems('Mods')) do
        if holds_mod('Mods/' .. name) then found[#found + 1] = name end
    end
    if #found == 0 then return end
    table.sort(found)
    if #found > 1 then
        report('copies of the mod', 'more than one copy of the mod in Mods, keep only one: ' .. table.concat(found, ', '))
    end
    for _, name in ipairs(found) do
        if name == 'Calculatro' then return 'Mods/Calculatro' end
    end
    return 'Mods/' .. found[1]
end

-- install_mod.ps1 leaves the Python interpreter to run (the venv's
-- pythonw.exe) in the mod's launch.txt. Without one, a release's own Python
-- (build_release.ps1 puts it and the app in the mod's python folder) is run if
-- it's there. The app exits with the game (by its pid), and on its own if one
-- is already running, so starting it again when it's there does nothing (see
-- `check_app`).
function Calculatro.launch_command(pid)
    local folder = Calculatro.mod_folder()
    if not folder then return end
    local exe
    local text = love.filesystem.read(folder .. '/launch.txt')
    if text then
        exe = text:match('^[^\n]*'):match('^%s*(.-)%s*$')
        if exe == '' then return end
    else
        local python = folder .. '/python/pythonw.exe'
        if not love.filesystem.getInfo(python) then return end
        exe = save_path(python):gsub('/', '\\')
    end
    return exe, '-m calculatro watch --game-pid ' .. string.format('%d', pid)
end

-- Through Windows itself rather than os.execute, whose cmd.exe would flash a
-- console window over the game. Returns true if Windows started it, which
-- says nothing about whether it's still running a moment later.
function Calculatro.launch()
    local ffi = windows()
    if not ffi then return false end  -- not LuaJIT (the tests)
    local exe, params = Calculatro.launch_command(ffi.C.GetCurrentProcessId())
    if not exe then
        error("nothing to start: no launch.txt or python folder found for the mod in Mods (was its zip extracted?)")
    end
    local result = ffi.load('shell32').ShellExecuteW(nil, wide(ffi, 'open'), wide(ffi, exe), wide(ffi, params), nil, 0)
    local code = tonumber(ffi.cast('intptr_t', result))
    if code <= 32 then
        error(string.format('could not start %s (ShellExecuteW error %d)', exe, code))
    end
    return true
end

-- Seconds without an answer before starting the app again, each counted from
-- the last start. Nothing notices it's gone but its silence: ShellExecuteW
-- succeeds even if Python dies straight away, or once it crashes later on.
-- Each start stalls a frame, so it stops after these until the app answers.
local RESTART_AFTER = { 5, 15, 45 }
local FAILED_AFTER = 2  -- restarts before the panel says so, about 20 seconds in
-- The same once it has answered that it's working on it, or has sent some of the
-- odds. A value or a search may take the app 30 seconds, and then some for an
-- estimate, with nothing new to send meanwhile.
local STALLED_AFTER = 90

function Calculatro.start_app()
    Calculatro.app_started = false
    guard('starting the app', function() Calculatro.app_started = Calculatro.launch() end)
    Calculatro.silent_since, Calculatro.heard_at = Calculatro.clock, Calculatro.clock
end

-- Whether the panel should say the app isn't coming: Windows couldn't start it,
-- or it's been started again and again without answering.
function Calculatro.app_failed()
    return not Calculatro.app_started or Calculatro.restarts >= FAILED_AFTER
end

-- Whether the app has said it's working on the latest snapshot, but not sent all
-- its odds. Only while selecting: until then it has no more to say than that.
function Calculatro.app_working()
    return Calculatro.state_id ~= nil and Calculatro.ack_id == Calculatro.state_id
        and Calculatro.answered_id ~= Calculatro.state_id and G.STATE == G.STATES.SELECTING_HAND
end

-- An answer to the latest snapshot means it's running, whoever started it. Once
-- it has nothing left to send, it gets restarts afresh if it stops later. Until
-- then it may have died working on it, and one that every hand kills would
-- otherwise be started again forever. A start Windows refused isn't tried
-- again: a path that's wrong now will still be wrong in 5 seconds.
function Calculatro.check_app()
    local wait, since = RESTART_AFTER[Calculatro.restarts + 1], Calculatro.silent_since
    if Calculatro.state_id and Calculatro.ack_id == Calculatro.state_id then
        Calculatro.app_started, Calculatro.silent_since = true, Calculatro.clock
        if not (Calculatro.app_working() or Calculatro.searching) then
            if Calculatro.answered_id == Calculatro.state_id then Calculatro.restarts = 0 end
            Calculatro.heard_at = Calculatro.clock  -- it owes nothing: what's next is waited for from here
            return
        end
        wait, since = wait and STALLED_AFTER, Calculatro.heard_at
    end
    if not Calculatro.app_started then return end
    if wait and Calculatro.clock - since >= wait then
        Calculatro.restarts = Calculatro.restarts + 1
        Calculatro.start_app()
        if Calculatro.app_started and Calculatro.restarts >= FAILED_AFTER then
            local exe = Calculatro.launch_command(0)
            report('the app answering', string.format('the app is not answering after %d starts of %s',
                                                      Calculatro.restarts + 1, tostring(exe)))
        end
    end
end
