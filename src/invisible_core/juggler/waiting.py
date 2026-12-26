"""Every wait of a caller's thread, said before it starts.

A consumer that has to know when the thread of a call stops making progress assigns `about_to_wait`: it is called on that thread, right
before the client sleeps, waits for a state of the browser, or waits for a reply that has not arrived. The wrapper uses it for the place
of the reply of the running call among the messages of its client: a place is never held across a wait.
"""
from typing import Callable


def _nobody(for_reply: bool) -> None:
    """The hook of a consumer that does not ask."""


#: Called before every wait, on the thread that is about to wait. `for_reply` is True when what it waits for is the reply of a command
#: already written, False for anything else (a pause, a state of the page). Assigned by the consumer, read at each wait.
about_to_wait: Callable[[bool], None] = _nobody
