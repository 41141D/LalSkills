"""Observer control through the settings table (architecture §9.1, P16). No sockets or signals needed."""

from __future__ import annotations

from datetime import timedelta

from lallite.core.store import Store
from lallite.core.util import fmt, parse


def request_stop(store: Store) -> dict:
    with store.write():
        store.set_setting("observer.control", "stop")
        store.audit("cli", "observer.stop")
    return {"requested": "stop"}


def pause(store: Store, minutes: int) -> dict:
    until = fmt(parse(store.clock.now()) + timedelta(minutes=minutes))
    with store.write():
        store.set_setting("observer.paused_until", until)
        store.audit("cli", "observer.pause", until=until)
    return {"paused_until": until}


def resume(store: Store) -> dict:
    with store.write():
        store.set_setting("observer.paused_until", None)
        store.audit("cli", "observer.resume")
    return {"paused_until": None}
