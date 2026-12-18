"""Bounded pattern matching for text and structured tool results."""

import re

import regex

from argus.security.events import GateType, SecurityEvent
from argus.security.payload import (
    BinaryText,
    EnumKey,
    EnumView,
    ModelFields,
    normalize,
)
from argus.security.prompt_shield.shield import MAX_TEXT

REPLACEMENT = "[REDACTED]"
_NON_SECRET_TOKENS = {
    "max_token",
    "max_tokens",
    "total_token",
    "total_tokens",
    "prompt_token",
    "prompt_tokens",
    "completion_token",
    "completion_tokens",
    "input_token",
    "input_tokens",
    "output_token",
    "output_tokens",
    "cached_token",
    "cached_tokens",
    "reasoning_token",
    "reasoning_tokens",
    "num_token",
    "num_tokens",
    "n_token",
    "n_tokens",
    "page_token",
    "next_token",
    "next_page_token",
    "prev_page_token",
    "previous_page_token",
    "cursor_token",
    "continuation_token",
    "pad_token",
}
_NON_SECRET_TOKEN_PREFIX = (
    r"(?:max|total|prompt|completion|input|output|cached|reasoning|num|n|"
    r"page|next|next[_-]?page|prev[_-]?page|previous[_-]?page|cursor|continuation|pad)"
)
_KEY = (
    r"(?:api[_-]?key|password|passwd|(?:aws[_-]?)?secret[_-]?(?:access[_-]?)?key|"
    r"(?:signing|access)[_-]?key|webhook_secret|secret|"
    r"(?<![A-Za-z0-9_-])[_-]*+(?!" + _NON_SECRET_TOKEN_PREFIX + r"[_-]?tokens?\b)"
    r"(?:[A-Za-z0-9]++[_-]++)*+[A-Za-z0-9]{0,32}token|"
    r"authorization|client_secret|private[_-]?key)"
)
_STRUCTURED_ASSIGN = regex.compile(
    r"""(?i)["']?""" + _KEY + r"""["']?\s*[=:]\s*(?=[\[{])"""
)
SENSITIVE = re.compile(
    r"(?:^|_)(?:password|passwd|secret|(?:aws_?)?secret_?(?:access_?)?key|api_?key|private_?key|authorization|(?:signing|access)_?key)$"
)


_SENSITIVE_KEY = regex.compile(
    r"(?i)^(?:"
    + _KEY
    + r"|[A-Za-z0-9_-]*(?:password|passwd|api[_-]?key|secret(?:[_-]?key)?|private[_-]?key))$"
)


def _sensitive(key, value):
    norm = (
        re.sub(r"[./:\s-]+", "_", re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", key))
        .strip("_")
        .lower()
    )
    if any(norm == ns or norm.endswith("_" + ns) for ns in _NON_SECRET_TOKENS):
        return False
    if SENSITIVE.search(norm):
        return True
    if not _SENSITIVE_KEY.fullmatch(norm):
        return False
    if norm == "token" or norm.endswith("token"):
        return isinstance(value, (str, dict, list))
    return True


SECRET_PATTERNS = [
    (
        r"(?s)-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----.*?(?:-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----|\Z)",
        "private_key",
    ),
    (r"(?i)\b[a-z][a-z0-9+.-]{0,31}://[^\s/@]+@[^\s/]+", "credential_url"),
    (r"(?i)Bearer\s+[A-Za-z0-9\-._~+/=]+", "bearer_token"),
    (
        r"""(?i)["']?"""
        + _KEY
        + r"""["']?\s*[=:]\s*(?!["']?\[REDACTED\]["']?)(?:"(?:[^"\\]++|\\.)*"|'[^']*'|[^\s,;}]+)""",
        "generic_api_key",
    ),
    (r"(?i)(?<![A-Za-z0-9_-])sk-(?!learn-)(?:proj-)?[A-Za-z0-9_-]{20,}", "openai_key"),
    (r"(?i)gh[pousr]_[A-Za-z0-9]{32,}", "github_token"),
    (r"(?i)github_pat_[A-Za-z0-9_]{36,}", "github_pat"),
    (r"(?:AKIA|ASIA)[0-9A-Z]{16}", "aws_access_key"),
    (r"(?i)glpat-[\w-]{12,}", "gitlab"),
    (r"(?i)(?:sk|rk)_live_[A-Za-z0-9]{12,}", "stripe"),
    (r"AIza[\w-]{35,}", "google"),
    (r"(?i)npm_[a-zA-Z0-9]{20,}", "npm"),
    (r"(?<![\w-])eyJ[\w-]++\.[\w-]++\.[\w-]*+", "jwt"),
    (r"xox[baprs]-[\w-]+", "slack"),
    (
        r"(?<![\w.%+-])[\w.%+-]++@(?!(?:[\w-]+\.)+(?i:png|jpe?g|gif|webp|tiff?|icns|svg|heic|avif|bmp|ico)(?![\w-]|\.[A-Za-z0-9_-]))(?:[\w-]++\.(?=[\w-]))++[a-zA-Z]{2,}+",
        "email",
    ),
]


def _balanced_end(text: str, start: int, unclosed: set[int], budget: list[int]) -> int:
    """Find matching closer for '{'/'[' at start; O(N) total via unclosed memo + budget."""
    if start in unclosed or start >= len(text) or text[start] not in "{[":
        return -1
    stack: list[tuple[int, str]] = [(start, "]" if text[start] == "[" else "}")]
    in_quote: str | None = None
    escaped = False
    i = start + 1
    n = len(text)
    while i < n and stack:
        if budget[0] <= 0:
            unclosed.add(start)
            return -1
        budget[0] -= 1
        ch = text[i]
        if in_quote is not None:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == in_quote:
                in_quote = None
        else:
            if ch in ('"', "'"):
                in_quote = ch
            elif ch == "{":
                stack.append((i, "}"))
            elif ch == "[":
                stack.append((i, "]"))
            elif ch == stack[-1][1]:
                stack.pop()
        i += 1
    if not stack:
        return i
    for open_idx, _ in stack:
        unclosed.add(open_idx)
    return -1


def _redact_nested_assignments(text: str) -> tuple[str, bool]:
    """Replace sensitive key assignments whose value is a nested {...} or [...]."""
    if "{" not in text and "[" not in text:
        return text, False
    match = _STRUCTURED_ASSIGN.search(text)
    if match is None:
        return text, False
    out: list[str] = []
    pos = 0
    changed = False
    unclosed: set[int] = set()
    budget = [max(4096, 2 * len(text))]
    while match is not None:
        end = _balanced_end(text, match.end(), unclosed, budget)
        if end == -1:
            # Fail closed on truncated, malformed, or budget-exhausted nested
            # secret assignments: redact from the assignment through EOF.
            out.append(text[pos : match.start()])
            out.append(REPLACEMENT)
            return "".join(out), True
        out.append(text[pos : match.start()])
        out.append(REPLACEMENT)
        pos = end
        changed = True
        match = _STRUCTURED_ASSIGN.search(text, pos)
    if not changed:
        return text, False
    out.append(text[pos:])
    return "".join(out), True


_JSON_STRING_RE = re.compile(r'"(?:[^"\\]|\\.)*"')
_LONE_SURROGATE_RE = re.compile(r"[\ud800-\udfff]")


def _decode_json_strings_in_place(text: str) -> str:
    """Decode \\uXXXX and \\/ escapes inside valid JSON strings, keeping layout intact."""
    if "\\u" not in text and "\\/" not in text:
        return text
    import json

    def _repl(match: re.Match[str]) -> str:
        raw = match.group(0)
        if "\\u" not in raw and "\\/" not in raw:
            return raw
        try:
            out = json.dumps(json.loads(raw), ensure_ascii=False)
        except ValueError:
            return raw
        return _LONE_SURROGATE_RE.sub(lambda m: f"\\u{ord(m.group(0)):04x}", out)

    return _JSON_STRING_RE.sub(_repl, text)


class SecretRedactor:
    def __init__(self, event_sink=None, extra_patterns=None):
        self._patterns = [
            ((re if label == "email" else regex).compile(p), label)
            for p, label in SECRET_PATTERNS
        ]
        self._custom = list(
            (regex.compile(p), f"custom_secret_{i}")
            for i, p in enumerate(extra_patterns or [])
        )
        self._event_sink = event_sink

    def _record(self, label):
        if self._event_sink:
            self._event_sink(
                SecurityEvent.from_context(
                    gate=GateType.REDACTION,
                    outcome="redacted",
                    rule_triggered=label,
                    blocked_value=REPLACEMENT,
                )
            )
        return REPLACEMENT

    def _silent(self) -> "SecretRedactor":
        clone = object.__new__(SecretRedactor)
        clone._patterns = self._patterns
        clone._custom = self._custom
        clone._event_sink = None
        return clone

    @staticmethod
    def _merge_spans(
        spans: list[tuple[int, int, str]],
    ) -> tuple[list[tuple[int, int]], list[str]]:
        ordered = sorted(spans, key=lambda item: (item[0], item[1]))
        merged: list[tuple[int, int]] = []
        labels: list[str] = []
        seen: set[str] = set()
        for start, end, label in ordered:
            if label not in seen:
                seen.add(label)
                labels.append(label)
            if merged and start <= merged[-1][1]:
                if end > merged[-1][1]:
                    merged[-1] = (merged[-1][0], end)
            else:
                merged.append((start, end))
        return merged, labels

    @staticmethod
    def _replace_spans(text: str, spans: list[tuple[int, int]]) -> str:
        pieces: list[str] = []
        pos = 0
        for start, end in spans:
            pieces.append(text[pos:start])
            pieces.append(REPLACEMENT)
            pos = end
        pieces.append(text[pos:])
        return "".join(pieces)

    @staticmethod
    def _reconcile_wire(
        orig, wired, cleaned_full, cleaned_wire, has_escape: bool
    ) -> tuple[bool, object]:
        if type(orig) is not type(wired):
            return False, None
        if cleaned_wire == REPLACEMENT:
            return True, REPLACEMENT
        if isinstance(orig, dict):
            if (
                list(orig.keys()) != list(wired.keys())
                or not isinstance(cleaned_full, dict)
                or not isinstance(cleaned_wire, dict)
                or len(cleaned_full) != len(orig)
                or len(cleaned_wire) != len(orig)
            ):
                return False, None
            out = {}
            for (ok, ov), wv, (cfk, cfv), (cwk, cwv) in zip(
                orig.items(),
                wired.values(),
                cleaned_full.items(),
                cleaned_wire.items(),
            ):
                if cfk != ok and cwk != REPLACEMENT:
                    return False, None
                safe, val = SecretRedactor._reconcile_wire(ov, wv, cfv, cwv, has_escape)
                if not safe:
                    return False, None
                out[cwk] = val
            return True, out
        if isinstance(orig, list):
            if (
                len(orig) != len(wired)
                or not isinstance(cleaned_full, list)
                or not isinstance(cleaned_wire, list)
            ):
                return False, None
            out = []
            for o, w, cf, cw in zip(orig, wired, cleaned_full, cleaned_wire):
                safe, val = SecretRedactor._reconcile_wire(o, w, cf, cw, has_escape)
                if not safe:
                    return False, None
                out.append(val)
            return True, out
        if orig != wired and wired != REPLACEMENT:
            if (cleaned_full != orig and cleaned_wire != cleaned_full) or has_escape:
                return True, REPLACEMENT
        return True, cleaned_wire

    @staticmethod
    def _merge_redacted_trees(orig, a, b):
        if a == b:
            return a
        if a == REPLACEMENT or b == REPLACEMENT:
            return REPLACEMENT
        if isinstance(orig, dict) and isinstance(a, dict) and isinstance(b, dict):
            if len(a) != len(orig) or len(b) != len(orig):
                return REPLACEMENT
            out = {}
            for (ok, ov), (ak, av), (bk, bv) in zip(orig.items(), a.items(), b.items()):
                key = (
                    REPLACEMENT
                    if ak == REPLACEMENT or bk == REPLACEMENT or ak != bk
                    else ak
                )
                if key in out:
                    return REPLACEMENT
                out[key] = SecretRedactor._merge_redacted_trees(ov, av, bv)
            return out
        if isinstance(orig, list) and isinstance(a, list) and isinstance(b, list):
            if len(a) != len(orig) or len(b) != len(orig):
                return REPLACEMENT
            return [
                SecretRedactor._merge_redacted_trees(o, av, bv)
                for o, av, bv in zip(orig, a, b)
            ]
        if a == orig:
            return b
        if b == orig:
            return a
        return REPLACEMENT

    def _find_custom_spans(self, text: str) -> list[tuple[int, int, str]]:
        spans: list[tuple[int, int, str]] = []
        for pat, label in self._custom:
            for m in pat.finditer(text, timeout=0.02):
                if m.end() > m.start():
                    spans.append((m.start(), m.end(), label))
        return spans

    def redact(
        self,
        text: str,
        *,
        skip_labels: set[str] | None = None,
        _apply_custom: bool = True,
    ) -> str:
        if len(text) > MAX_TEXT:
            return self._record("size_limit")
        if (
            not skip_labels
            and text != REPLACEMENT
            and text.lstrip().startswith(("{", "["))
        ):
            import json

            shadowed: list[tuple[str, object]] = []

            def _track_dups(pairs):
                obj = {}
                for k, v in pairs:
                    if k in obj:
                        shadowed.append((k, obj[k]))
                    obj[k] = v
                return obj

            try:
                parsed = json.loads(text, object_pairs_hook=_track_dups)
            except json.JSONDecodeError:
                parsed = None
            except (RecursionError, ValueError):
                return self._record("parse_limit")
            if isinstance(parsed, (dict, list)):
                separators = (",", ":") if '": ' not in text else (", ", ": ")
                decoded_text = (
                    _decode_json_strings_in_place(text)
                    if (_apply_custom and self._custom)
                    else text
                )
                # Duplicate JSON keys are a parser-differential smuggling
                # vector: fail closed if any shadowed or active entry contains
                # a secret (built-in, sensitive key, or custom pattern).
                if shadowed:
                    silent = self._silent()
                    try:
                        shadow_hit = any(
                            silent._clean({k: v}, _apply_custom=_apply_custom) != {k: v}
                            for k, v in shadowed
                        )
                        active_hit = (
                            silent._clean(parsed, _apply_custom=_apply_custom) != parsed
                        )
                    except RecursionError:
                        return self._record("recursion_limit")
                    if shadow_hit or active_hit:
                        return self._record("duplicate_key")
                    if _apply_custom:
                        for pat, label in self._custom:
                            try:
                                if pat.search(text, timeout=0.02) or (
                                    decoded_text != text
                                    and pat.search(decoded_text, timeout=0.02)
                                ):
                                    return self._record(label)
                            except TimeoutError:
                                return self._record("scan_timeout")
                if not (_apply_custom and self._custom):
                    try:
                        cleaned = self._clean(parsed, _apply_custom=False)
                    except RecursionError:
                        return self._record("recursion_limit")
                    if cleaned != parsed:
                        text = json.dumps(
                            cleaned,
                            ensure_ascii="\\u" in text,
                            separators=separators,
                        )
                else:
                    try:
                        raw_spans = self._find_custom_spans(text)
                        dec_spans = (
                            self._find_custom_spans(decoded_text)
                            if decoded_text != text
                            else raw_spans
                        )
                    except TimeoutError:
                        return self._record("scan_timeout")
                    if not raw_spans and not dec_spans:
                        try:
                            cleaned = self._clean(parsed)
                        except RecursionError:
                            return self._record("recursion_limit")
                        if cleaned != parsed:
                            text = json.dumps(
                                cleaned,
                                ensure_ascii="\\u" in text,
                                separators=separators,
                            )
                    elif decoded_text == text or not raw_spans or not dec_spans:
                        src, spans = (
                            (decoded_text, dec_spans)
                            if dec_spans
                            else (text, raw_spans)
                        )
                        has_escape = decoded_text != text and src is text
                        merged, labels = self._merge_spans(spans)
                        wire = self._replace_spans(src, merged)
                        try:
                            parsed_wire = json.loads(wire)
                        except json.JSONDecodeError:
                            parsed_wire = None
                        except (RecursionError, ValueError):
                            return self._record("parse_limit")
                        if not isinstance(parsed_wire, (dict, list)):
                            # Wire replacement broke JSON syntax (e.g. number or
                            # structural match). Only keep `wire` if there are no
                            # escapes that could truncate a wire match and the
                            # parsed JSON had no other secrets to redact.
                            try:
                                if (
                                    "\\" in text
                                    or self._silent()._clean(parsed) != parsed
                                ):
                                    return self._record(labels[0])
                            except RecursionError:
                                return self._record("recursion_limit")
                            for label in labels:
                                self._record(label)
                            text = wire
                        else:
                            try:
                                silent = self._silent()
                                cleaned_full = silent._clean(parsed)
                                cleaned_wire = silent._clean(parsed_wire)
                                safe, reconciled = self._reconcile_wire(
                                    parsed,
                                    parsed_wire,
                                    cleaned_full,
                                    cleaned_wire,
                                    has_escape,
                                )
                            except RecursionError:
                                return self._record("recursion_limit")
                            if not safe:
                                return self._record(labels[0])
                            for label in labels:
                                self._record(label)
                            if reconciled != parsed_wire:
                                if cleaned_wire != parsed_wire:
                                    try:
                                        self._clean(parsed_wire)
                                    except RecursionError:
                                        return self._record("recursion_limit")
                                text = json.dumps(
                                    reconciled,
                                    ensure_ascii="\\u" in text,
                                    separators=separators,
                                )
                            else:
                                text = wire
                    else:
                        # Both raw wire and in-place-decoded JSON matched custom
                        # patterns; combine both redactions so neither raw-escape
                        # nor decoded-layout patterns can be bypassed.
                        raw_merged, raw_labels = self._merge_spans(raw_spans)
                        dec_merged, dec_labels = self._merge_spans(dec_spans)
                        labels = list(dict.fromkeys([*raw_labels, *dec_labels]))
                        raw_wire = self._replace_spans(text, raw_merged)
                        dec_wire = self._replace_spans(decoded_text, dec_merged)
                        try:
                            parsed_raw = json.loads(raw_wire)
                            parsed_dec = json.loads(dec_wire)
                        except json.JSONDecodeError:
                            return self._record(labels[0])
                        except (RecursionError, ValueError):
                            return self._record("parse_limit")
                        if not isinstance(parsed_raw, (dict, list)) or not isinstance(
                            parsed_dec, (dict, list)
                        ):
                            return self._record(labels[0])
                        try:
                            silent = self._silent()
                            cleaned_full = silent._clean(parsed)
                            cleaned_raw = silent._clean(parsed_raw)
                            cleaned_dec = silent._clean(parsed_dec)
                            safe_raw, rec_raw = self._reconcile_wire(
                                parsed, parsed_raw, cleaned_full, cleaned_raw, True
                            )
                            safe_dec, rec_dec = self._reconcile_wire(
                                parsed, parsed_dec, cleaned_full, cleaned_dec, False
                            )
                            if not safe_raw or not safe_dec:
                                return self._record(labels[0])
                            combined = self._merge_redacted_trees(
                                parsed, rec_raw, rec_dec
                            )
                        except RecursionError:
                            return self._record("recursion_limit")
                        if combined == REPLACEMENT:
                            return self._record(labels[0])
                        for label in labels:
                            self._record(label)
                        if cleaned_dec != parsed_dec:
                            try:
                                self._clean(parsed_dec)
                            except RecursionError:
                                return self._record("recursion_limit")
                        text = json.dumps(
                            combined,
                            ensure_ascii="\\u" in text,
                            separators=separators,
                        )
        if (":" in text or "=" in text) and ("{" in text or "[" in text):
            text, nested_changed = _redact_nested_assignments(text)
            if nested_changed:
                self._record("generic_api_key")
        lower = text.lower() if len(text) > 4096 else None
        for pattern, label in self._patterns:
            if skip_labels and label in skip_labels:
                continue
            if lower is not None:
                if label == "generic_api_key" and (
                    (":" not in text and "=" not in text)
                    or not any(
                        word in lower
                        for word in (
                            "key",
                            "password",
                            "passwd",
                            "secret",
                            "token",
                            "authorization",
                        )
                    )
                ):
                    continue
                if (
                    label == "aws_access_key"
                    and "AKIA" not in text
                    and "ASIA" not in text
                ):
                    continue
                if label == "google" and "AIza" not in text:
                    continue
                if label == "email" and "@" not in text:
                    continue
            # Unbounded multi-line fields must see the whole input. Token
            # prefixes can be searched in overlapping windows, extending any
            # edge match against the original text before replacing it.
            if (
                label
                in {
                    "openai_key",
                    "github_token",
                    "github_pat",
                    "aws_access_key",
                    "gitlab",
                    "stripe",
                    "google",
                    "npm",
                    "slack",
                }
                and len(text) > 65536
            ):
                pieces = []
                start = pos = 0
                while pos < len(text):
                    end = min(pos + 65536, len(text))
                    match = pattern.search(text, pos, end)
                    if match is None:
                        if end == len(text):
                            break
                        pos = end - 256
                        continue
                    if match.end() == end:
                        match = pattern.match(text, match.start())
                    pieces.extend((text[start : match.start()], REPLACEMENT))
                    start = pos = match.end()
                if pieces:
                    self._record(label)
                    text = "".join([*pieces, text[start:]])
            else:
                text, count = pattern.subn(REPLACEMENT, text)
                if count:
                    self._record(label)
        if _apply_custom:
            for pattern, label in self._custom:
                try:
                    text, count = pattern.subn(REPLACEMENT, text, timeout=0.02)
                except TimeoutError:
                    return self._record("scan_timeout")
                if count:
                    self._record(label)
        return text

    def clean(self, value):
        return self._clean(normalize(value))

    def _clean(self, value, *, _apply_custom: bool = True):
        if isinstance(value, EnumView):
            # Name and display text are scan-only. Never emit the projection.
            cleaned = [self._clean(part, _apply_custom=_apply_custom) for part in value]
            return cleaned[0] if cleaned == value else REPLACEMENT
        if isinstance(value, dict):
            result = {}
            for k, v in value.items():
                labels = k.labels if isinstance(k, EnumKey) else ()
                key = self.redact(str(k), _apply_custom=_apply_custom)
                if any(
                    self.redact(label, _apply_custom=_apply_custom) != label
                    for label in labels
                    if label
                ):
                    key = REPLACEMENT
                clean = (
                    REPLACEMENT
                    if v == REPLACEMENT
                    else (
                        self._record("sensitive_field")
                        if any(_sensitive(name, v) for name in (k, *labels) if name)
                        else self._clean(v, _apply_custom=_apply_custom)
                    )
                )
                if not isinstance(value, ModelFields) or k not in value.excluded:
                    result[key] = clean
            return result
        if isinstance(value, list):
            return [self._clean(v, _apply_custom=_apply_custom) for v in value]
        if isinstance(value, BinaryText):
            return self.redact(
                value, skip_labels={"email"}, _apply_custom=_apply_custom
            )
        return (
            self.redact(value, _apply_custom=_apply_custom)
            if isinstance(value, str)
            else value
        )
