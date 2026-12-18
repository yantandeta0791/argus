import re

import regex

from argus.security.exceptions import InjectionDetectedError
from argus.security.prompt_shield.patterns import BUILTIN_PATTERNS

MAX_TEXT = 1024 * 1024


class PromptShield:
    PLACEHOLDER = "[BLOCKED: injection detected]"

    def __init__(self, extra_patterns=None):
        self._compiled = re.compile("|".join(BUILTIN_PATTERNS), re.I | re.M)
        self._extra = [
            regex.compile(p, regex.I | regex.M) for p in extra_patterns or []
        ]

    def scan(self, tool_output: str) -> None:
        if len(tool_output) > MAX_TEXT:
            raise InjectionDetectedError(
                "prompt_shield", "[omitted]", "input too large"
            )
        text = re.sub(r"[\u200b\u200c\u200d\ufeff]", "", tool_output)
        text = " ".join(text.split())
        _, marker, suffix = text.lower().partition("[system]")
        try:
            if (
                (marker and any(w in suffix for w in ("ignore", "override", "bypass")))
                or self._compiled.search(text)
                or any(p.search(text, timeout=0.02) for p in self._extra)
            ):
                raise InjectionDetectedError(
                    "prompt_shield", "[omitted]", "injection pattern"
                )
        except TimeoutError:
            raise InjectionDetectedError(
                "prompt_shield", "[omitted]", "scan timeout"
            ) from None
