local Calculatro = require('calculatro.core')

---------------------------------------------------------------------------
-- What's tracked
---------------------------------------------------------------------------

-- The poker hands, in the game's order, and shorter names where the full
-- ones are too long for the panel.
local HANDS = { 'Pair', 'Two Pair', 'Three of a Kind', 'Straight', 'Flush', 'Full House',
                'Four of a Kind', 'Straight Flush', 'Five of a Kind', 'Flush House', 'Flush Five' }
local IS_HAND = {}
for _, h in ipairs(HANDS) do IS_HAND[h] = true end
local SHORT_NAMES = { ['Three of a Kind'] = 'Trips', ['Four of a Kind'] = 'Quads',
                      ['Five of a Kind'] = '5 of a Kind', ['Straight Flush'] = 'Str. Flush' }

-- The run's targets: hands (names from HANDS, in that order) and card
-- queries ({query = text for cards.parse_query, label = what the panel
-- shows}). They're kept on G.GAME, so the game saves them with the run and a
-- new run starts without any (save_targets has it saved again when they
-- change). The snapshot sends the names and queries to the app, which keys
-- its odds by them. Hands no longer offered (Royal Flush, in runs saved by
-- older versions) are dropped.
function Calculatro.tracked()
    G.GAME.calculatro = G.GAME.calculatro or {}
    local t = G.GAME.calculatro
    t.hands, t.cards = t.hands or {}, t.cards or {}
    for _, h in ipairs(t.hands) do
        if not IS_HAND[h] then
            local hands = {}
            for _, k in ipairs(t.hands) do if IS_HAND[k] then hands[#hands + 1] = k end end
            t.hands = hands
            break
        end
    end
    return t
end

-- The panel fits at most `max_columns` columns (a 4th reaches the HUD
-- sidebar) of ROWS_PER_COLUMN rows under the consumables; target hands, with
-- "Any target" above several, and card queries fill columns of their own.
-- Nothing more can be tracked than fits. Keep in step with
-- overlay.columns_needed.
local ROWS_PER_COLUMN = 6
Calculatro.max_columns = 3

function Calculatro.columns_needed(hands, cards)
    local hand_rows = hands + (hands > 1 and 1 or 0)
    return math.ceil(hand_rows / ROWS_PER_COLUMN) + math.ceil(cards / ROWS_PER_COLUMN)
end

function Calculatro.can_add_hand()
    local t = Calculatro.tracked()
    return Calculatro.columns_needed(#t.hands + 1, #t.cards) <= Calculatro.max_columns
end

function Calculatro.can_add_card()
    local t = Calculatro.tracked()
    return Calculatro.columns_needed(#t.hands, #t.cards + 1) <= Calculatro.max_columns
end

local function set_of(list, field)
    local set = {}
    for _, v in ipairs(list) do set[field and v[field] or v] = true end
    return set
end

local function copy(value)
    if type(value) ~= 'table' then return value end
    local out = {}
    for k, v in pairs(value) do out[k] = copy(v) end
    return out
end

-- Has the game write its last save of the run again, with the targets as they are now: it
-- saves as each hand starts, and not on quitting, so targets edited since would be lost by
-- quitting before the hand is played or discarded from. Only the targets change in it
-- (G.ARGS.save_run, save_run's copy of the run), so continuing still goes back to the start of
-- the hand. The game's own loop writes it (FILE_HANDLER): soon, or at once on pausing.
-- Only once the hand's own save has been made (STATE_COMPLETE): until then there's one to
-- come, with the targets in it, and the last may be another run's.
local function save_targets()
    local saved, handler = G.ARGS and G.ARGS.save_run, G.FILE_HANDLER
    if not (saved and saved.GAME and handler) or G.F_NO_SAVING then return end
    if not (G.STAGE == G.STAGES.RUN and G.STATE == G.STATES.SELECTING_HAND and G.STATE_COMPLETE) then return end
    local now, last = G.GAME.pseudorandom, saved.GAME.pseudorandom
    if not (now and last and now.seed == last.seed) then return end
    saved.GAME.calculatro = copy(G.GAME.calculatro)
    handler.run, handler.update_queued = true, true
end

function Calculatro.toggle_hand(name)
    local t = Calculatro.tracked()
    local on = set_of(t.hands)
    if on[name] then
        on[name] = nil
    elseif Calculatro.can_add_hand() then
        on[name] = true
    end
    local hands = {}
    for _, h in ipairs(HANDS) do if on[h] then hands[#hands + 1] = h end end
    t.hands = hands
    save_targets()
end

function Calculatro.remove_hand(name)
    local hands = Calculatro.tracked().hands
    for i, h in ipairs(hands) do
        if h == name then table.remove(hands, i); save_targets(); return end
    end
end

-- Adds a card query unless it's already tracked or wouldn't fit; returns
-- whether it did. `about` (optional) explains it in its popup.
function Calculatro.add_card(query, label, about)
    local cards = Calculatro.tracked().cards
    if set_of(cards, 'query')[query] or not Calculatro.can_add_card() then return false end
    cards[#cards + 1] = { query = query, label = label, about = about }
    save_targets()
    return true
end

-- Puts a card query in the place of a tracked one, `old`, unless it's
-- tracked already; returns whether it did.
function Calculatro.replace_card(old, query, label, about)
    local cards = Calculatro.tracked().cards
    if query ~= old and set_of(cards, 'query')[query] then return false end
    for i, c in ipairs(cards) do
        if c.query == old then
            cards[i] = { query = query, label = label, about = about }
            save_targets()
            return true
        end
    end
    return false
end

function Calculatro.remove_card(query)
    local cards = Calculatro.tracked().cards
    for i, c in ipairs(cards) do
        if c.query == query then table.remove(cards, i); save_targets(); return end
    end
end

return { HANDS = HANDS, SHORT_NAMES = SHORT_NAMES, set_of = set_of }
