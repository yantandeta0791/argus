import re
from typing import Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator


class Constraints(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    allowed_paths: list[str] | None = Field(
        default=None, validation_alias=AliasChoices("allowed_paths", "paths")
    )
    denied_paths: list[str] = []
    allowed_hosts: list[str] | None = None
    denied_hosts: list[str] = []
    arg_patterns: dict[str, str] = {}

    @field_validator("arg_patterns")
    @classmethod
    def validate_patterns(cls, patterns):
        try:
            for pattern in patterns.values():
                re.compile(pattern)
        except re.error as exc:
            raise ValueError("Invalid argument regex") from exc
        return patterns


class ToolRule(Constraints):
    tool: str


class PolicyRule(ToolRule):
    role: str
    effect: Literal["allow", "deny"] = "allow"


class PolicyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    rules: list[PolicyRule] = []
    permissive: bool = False
    role_constraints: dict[str, Constraints] = {}

    def is_empty(self) -> bool:
        return not self.rules
