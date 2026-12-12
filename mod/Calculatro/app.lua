local Calculatro = require('calculatro.core')
local files = require('calculatro.files')
local log = require('calculatro.log')

local save_path, ffi, wide, platform = files.save_path, files.ffi, files.wide, files.platform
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

-- The install script leaves the Python interpreter to run (the venv's pythonw.exe
-- on Windows, bin/python on macOS) in the mod's launch.txt. Without one, a
-- release's own Python (the build script puts it and the app in the mod's python
-- folder) is run if it's there. The app exits with the game (by its pid), and on
-- its own if one is already running, so starting it again when it's there does
-- nothing (see `check_app`).
function Calculatro.launch_command(pid)
    local folder = Calculatro.mod_folder()
    if not folder then return end
    local exe
    local text = love.filesystem.read(folder .. '/launch.txt')
    if text then
        exe = text:match('^[^\n]*'):match('^%s*(.-)%s*$')
        if exe == '' then return end
    else
        local windows = platform() == 'Windows'
        local own, other = windows and 'python/pythonw.exe' or 'python/bin/python3',
                           windows and 'python/bin/python3' or 'python/pythonw.exe'
        local python = folder .. '/' .. own
        if not love.filesystem.getInfo(python) then
            python = folder .. '/' .. other
            if not love.filesystem.getInfo(python) then return end
        end
        exe = save_path(python)
        if windows then exe = exe:gsub('/', '\\') end
    end
    return exe, '-m calculatro watch --game-pid ' .. string.format('%d', pid)
end

-- Starts the app without a console: ShellExecuteW on Windows (cmd.exe would
-- flash a window over the game), posix_spawn on macOS, where the app must also
-- be detached from the Terminal the game was started from. Returns true if the
-- OS started it, which says nothing about whether it's still running later.
function Calculatro.launch()
    local f = ffi()
    if not f then return false end  -- not LuaJIT (the tests)
    local pid = f.os == 'Windows' and f.C.GetCurrentProcessId() or f.C.getpid()
    local exe, params = Calculatro.launch_command(pid)
    if not exe then
        error("nothing to start: no launch.txt or python folder found for the mod in Mods (was its zip extracted?)")
    end
    if f.os == 'Windows' then
        local result = f.load('shell32').ShellExecuteW(nil, wide(f, 'open'), wide(f, exe), wide(f, params), nil, 0)
        local code = tonumber(f.cast('intptr_t', result))
        if code <= 32 then
            error(string.format('could not start %s (ShellExecuteW error %d)', exe, code))
        end
        return true
    end
    -- Opaque spawn structures: a generously sized, aligned buffer is enough,
    -- and the functions only access it through their C definitions.
    local actions, attr = f.new('uint64_t[64]'), f.new('uint64_t[64]')
    if f.C.posix_spawn_file_actions_init(actions) ~= 0 then error('posix_spawn_file_actions_init failed') end
    for _, fd in ipairs({ 0, 1, 2 }) do
        local code = f.C.posix_spawn_file_actions_addopen(actions, fd, '/dev/null', 2, 0)
        if code ~= 0 then error(string.format('posix_spawn_file_actions_addopen error %d', code)) end
    end
    if f.C.posix_spawnattr_init(attr) ~= 0 then error('posix_spawnattr_init failed') end
    -- 0x02 is POSIX_SPAWN_SETPGROUP; group 0 makes the child its own group leader.
    if f.C.posix_spawnattr_setpgroup(attr, 0) ~= 0 then error('posix_spawnattr_setpgroup failed') end
    if f.C.posix_spawnattr_setflags(attr, 0x02) ~= 0 then error('posix_spawnattr_setflags failed') end
    local args, count = { exe }, 0
    for word in params:gmatch('%S+') do count = count + 1; args[count + 1] = word end
    local argv = f.new('char *[' .. (count + 2) .. ']')
    for i, word in ipairs(args) do argv[i - 1] = f.cast('char *', word) end
    local child = f.new('int[1]')
    local code = f.C.posix_spawn(child, exe, actions, attr, argv, nil)
    if code ~= 0 then error(string.format('could not start %s (posix_spawn error %d)', exe, code)) end
    return true
end

-- Seconds without an answer before starting the app again, each counted from
-- the last start. Nothing notices it's gone but its silence: ShellExecuteW
-- succeeds even if Python dies straight away, or once it crashes later on.
-- Each start stalls a frame, so it stops after these until the app answers.
local RESTART_AFTER = { 5, 15, 45 }
local FAILED_AFTER = 2  -- restarts before the panel says so, about 20 seconds in

function Calculatro.start_app()
    Calculatro.app_started = false
    guard('starting the app', function() Calculatro.app_started = Calculatro.launch() end)
    Calculatro.silent_since = Calculatro.clock
end

-- Whether the panel should say the app isn't coming: Windows couldn't start it,
-- or it's been started again and again without answering.
function Calculatro.app_failed()
    return not Calculatro.app_started or Calculatro.restarts >= FAILED_AFTER
end

-- An answer to the latest snapshot means it's running, whoever started it, and
-- it gets restarts afresh if it stops later. A start Windows refused isn't
-- tried again: a path that's wrong now will still be wrong in 5 seconds.
function Calculatro.check_app()
    if Calculatro.state_id and Calculatro.ack_id == Calculatro.state_id then
        Calculatro.app_started, Calculatro.restarts, Calculatro.silent_since = true, 0, Calculatro.clock
        return
    end
    if not Calculatro.app_started then return end
    local wait = RESTART_AFTER[Calculatro.restarts + 1]
    if wait and Calculatro.clock - Calculatro.silent_since >= wait then
        Calculatro.restarts = Calculatro.restarts + 1
        Calculatro.start_app()
        if Calculatro.app_started and Calculatro.restarts >= FAILED_AFTER then
            local exe = Calculatro.launch_command(0)
            report('the app answering', string.format('the app is not answering after %d starts of %s',
                                                      Calculatro.restarts + 1, tostring(exe)))
        end
    end
end
