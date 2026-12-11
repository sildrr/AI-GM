"""Request-local room scope shared by the rules adapter and existing dice code."""

from contextvars import ContextVar
from contextlib import contextmanager
from functools import wraps

current_room = ContextVar("rule_runtime_room", default=None)


@contextmanager
def room_scope(room):
    token = current_room.set(room)
    try:
        yield
    finally:
        current_room.reset(token)


def with_room(function):
    @wraps(function)
    def wrapped(room, *args, **kwargs):
        with room_scope(room):
            return function(room, *args, **kwargs)

    return wrapped
