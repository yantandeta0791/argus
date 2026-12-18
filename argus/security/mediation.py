"""Shared async bridge for SDK gateways and legacy synchronous implementations."""

import asyncio
import inspect
from contextlib import contextmanager

from argus.security.identity import reset_caller_context, set_caller_context
from argus.security.provenance import mark_retrieval, reset_provenance, set_provenance


async def gate(gateway, name, *args, **kwargs):
    method = getattr(gateway, "a" + name, None)
    if inspect.iscoroutinefunction(method):
        return await method(*args, **kwargs)
    return await asyncio.to_thread(getattr(gateway, name), *args, **kwargs)


@contextmanager
def caller(caller_id, hop_depth):
    tokens = set_caller_context(caller_id, hop_depth) if caller_id is not None else None
    try:
        yield
    finally:
        if tokens:
            reset_caller_context(tokens)


@contextmanager
def retrieval():
    """Keep successful retrievals tainted. No data crosses the boundary on failure."""
    tokens = set_provenance("untrusted_retrieval")
    try:
        yield
    finally:
        reset_provenance(tokens)
    mark_retrieval()
