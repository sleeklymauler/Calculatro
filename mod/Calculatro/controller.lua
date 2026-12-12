---------------------------------------------------------------------------
-- Gamepad support. Balatro already makes every button with `config.button`
-- focusable and clicks what's focused on A, so the panel's buttons need no new
-- UI: what's missing is a way to toggle the panel and to back out of a page.
-- Both use the game controller's registry, the same mechanism the game uses
-- for its own button pips, so this needs neither a Lovely patch nor a global
-- override (see AGENTS.md).
---------------------------------------------------------------------------
local Calculatro = require('calculatro.core')
require('calculatro.editor')  -- Calculatro.act
require('calculatro.panel')   -- Calculatro.in_blind, Calculatro.toggle_panel

-- L1 / LB / L trigger is free while selecting a hand; B only closes one of our
-- pages, and is registered only while a page is open (in a hand it deselects
-- cards, so it must not steal the press otherwise).
Calculatro.controller_binding = { toggle = 'triggerleft', back = 'b' }

function Calculatro.refresh_controller()
    local controller = G and G.CONTROLLER
    local back = not not (Calculatro.editor or Calculatro.settings_open)
    local wanted = Calculatro.in_blind() and (back and Calculatro.controller_binding.back
                                                   or Calculatro.controller_binding.toggle) or nil
    local node = Calculatro.controller_node
    if node and node.button ~= wanted then
        node.REMOVED = true  -- the game drops it from its registry next frame
        node, Calculatro.controller_node = nil, nil
    end
    if not wanted or node then return end
    if not controller or not controller.add_to_registry then return end
    node = { T = { x = 0, y = 0, w = 0, h = 0 }, button = wanted, click = function()
        if back then Calculatro.act({ 'done' }) else Calculatro.toggle_panel() end
    end }
    controller:add_to_registry(node, wanted)
    Calculatro.controller_node = node
end

return Calculatro
