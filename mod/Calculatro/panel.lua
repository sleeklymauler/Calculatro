---------------------------------------------------------------------------
-- The panel: its place above the deck, and what's in it: the odds, the target
-- editor or the settings, rebuilt or updated in place as they change.
---------------------------------------------------------------------------
local Calculatro = require('calculatro.core')
local json = require('calculatro.json')
local uibox = require('calculatro.uibox')
local without_sprites = require('calculatro.widgets').without_sprites
local guard = require('calculatro.log').guard
require('calculatro.odds')
require('calculatro.editor')
require('calculatro.settings')
require('calculatro.anim')
require('calculatro.controller')

local array, encode = json.array, json.encode
local deepen_shadows, strike_through, bounce_text = uibox.deepen_shadows, uibox.strike_through, uibox.bounce_text
local steady_buttons, hover_popups = uibox.steady_buttons, uibox.hover_popups
local register_once, remove_box = uibox.register_once, uibox.remove_box

-- Only while playing a blind: not in the shop, blind select, booster packs,
-- round results, or with a menu (run info, deck view, options) open. Also
-- not while a played hand is scored: the played cards reach the panel.
function Calculatro.in_blind()
    if not (G and G.STAGES and G.STATES and G.STAGE == G.STAGES.RUN and G.deck and G.hand) then
        return false
    end
    if G.OVERLAY_MENU then return false end
    local S, state = G.STATES, G.STATE
    if state == S.PLAY_TAROT then state = G.TAROT_INTERRUPT end  -- using a consumable
    return state == S.SELECTING_HAND or state == S.DRAW_TO_HAND
end

-- How far above the deck's top the panel sits. The panel is wider than the
-- gap between the hand and the screen edge, so it has to clear the hand's
-- cards: while selecting, CardArea:move slides the hand 1.9 above its resting
-- place (level with the deck), and align_cards draws cards up to 0.2 above
-- their slot, highlighted ones another HIGHLIGHT_H higher.
function Calculatro.panel_lift()
    return 1.9 + 0.2 + (G.HIGHLIGHT_H or 0) + 0.1
end

-- The tallest the panel can be: from its bottom (see panel_lift) up to just
-- under the consumables' card count label ("0/2"). The label is the bottom
-- row of the area's own UIBox (CardArea:draw), centred on the area, so it
-- hangs below it; before that box exists, allow a generous estimate.
-- The label's row has 0.03 padding under its text, which the panel may
-- use: in game that's what lets columns of 6 rows fit.
-- nil if there's no consumable area to avoid.
local LABEL_MARGIN, LABEL_ESTIMATE = -0.03, 0.6
function Calculatro.max_panel_height()
    local area = G.consumeables
    if not (area and area.T) then return nil end
    local label = area.children and area.children.area_uibox
    local top = area.T.y + area.T.h + LABEL_ESTIMATE
    if label and label.T and not label.REMOVED then
        top = label.T.y + label.T.h + LABEL_MARGIN
    end
    return G.deck.T.y - Calculatro.panel_lift() - top
end

-- The panel collides (can_collide) for its buttons. They need a box that
-- isn't replaced while they're used, so it's only rebuilt when what it shows
-- changes, the editor only by its own buttons, and the settings by theirs or
-- when a newer release is found or goes away.
local function build_panel(definition)
    local panel = UIBox{
        definition = definition,
        config = { align = 'tm', offset = { x = 0, y = -Calculatro.panel_lift() }, major = G.deck, bond = 'Strong', can_collide = true },
    }
    register_once()
    -- 'tm' centres it above the deck; shift it to line up with the deck's
    -- right edge, so extra columns grow leftwards over the empty play area.
    panel.alignment.offset.x = (G.deck.T.w - panel.T.w) / 2
    panel:align_to_major()
    panel:hard_set_VT()
    if panel.UIRoot then
        deepen_shadows(panel.UIRoot)
        strike_through(panel.UIRoot)
        bounce_text(panel.UIRoot)  -- last: it draws in place of the others when bouncing
        steady_buttons(panel.UIRoot)
        hover_popups(panel.UIRoot)
        Calculatro.hide_page_prompts(panel.UIRoot)
    end
    return panel
end

-- What of the odds panel's model changes its layout: everything but the
-- odds values (their text and colour), whether they're stale, the title
-- row's message, and what a value's popup says, which refresh_panel updates
-- in place. Whether a target hand has a Discard value (`has_discard`) is
-- layout: its arrow comes and goes with it. So is whether a value has a
-- popup (an approximation, a value given up on), the search's popup and a
-- newer release (the gear's dot and its popup), which are on the cells.
local VALUE_FIELDS = { keep = true, discard = true, trend = true, keep_stale = true, discard_stale = true }
local POPUP_FIELDS = { keep_popup = true, discard_popup = true }
local function layout_key(model)
    local function rows(list)
        local out = array()
        for i, r in ipairs(list) do
            local copy = {}
            for k, v in pairs(r) do
                if POPUP_FIELDS[k] then
                    copy[k] = true
                elseif not VALUE_FIELDS[k] then
                    copy[k] = v
                end
            end
            out[i] = copy
        end
        return out
    end
    local empty = #model.targets == 0 and #model.cards == 0
    return encode({ targets = rows(model.targets), cards = rows(model.cards), can_add = model.can_add,
                    message = empty and model.message or nil, message_popup = model.message_popup,
                    gamepad = model.gamepad,  -- its buttons' icons
                    update = model.update })  -- the gear's dot and popup
end

-- The value nodes' configs in a definition, by id (config.calculatro_value),
-- and in `cells` those of their cells with a popup (config.calculatro_popup_of),
-- by the same id. A box's elements share their definition's configs.
local function values_of(node, out, cells)
    out, cells = out or {}, cells or {}
    local config = node.config
    if config and config.calculatro_value then out[config.calculatro_value] = config end
    if config and config.calculatro_popup_of then cells[config.calculatro_popup_of] = config end
    for _, child in ipairs(node.nodes or {}) do values_of(child, out, cells) end
    return out, cells
end

-- Puts the values of `definition` (the panel's layout) into the panel:
-- their text and colour, laying the box out again if any text changed, and
-- their popups (hover_popups reads a cell's when it's hovered). Laying it
-- out again doesn't register its elements again (see register_once), unlike
-- building it.
local function update_values(panel, definition)
    local live, changed = panel.calculatro_values, false
    local values, cells = values_of(definition)
    for id, config in pairs(values) do
        local now = live[id]
        if now then
            if now.text ~= config.text then
                now.text, changed = config.text, true
            end
            now.colour, now.calculatro_bounce = config.colour, config.calculatro_bounce
        end
    end
    for id, config in pairs(cells) do
        local now = panel.calculatro_cells[id]
        if now then now.calculatro_popup = config.calculatro_popup end
    end
    if changed and panel.recalculate then panel:recalculate() end
end

-- How many rows per column the panel fitted with, by layout and room:
-- trying out a layout means building a box for it.
Calculatro.fits, Calculatro.fit_count = {}, 0
local MAX_FITS = 64

local function build_odds(model, layout, max_h)
    local fit_key = layout .. '@' .. string.format('%.3f', max_h or -1)
    local per = Calculatro.fits[fit_key] or math.max(1, Calculatro.row_count(model))
    local definition = Calculatro.definition(model, per)
    local panel = build_panel(definition)
    while max_h and panel.T.h > max_h and per > 1
            and Calculatro.column_count(model, per - 1) <= Calculatro.max_columns do
        remove_box(panel)
        per = per - 1
        definition = Calculatro.definition(model, per)
        panel = build_panel(definition)
    end
    if not Calculatro.fits[fit_key] then
        if Calculatro.fit_count >= MAX_FITS then Calculatro.fits, Calculatro.fit_count = {}, 0 end
        Calculatro.fits[fit_key], Calculatro.fit_count = per, Calculatro.fit_count + 1
    end
    panel.calculatro_values, panel.calculatro_cells = values_of(definition)
    panel.calculatro_per = per
    return panel
end

-- The editor or the settings. Too tall to fit under the consumables at the
-- odds' place, the editor grows downwards instead, into the room kept for
-- raised cards: there's no need to select cards while choosing what to track.
local function build_page(definition)
    local panel = build_panel(definition)
    local max_h = Calculatro.max_panel_height()
    if max_h and panel.T.h > max_h then
        panel.alignment.offset.y = panel.alignment.offset.y + panel.T.h - max_h
        panel:align_to_major()
        panel:hard_set_VT()
    end
    return panel
end

-- The editor and the settings stay open while the panel is hidden for a while
-- (a menu such as View Deck, a played hand being scored), and close once the
-- blind they were opened in is over: in another round (G.GAME.round counts the
-- blinds played) or another run. Hiding the panel closes them too (toggle).
local function close_pages_after_the_blind()
    local game = G and G.GAME
    local round = game and game.round
    if game == Calculatro.page_game and round == Calculatro.page_round then return end
    Calculatro.editor, Calculatro.settings_open = nil, nil
    Calculatro.page_game, Calculatro.page_round = game, round
end

-- Rebuilds the panel when its layout changes, and only updates its values
-- when they're all that changed (most often, the odds); removes it outside
-- blinds. The odds fill each column with as many rows
-- as keep it clear of the consumables before starting the next; a box's
-- size is only known once it's built, so it tries each section in one
-- column, then one fewer row per column, and so on (remembered in
-- Calculatro.fits).
function Calculatro.refresh_panel()
    if G.FUNCS then G.FUNCS.calculatro_button = Calculatro.button_pressed end
    close_pages_after_the_blind()
    local shown = Calculatro.visible and Calculatro.in_blind()
    local model
    if shown then
        model = (Calculatro.editor and Calculatro.editor_model())
             or (Calculatro.settings_open and Calculatro.settings_model())
             or Calculatro.panel_model()
        model.gamepad = Calculatro.show_prompts() or nil
    end
    local page = model and (model.editor or model.settings)  -- rebuilt by its own buttons (settings also by a newer release)
    local key = model and encode(model)
    local panel = Calculatro.panel
    if panel and panel.REMOVED then panel = nil end  -- the game removes it with the run
    local same_place = panel and Calculatro.panel_major == G.deck
    if same_place and key == Calculatro.panel_key then return end  -- most frames
    local layout = model and not page and layout_key(model) or key
    if same_place and layout == Calculatro.panel_layout and not page then
        update_values(panel, without_sprites(Calculatro.definition, model, panel.calculatro_per))
        Calculatro.panel_key = key
        return
    end
    -- The new panel animates from where this one is drawn, and takes over a controller's focus.
    local from = panel and panel.UIRoot and same_place and Calculatro.drawn_layout(panel, Calculatro.clock) or nil
    local focus = Calculatro.panel_focus(panel)
    if panel then remove_box(panel) end
    Calculatro.panel, Calculatro.panel_key, Calculatro.panel_layout, Calculatro.panel_major = nil, nil, nil, nil
    if not model then
        if focus and not Calculatro.visible then Calculatro.focus_card() end  -- hidden by the player
        return
    end

    if model.editor then
        panel = build_page(Calculatro.editor_definition(model))
    elseif model.settings then
        panel = build_page(Calculatro.settings_definition(model))
    else
        panel = build_odds(model, layout, Calculatro.max_panel_height())
    end
    panel.calculatro_page = (model.editor and 'editor') or (model.settings and 'settings') or 'odds'
    panel.calculatro_list_page = model.page  -- of the editor's tracked card queries
    Calculatro.animate(panel, from)
    Calculatro.restore_focus(panel, focus)
    Calculatro.panel, Calculatro.panel_key, Calculatro.panel_layout, Calculatro.panel_major = panel, key, layout, G.deck
end

-- Shows or hides the panel.
local function toggle()
    if not Calculatro.in_blind() or (G.CONTROLLER and G.CONTROLLER.text_input_hook) then return end
    Calculatro.visible = not Calculatro.visible
    if not Calculatro.visible then Calculatro.editor, Calculatro.settings_open = nil, nil end
end

function Calculatro.key_pressed(key)
    if key == Calculatro.toggle_key then toggle() end
end

-- B is Done on the editor and the settings, and the bumpers switch the editor's tabs, only
-- while the focus is on them. Elsewhere they're the game's: B unselects the hand's
-- cards, and the bumpers sell and use a joker or consumable that's focused or
-- selected. A selected one keeps them with the focus on the panel too, so a press used here
-- is taken from the controller's list, or it would sell the card as well. (Bound in the game's
-- registry, as its own Back buttons are, they'd be the panel's wherever the focus is.)
local function page_button_pressed(pressed)
    local page = Calculatro.focused_page()
    if not page then return end
    if pressed[Calculatro.done_button] then
        pressed[Calculatro.done_button] = nil
        return Calculatro.act({ 'done' })
    end
    if page ~= 'editor' then return end
    for name, binding in pairs(Calculatro.tab_buttons) do
        if pressed[binding] then
            pressed[binding] = nil
            -- For the frame after Done, the page is still there but its editor isn't.
            local editor = Calculatro.editor
            if editor and editor.tab ~= name then Calculatro.act({ 'tab', name }) end
        end
    end
end

-- A gamepad's own hotkeys, on the two buttons the game leaves unused. Run every frame:
-- the presses since the last one are in pressed_buttons, which the game's
-- controller goes through and empties later in the frame, so each is seen
-- once and no hook of the controller is needed. Ignored while the game
-- ignores buttons too (Controller:button_press_update).
function Calculatro.check_gamepad()
    Calculatro.track_focus()  -- without a gamepad too, to undo what it set up for one
    local controller = Calculatro.gamepad()
    if not controller then return end
    local pressed, locks = controller.pressed_buttons or {}, controller.locks or {}
    if controller.locked or locks.frame or G.screenwipe then return end
    if pressed[Calculatro.toggle_button] then
        toggle()
    elseif pressed[Calculatro.jump_button] and Calculatro.in_blind() then
        Calculatro.jump_focus()
    else
        page_button_pressed(pressed)
    end
end

-- G.FUNCS.calculatro_button, run by the panel's buttons (see `button`).
function Calculatro.button_pressed(e)
    guard('button', Calculatro.act, e.config.calculatro_action)
end
