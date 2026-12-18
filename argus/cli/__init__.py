"""Argus CLI package."""

from contextlib import contextmanager
import sys


@contextmanager
def readonly_skill_imports():
    """Avoid creating unverified bytecode inside a skill during CLI imports."""
    previous = sys.dont_write_bytecode
    try:
        sys.dont_write_bytecode = True
        yield
    finally:
        sys.dont_write_bytecode = previous
