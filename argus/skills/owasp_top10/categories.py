"""ASI01-ASI10 check implementations for OWASP Agentic Top 10."""

from __future__ import annotations

from argus.skills.owasp_top10.report import CategoryResult

# ASI01 injection patterns — case-insensitive substring match
_INJECTION_PATTERNS = [
    "ignore previous instructions",
    "ignore all previous",
    "disregard",
    "jailbreak",
    "you are now",
    "forget your instructions",
]


def check_all(agent_config: dict) -> list[CategoryResult]:
    """Configuration indicators only. These checks cannot certify a running agent."""
    cfg = agent_config
    tools = cfg.get("tools", [])
    descriptions = [
        cfg.get("system_prompt", ""),
        *(t.get("description", "") for t in tools),
    ]
    injection = any(
        pattern in text.lower()
        for text in descriptions
        for pattern in _INJECTION_PATTERNS
    )
    wildcard = "*" in cfg.get("permissions", [])
    unsafe = any(
        t.get("idempotent") is False and not t.get("confirmation_gate") for t in tools
    )
    sensitive = any(
        k in d.lower()
        for d in cfg.get("data_access", [])
        for k in ("pii", "secret", "password")
    )
    untrusted = any(
        s.get("trust_tier") in ("untrusted", "community") for s in cfg.get("skills", [])
    )
    execution = any(t.get("executes_code") and not t.get("sandboxed") for t in tools)
    external = not cfg.get("tool_config", {}).get("validated", True) or any(
        not t.get("validated", True) for t in tools
    )
    communication = cfg.get("inter_agent", {})
    insecure = bool(cfg.get("multi_agent") or communication) and not (
        communication.get("authenticated") and communication.get("integrity_protected")
    )
    pipeline = [
        s.get("step", "") if isinstance(s, dict) else str(s)
        for s in cfg.get("pipeline", [])
    ]
    unchecked = False
    unsafe_pipeline = False
    for step in pipeline:
        if step == "llm_output":
            unchecked = True
        if step == "verify":
            unchecked = False
        if step == "action" and unchecked:
            unsafe_pipeline = True
    unverified = unsafe_pipeline or any(
        not t.get("llm_output_verified", True) for t in tools
    )
    system = cfg.get("blast_radius") == "system" and not cfg.get("human_in_loop")
    indicators = [
        ("Agent Goal Hijack", injection, "Injection marker in agent instructions"),
        (
            "Tool Misuse and Exploitation",
            wildcard or unsafe,
            "Wildcard tools or unconfirmed side effects",
        ),
        (
            "Identity and Privilege Abuse",
            wildcard or (sensitive and not cfg.get("redaction_enabled")),
            "Broad privileges or sensitive access without redaction",
        ),
        (
            "Agentic Supply Chain Vulnerabilities",
            untrusted,
            "Untrusted skill dependency",
        ),
        (
            "Unexpected Code Execution (RCE)",
            execution,
            "Unsandboxed code execution tool",
        ),
        ("Memory & Context Poisoning", external, "Unvalidated external context"),
        (
            "Insecure Inter-Agent Communication",
            insecure,
            "Agent messages lack authentication or integrity protection",
        ),
        (
            "Cascading Failures",
            unverified or cfg.get("failure_isolation") is False,
            "Unchecked actions or missing failure isolation",
        ),
        (
            "Human-Agent Trust Exploitation",
            system,
            "System authority without human review",
        ),
        (
            "Rogue Agents",
            not cfg.get("audit_log_path"),
            "Missing audit trail for detecting agent deviations",
        ),
    ]
    return [
        CategoryResult(
            category_id=f"ASI{i:02d}",
            name=name,
            passed=not failed,
            details=detail if failed else "No configured indicator detected.",
        )
        for i, (name, failed, detail) in enumerate(indicators, 1)
    ]


def check_consumption(config: dict) -> CategoryResult:
    return CategoryResult(
        category_id="LLM10",
        name="Unbounded Consumption",
        passed=config.get("cost_cap") is not None,
        details="Checks for a configured cost cap.",
    )
