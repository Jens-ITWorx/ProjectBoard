"""PB-1302: who is acting in this request, for the change log's actor column.

A middleware gives every request its own holder. FastAPI runs sync dependencies and endpoints in worker threads
with a copy of the request context; the copy shares this holder object, so the subject that `identity` stores is
visible to the endpoint's database sessions, whichever thread they run in.
"""
from contextvars import ContextVar

_holder: ContextVar[dict | None] = ContextVar("projectboard_request", default=None)


def start() -> dict:
    holder: dict = {}
    _holder.set(holder)
    return holder


def remember(subject: str, name: str | None = None) -> None:
    holder = _holder.get()
    if holder is not None:
        holder["subject"] = subject
        if name:
            holder["name"] = name


def current() -> dict:
    return _holder.get() or {}
