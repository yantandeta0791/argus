"""Preserve FunctionTool signatures without exposing the original via __wrapped__."""

import asyncio
import inspect
from typing import Any, get_type_hints

from pydantic import BaseModel, ValidationError

from argus.adapters._tool import tool_errors
from argus.security.mediation import gate, retrieval


def _wrap_single_autogen_tool(tool, gateway, agent_role):
    from autogen_core import CancellationToken, tools
    from autogen_core.tools import FunctionTool

    name = getattr(tool, "name", None)
    if not isinstance(name, str):
        name = tool.__name__
    description = getattr(tool, "description", None) or tool.__doc__ or "Secured tool"
    plain = inspect.iscoroutinefunction(tool) or not hasattr(tool, "run_json")
    fn = tool if plain else getattr(tool, "_func", None)

    if isinstance(tool, getattr(tools, "BaseTool", ())) and not isinstance(
        tool, FunctionTool
    ):

        class SecuredTool(tools.BaseTool):
            async def run(self, args, cancellation_token):
                await gate(gateway, "pre_tool_call", agent_role, name, args)
                with tool_errors(gateway):
                    output = await tool.run(args, cancellation_token)
                with retrieval():
                    clean = await gate(gateway, "post_tool_call", output)
                declared = self.return_type()
                if isinstance(declared, type) and issubclass(declared, BaseModel):
                    try:
                        return declared.model_validate(clean)
                    except ValidationError:
                        raise RuntimeError(
                            "Redacted result failed validation"
                        ) from None
                return clean

            def return_value_as_string(self, value):
                return tool.return_value_as_string(value)

        return SecuredTool(
            tool.args_type(),
            tool.return_type(),
            name,
            description,
            strict=tool.schema.get("strict", False),
        )

    async def secured(**kwargs):
        token = kwargs.pop("cancellation_token", None)
        await gate(gateway, "pre_tool_call", agent_role, name, kwargs)
        with tool_errors(gateway):
            if plain:
                if token is not None:
                    kwargs["cancellation_token"] = token
                output = await asyncio.to_thread(tool, **kwargs)
                if inspect.isawaitable(output):
                    output = await output
            else:
                output = await tool.run_json(kwargs, token or CancellationToken())
        with retrieval():
            return await gate(gateway, "post_tool_call", output)

    secured.__name__ = name
    if inspect.isfunction(fn) or inspect.ismethod(fn):
        signature = inspect.signature(fn)
        hints = get_type_hints(fn, include_extras=True)
        secured.__signature__ = signature
        secured.__annotations__ = {k: hints.get(k, Any) for k in signature.parameters}
        secured.__annotations__["return"] = hints.get("return", Any)
    return FunctionTool(secured, description=description, name=name)


def wrap_tools(tools, gateway, agent_role="default"):
    return [_wrap_single_autogen_tool(t, gateway, agent_role) for t in tools]
