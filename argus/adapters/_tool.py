"""Strict adapters expose metadata and mediated methods only."""

import asyncio
import inspect
from contextlib import contextmanager

from argus.security.exceptions import ArgusSecurityError
from argus.security.mediation import caller, gate, retrieval


@contextmanager
def tool_errors(gateway):
    """Never send arbitrary exception text, args or tracebacks to a model."""
    try:
        yield
    except BaseException as exc:
        discard = getattr(type(gateway), "discard_call", None)
        if discard:
            discard(gateway)
        if isinstance(exc, ArgusSecurityError) or not isinstance(exc, Exception):
            raise
        raise RuntimeError("Tool failed [REDACTED]") from None


class MediatedTool:
    def __init__(
        self, tool, gateway, agent_role="default", caller_id=None, hop_depth=0
    ):
        self.name = tool.name
        self.description = getattr(tool, "description", "")
        self.args_schema = getattr(tool, "args_schema", None)
        self.metadata = getattr(tool, "metadata", None)
        self._caller_id = caller_id
        self._hop_depth = hop_depth
        name = tool.name

        def invoke(*args, **kwargs):
            data = self._arguments(args, kwargs)
            with caller(caller_id, hop_depth):
                gateway.pre_tool_call(agent_role, name, data)
                with tool_errors(gateway):
                    output = self._invoke(tool, *args, **kwargs)
                with retrieval():
                    return self._restore(output, gateway.post_tool_call(output))

        async def ainvoke(*args, **kwargs):
            data = self._arguments(args, kwargs)
            with caller(caller_id, hop_depth):
                await gate(gateway, "pre_tool_call", agent_role, name, data)
                with tool_errors(gateway):
                    output = await self._ainvoke(tool, *args, **kwargs)
                with retrieval():
                    return self._restore(
                        output, await gate(gateway, "post_tool_call", output)
                    )

        self._call = invoke
        self._acall = ainvoke
        self._fields = (
            list(getattr(self.args_schema, "model_fields", {}))
            if isinstance(self.args_schema, type)
            else []
        )

    def _restore(self, original, clean):
        return clean

    def _arguments(self, args, kwargs):
        if len(args) == 1 and isinstance(args[0], dict):
            return {**args[0], **kwargs}
        names = self._fields or ["input"]
        return {
            **{
                names[i] if i < len(names) else f"arg{i}": v for i, v in enumerate(args)
            },
            **kwargs,
        }

    async def _ainvoke(self, tool, *args, **kwargs):
        method = getattr(tool, self._async_method, None)
        if method is None:
            return await asyncio.to_thread(self._invoke, tool, *args, **kwargs)
        result = method(*args, **kwargs)
        return await result if inspect.isawaitable(result) else result
