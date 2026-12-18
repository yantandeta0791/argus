"""Lazy public API for LLM integrations."""

from importlib import import_module


def __getattr__(name):
    if name not in __all__:
        raise AttributeError(name)
    module = {
        "LLMRouter": "router",
        "SpendTracker": "tracker",
        "StateCostEntry": "tracker",
    }.get(name, "config")
    return getattr(import_module(f"argus.llm.{module}"), name)


__all__ = [
    "LLMRouter",
    "ModelConfig",
    "SpendConfig",
    "SpendTracker",
    "StateCostEntry",
    "load_config",
]
