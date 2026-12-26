"""Say a wait, from a module that must not load the juggler package.

The hook a consumer assigns is `juggler.waiting.about_to_wait`: see there what it is for. Most waits of the core outside `juggler`
(an exchange with a proxy, a download, the end of a process) are in modules that `import invisible_core` loads, and those say the wait
here, before they start it."""
import sys


def about_to_wait() -> None:
    """The calling thread is about to wait for something that is not the reply of a command. With the juggler package never loaded no
    consumer can have assigned the hook, and there is nobody to say it to."""
    waiting = sys.modules.get("invisible_core.juggler.waiting")
    if waiting is not None:
        waiting.about_to_wait(False)
