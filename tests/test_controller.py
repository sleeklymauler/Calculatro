"""Playing with a controller: the gamepad's hotkeys, and the focus on a panel that's rebuilt as it changes.

The mock of the game's controller has only what the mod uses of it. Its focus is moved by hand, or by the
`snap_to` the mod asks for, which the game's acts on later in the same frame.
"""

import pytest

from mocked_game import MOD_DIR
from panel_driver import click, panel_texts, track

# Elements like the game's, made from a definition: each a child of its parent's, with a place in the box
# (role.offset) and in the room (T). Cells go left to right and rows top to bottom, which is all the focus needs.
BUILT = r"""
local mock = UIBox
function UIBox(args)
  local box = mock(args)
  box.role = {major = G.deck}
  box.T.x, box.T.y = 10, 3
  local function build(node, x, y)
    local e = {UIT = node.n, config = node.config or {}, children = {}, UIBox = box,
               states = {collide = {can = false}, visible = true},
               draw_children = function(self) DRAWN[#DRAWN + 1] = self.config.calculatro_prompt end}
    local w, h = 0, 0
    for _, child in ipairs(node.nodes or {}) do
      local built
      if child.n == 'R' then built = build(child, x, y + h) else built = build(child, x + w, y) end
      e.children[#e.children + 1] = built
      if child.n == 'R' then w, h = math.max(w, built.T.w), h + built.T.h
      else w, h = w + built.T.w, math.max(h, built.T.h) end
    end
    w, h = math.max(w, e.config.minw or e.config.w or 0.1), math.max(h, e.config.minh or 0.25)
    e.role = {offset = {x = x, y = y}}
    e.T = {x = box.T.x + x, y = box.T.y + y, w = w, h = h}
    return e
  end
  local height = box.T.h
  box.UIRoot = build(args.definition, 0, 0)
  box.T.h = height  -- what the mod fits its columns by, as in the other tests
  return box
end
G.deck.T.x = 16
PROMPT_SPRITES = 0
DRAWN = {}  -- the icons whose contents have been drawn
function create_button_binding_pip(args)  -- the game's
  PROMPT_SPRITES = PROMPT_SPRITES + 1
  local sprite = Sprite(0, 0, args.scale, args.scale, 'gamepad_ui', {x = 16, y = 0})
  return {n = 'ROOT', config = {}, nodes = {{n = 'O', config = {object = sprite}}}}
end
G.SETTINGS.reduced_motion = true  -- nothing here is drawn
UIElement = {click = function() end, hover = function() end}
G.CONTROLLER = {
  HID = {controller = true, dpad = true}, locks = {}, pressed_buttons = {}, focused = {}, dragging = {},
  is_node_focusable = function(self, node) return not node.created_on_pause end,
  snap_to = function(self, args) SNAPS = (SNAPS or 0) + 1; self.focused.target = args.node end,
}
function ELEMENT(id)
  local function walk(e)
    if e.config.id == id then return e end
    for _, c in ipairs(e.children) do local found = walk(c); if found then return found end end
  end
  return walk(BOXES[#BOXES].UIRoot)
end
for _, c in ipairs(G.hand.cards) do c.area = G.hand end
"""


@pytest.fixture
def pad(lua):
    """The mod with a gamepad in use, a panel with rows of both kinds, and the focus on the hand's second card."""
    rt, mod = lua
    rt.execute(BUILT)
    track(lua, ("pair", "trips"), ("at least 1 king", "at least 1 ace"))
    mod.update(1.0)
    rt.execute("G.CONTROLLER.focused.target = G.hand.cards[2]")
    mod.update(0.01)
    return rt, mod


def press(pad, button: str) -> None:
    """A button pressed since the last frame, then the controller emptying its list, as the game's does."""
    rt, mod = pad
    rt.eval("G.CONTROLLER.pressed_buttons")[button] = True
    mod.update(0.01)
    rt.execute("G.CONTROLLER.pressed_buttons = {}")
    mod.update(0.01)


def focus(pad, id: str) -> None:
    rt, mod = pad
    rt.eval("G.CONTROLLER.focused").target = rt.eval("ELEMENT")(id)
    assert rt.eval("G.CONTROLLER.focused.target") is not None, id
    mod.update(0.01)


def focused(pad) -> str | int | None:
    """The focused element's id, or the focused card's place in the hand. An element of a box that's been
    replaced is an error: the game would have dropped it."""
    rt, _ = pad
    target = rt.eval("G.CONTROLLER.focused.target")
    if target is None:
        return None
    for i, card in enumerate(rt.eval("G.hand.cards").values(), 1):
        if rt.eval("rawequal")(card, target):
            return i
    assert not target.UIBox.REMOVED
    return target.config.id


# --- The hotkeys -----------------------------------------------------------

def test_right_stick_shows_and_hides_the_panel(pad):
    rt, _ = pad
    press(pad, "rightstick")
    assert panel_texts(rt) is None and focused(pad) == 2
    press(pad, "rightstick")
    assert panel_texts(rt) and focused(pad) == 2


def test_hiding_the_panel_gives_its_focus_to_the_hand(pad):
    focus(pad, "calculatro_search_Pair")
    press(pad, "rightstick")
    assert focused(pad) == 2


@pytest.mark.parametrize("ignoring", [
    "G.CONTROLLER.locked = true", "G.CONTROLLER.locks.frame = true", "G.screenwipe = {}",
    "G.CONTROLLER.text_input_hook = {}", "G.CONTROLLER.HID.controller = false"])
def test_hotkey_is_ignored_when_the_game_ignores_buttons(pad, ignoring):
    rt, _ = pad
    rt.execute(ignoring)
    press(pad, "rightstick")
    assert panel_texts(rt)


def test_hotkeys_do_nothing_outside_a_blind(pad):
    rt, mod = pad
    rt.execute("G.STATE = G.STATES.SHOP; SNAPS = 0")
    press(pad, "rightstick")
    press(pad, "leftstick")
    assert mod.visible and rt.eval("SNAPS") == 0


def test_left_stick_goes_between_the_hand_and_the_panel(pad):
    press(pad, "leftstick")
    assert focused(pad) == "calculatro_search_Any target"
    focus(pad, "calculatro_remove_Pair")
    press(pad, "leftstick")
    assert focused(pad) == 2
    press(pad, "leftstick")
    assert focused(pad) == "calculatro_remove_Pair"  # where it was


def test_left_stick_with_nothing_to_search(pad):
    _, mod = pad
    track(pad)
    mod.update(0.01)
    press(pad, "leftstick")
    assert focused(pad) == "calculatro_open"


def test_left_stick_goes_to_another_card_once_its_own_is_gone(pad):
    rt, _ = pad
    press(pad, "leftstick")
    rt.execute("table.remove(G.hand.cards, 2)")
    press(pad, "leftstick")
    assert focused(pad) == 1


@pytest.mark.parametrize("button", ["leftstick", "rightstick"])  # back from the panel, and hiding it
@pytest.mark.parametrize("area", ["jokers", "consumeables"])
def test_leaving_the_panel_goes_back_to_a_joker_or_consumable(pad, area, button):
    rt, mod = pad
    rt.execute(f"CARD = {{config = {{}}, T = {{x = 1, y = 0, w = 2, h = 2.75}}}}; G.{area}.cards = {{CARD}}")
    rt.execute("G.CONTROLLER.focused.target = CARD")
    mod.update(0.01)
    press(pad, "leftstick")
    assert focused(pad) == "calculatro_search_Any target"
    press(pad, button)
    assert rt.eval("G.CONTROLLER.focused.target == CARD")


def test_left_stick_goes_to_the_hand_once_the_joker_is_sold(pad):
    rt, mod = pad
    rt.execute("G.CONTROLLER.focused.target = G.jokers.cards[1]")
    mod.update(0.01)
    press(pad, "leftstick")
    rt.execute("table.remove(G.jokers.cards, 1)")
    press(pad, "leftstick")
    assert focused(pad) == 1


def test_left_stick_leaves_a_card_being_dragged(pad):
    rt, _ = pad
    rt.execute("G.CONTROLLER.dragging.target = G.hand.cards[2]")
    press(pad, "leftstick")
    assert focused(pad) == 2


# --- Keeping the focus -----------------------------------------------------

def test_focus_stays_on_its_button_as_the_panel_is_rebuilt(pad):
    rt, mod = pad
    focus(pad, "calculatro_search_Pair")
    rt.execute("G.CONTROLLER.focused.target.focus_timer = 5")
    boxes = rt.eval("#BOXES")
    track(pad, ("pair", "trips", "flush"), ("at least 1 king",))
    mod.update(0.01)
    assert rt.eval("#BOXES") > boxes and focused(pad) == "calculatro_search_Pair"
    assert rt.eval("G.CONTROLLER.focused.target.focus_timer") == 5  # its outline doesn't flash again


def test_focus_stays_on_a_button_that_turns_inert(pad):
    rt, mod = pad
    focus(pad, "calculatro_search_Pair")
    assert click(pad, "calculatro_search_Pair")
    e = rt.eval("G.CONTROLLER.focused.target")
    assert focused(pad) == "calculatro_search_Pair" and not e.config.button  # searching
    assert e.config.force_focus and e.states.collide.can  # what the game's controller needs to stay on it


def test_removing_a_row_goes_to_the_same_button_of_the_next(pad):
    focus(pad, "calculatro_remove_at least 1 king")
    assert click(pad, "calculatro_remove_at least 1 king")
    assert focused(pad) == "calculatro_remove_at least 1 ace"


@pytest.mark.parametrize("hands, cards", [
    (("pair",), ("at least 1 king", "at least 1 ace")),  # to one column
    (("pair", "trips"), ("at least 1 king",)),  # the same, from the last row
    ((), tuple(f"at least 1 {rank}" for rank in ("king", "ace", "queen", "jack", "9"))),
    (("pair", "trips", "flush"), tuple(f"at least 1 {rank}" for rank in ("king", "ace", "queen", "jack", "9", "8")))])
def test_removing_rows_goes_down_the_list_then_up_it(pad, hands, cards):
    """Whichever column they're in, and however many are left."""
    rt, mod = pad
    ids = [f"calculatro_remove_{name}" for name in (
        *({"pair": "Pair", "trips": "Three of a Kind", "flush": "Flush"}[hand] for hand in hands), *cards)]
    for start in range(len(ids)):
        track(pad, hands, cards)
        mod.update(0.01)
        left = list(ids)
        focus(pad, left[start])
        while len(left) > 1:
            at = left.index(focused(pad))
            assert click(pad, left.pop(at))
            assert focused(pad) == left[min(at, len(left) - 1)]


def test_removing_the_only_row_of_the_last_page(pad):
    """The list goes back a page, to its last row."""
    rt, mod = pad
    names = [f"at least 1 {rank}" for rank in ("king", "ace", "queen", "jack", "9", "8")]
    track(pad, (), names)
    assert click(pad, "calculatro_open") and click(pad, "calculatro_tab_cards")
    assert click(pad, "calculatro_page_next") and mod.editor.page == 2
    focus(pad, f"calculatro_remove_{names[5]}")
    assert click(pad, f"calculatro_remove_{names[5]}")
    assert mod.editor.page == 1 and focused(pad) == f"calculatro_remove_{names[4]}"


def test_removing_the_only_row(pad):
    _, mod = pad
    track(pad, ("pair",))
    mod.update(0.01)
    focus(pad, "calculatro_remove_Pair")
    assert click(pad, "calculatro_remove_Pair")
    assert focused(pad) in ("calculatro_open", "calculatro_settings")


def test_focus_elsewhere_is_left_alone(pad):
    rt, mod = pad
    rt.execute("SNAPS = 0")
    track(pad, ("flush",))
    mod.update(0.01)
    focus(pad, "calculatro_search_Flush")
    rt.execute("G.CONTROLLER.HID.axis_cursor = true")  # the right stick's pointer
    track(pad, ("straight", "flush"))
    mod.update(0.01)
    assert rt.eval("SNAPS") == 0


@pytest.mark.parametrize(("opener", "inside"), [
    ("calculatro_open", "calculatro_hand_Pair"),
    ("calculatro_settings", "calculatro_setting_face_down"),
])
def test_pages_take_the_focus_and_give_it_back(pad, opener, inside):
    rt, _ = pad
    focus(pad, opener)
    assert click(pad, opener)
    assert focused(pad) == inside
    assert click(pad, "calculatro_done")  # what pressing B does too
    assert focused(pad) == opener


def test_page_opened_from_a_row_since_removed(pad):
    _, mod = pad
    focus(pad, "calculatro_edit_at least 1 king")
    assert click(pad, "calculatro_edit_at least 1 king")
    assert focused(pad) == "calculatro_cmp_prev"
    mod.remove_card("at least 1 king")
    assert click(pad, "calculatro_done")
    assert focused(pad) == "calculatro_search_Any target"


def test_done_leaves_the_focus_on_the_hand(pad):
    rt, mod = pad
    assert click(pad, "calculatro_open")
    assert focused(pad) == 2
    assert click(pad, "calculatro_done")
    assert focused(pad) == 2


def left_to_game(pad, button: str) -> bool:
    """Presses a button; whether the press is left for the game."""
    rt, mod = pad
    rt.eval("G.CONTROLLER.pressed_buttons")[button] = True
    mod.update(0.01)
    left = bool(rt.eval("G.CONTROLLER.pressed_buttons")[button])
    rt.execute("G.CONTROLLER.pressed_buttons = {}")
    mod.update(0.01)
    return left


def test_bumpers_switch_tabs_on_the_editor(pad):
    """The game doesn't get the press, even one that changes nothing: it would sell a joker that's selected."""
    _, mod = pad
    focus(pad, "calculatro_open")
    assert click(pad, "calculatro_open")
    for button, tab in (("rightshoulder", "cards"), ("rightshoulder", "cards"),
                        ("leftshoulder", "hands"), ("leftshoulder", "hands")):
        assert not left_to_game(pad, button)
        assert mod.editor.tab == tab
        assert str(focused(pad)).startswith("calculatro_")


@pytest.mark.parametrize("button", ["leftshoulder", "rightshoulder"])
def test_bumper_in_the_frame_after_done_does_nothing(pad, button):
    """The game runs Done's click after the mod's update, so the editor is closed but still drawn in the next one."""
    rt, mod = pad
    rt.execute("for _, c in ipairs(G.jokers.cards) do c.T = {x = 5, y = 0, w = 2, h = 2.75} end")
    focus(pad, "calculatro_open")
    assert click(pad, "calculatro_open")
    focus(pad, "calculatro_done")
    done = rt.eval("ELEMENT")("calculatro_done")
    rt.eval("G.FUNCS")[done.config.button](done)
    assert mod.editor is None and mod.focused_page() == "editor"
    rt.eval("G.CONTROLLER.pressed_buttons")[button] = True
    mod.check_gamepad()  # not through `update`, which would catch an error and log it
    assert not rt.eval("G.CONTROLLER.pressed_buttons")[button]  # nor does it sell a selected joker
    mod.update(0.01)
    assert mod.editor is None and focused(pad) == "calculatro_open"


@pytest.mark.parametrize("target", ["G.jokers.cards[1]", "G.hand.cards[1]", "nil"])
def test_bumpers_are_the_games_off_the_editor(pad, target):
    rt, mod = pad
    focus(pad, "calculatro_open")
    assert click(pad, "calculatro_open")
    assert not left_to_game(pad, "rightshoulder")
    rt.execute(f"G.CONTROLLER.focused.target = {target}")
    mod.update(0.01)
    assert left_to_game(pad, "leftshoulder") and mod.editor.tab == "cards"


def icons_drawn(rt) -> list[str]:
    return sorted(rt.execute("""
        DRAWN = {}
        local function walk(e) e:draw_children(); for _, c in ipairs(e.children) do walk(c) end end
        walk(BOXES[#BOXES].UIRoot)
        return DRAWN""").values())


def test_page_icons_are_drawn_only_with_the_focus_on_the_page(pad):
    rt, mod = pad
    page = ["b", "leftshoulder", "leftstick", "rightshoulder"]
    focus(pad, "calculatro_open")
    assert click(pad, "calculatro_open")
    assert icons_drawn(rt) == page
    assert not left_to_game(pad, "rightshoulder")  # nor do they go away as it's rebuilt
    assert icons_drawn(rt) == page
    boxes = rt.eval("#BOXES")
    for target in ("G.jokers.cards[1]", "G.hand.cards[1]", "nil"):
        rt.execute(f"G.CONTROLLER.focused.target = {target}")
        mod.update(0.01)
        assert icons_drawn(rt) == ["leftstick"]
    focus(pad, "calculatro_done")
    assert icons_drawn(rt) == page
    assert rt.eval("#BOXES") == boxes  # without rebuilding the panel


@pytest.mark.parametrize("page", [None, "calculatro_settings"])
def test_bumpers_are_the_games_on_the_other_pages(pad, page):
    _, mod = pad
    focus(pad, "calculatro_open")
    assert page is None or click(pad, page)
    assert left_to_game(pad, "leftshoulder") and left_to_game(pad, "rightshoulder")
    assert mod.editor is None


@pytest.mark.parametrize("page", ["calculatro_open", "calculatro_settings"])
def test_b_is_done_with_the_focus_on_the_page(pad, page):
    rt, mod = pad
    focus(pad, page)
    assert click(pad, page)
    assert not left_to_game(pad, "b")
    assert mod.editor is None and not mod.settings_open
    assert focused(pad) == page  # the button that opened it
    assert left_to_game(pad, "b")  # nothing to close on the odds


@pytest.mark.parametrize("page", ["calculatro_open", "calculatro_settings"])
@pytest.mark.parametrize("target", ["G.hand.cards[1]", "G.jokers.cards[1]", "nil"])
def test_b_is_the_games_off_the_panel(pad, page, target):
    """In the hand, it unselects the cards, with one press."""
    rt, mod = pad
    focus(pad, page)
    assert click(pad, page)
    rt.execute(f"G.CONTROLLER.focused.target = {target}")
    mod.update(0.01)
    assert left_to_game(pad, "b")
    assert mod.editor or mod.settings_open


# --- What the game's controller reads --------------------------------------

def nav(rt, id: str) -> str | None:
    args = rt.eval("ELEMENT")(id).config.focus_args
    return args and args.nav


def ways(rt) -> dict[str, str]:
    """Where up and down go to on the panel: the button the game takes to be just above or below the focused one."""
    out = {}
    here = rt.eval("G.CONTROLLER.focused.target.T")

    def walk(e):
        args = e.config.focus_args
        if args and args.funnel_to:
            place = args.funnel_to.T
            assert args.funnel_to.config.focus_args.funnel_from.config.id == e.config.id
            assert place.x == pytest.approx(here.x + here.w / 2)
            dy = place.y - here.y - here.h / 2
            assert 0.1 < abs(dy) < 0.2  # the game ignores what's within 0.1
            out["up" if dy < 0 else "down"] = e.config.id
        for child in e.children.values():
            walk(child)
    walk(rt.eval("BOXES[#BOXES].UIRoot"))
    return out


def test_up_and_down_go_to_the_nearest_button_of_the_panel(pad):
    """However far to the side, and whatever else is nearer. Left and right don't leave the row (nav = 'wide')."""
    rt, mod = pad
    track(pad, ("pair", "trips"))  # one column: the mock doesn't line up the rows of two
    mod.update(0.01)
    focus(pad, "calculatro_search_Any target")
    assert ways(rt) == {"up": "calculatro_settings", "down": "calculatro_search_Pair"}
    assert nav(rt, "calculatro_open") == nav(rt, "calculatro_remove_Pair") == "wide"
    focus(pad, "calculatro_open")
    assert ways(rt) == {"down": "calculatro_search_Any target"}  # up leaves the panel
    assert nav(rt, "calculatro_settings") is None and nav(rt, "calculatro_search_Pair") == "wide"
    rt.execute("G.CONTROLLER.focused.target = G.hand.cards[1]")
    mod.update(0.01)
    assert ways(rt) == {} and nav(rt, "calculatro_search_Pair") is None  # from outside, the game's own rules


@pytest.fixture
def cards_tab(pad):
    """The Cards tab with every row of the card builder in use, down to `not` and Add."""
    rt, mod = pad
    assert click(pad, "calculatro_open") and click(pad, "calculatro_tab_cards")
    assert click(pad, "calculatro_rank_7") and click(pad, "calculatro_special_next")
    for id in ("calculatro_negate", "calculatro_add"):
        assert rt.eval("ELEMENT")(id).config.button, id
    return pad


def step_of(rt, id: str) -> int:
    """The number of a button's row in the card builder."""
    return rt.eval("""function(id)
        local function walk(e, step)
          step = e.config.calculatro_step or step
          if e.config.id == id then return step end
          for _, c in ipairs(e.children) do local found = walk(c, step); if found then return found end end
        end
        return walk(BOXES[#BOXES].UIRoot) end""")(id)


@pytest.mark.parametrize("button", [
    "calculatro_preset_next", "calculatro_rank_2", "calculatro_rank_12", "calculatro_rank_13", "calculatro_rank_14",
    "calculatro_suit_Spades", "calculatro_suit_Diamonds", "calculatro_negate", "calculatro_special_next"])
def test_the_card_builder_is_gone_through_a_row_at_a_time(cards_tab, button):
    """From the ace, Special is nearer than the suits, and Count than the row above."""
    rt, _ = cards_tab
    focus(cards_tab, button)
    to, own = ways(rt), step_of(rt, button)
    assert (step_of(rt, to["up"]), step_of(rt, to["down"])) == (own - 1, own + 1)


@pytest.mark.parametrize("button", ["calculatro_negate", "calculatro_special_prev", "calculatro_special_next"])
def test_down_from_special_goes_to_add(cards_tab, button):
    focus(cards_tab, button)
    assert ways(cards_tab[0])["down"] == "calculatro_add"


def test_the_tracked_list_is_not_reached_by_up_and_down_from_the_builder(cards_tab):
    """From the far right of Count with a range, the list's second row is nearer than the row below."""
    rt, _ = cards_tab
    while rt.eval("ELEMENT")("calculatro_high_next") is None:
        assert click(cards_tab, "calculatro_cmp_next")
    button = "calculatro_high_next"
    focus(cards_tab, button)
    at, listed = rt.eval("ELEMENT")(button), rt.eval("ELEMENT")("calculatro_remove_at least 1 ace")
    # As in the game, whose padding the mock leaves out: just to the right, and a little lower.
    listed.role.offset.x = at.role.offset.x + at.T.w
    listed.role.offset.y = at.role.offset.y + at.T.h
    rt.execute("G.CONTROLLER.focused.target = nil")
    cards_tab[1].update(0.01)
    focus(cards_tab, button)
    assert step_of(rt, ways(rt)["down"]) == step_of(rt, button) + 1


def test_right_from_the_rank_row_reaches_the_tracked_list(cards_tab):
    """The list's rows are shorter than the builder's, so the second's middle is a little off the Rank row's."""
    rt, _ = cards_tab
    rank, listed = rt.eval("ELEMENT")("calculatro_preset_next"), rt.eval("ELEMENT")("calculatro_remove_at least 1 ace")
    rank.T.h, listed.T.h = 0.32, 0.266
    middle = rank.role.offset.y + rank.T.h / 2
    for off in (-0.15, 0.15):
        listed.role.offset.y = middle + off - listed.T.h / 2
        rt.execute("G.CONTROLLER.focused.target = nil")
        cards_tab[1].update(0.01)
        focus(cards_tab, "calculatro_preset_next")
        assert nav(rt, "calculatro_remove_at least 1 ace") is None  # left to the game, which goes right to it
        assert step_of(rt, ways(rt)["down"]) == step_of(rt, "calculatro_preset_next") + 1


def test_a_builder_row_with_nothing_to_focus_is_passed(cards_tab):
    rt, _ = cards_tab
    own = step_of(rt, "calculatro_rank_14")
    rt.eval("""function(step)
        local function clear(e) e.config.button = nil; for _, c in ipairs(e.children) do clear(c) end end
        local function walk(e)
          if e.config.calculatro_step == step then clear(e) end
          for _, c in ipairs(e.children) do walk(c) end
        end
        walk(BOXES[#BOXES].UIRoot) end""")(own + 1)
    focus(cards_tab, "calculatro_rank_14")
    assert step_of(rt, ways(rt)["down"]) == own + 2


PLACE_CARDS = """
for i, c in ipairs(G.hand.cards) do c.T = {x = 2 * i, y = 7, w = 2, h = 2.75} end
for i, c in ipairs(G.jokers.cards) do c.T, c.config = {x = 2 * i, y = -1, w = 2, h = 2.75}, c.config or {} end
G.consumeables.cards = {{T = {x = 30, y = -1, w = 2, h = 2.75}, config = {}}}
"""


def wide_cards(rt) -> list[str]:
    """The jokers and consumables that up goes to from any distance to the side."""
    return list(rt.execute("""
        local out = {}
        for name, area in pairs({joker = G.jokers, consumable = G.consumeables}) do
          for i, c in ipairs(area.cards) do
            if c.config.focus_args then out[#out + 1] = name .. ' ' .. i .. ' ' .. c.config.focus_args.nav end
          end
        end
        return out""").values())


@pytest.mark.parametrize("button", ["calculatro_open", "calculatro_settings"])
def test_up_from_the_top_row_reaches_the_nearest_joker(pad, button):
    rt, mod = pad
    rt.execute(PLACE_CARDS)
    focus(pad, button)
    mod.update(0.01)
    assert wide_cards(rt) == ["joker 2 wide"]
    rt.execute("G.jokers.cards[2].created_on_pause = true")  # which the game never focuses
    mod.update(0.01)
    assert wide_cards(rt) == ["joker 1 wide"]
    rt.execute("G.consumeables.cards[1].T.x = 11")
    mod.update(0.01)
    assert wide_cards(rt) == ["consumable 1 wide"]
    rt.execute("G.jokers.cards, G.consumeables.cards = {}, {}")
    mod.update(0.01)
    assert wide_cards(rt) == []


@pytest.mark.parametrize("leave", [
    "G.CONTROLLER.focused.target = ELEMENT('calculatro_search_Pair')",  # a lower row
    "G.CONTROLLER.focused.target = G.hand.cards[1]",
    "G.CONTROLLER.focused.target = G.jokers.cards[2]",
    "G.CONTROLLER.HID.controller = false",
    "G.CONTROLLER.pressed_buttons = {rightstick = true}",  # hides the panel
    "G.STATE = -1",  # no longer in a blind
])
def test_jokers_are_only_wide_from_the_top_row(pad, leave):
    """Anywhere else the game's own rules hold, from the hand above all."""
    rt, mod = pad
    rt.execute(PLACE_CARDS)
    focus(pad, "calculatro_open")
    mod.update(0.01)
    assert wide_cards(rt)
    rt.execute(leave)
    mod.update(0.01)
    rt.execute("G.CONTROLLER.pressed_buttons = {}")  # the game's empties them each frame
    mod.update(0.01)  # a panel that went away in the last frame is noticed in this one
    assert wide_cards(rt) == []


def test_inert_buttons_are_not_made_focusable(pad):
    rt, mod = pad
    rt.execute("G.GAME.current_round = {hands_left = 1, discards_left = 0}")  # nothing to search for
    mod.update(0.01)
    focus(pad, "calculatro_open")
    mod.update(0.01)
    config = rt.eval("ELEMENT")("calculatro_search_Pair").config
    assert not config.button and not config.focus_args and not config.force_focus


def test_cells_with_a_popup_take_the_focus(pad):
    rt, _ = pad
    assert rt.eval("ELEMENT")("calculatro_name_at least 1 king").config.force_focus


PROMPTS = r"""
-- Each icon as button:its tile's colour, if it has its sprite, and the buttons the game presses by a binding.
return function(node)
  local out = {}
  local function walk(n)
    local c = n.config or {}
    if c.calculatro_prompt then
      local tile = n.nodes[1]
      out[#out + 1] = c.calculatro_prompt .. ':' .. (tile.nodes[1] and tile.config.colour)
    end
    if c.id == 'calculatro_done' then out[#out + 1] = 'Done' end
    if c.focus_args and c.focus_args.button then out[#out + 1] = c.text .. '=' .. c.focus_args.button end
    for _, child in ipairs(n.nodes or {}) do walk(child) end
  end
  walk(node)
  return out
end
"""


def prompts(rt) -> list[str]:
    return list(rt.execute(PROMPTS)(rt.eval("BOXES[#BOXES]").definition).values())


def test_prompts(pad):
    rt, _ = pad
    assert prompts(rt) == ["leftstick:muted"]
    page = ["leftstick:muted", "b:clear", "Done"]  # B's icon is left of Done
    assert click(pad, "calculatro_settings")
    assert prompts(rt) == page
    assert click(pad, "calculatro_done")
    assert click(pad, "calculatro_open")
    tabs = ["leftshoulder:muted", "rightshoulder:muted"]  # not bound: see test_bumpers_*
    assert prompts(rt) == page + tabs
    assert click(pad, "calculatro_tab_cards")
    assert prompts(rt) == page + tabs


def test_prompts_only_while_a_gamepad_is_used(pad):
    rt, mod = pad
    rt.execute("G.CONTROLLER.HID.controller = false")
    mod.update(0.01)
    assert prompts(rt) == []
    assert click(pad, "calculatro_open")
    assert prompts(rt) == ["Done"]


@pytest.mark.parametrize("pointer", ["mouse", "touch"])
def test_a_drifting_stick_is_not_a_gamepad_in_use(pad, pointer):
    """The game's set_HID_flags('axis') sets HID.controller without clearing the mouse's flag."""
    rt, mod = pad
    rt.execute(f"G.CONTROLLER.HID = {{{pointer} = true, pointer = true, controller = false}}")
    mod.update(0.01)
    boxes = rt.eval("#BOXES")
    assert prompts(rt) == []
    for drifting in ("true", "false", "true"):  # each move of the mouse clears it again
        rt.execute(f"G.CONTROLLER.HID.controller = {drifting}")
        mod.update(0.01)
        assert rt.eval("#BOXES") == boxes and prompts(rt) == []
    rt.execute("G.CONTROLLER.HID = {controller = true, dpad = true}")  # pushed far enough to be a button
    mod.update(0.01)
    assert prompts(rt) == ["leftstick:muted"]


@pytest.mark.parametrize("held", ["dpleft", "triggerleft"])
def test_prompts_do_not_wait_for_a_stick_or_trigger(pad, held):
    """The game never sees one released once the mouse is used, so it stays in held_buttons."""
    rt, mod = pad
    rt.execute(f"G.CONTROLLER.held_buttons = {{{held} = true}}")
    rt.execute("G.CONTROLLER.HID = {mouse = true, pointer = true, controller = false}")
    mod.update(0.01)
    assert prompts(rt) == []
    rt.execute("G.CONTROLLER.HID = {controller = true, dpad = true}")
    mod.update(0.01)
    assert prompts(rt) == ["leftstick:muted"]


@pytest.mark.parametrize("pressing", [
    "G.CONTROLLER.held_buttons = {a = true}", "G.CONTROLLER.is_cursor_down = true", "G.CONTROLLER.L_cursor_queue = {}"])
def test_prompts_wait_for_a_press_to_end(pad, pressing):
    """Showing them rebuilds the panel, and a button replaced before it's released isn't clicked."""
    rt, mod = pad
    rt.execute("G.CONTROLLER.HID.controller = false")
    mod.update(0.01)
    boxes = rt.eval("#BOXES")
    rt.execute("G.CONTROLLER.HID.controller = true; " + pressing)
    mod.update(0.01)
    assert rt.eval("#BOXES") == boxes and prompts(rt) == []
    rt.execute("G.CONTROLLER.held_buttons, G.CONTROLLER.is_cursor_down, G.CONTROLLER.L_cursor_queue = {}, false, nil")
    mod.update(0.01)
    assert prompts(rt) == ["leftstick:muted"]


def test_prompt_sprites_are_not_made_for_values_only(pad):
    """The game keeps every sprite until it's removed, and a definition read for its values is never built."""
    rt, mod = pad
    model = mod.panel_model()
    model.gamepad = True
    made = rt.eval("PROMPT_SPRITES")
    rt.eval("require('calculatro.widgets')").without_sprites(mod.definition, model, 4)
    assert rt.eval("PROMPT_SPRITES") == made


def test_no_hook_into_the_games_controller():
    """The gamepad's presses are read from the controller's list, without patching or overriding the game."""
    assert (MOD_DIR / "lovely.toml").read_text(encoding="utf-8").count("[patches.pattern]") == 2
