---------------------------------------------------------------------------
-- Playing with a controller. The game's own (G.CONTROLLER) moves a focus
-- between buttons and cards with the d-pad and the left stick, and the panel's
-- buttons are ones it finds. What's here is what it can't do for a panel that's
-- rebuilt as it changes: keep the focus on the same button in the new box, or
-- put it somewhere sensible, and jump between the panel and the hand.
--
-- The focus is only ever moved through Controller:snap_to, which the controller
-- acts on later in the same frame, once the new box's elements are in place.
---------------------------------------------------------------------------
local Calculatro = require('calculatro.core')
local ui_children = require('calculatro.uibox').ui_children

-- The game's controller while the player is using a gamepad, else nil. It's
-- never one with a mouse and keyboard, which have no focus.
function Calculatro.gamepad()
    local controller = G and G.CONTROLLER
    return controller and controller.HID and controller.HID.controller and controller or nil
end

-- Whether the panel shows a gamepad's button icons: while one is used. They have
-- room of their own in the layout, so this rebuilds the panel, which would lose a
-- press under way (its button would be gone before it's released): it
-- only changes between presses.
function Calculatro.show_prompts()
    local controller = G and G.CONTROLLER or {}
    local pressing = controller.is_cursor_down or controller.L_cursor_queue or next(controller.held_buttons or {})
    if not pressing then Calculatro.prompts = Calculatro.gamepad() ~= nil end
    return Calculatro.prompts
end

local function focused(controller)
    return controller.focused and controller.focused.target
end

-- The first element under `e` (in the order they're laid out) that `wanted` accepts.
local function first(e, wanted)
    if wanted(e) then return e end
    for _, child in ipairs(ui_children(e)) do
        local found = first(child, wanted)
        if found then return found end
    end
end

local function by_id(root, id)
    return id and first(root, function(e) return e.config.id == id end)
end

local function is_button(e) return e.config.button == 'calculatro_button' end
-- Cells with a popup take the focus too, to show it (see hover_popups).
local function can_focus(e) return is_button(e) or e.config.force_focus end

-- An element's centre, relative to what the panel hangs on (the deck). From the
-- box's place and the element's in it: its own T only catches up later in the
-- frame (as in anim.lua).
local function centre(e, panel)
    local major, offset = panel.role.major, e.role.offset
    return panel.T.x + offset.x + e.T.w / 2 - major.T.x, panel.T.y + offset.y + e.T.h / 2 - major.T.y
end

-- The focusable element nearest to a place, by the distance the game's
-- controller goes by: for a button that's gone, usually the same one of the
-- row that has taken its row's place.
local function nearest(panel, x, y)
    local best, least
    local function walk(e)
        if can_focus(e) then
            local ex, ey = centre(e, panel)
            local distance = math.abs(ex - x) + math.abs(ey - y)
            if not least or distance < least then best, least = e, distance end
        end
        for _, child in ipairs(ui_children(e)) do walk(child) end
    end
    walk(panel.UIRoot)
    return best
end

-- Where the focus goes on a panel it wasn't on: the first best-discard button
-- on the odds (else their +), and a page's first control, rather than its Done.
local function starting_point(panel)
    local root = panel.UIRoot
    if panel.calculatro_page == 'odds' then
        return first(root, function(e) return is_button(e) and tostring(e.config.id):find('^calculatro_search_') end)
            or first(root, is_button)
    end
    local inset = by_id(root, 'calculatro_inset')
    return inset and first(inset, is_button) or first(root, is_button)
end

local function snap(controller, e)
    -- A button that's inert for now (a search under way, the tab just chosen)
    -- keeps the focus, so it's still there once it works again.
    if not can_focus(e) then e.config.force_focus, e.states.collide.can = true, true end
    controller:snap_to({ node = e })
end

local function live(panel)
    return panel and panel.UIRoot and not panel.REMOVED and panel or nil
end

-- What of `panel` has the focus, to be given to restore_focus once it's been
-- replaced (removing it takes the focus away); nil if none of it has. Nor while the right
-- stick moves a pointer, which should stay where the player put it.
function Calculatro.panel_focus(panel)
    local controller = Calculatro.gamepad()
    local e = live(panel) and controller and not controller.HID.axis_cursor and focused(controller)
    if not e or e.UIBox ~= panel then return nil end
    local x, y = centre(e, panel)
    return { id = e.config.id, page = panel.calculatro_page, x = x, y = y, timer = e.focus_timer }
end

-- The page the focus is on, 'editor' or 'settings', where some of the gamepad's buttons are the
-- panel's (page_button_pressed); nil on the odds or off the panel.
function Calculatro.focused_page()
    local focus = Calculatro.panel_focus(Calculatro.panel)
    return focus and focus.page ~= 'odds' and focus.page or nil
end

-- Has the icons of those buttons under `e` drawn only while they're the panel's. Decided
-- as they're drawn, when the controller has settled the frame's focus: so they don't
-- blink as the page is rebuilt, and nothing is laid out again (they keep their room).
-- The jump button's stays, since it works from anywhere.
function Calculatro.hide_page_prompts(e)
    local binding = e.config.calculatro_prompt
    if binding and binding ~= Calculatro.jump_button then
        local draw_children = e.draw_children
        function e:draw_children(...)
            if Calculatro.focused_page() then return draw_children(self, ...) end
        end
    end
    for _, child in ipairs(ui_children(e)) do Calculatro.hide_page_prompts(child) end
end

-- Puts the focus the last panel had (panel_focus) on the one that replaced it:
-- on the same button, or the nearest if it's gone. Opening a page goes to its
-- first control, and closing it goes back to the button that opened it.
function Calculatro.restore_focus(panel, focus)
    local controller = Calculatro.gamepad()
    if not (focus and controller and live(panel)) then return end
    local page, e = panel.calculatro_page, nil
    if page == focus.page then
        e = by_id(panel.UIRoot, focus.id)
        -- The game flashes the outline of what it has just focused; this isn't new.
        if e then e.focus_timer = focus.timer else e = nearest(panel, focus.x, focus.y) end
    elseif page == 'odds' then
        e = by_id(panel.UIRoot, Calculatro.page_opener)
    else
        Calculatro.page_opener = focus.id
    end
    e = e or starting_point(panel)
    if e then snap(controller, e) end
end

-- Whether a card is in the hand, or is a joker or consumable the player has. One
-- that's gone (played, sold, used) can still name the area it was in.
local function is_held(card)
    for _, area in ipairs({ G.hand or {}, G.jokers or {}, G.consumeables or {} }) do
        for _, held in ipairs(area.cards or {}) do
            if held == card then return true end
        end
    end
    return false
end

-- The focus back to the card it was last on (in the hand, a joker or a consumable), or
-- the hand's first if that's gone.
function Calculatro.focus_card()
    local controller, last = Calculatro.gamepad(), Calculatro.last_card
    local target = last and is_held(last) and last or (G.hand and G.hand.cards or {})[1]
    if controller and target then controller:snap_to({ node = target }) end
end

-- Between the panel and the cards, back to where it last was on each.
function Calculatro.jump_focus()
    local controller, panel = Calculatro.gamepad(), live(Calculatro.panel)
    if not (controller and panel) or (controller.dragging and controller.dragging.target) then return end
    local e = focused(controller)
    if e and e.UIBox == panel then return Calculatro.focus_card() end
    local last = Calculatro.last_focus
    local target = last and last.page == panel.calculatro_page and by_id(panel.UIRoot, last.id)
    target = target and can_focus(target) and target or starting_point(panel)
    if target then snap(controller, target) end
end

-- The game's controller only moves the focus to what's within 45 degrees of
-- the direction pressed (Controller:update_focus), so from a row's buttons,
-- up wouldn't reach the + and the gear at the far end of the title row. With
-- focus_args.nav = 'wide' it goes up or down to anything above or below, but
-- also to either side, whichever is pressed, within the row. So the buttons
-- in other rows than `from`, the focused element, are made wide, and the rest
-- (all of them with nothing on the panel focused) aren't.
--
-- It goes to the nearest of those, which can be past a shorter row: from the queen, king and
-- ace, Special is nearer than the suits. So from a numbered row (config.calculatro_step,
-- the card builder's), the numbered ones past the next each way that has
-- something to focus can't be focused at all (type = 'none').
local function guide(panel, from)
    local list, own = {}, nil
    local function walk(e, step)
        step = e.config.calculatro_step or step
        if can_focus(e) then list[#list + 1] = { e = e, step = step } end
        if e == from then own = step end
        for _, child in ipairs(ui_children(e)) do walk(child, step) end
    end
    walk(panel.UIRoot)
    local above, below = -math.huge, math.huge
    for _, item in ipairs(list) do
        local step = own and item.step
        if step and step < own then above = math.max(above, step) end
        if step and step > own then below = math.min(below, step) end
    end
    for _, item in ipairs(list) do
        local e, step = item.e, own and item.step
        local dy = from and math.abs(e.T.y + e.T.h / 2 - from.T.y - from.T.h / 2) or 0
        if step and (step < above or step > below) then
            e.config.focus_args = { type = 'none' }
        else
            e.config.focus_args = dy > math.max(0.1, e.T.h / 2) and { nav = 'wide' } or nil
        end
    end
    panel.calculatro_guided = from
end

-- Whether nothing on the panel that takes the focus is in a row above `from`.
local function in_top_row(panel, from)
    local _, from_y = centre(from, panel)
    return not first(panel.UIRoot, function(e)
        if not can_focus(e) then return false end
        local _, y = centre(e, panel)
        return from_y - y > math.max(0.1, e.T.h / 2, from.T.h / 2)
    end)
end

-- The joker or consumable nearest to `from`, of those the controller can focus
-- and that are clear above it: beside it, a wide one could be reached by left and right too.
local function nearest_card_above(controller, from)
    local x, y = from.T.x + from.T.w / 2, from.T.y + from.T.h / 2
    local best, least
    for _, area in ipairs({ G.jokers or {}, G.consumeables or {} }) do
        for _, card in ipairs(area.cards or {}) do
            if controller:is_node_focusable(card) then
                local dx, dy = card.T.x + card.T.w / 2 - x, y - card.T.y - card.T.h / 2
                local distance = math.abs(dx) + math.abs(dy)
                if dy > card.T.h / 2 and (not least or distance < least) then best, least = card, distance end
            end
        end
    end
    return best
end

-- Up from the panel's top row goes on to the jokers and consumables, which are
-- often too far to the side for the 45 degrees: the nearest is made wide, only while
-- the focus is on that row. So up from the hand still goes where the game sends it.
local WIDE_CARD = { nav = 'wide' }
local function guide_to_cards(controller, panel, from)
    local card = from and in_top_row(panel, from) and nearest_card_above(controller, from) or nil
    local last = Calculatro.wide_card
    if last and last ~= card and last.config and last.config.focus_args == WIDE_CARD then
        last.config.focus_args = nil
    end
    if card and not card.config.focus_args then card.config.focus_args = WIDE_CARD end
    Calculatro.wide_card = card
end

-- Follows the focus: remembers where it is, for jump_focus, and prepares the
-- panel's buttons and the jokers for where it can go from there. Run every frame.
function Calculatro.track_focus()
    local controller, panel = Calculatro.gamepad(), live(Calculatro.panel)
    local e = controller and focused(controller) or nil
    local on_panel = e and panel and e.UIBox == panel and e or nil
    if panel and panel.calculatro_guided ~= on_panel then guide(panel, on_panel) end
    guide_to_cards(controller, panel, on_panel)
    if on_panel then
        Calculatro.last_focus = { page = panel.calculatro_page, id = e.config.id }
    elseif e and is_held(e) then
        Calculatro.last_card = e
    end
end
