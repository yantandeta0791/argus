"""Materialize tool-boundary data into inspectable containers and scalar values."""

import re
import sys
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from datetime import date, time, timedelta
from decimal import Decimal
from enum import Enum
from ipaddress import IPv4Address, IPv6Address
from pathlib import PurePath
from urllib.parse import ParseResult, SplitResult
from uuid import UUID

from pydantic import AnyUrl, BaseModel


class PathText(str):
    """Keep relative Path arguments identifiable even under unknown field names."""


class BinaryText(str):
    """Printable ASCII extracted from verified binary media (skips email PII false hits)."""


_VALUES = (
    UUID,
    Decimal,
    date,
    time,
    timedelta,
    IPv4Address,
    IPv6Address,
    PurePath,
    re.Pattern,
    AnyUrl,
)
_RESTORABLE = (Enum, *_VALUES)


def _numpy_value(obj):
    # An instance implies NumPy is already imported. Keep it optional.
    np = sys.modules.get("numpy")
    return np is not None and isinstance(obj, (np.ndarray, np.generic))


class EnumView(list):
    """The first item carries the argument value, the rest are scan-only text."""


class EnumKey(str):
    """A string mapping key with additional spellings for security checks."""

    def __new__(cls, value, labels):
        key = super().__new__(cls, value)
        key.labels = labels
        return key


class ModelFields(dict):
    """Keep excluded fields visible to scanners only."""

    def __init__(self, data, excluded):
        super().__init__(data)
        self.excluded = excluded


def restore_values(original, inspected, clean):
    """Restore known value types only when their entire projection was clean."""
    if isinstance(original, Enum) and isinstance(inspected, EnumView):
        return original if inspected[0] == clean and clean != "[REDACTED]" else clean
    if isinstance(original, _RESTORABLE) or _numpy_value(original):
        return original if inspected == clean else clean
    if isinstance(original, dict) and isinstance(clean, dict):
        # Normalization preserves insertion order and rejects ambiguous keys.
        # Only restore scalar keys whose spelling survived the redactor.
        keys = dict(zip(inspected, original, strict=True))
        result = {}
        for key, value in clean.items():
            if key not in keys or key == "[REDACTED]":
                result[key] = value
                continue
            source = keys[key]
            restored = (
                source
                if isinstance(source, (Enum, UUID))
                or type(source) in (int, float, bool, type(None))
                else key
            )
            result[restored] = restore_values(original[source], inspected[key], value)
        return result
    if isinstance(original, (list, tuple)) and isinstance(clean, list):
        return [
            restore_values(*parts)
            for parts in zip(original, inspected, clean, strict=True)
        ]
    return clean


def normalize(value):
    active = set()

    def visit(obj):
        if len(active) > 128:
            raise ValueError("Payload nesting limit exceeded")
        if type(obj) in (str, PathText, BinaryText, EnumKey):
            obj.encode("utf-8")
            return obj
        if obj is None or type(obj) in (bool, int, float):
            return obj
        if isinstance(obj, Enum):
            if id(obj) in active:
                raise ValueError("Cyclic enum")
            active.add(id(obj))
            try:
                return EnumView([visit(obj.value), visit(obj.name), visit(str(obj))])
            finally:
                active.remove(id(obj))
        if isinstance(obj, str):
            return visit(str.__str__(obj))
        if isinstance(obj, PurePath):
            return visit(PathText(obj))
        if isinstance(obj, (bytes, bytearray, memoryview)):
            return bytes(obj).decode(errors="replace")
        if isinstance(obj, re.Pattern):
            return visit(obj.pattern)
        if isinstance(obj, _VALUES):
            return visit(str(obj))
        if isinstance(obj, (ParseResult, SplitResult)):
            return obj.geturl()
        if id(obj) in active:
            raise ValueError("Cyclic payload")
        active.add(id(obj))
        try:
            if isinstance(obj, BaseModel):
                declared = type(obj).model_fields
                data = {k: getattr(obj, k) for k in declared}
                data.update(
                    {k: getattr(obj, k) for k in type(obj).model_computed_fields}
                )
                data.update(obj.model_extra or {})
                return ModelFields(
                    visit(data), {k for k, field in declared.items() if field.exclude}
                )
            if _numpy_value(obj):
                item = obj.tolist()
                # Extended precision scalars may not have a native equivalent.
                return str(obj) if type(item) is type(obj) else visit(item)
            if isinstance(obj, complex):
                return str(obj)
            if is_dataclass(obj) and not isinstance(obj, type):
                # Unlike asdict, walk fields under the same cycle guard.
                return visit({f.name: getattr(obj, f.name) for f in fields(obj)})
            if isinstance(obj, Mapping):
                result = {}
                for key, item in obj.items():
                    key = visit(key)
                    if isinstance(key, EnumView):
                        if isinstance(key[0], (dict, list)):
                            raise ValueError("Compound mapping key")
                        key = EnumKey(str(key[0]), key[1:])
                    if not isinstance(key, str):
                        if isinstance(key, (dict, list)):
                            raise ValueError("Compound mapping key")
                        key = str(key)
                    if key in result:
                        raise ValueError("Ambiguous mapping key")
                    result[key] = visit(item)
                return (
                    ModelFields(result, obj.excluded)
                    if isinstance(obj, ModelFields)
                    else result
                )
            if isinstance(obj, EnumView):
                return EnumView(visit(v) for v in obj)
            if isinstance(obj, (list, tuple, set, frozenset)):
                return [visit(v) for v in obj]
            attrs = dict(getattr(obj, "__dict__", {}))
            for cls in type(obj).__mro__:
                slots = vars(cls).get("__slots__", ())
                for key in (slots,) if isinstance(slots, str) else slots:
                    if key in ("__dict__", "__weakref__"):
                        continue
                    if key.startswith("__") and not key.endswith("__"):
                        key = "_" + cls.__name__.lstrip("_") + key
                    if hasattr(obj, key):
                        attrs[key] = getattr(obj, key)
            if attrs:
                return visit(attrs)
            if type(obj).__str__ is object.__str__:
                raise ValueError("Opaque payload")
            return str(obj)
        finally:
            active.remove(id(obj))

    try:
        return visit(value)
    except Exception:
        raise ValueError("Cannot safely inspect tool payload") from None


def leaves(value, key="", *, keys=True):
    yield from _leaves(normalize(value), key, keys=keys)


def _leaves(value, key, *, keys):
    """Visit normalized fields. Sequence members inherit their argument name."""
    if isinstance(value, dict):
        for k, v in value.items():
            if keys:
                yield "", k
                if isinstance(k, EnumKey):
                    for label in k.labels:
                        yield "", label
            yield from _leaves(v, k, keys=keys)
    elif isinstance(value, EnumView):
        yield from _leaves(value[0], key, keys=keys)
        for label in value[1:]:
            yield from _leaves(label, "", keys=keys)
    elif isinstance(value, list):
        for v in value:
            yield from _leaves(v, key, keys=keys)
    else:
        yield key, value
