"""A target out of view is brought into view with the wheel, as a person does it.

The engine's own scroll moves a box with no `wheel` event, which a page reads. So before a click, a hover, a check or the press
of a drag of a hand,
the pointer goes over the box that hides the element and the wheel turns until the point shows. Where the wheel cannot do
it (`overflow: hidden`, a page that cancels the wheel, a sideways overflow, a fixed element, a transformed frame), the
action scrolls as before: it has to succeed. A point that is in view but covered, `scroll_into_view_if_needed`, `screenshot`
and what is no gesture are not here: they scroll as before. A drag is one until its button goes down, not after.
"""
from __future__ import annotations

from typing import Callable, Optional

from . import waiting

#: Wheel series of one action at most: the page can move the element away each time.
_TURNS = 3
#: A wheel scroll is smooth: the point is read until it is the same across two frames of the page, `_LOOKS` times at most.
#: A point still where the series found it is believed only from the `_STARTS`th look: the scroll takes frames to begin.
_LOOKS, _STARTS = 60, 8
#: Two frames of the top document, from its utility world. A hidden document draws none, and none is waited for.
_FRAMES_JS = ("document.hidden || new Promise(done => requestAnimationFrame(() => requestAnimationFrame("
              "() => done(true))))")
#: The budget of a series when the hand names none, the one of `mouse.wheel`.
_BUDGET_S = 1.5
#: Where in the visible part of a box the pointer may rest, as fractions of it.
_SPOTS = (0.2, 0.35, 0.5, 0.65, 0.8)
#: How far the pointer goes when the wheel turns to another box than the last series did, CSS px.
_BESIDE = 20.0

#: `chainOf(el)`: the boxes that clip `el`, the inner first and the viewport of its document last, in that viewport's px.
_WALK = """
  const doc = el ? el.ownerDocument : document, win = doc.defaultView, html = doc.documentElement, body = doc.body;
  const root = doc.scrollingElement || html;
  const up = (n) => n.assignedSlot || n.parentElement || n.getRootNode().host || null;
  const style = (n) => win.getComputedStyle(n);
  const visible = (s) => s.overflowX === 'visible' && s.overflowY === 'visible';
  // The viewport takes the overflow of the root element, or of body when the root's is visible.
  const source = body && visible(style(html)) ? body : html;
  const room = (n, s) => {
    const max = n.scrollHeight - n.clientHeight, t = n.scrollTop;
    return s.flexDirection === 'column-reverse' && s.display.endsWith('flex') ? [max + t, -t] : [t, max - t];
  };
  const holdsFixed = (s) => s.transform !== 'none' || s.perspective !== 'none' || s.filter !== 'none'
    || /paint|layout|strict|content/.test(s.contain) || /transform|perspective|filter/.test(s.willChange);
  const inTopLayer = (n) => n.matches(':modal, :popover-open');
  const chainOf = (of) => {
    const boxes = [];
    let position = style(of).position, top = inTopLayer(of);
    for (let p = top ? null : up(of); p && p !== html && p !== source; p = up(p)) {
      const s = style(p);
      if (s.display === 'contents') continue;
      const holds = position === 'fixed' ? holdsFixed(s)
        : position === 'absolute' ? s.position !== 'static' || holdsFixed(s) : true;
      if (!holds) continue;
      position = s.position;
      if (s.display !== 'inline' && !visible(s)) {
        const r = p.getBoundingClientRect(), [back, ahead] = room(p, s);
        boxes.push({node: p, left: r.left + p.clientLeft, top: r.top + p.clientTop,
                    width: p.clientWidth, height: p.clientHeight,
                    wheel: s.overflowY === 'auto' || s.overflowY === 'scroll', up: back, down: ahead});
      }
      if (inTopLayer(p)) { top = true; break; }
    }
    const overflow = style(source).overflowY;
    boxes.push({node: null, left: 0, top: 0, width: root.clientWidth, height: root.clientHeight,
                wheel: !top && position !== 'fixed' && overflow !== 'hidden' && overflow !== 'clip',
                up: root.scrollTop, down: root.scrollHeight - root.clientHeight - root.scrollTop});
    return boxes;
  };
"""

#: The boxes of `el`, or the viewport alone when `el` is null.
BOXES_JS = "(injected, el) => {" + _WALK + "  return chainOf(el || html).map(({node, ...box}) => box);\n}"

#: The first of `points` where a wheel turned by `dy` moves the box number `level` of `el`: not over a frame, and no box
#: between what is under the point and that one can still scroll that way. -1 when none.
SPOT_JS = "(injected, el, level, dy, points) => {" + _WALK + """
  const node = chainOf(el || html)[level].node;
  const takes = (n) => {
    const s = style(n);
    if (s.overflowY !== 'auto' && s.overflowY !== 'scroll') return false;
    const [back, ahead] = room(n, s);
    return (dy > 0 ? ahead : back) > 0.5;
  };
  return points.findIndex(([x, y]) => {
    let hit = doc.elementFromPoint(x, y);
    while (hit && hit.shadowRoot) {
      const inner = hit.shadowRoot.elementFromPoint(x, y);
      if (!inner || inner === hit) break;
      hit = inner;
    }
    if (!hit || hit.localName === 'iframe' || hit.localName === 'frame') return false;
    for (let n = hit; n && n !== html && n !== source; n = up(n)) if (takes(n)) return n === node;
    return node === null;
  });
}"""


def _rect(box: dict) -> tuple:
    return box["left"], box["top"], box["left"] + box["width"], box["top"] + box["height"]


def _meet(a: tuple, b: tuple) -> tuple:
    return max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])


def _inside(point: tuple, rect: tuple) -> bool:
    return rect[0] <= point[0] < rect[2] and rect[1] <= point[1] < rect[3]


def shown(levels: list) -> list:
    """What of each box of `levels` is in view: it, clipped by every box around it."""
    out, seen = [None] * len(levels), None
    for k in range(len(levels) - 1, -1, -1):
        seen = _rect(levels[k]) if seen is None else _meet(_rect(levels[k]), seen)
        out[k] = seen
    return out


def decide(levels: list, point: tuple, frac: float) -> Optional[tuple]:
    """Which box the wheel should turn, and by how much.

    `levels` are the boxes that clip the element, the inner first and the viewport last, `point` the one to act on, in the
    same px. None: the point is in view, leave it. `(level, None)`: the wheel cannot do it. `(level, dy)`: turn that box
    by `dy` px (positive: down), which leaves the point `frac` of the way down what shows of the box.

    The outer box goes first, as a person scrolls the page to a list before the list to its line."""
    views = shown(levels)
    targets = [point]
    for box in levels[:-1]:
        x, y = targets[-1]
        left, top, right, bottom = _rect(box)
        # Where the point will be, at most, once that box has been scrolled to it.
        targets.append((min(max(x, left + 1), right - 1), min(max(y, top + 1), bottom - 1)))
    chosen = None
    for k in range(len(levels) - 1, -1, -1):
        target = targets[k]
        if not _inside(target, _rect(levels[k])):
            chosen = k
            break
        if k and target != point:
            # The box inside has to scroll, and too little of it shows to do it: bring more of it in first.
            height = max(0.0, views[k - 1][3] - views[k - 1][1])
            if height < 0.5 * min(levels[k - 1]["height"], views[k][3] - views[k][1]):
                chosen, target = k, (target[0], levels[k - 1]["top"] + levels[k - 1]["height"] / 2.0)
                break
    if chosen is None:
        return None
    box, view = levels[chosen], views[chosen]
    height = view[3] - view[1]
    if not box["wheel"] or height <= 0 or not view[0] <= target[0] <= view[2]:
        return chosen, None
    dy = min(max(target[1] - (view[1] + height * frac), -box["up"]), box["down"])
    return (chosen, dy) if abs(dy) >= 1 else (chosen, None)


class Hand:
    """The hand that turns the wheel: `move_to(x, y)` takes the pointer there, `plan()` draws a series as `Actions.hand_plan`
    does, `budget_s` is what a series may take, `now` and `sleep` its clock (None: the real one). `back(x, y)` is the walk of a
    client that draws its own approach (`engine_approach` False): after the wheel it takes the pointer onto the element again,
    the last event left to the action."""

    __slots__ = ("move_to", "plan", "budget_s", "now", "sleep", "back")

    def __init__(self, move_to: Callable, plan: Callable, budget_s: Optional[float] = None, now=None, sleep=None,
                 back: Optional[Callable] = None) -> None:
        self.move_to, self.plan, self.budget_s, self.now, self.sleep = move_to, plan, budget_s, now, sleep
        self.back = back


class Reach:
    """The wheel of one action: `turn` is asked on every turn of the action's loop, before it looks at the point."""

    def __init__(self, actions, hand: Hand, frame_id: str, position, deadline) -> None:
        self.actions, self.hand = actions, hand
        self.frame, self.position, self.deadline = frame_id, position, deadline
        #: The count of misses on whose turn the wheel moved the page: the loop's own alignment does not move it again.
        self.answered: Optional[int] = None
        #: The last look found the point in view: a scroll asked for that point moves nothing.
        self.point_in_view = False
        #: The wheel took the pointer off where the client's walk left it.
        self.away = False
        self._turns = _TURNS
        self._level: Optional[int] = None

    def turn(self, element: str, misses: int) -> bool:
        """Turn the wheel toward `element`. True when the page moved and the loop should look again."""
        from ._behaviour import ReachRhythm, _rng

        self.point_in_view = False
        actions = self.actions
        point = actions._center_point(self.frame, element, self.position, self.deadline)
        if point is None:
            return False
        found = self._levels(element)
        if found is None:
            return False
        levels, where = found
        try:
            nonce = actions.acts.next("reach")
            rng = _rng(actions.session_seed, "reach-spot", nonce)
            verdict = decide(levels, point, rng.uniform(0.35, 0.65))
            self.point_in_view = verdict is None
            if verdict is None or verdict[1] is None or self._turns <= 0:
                return False
            level, dy = verdict
            rhythm = ReachRhythm(actions.session_seed, nonce)
            budget = self._budget(dy, rhythm)
            spot = None if budget is None else self._spot(levels, level, where, dy, rng)
        finally:
            self._release(where, element)
        if spot is None:
            self._turns = 0
            return False
        if spot != actions.position:
            self.away = True
            self.hand.move_to(*spot)
        plan = self.hand.plan()
        if plan is None:
            self._turns = 0
            return False
        actions.wheel(0.0, dy, plan=rhythm.plan(plan), budget_s=budget, notch_floor=rhythm.floor_ms,
                      now=self.hand.now, sleep=self.hand.sleep)
        self.away = True  # the element moved under the pointer, or from it
        after = self._settled(element, point)
        self._turns -= 1
        if after is not None and abs(after[0] - point[0]) < 1 and abs(after[1] - point[1]) < 1:
            self._turns = 0  # the page does not scroll for a wheel
            return False
        self._level = level
        self.answered = misses
        return True

    def come_back(self, point) -> bool:
        """Walk the pointer onto `point` with the client's own walk (`Hand.back`) after the wheel of this action; True when it did."""
        if not self.away or self.hand.back is None:
            return False
        self.away = False
        self.hand.back(*point)
        return True

    def _levels(self, element: str) -> Optional[tuple]:
        """The boxes that clip `element` in the main frame's px, the inner first, and for each the document that holds it,
        as `(frame, node, index, origin)`, what SPOT_JS is asked. An element of a frame is clipped by its own document and
        then, at every frame above, by what clips the frame that holds it: a frame in a scrolled frame is out of view while
        its box still has a place in the main frame's viewport. None: a scaled or turned frame (its px are not the page's),
        or a frame whose element is not found."""
        inj, main = self.actions.inj, self.actions.lifecycle.main_frame
        levels, where, frame, node = [], [], self.frame, element
        while True:
            x = y = 0.0
            if frame != main:
                here = inj.frame_origin(frame)
                ex, ey = here.get("ex"), here.get("ey")
                if ex and ey and max(abs(ex["x"] - 1), abs(ex["y"]), abs(ey["x"]), abs(ey["y"] - 1)) > 1e-3:
                    break
                x, y = here["x"], here["y"]
            for index, box in enumerate(inj.call(frame, BOXES_JS, {"objectId": node})):
                levels.append(dict(box, left=box["left"] + x, top=box["top"] + y))
                where.append((frame, node, index, (x, y)))
            if frame == main:
                return levels, where
            parent = self.actions.lifecycle.frames[frame].parent
            node = self._owner(parent, frame)
            if node is None:
                break
            frame = parent
        self._release(where, element)
        return None

    def _owner(self, parent: str, child: str) -> Optional[str]:
        """The element of `parent` whose frame is `child`, a handle the caller disposes."""
        actions = self.actions
        found = None
        for handle in actions.inj.query_selector_all(parent, "iframe, frame, object, embed"):
            if found is None:
                told = actions.c.send("Page.describeNode", {"frameId": parent, "objectId": handle},
                                      session=actions.session, timeout=None)
                if told.get("contentFrameId") == child:
                    found = handle
                    continue
            actions.inj.dispose(parent, handle)
        return found

    def _release(self, where: list, element: str) -> None:
        for frame, node in {(frame, node) for frame, node, _i, _o in where if node != element}:
            self.actions.inj.dispose(frame, node)

    def _spot(self, levels, level, where, dy, rng) -> Optional[tuple]:
        """Where the pointer rests to turn the wheel of box `level`: where it is, if that will do."""
        left, top, right, bottom = shown(levels)[level]
        points = [(left + (right - left) * fx, top + (bottom - top) * fy) for fx in _SPOTS for fy in _SPOTS]
        rng.shuffle(points)
        here = self.actions.position
        if self._level is not None and self._level != level:
            # A wheel keeps the box it began on while the pointer stays put.
            points = [p for p in points if abs(p[0] - here[0]) + abs(p[1] - here[1]) >= _BESIDE]
        elif here != (0, 0) and _inside(here, (left, top, right, bottom)):
            points.insert(0, here)
        frame, node, index, (sx, sy) = where[level]
        found = self.actions.inj.call(frame, SPOT_JS, {"objectId": node}, index, dy, [[x - sx, y - sy] for x, y in points])
        return points[found] if found >= 0 else None

    def _budget(self, dy: float, rhythm) -> Optional[float]:
        """Seconds for the series; None when the action has not the time for its shortest."""
        from .actions import NOTCH_PX

        budget = self.hand.budget_s or _BUDGET_S
        left = self.deadline.left()
        if left is None:
            return budget
        count = max(1, int(abs(dy) / NOTCH_PX + 0.5))
        if sum(rhythm.floor_ms(i) for i in range(count - 1)) / 1000.0 + 0.3 > left / 2.0:
            return None
        return min(budget, left / 2.0)

    def _settled(self, element: str, start):
        """The point once it stands still; `start` is where it was before the series."""
        top = self.actions.lifecycle.main_frame
        last = None
        for i in range(_LOOKS):
            waiting.about_to_wait(False)
            left = self.deadline.left()
            self.actions.inj.evaluate(top, _FRAMES_JS, timeout=30.0 if left is None else max(left, 0.1))
            point = self.actions._center_point(self.frame, element, self.position, self.deadline)
            if i and point == last and (point != start or i >= _STARTS):
                break
            last = point
            if self.deadline.passed():
                break
        return last
