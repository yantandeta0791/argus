"""CrewAI's structured conversion binds to the secured _run method."""

from argus.adapters._tool import MediatedTool


class ArgusCrewAIToolWrapper(MediatedTool):
    _async_method = "arun"

    def _invoke(self, tool, *args, **kwargs):
        return tool.run(*args, **kwargs)

    def run(self, *args, **kwargs):
        return self._call(*args, **kwargs)

    async def arun(self, *args, **kwargs):
        return await self._acall(*args, **kwargs)

    _run = run
    _arun = arun


def _native(tool, wrapped):
    try:
        from crewai.tools import BaseTool
    except ImportError:
        return wrapped
    if not isinstance(tool, BaseTool):
        return wrapped

    class SecuredTool(BaseTool):
        def _run(self, *args, **kwargs):
            return wrapped.run(*args, **kwargs)

        async def _arun(self, *args, **kwargs):
            return await wrapped.arun(*args, **kwargs)

        arun = _arun

    return SecuredTool(
        name=tool.name,
        description=tool.description,
        args_schema=tool.args_schema,
        result_as_answer=tool.result_as_answer,
        max_usage_count=tool.max_usage_count,
    )


def wrap_tools(tools, gateway, agent_role="default", caller_id=None, hop_depth=0):
    return [
        _native(t, ArgusCrewAIToolWrapper(t, gateway, agent_role, caller_id, hop_depth))
        for t in tools
    ]
