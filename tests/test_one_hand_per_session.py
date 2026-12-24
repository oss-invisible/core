"""One person holds the mouse of a session: a tab and a gesture change the streams, never the hand."""
from invisible_core import juggler
from invisible_core.juggler.actions import Actions

SEED = 4242


def _page(number):
    return Actions(None, "S", None, None, acts=juggler.PageActs(number), session_seed=SEED)


def test_every_gesture_of_every_page_is_the_hand_of_the_session():
    persona = juggler.PointerPersona.from_seed(SEED)
    for number in (0, 1, juggler.popup_number(0, 1)):
        page = _page(number)
        assert page.pointer_persona == persona
        # the drag draws with the the hand of the session, not with a second one
        one = juggler.session_hand(SEED)[1]
        assert (page.motion.seed, page.motion.style) == (one.seed, one.style)


def test_two_pages_and_two_kinds_of_act_draw_their_own_curves():
    _, motion = juggler.session_hand(SEED)

    def curve(page, act, n):
        index = juggler.path_index(act, juggler.act_nonce(page, n))
        return [(w.x, w.y) for w in motion.path(10, 10, 600, 400, index=index)]

    drawn = [curve(0, "drag", 1), curve(1, "drag", 1), curve(0, "drag", 2), curve(0, "hand", 1)]
    assert len({tuple(c) for c in drawn}) == len(drawn)
    assert curve(1, "drag", 1) == drawn[1]
