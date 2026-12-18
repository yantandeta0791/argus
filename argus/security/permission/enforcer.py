"""Deny-first evaluation of normalized arguments."""

import ipaddress
import os
import re
import socket
import sys
import unicodedata
from fnmatch import fnmatchcase
from itertools import chain
from urllib.parse import unquote, urlsplit

import regex

from argus.security.exceptions import PermissionDeniedError
from argus.security.payload import PathText, leaves, normalize
from argus.security.permission.policy import PolicyConfig

_URL = re.compile(
    r"(?P<special>(?<![\w+.-])(?:https?|wss?|ftp):)/*"
    r"|[a-z][a-z0-9+.\-]{0,31}://|(?<![\w./:\-])//",
    re.I,
)
_CONTENT_KEYS = {"content", "body", "text", "code", "data", "message", "script"}
_HOST_KEY = re.compile(
    r"(?:^|_)(?:urls?|uris?|hosts?|hostnames?|domains?|endpoints?|servers?|webhooks?|callbacks?)(?:_|$)"
)
_PATH_KEYS = set(
    "path paths file files filename filepath file_path directory source destination src dest output_file input_file target dir cwd root".split()
)
_LIMIT = 131072


def _key(key):
    key = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", key)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", key).lower().replace("-", "_")


def canonical_host(host):
    host = unicodedata.normalize("NFKC", host).lower()
    if not host.isascii():
        host = host.encode("idna").decode("ascii")
    host = host.rstrip(".")
    try:
        ip = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        try:
            return socket.inet_ntoa(socket.inet_aton(host))
        except (ValueError, OSError, OverflowError):
            return host
    return str(getattr(ip, "ipv4_mapped", None) or ip)


def _authorities(prefix, tail):
    # Only inspect the authority. Path and query punctuation has no bearing on
    # the destination. Check both interpretations of whitespace in userinfo.
    authority = re.split(r"[/#?]", tail, maxsplit=1)[0]
    if "@" in authority:
        yield prefix + authority.rsplit("@", 1)[1].split(" ", 1)[0].rstrip(
            "'\");,|}>”’"
        )
    token = re.split(r"""[\s<>"“”]""", authority, maxsplit=1)[0].rstrip("',;|}’")
    for opening, closing in (("(", ")"), ("[", "]")):
        extra = token.count(closing) - token.count(opening)
        if extra > 0 and token.endswith(closing * extra):
            token = token[:-extra]
    if token or prefix not in ("", "//"):
        yield prefix + token


def _urls(text, named, code=False, normalize_backslashes=True):
    text = text.strip().replace("\\/", "/")
    if normalize_backslashes:
        text = text.replace("\\", "/")
    matches = list(_URL.finditer(text))
    # A named field can also be a bare host, including host:port or IPv6.
    before = text[: matches[0].start()] if matches else text
    if named and before and not before.startswith(("/", "./", "../", "~/", "#")):
        if not matches or "/" in before:
            if "@" in before:
                yield from _authorities("", before)
            for token in re.split(
                r"[\s,;|]+", before.split("/", 1)[0].split("?", 1)[0]
            ):
                if token:
                    yield token
    for i, match in enumerate(matches):
        prefix = match.group()
        if match["special"]:
            prefix = match["special"] + "//"
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        tail = text[match.end() : end]
        if (
            prefix == "//"
            and code
            and re.fullmatch(r"[\w.-]+\.(?:js|ts|jsx|tsx)", tail)
        ):
            continue
        yield from _authorities(prefix, tail)


def destinations(data):
    for key, value in leaves(data):
        if not isinstance(value, str):
            continue
        key = _key(key)
        named = key in {
            "link",
            "href",
            "address",
            "baseurl",
            "ip",
            "proxy",
            "target",
            "site",
            "origin",
        } or _HOST_KEY.search(key)
        # URL parsers remove ASCII tabs/newlines even inside the authority.
        text = re.sub(r"[\t\n\r]+(?=[a-zA-Z][a-zA-Z0-9+.\-]{0,31}://)", " ", value)
        text = text.translate({9: None, 10: None, 13: None})
        is_code = key in {"script", "code"}
        urls = _urls(text, named, is_code, normalize_backslashes=False)
        if "\\" in text.replace("\\/", "/"):
            urls = chain(urls, _urls(text, named, is_code, normalize_backslashes=True))
        if text != value:
            # A control character may also separate two complete URLs.
            urls = chain(
                urls, _urls(value, named, is_code, normalize_backslashes=False)
            )
            if "\\" in value.replace("\\/", "/"):
                urls = chain(
                    urls, _urls(value, named, is_code, normalize_backslashes=True)
                )
        for url in urls:
            try:
                if url.count(":") > 1 and "/" not in url and "[" not in url:
                    yield canonical_host(str(ipaddress.IPv6Address(url)))
                    continue
                relative = url.startswith("//")
                if url.endswith("]") and "[" not in url:
                    url = url[:-1]
                parsed = urlsplit(url if "://" in url or relative else "//" + url)
                if parsed.scheme == "file" and parsed.hostname in (None, "localhost"):
                    continue
                if relative and not parsed.netloc:
                    continue
                if (
                    "\\" in parsed.netloc
                    or not parsed.hostname
                    or "%" in parsed.hostname
                ):
                    raise ValueError
                host = canonical_host(parsed.hostname)
                if relative and ":" not in host:
                    labels = host.split(".")
                    if len(labels) < 2 or not all(
                        re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                        for label in labels
                    ):
                        continue
                yield host
            except ValueError:
                yield "[invalid-host]"


def _paths(data):
    """Collect grants separately from broader deny-only interpretations."""
    named_paths, inferred, checks = [], [], []
    optional = False
    for key, value in leaves(data):
        key = _key(key)
        named = key in _PATH_KEYS or key.endswith(("_path", "_file", "_dir"))
        if value is None:
            optional |= named
            continue
        if not isinstance(value, str):
            if named:
                raise ValueError("Invalid path")
            continue
        for part in re.split(r"[,\r\n]", value):
            path = part.strip()
            uri = path.lower().startswith("file:")
            if uri:
                path = unquote(urlsplit(path).path, errors="strict")
            elif not named:
                if path.startswith(("/*", "// ", "//\t")) and ".." not in path.split(
                    "/"
                ):
                    continue
                if not (
                    isinstance(value, PathText)
                    or path.startswith(("/", "./"))
                    or re.match(r"^~[^/\s]*(?:/|$)", path)
                    or ".." in path.split("/")
                ):
                    continue
            checks.append(path)
            # Whitespace can be literal in local filenames. Never grant a
            # path solely because its trimmed spelling was allowed.
            if not uri and part != path and (named or isinstance(value, PathText)):
                checks.append(part)
                named_paths.append(part)
            if named or uri or isinstance(value, PathText):
                named_paths.append(path)
            elif key not in _CONTENT_KEYS:
                inferred.append(path)
    return named_paths or inferred, checks, optional


def _deny_aliases(path):
    # Also check how the argument could resolve on a different execution host
    # or working directory. These aliases must never confer an allow grant.
    if path.startswith("~") and "/" in path:
        suffix = path.split("/", 1)[1]
        yield _path("~/" + suffix)
        yield _path("~*/" + suffix)
    if not path.startswith("/") and ".." in path.split("/"):
        yield _path("/" + path)


def _path(path):
    if not isinstance(path, str) or not path or "\0" in path:
        raise ValueError("Invalid path")
    resolved = os.path.realpath(os.path.expanduser(path))
    return resolved.casefold() if sys.platform in ("darwin", "win32") else resolved


def _matches(value, patterns):
    return any(fnmatchcase(value, p) for p in patterns)


def _targets(values, allowed, denied, canonical, deny):
    include = [canonical(p) for p in allowed or []]
    exclude = [canonical(p) for p in denied]
    if deny:
        return any(_matches(v, include + exclude) for v in values)
    if allowed is not None and not values:
        return False
    return all(
        not _matches(v, exclude) and (allowed is None or _matches(v, include))
        for v in values
    )


def _argument(value, pattern, deny):
    parts = [str(v) for _, v in leaves(value, keys=False)]
    if deny and isinstance(value, dict):
        # A mapping key can itself be a command or forbidden argument.
        parts += [str(v) for k, v in leaves(value) if not k]
    if sum(map(len, parts)) + len(parts) - 1 > _LIMIT:
        raise ValueError("Argument exceeds match budget")
    if not parts:
        return False
    compiled = regex.compile(pattern, regex.DOTALL)
    if deny:
        return any(compiled.search(s, timeout=0.02) for s in [*parts, " ".join(parts)])
    return all(compiled.fullmatch(s, timeout=0.02) for s in parts)


def satisfies(rule, data):
    deny = getattr(rule, "effect", None) == "deny"
    if rule.allowed_paths is not None or rule.denied_paths:
        targets, checks, optional = _paths(data)
        exclusions = [_path(p) for p in rule.denied_paths]
        if deny:
            exclusions.extend(_path(p) for p in rule.allowed_paths or [])
        matched = any(
            _matches(candidate, exclusions)
            for path in checks
            for candidate in (_path(path), *_deny_aliases(path))
        )
        if deny:
            if not matched:
                return False
        elif matched:
            return False
        elif rule.allowed_paths is not None and not (optional and not targets):
            if not _targets(
                [_path(p) for p in targets], rule.allowed_paths, [], _path, False
            ):
                return False
    if rule.allowed_hosts is not None or rule.denied_hosts:
        hosts = set(destinations(data))
        if "[invalid-host]" in hosts:
            raise ValueError("Invalid destination")
        if not _targets(
            hosts, rule.allowed_hosts, rule.denied_hosts, canonical_host, deny
        ):
            return False
    for key, pattern in rule.arg_patterns.items():
        if (
            not isinstance(data, dict)
            or key not in data
            or not _argument(data[key], pattern, deny)
        ):
            return False
    return True


class PermissionEnforcer:
    def __init__(self, config=None):
        self._policy = PolicyConfig.model_validate(
            config if config is not None else {}
        ).model_copy(deep=True)

    def enforce(self, role, tool_name, tool_input=None):
        allowed = self._policy.permissive
        try:
            data = normalize({} if tool_input is None else tool_input)
            for rule in self._policy.rules:
                if rule.role != role or not fnmatchcase(tool_name, rule.tool):
                    continue
                if satisfies(rule, data):
                    if rule.effect == "deny":
                        raise PermissionDeniedError(
                            "permission",
                            tool_name,
                            f"explicit deny role={role} tool={rule.tool}",
                        )
                    allowed = True
            constraints = self._policy.role_constraints.get(role)
            if allowed and (constraints is None or satisfies(constraints, data)):
                return
        except (ValueError, OSError, RuntimeError, regex.error):
            pass
        raise PermissionDeniedError(
            "permission", tool_name, f"role={role} tool={tool_name} denied"
        )
