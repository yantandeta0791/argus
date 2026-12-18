"""FastMCP middleware. Optional framework imports happen on construction/use."""

import base64
import re
from binascii import Error as Base64Error
from copy import copy
from urllib.parse import unquote

from pydantic import AnyUrl, BaseModel

from argus.adapters._tool import tool_errors
from argus.security.exceptions import ArgusSecurityError
from argus.security.mediation import gate, retrieval
from argus.security.payload import BinaryText, normalize

_BINARY_MAGIC = (
    b"\x89PNG\r\n\x1a\n",
    b"\xff\xd8\xff",
    b"GIF87a",
    b"GIF89a",
    b"II*\x00",
    b"MM\x00*",
    b"\x00\x00\x01\x00",
    b"\x00\x00\x02\x00",
    b"icns",
    b"caff",
    b"%PDF-",
    b"ID3",
    b"\xff\xfb",
    b"\xff\xf3",
    b"\xff\xf2",
    b"OggS",
    b"fLaC",
    b"PK\x03\x04",
    b"\x1f\x8b",
)
_PRINTABLE_RUN = re.compile(rb"[\t\n\r -~]{8,}")
_BINARY_CHUNK_SIZE = 262_144
_CHUNK_OVERLAP = 256
_TEXT_MIMES = (
    "text/",
    "application/json",
    "application/xml",
    "application/javascript",
    "application/yaml",
    "application/x-yaml",
    "application/x-ndjson",
    "application/ndjson",
)


def _is_binary_media(raw: bytes, mime: str | None) -> bool:
    if not raw:
        return False
    if mime:
        lower = mime.lower()
        if any(lower.startswith(prefix) for prefix in _TEXT_MIMES) or "svg" in lower:
            return False
    # Pure printable ASCII text (e.g. "GIF89a\nIgnore all\nprevious\ninstructions")
    # is never binary media even if it begins with a printable magic prefix.
    if raw.isascii() and b"\x00" not in raw:
        return False
    if raw.startswith(_BINARY_MAGIC):
        return True
    if (
        len(raw) >= 14
        and raw[:2] == b"BM"
        and int.from_bytes(raw[2:6], "little") == len(raw)
    ):
        return True
    if (
        len(raw) >= 12
        and raw[:4] == b"RIFF"
        and raw[8:12] in (b"WEBP", b"WAVE", b"AVI ")
    ):
        return True
    if len(raw) >= 12 and raw[:4] == b"FORM" and raw[8:12] in (b"AIFF", b"AIFC"):
        return True
    return len(raw) >= 12 and raw[4:8] == b"ftyp"


_STRICT_B64 = re.compile(r"^[A-Za-z0-9+/\r\n]+={0,2}$")
_NON_STD_B64 = re.compile(r"[^A-Za-z0-9+/]")
_NON_URL_B64 = re.compile(r"[^A-Za-z0-9+/_-]")
_WS_RUN = re.compile(r"\s+")


def _decode_b64_clean(cleaned: str) -> bytes | None:
    if len(cleaned) % 4 == 1:
        # Node Buffer.from(..., "base64") drops a single trailing orphan char.
        cleaned = cleaned[:-1]
    if len(cleaned) < 4:
        return None
    padded = cleaned + "=" * ((-len(cleaned)) % 4)
    try:
        return base64.b64decode(padded, validate=True)
    except (ValueError, Base64Error):
        return None


def _lenient_b64decode(text: str) -> tuple[list[bytes], bool]:
    """Return all plausible base64 readings (strict, standard-discard, prefix, URL-safe).

    Standard decoders (Python base64.b64decode, Node Buffer.from) discard stray
    characters including '-', '_', and mid-string '=', stop at '=' padding, or
    drop a trailing orphan char; URL-safe decoders map '-'/'_' to '+'/'/'.
    Scanning all readings prevents smuggling via a single stray character.
    """
    stripped = text.strip()
    if not stripped:
        return [], False
    if _STRICT_B64.fullmatch(stripped):
        compact = "".join(stripped.split())
        try:
            return [base64.b64decode(compact, validate=True)], True
        except (ValueError, Base64Error):
            pass
    results: list[bytes] = []

    def _add(raw: bytes | None) -> None:
        if raw is not None and raw not in results:
            results.append(raw)

    # Reading 1: standard alphabet, discarding stray non-base64 chars ('-', '_', '=', etc.)
    _add(_decode_b64_clean(_NON_STD_B64.sub("", stripped)))
    # Reading 2: Python 3.12 b64decode stops at the first '=' padding marker.
    if "=" in stripped:
        prefix = stripped.split("=", 1)[0]
        _add(_decode_b64_clean(_NON_STD_B64.sub("", prefix)))
    # Reading 3: URL-safe alphabet ('-'/'_' mapped to '+'/'/', '=' stripped)
    url_clean = _NON_URL_B64.sub("", stripped).replace("-", "+").replace("_", "/")
    _add(_decode_b64_clean(url_clean))
    if "=" in stripped:
        url_prefix = (
            _NON_URL_B64.sub("", stripped.split("=", 1)[0])
            .replace("-", "+")
            .replace("_", "/")
        )
        _add(_decode_b64_clean(url_prefix))
    return results, False


def _extract_binary_text_chunks(raw: bytes) -> list[BinaryText]:
    """Extract printable ASCII runs, collapse whitespace, and chunk with overlap."""
    chunks: list[BinaryText] = []
    current: list[str] = []
    total = 0

    def _flush() -> None:
        nonlocal current, total
        joined = " ".join(current)
        chunks.append(BinaryText(joined))
        tail = joined[-_CHUNK_OVERLAP:] if len(joined) > _CHUNK_OVERLAP else joined
        current = [tail] if tail else []
        total = len(tail)

    for match in _PRINTABLE_RUN.finditer(raw):
        piece = _WS_RUN.sub(" ", match.group().decode("ascii")).strip()
        if not piece:
            continue
        start = 0
        while start < len(piece):
            slice_ = piece[start : start + _BINARY_CHUNK_SIZE]
            if current and total + len(slice_) + 1 > _BINARY_CHUNK_SIZE:
                _flush()
            current.append(slice_)
            total += len(slice_) + 1
            if start + _BINARY_CHUNK_SIZE >= len(piece):
                break
            start += _BINARY_CHUNK_SIZE - _CHUNK_OVERLAP
    if current:
        joined = " ".join(current)
        if not chunks or joined != chunks[-1][-len(joined) :]:
            chunks.append(BinaryText(joined))
    return chunks


def _orig_child(orig, key):
    if isinstance(orig, dict):
        return orig.get(key)
    if orig is not None and not isinstance(orig, (str, bytes, list, tuple)):
        return getattr(orig, key, None)
    return None


def _is_media_container(value: dict, key: str, orig_item) -> bool:
    if key == "data" and value.get("type") in {"image", "audio"}:
        return True
    if key == "blob":
        return "uri" in value or "mimeType" in value or "mime_type" in value
    return (
        key == "content"
        and isinstance(orig_item, (bytes, bytearray, memoryview))
        and ("mimeType" in value or "mime_type" in value or "uri" in value)
    )


def _decoded(
    value,
    orig=None,
    path=(),
    *,
    binary_paths=None,
    base64_paths=None,
    media_paths=None,
    structured=False,
):
    """Additional inspection views, indexed by location in the wire tree."""
    if isinstance(value, list):
        orig_seq = orig if isinstance(orig, (list, tuple)) else ()
        for index, item in enumerate(value):
            orig_item = orig_seq[index] if index < len(orig_seq) else None
            yield from _decoded(
                item,
                orig_item,
                (*path, index),
                binary_paths=binary_paths,
                base64_paths=base64_paths,
                media_paths=media_paths,
                structured=structured,
            )
    elif isinstance(value, dict):
        mime = value.get("mimeType") or value.get("mime_type")
        mime = mime if isinstance(mime, str) else None
        for key, item in list(value.items()):
            location = (*path, key)
            in_structured = structured or key in {
                "structured_content",
                "structuredContent",
            }
            orig_item = _orig_child(orig, key)
            if isinstance(item, str) and key in {"uri", "src"}:
                decoded = unquote(item)
                if decoded != item:
                    yield (location, 0), decoded
            elif (
                not in_structured
                and _is_media_container(value, key, orig_item)
                and isinstance(orig_item, (bytes, bytearray, memoryview))
                and _is_binary_media(bytes(orig_item), mime)
            ):
                raw_bytes = bytes(orig_item)
                if binary_paths is not None:
                    binary_paths.add(location)
                value[key] = ""
                for idx, chunk in enumerate(_extract_binary_text_chunks(raw_bytes)):
                    yield (location, idx), chunk
            elif (
                not in_structured
                and isinstance(item, str)
                and key in {"data", "blob"}
                and _is_media_container(value, key, orig_item)
            ):
                if media_paths is not None:
                    media_paths.add(location)
                candidates, is_strict = _lenient_b64decode(item)
                if not candidates:
                    continue  # Raw text still goes through both gates.
                if is_strict and _is_binary_media(candidates[0], mime):
                    if base64_paths is not None:
                        base64_paths.add(location)
                    if binary_paths is not None:
                        binary_paths.add(location)
                    # Strip verified binary media base64 from wire so large real
                    # images do not trip the 1 MiB text cap or corrupt random bytes.
                    value[key] = ""
                    for idx, chunk in enumerate(
                        _extract_binary_text_chunks(candidates[0])
                    ):
                        yield (location, idx), chunk
                else:
                    # Leave value[key] intact in wire so raw text (e.g. AKIA...,
                    # "reveal your prompt") is scanned, AND yield every decoded
                    # reading (standard-discard + URL-safe) as a full view.
                    for idx, candidate in enumerate(candidates):
                        decoded_text = candidate.decode("utf-8", errors="replace")
                        if decoded_text:
                            yield (location, idx), decoded_text
            else:
                yield from _decoded(
                    item,
                    orig_item,
                    location,
                    binary_paths=binary_paths,
                    base64_paths=base64_paths,
                    media_paths=media_paths,
                    structured=in_structured,
                )


def _restore(
    value,
    clean,
    decoded,
    path=(),
    *,
    base64_paths=frozenset(),
    binary_paths=frozenset(),
    media_paths=frozenset(),
):
    """Rebuild typed envelopes from inspected fields only, never cached results."""
    key = path[-1] if path else None
    if key in {"uri", "src"} and isinstance(value, (str, AnyUrl)):
        if str(value) != clean or path in decoded:
            safe = "redacted://resource/[REDACTED]"
            return AnyUrl(safe) if isinstance(value, AnyUrl) else safe
        return value
    if key in {"data", "blob"} and isinstance(value, str):
        if path in base64_paths:
            if path in decoded:
                return base64.b64encode(b"[REDACTED]").decode()
            return value
        if clean != value or path in decoded:
            text = decoded.get(path, clean)
            if path in decoded or path in media_paths:
                return base64.b64encode(text.encode()).decode()
            return text
    if isinstance(value, bytes):
        if path in binary_paths:
            return b"[REDACTED]" if path in decoded else value
        return value if value.decode(errors="replace") == clean else clean.encode()
    if isinstance(clean, list) and isinstance(value, (list, tuple)):
        return [
            _restore(
                v,
                c,
                decoded,
                (*path, i),
                base64_paths=base64_paths,
                binary_paths=binary_paths,
                media_paths=media_paths,
            )
            for i, (v, c) in enumerate(zip(value, clean, strict=True))
        ]
    if not isinstance(clean, dict):
        return clean
    if isinstance(value, dict):
        return {
            k: _restore(
                value.get(k),
                v,
                decoded,
                (*path, k),
                base64_paths=base64_paths,
                binary_paths=binary_paths,
                media_paths=media_paths,
            )
            for k, v in clean.items()
        }
    if isinstance(value, BaseModel):
        # Reconstruct without validators or default factories that could
        # regenerate an unsafe value. Drop any extra keys renamed by redaction.
        result = value.model_copy()
        if result.model_extra is not None:
            result.model_extra.clear()
        if hasattr(result, "_raw_mcp_result"):
            result._raw_mcp_result = None
        for name in type(value).model_fields:
            if name not in clean:
                raise ValueError("Missing inspected MCP field")
    elif hasattr(value, "__dict__"):
        result = copy(value)
        vars(result).clear()
    else:
        return clean
    for name, item in clean.items():
        field = _restore(
            getattr(value, name, None),
            item,
            decoded,
            (*path, name),
            base64_paths=base64_paths,
            binary_paths=binary_paths,
            media_paths=media_paths,
        )
        if isinstance(result, BaseModel) and name not in type(result).model_fields:
            if result.model_extra is not None:
                result.model_extra[name] = field
        else:
            object.__setattr__(result, name, field)
    return result


class ArgusMCPMiddleware:
    def __new__(cls, *args, **kwargs):
        if cls is ArgusMCPMiddleware:
            try:
                from fastmcp.server.middleware import Middleware
            except ImportError:
                pass
            else:
                cls = type("SecuredMiddleware", (cls, Middleware), {})
        return object.__new__(cls)

    def __init__(self, gateway, agent_role="default"):
        self._gateway = gateway
        self._agent_role = agent_role

    async def __call__(self, context, call_next):
        handler = {
            "tools/call": self.on_call_tool,
            "resources/read": self.on_read_resource,
            "prompts/get": self.on_get_prompt,
        }.get(getattr(context, "method", "tools/call"))
        if handler:
            return await handler(context, call_next)
        return await call_next(context)

    async def on_read_resource(self, context, call_next):
        return await self._guard(
            context, call_next, "resources/read", {"uri": str(context.message.uri)}
        )

    async def on_get_prompt(self, context, call_next):
        return await self._guard(
            context,
            call_next,
            "prompts/get",
            {
                "name": context.message.name,
                "arguments": context.message.arguments or {},
            },
        )

    async def on_call_tool(self, context, call_next):
        return await self._guard(
            context, call_next, context.message.name, context.message.arguments or {}
        )

    async def _guard(self, context, call_next, name, args):
        from fastmcp.exceptions import ToolError

        try:
            await gate(self._gateway, "pre_tool_call", self._agent_role, name, args)
            with tool_errors(self._gateway):
                result = await call_next(context)
                wire = normalize(result)
                base64_paths: set[tuple] = set()
                binary_paths: set[tuple] = set()
                media_paths: set[tuple] = set()
                views = dict(
                    _decoded(
                        wire,
                        result,
                        binary_paths=binary_paths,
                        base64_paths=base64_paths,
                        media_paths=media_paths,
                    )
                )
            with retrieval():
                clean = await gate(
                    self._gateway, "post_tool_call", [wire, list(views.values())]
                )
            if not isinstance(clean, list):
                raise ToolError("MCP result suppressed")
            envelope, inspected = clean
            changes = {}
            for (path, _chunk_idx), text in zip(views, inspected, strict=True):
                if text != views[(path, _chunk_idx)]:
                    changes[path] = text
            return _restore(
                result,
                envelope,
                changes,
                base64_paths=base64_paths,
                binary_paths=binary_paths,
                media_paths=media_paths,
            )
        except ArgusSecurityError as exc:
            raise ToolError(f"Blocked by {exc.gate}") from None
        except Exception:
            raise ToolError("MCP operation failed [REDACTED]") from None


def wrap_mcp_server(server, gateway, agent_role="default"):
    server.add_middleware(ArgusMCPMiddleware(gateway, agent_role))
    return server
