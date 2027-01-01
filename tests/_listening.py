"""The half of the engine the doubles of the lifecycle tests did not have: `Page.setListenedEvents`.

The engine reports the requests of a page only while somebody listens, so `Lifecycle` judges the quiets (networkidle) only
while it is told that somebody does. A double that judges them says so (`Lifecycle.context_listens`) and takes the command
a wait sends, answering what the engine answers on a page that has had no quiet yet.
"""

from __future__ import annotations


class _Answer:
    def outcome(self):
        return {"quietMs": 0}, 0


class Listening:
    def send_async(self, method, params=None, session=None, on_done=None, timeout=None):
        assert method == "Page.setListenedEvents", method
        if on_done is not None:
            on_done(_Answer())
        return _Answer()
