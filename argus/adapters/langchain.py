"""Lazy LangChain adapter with a strict SDK fallback."""

from dataclasses import replace

from argus.adapters._tool import MediatedTool
from argus.security.payload import normalize


class ArgusToolWrapper(MediatedTool):
    _async_method = "ainvoke"
    _artifact = False
    _id_field = None

    def _restore(self, original, clean):
        if not isinstance(clean, dict):
            return clean
        try:
            from langgraph.types import Command
        except ImportError:
            return clean
        if not isinstance(original, Command):
            return clean
        # Restore control flow only when the destination was unchanged.
        if (
            clean["goto"] != normalize(original.goto)
            or clean["graph"] != original.graph
        ):
            raise RuntimeError("Unsafe command destination")
        update = clean["update"]
        if isinstance(update, dict) and isinstance(update.get("messages"), list):
            from langchain_core.messages import convert_to_messages

            update["messages"] = convert_to_messages(update["messages"])
        return replace(original, update=update, resume=clean["resume"])

    def _injected_id(self, args):
        if self._id_field and args and isinstance(args[0], dict):
            return args[0].get(self._id_field)

    def _unwrap(self, output):
        from langchain_core.messages import ToolMessage

        if isinstance(output, ToolMessage):
            return (
                (output.content, output.artifact) if self._artifact else output.content
            )
        return output

    def _invoke(self, tool, *args, **kwargs):
        call_id = self._injected_id(args)
        if call_id or self._artifact:
            return self._unwrap(
                tool.run(*args, tool_call_id=call_id or "argus", **kwargs)
            )
        return tool.invoke(*args, **kwargs)

    async def _ainvoke(self, tool, *args, **kwargs):
        call_id = self._injected_id(args)
        if call_id or self._artifact:
            return self._unwrap(
                await tool.arun(*args, tool_call_id=call_id or "argus", **kwargs)
            )
        return await super()._ainvoke(tool, *args, **kwargs)

    def invoke(self, input, **kwargs):
        return self._call(input, **kwargs)

    async def ainvoke(self, input, **kwargs):
        return await self._acall(input, **kwargs)

    def _run(self, *args, **kwargs):
        return self.invoke(self._arguments(args, kwargs))

    async def _arun(self, *args, **kwargs):
        return await self.ainvoke(self._arguments(args, kwargs))

    run = _run
    arun = _arun

    def batch(self, inputs, **kwargs):
        return [self.invoke(item, **kwargs) for item in inputs]

    async def abatch(self, inputs, **kwargs):
        return [await self.ainvoke(item, **kwargs) for item in inputs]


def _native(tool, wrapped):
    try:
        from langchain_core.tools import BaseTool
    except ImportError:
        return wrapped
    if not isinstance(tool, BaseTool):
        return wrapped

    from langchain_core.tools import InjectedToolCallId

    schema = tool.args_schema or tool.get_input_schema()
    for name, field in getattr(schema, "model_fields", {}).items():
        if any(
            m is InjectedToolCallId or isinstance(m, InjectedToolCallId)
            for m in field.metadata
        ):
            wrapped._id_field = name
    wrapped._artifact = tool.response_format == "content_and_artifact"

    class SecuredTool(BaseTool):
        def run(self, *args, **kwargs):
            from argus.security.provenance import mark_retrieval

            result = super().run(*args, **kwargs)
            mark_retrieval()
            return result

        def _format(self, result):
            if self.response_format == "content_and_artifact":
                return tuple(result) if isinstance(result, list) else (result, None)
            return result

        def _run(self, *args, **kwargs):
            return self._format(wrapped._run(*args, **kwargs))

        async def _arun(self, *args, **kwargs):
            return self._format(await wrapped._arun(*args, **kwargs))

        async def arun(self, *args, **kwargs):
            # BaseTool dispatches _arun in a child Task. Mark its parent too.
            from argus.security.provenance import mark_retrieval

            result = await super().arun(*args, **kwargs)
            mark_retrieval()
            return result

        def batch(self, inputs, config=None, *, return_exceptions=False, **kwargs):
            from langchain_core.runnables.config import get_config_list

            results = []
            for item, cfg in zip(inputs, get_config_list(config, len(inputs))):
                try:
                    results.append(self.invoke(item, cfg, **kwargs))
                except Exception as exc:
                    if not return_exceptions:
                        raise
                    results.append(exc)
            return results

        async def abatch(
            self, inputs, config=None, *, return_exceptions=False, **kwargs
        ):
            from langchain_core.runnables.config import get_config_list

            results = []
            for item, cfg in zip(inputs, get_config_list(config, len(inputs))):
                try:
                    results.append(await self.ainvoke(item, cfg, **kwargs))
                except Exception as exc:
                    if not return_exceptions:
                        raise
                    results.append(exc)
            return results

    return SecuredTool(
        name=tool.name,
        description=tool.description,
        args_schema=schema,
        metadata=tool.metadata,
        return_direct=tool.return_direct,
        response_format=tool.response_format,
    )


def wrap_tools(tools, gateway, agent_role="default", caller_id=None, hop_depth=0):
    return [
        _native(t, ArgusToolWrapper(t, gateway, agent_role, caller_id, hop_depth))
        for t in tools
    ]
