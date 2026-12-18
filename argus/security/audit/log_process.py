"""Single-writer UNIX audit service. ACK only after a durable append."""

import asyncio
import fcntl
import json
import os
import stat
import sys
from contextlib import suppress
from datetime import UTC, datetime
from uuid import uuid4

from argus.security.audit.chain import GENESIS_HASH, build_entry


def resume(log):
    """Bound startup work by the last two record sizes, leaving log at EOF."""
    size = log.seek(0, os.SEEK_END)
    chunk = 8192
    if size <= chunk:
        # Retain exact line diagnostics and legacy warnings for small logs.
        log.seek(0)
        return _check_small_log(log)
    end = size
    blocks = []
    delimiters = 0
    limit = 32 * 1024 * 1024
    while end and delimiters < 3:
        start = max(0, end - chunk)
        log.seek(start)
        block = log.read(end - start)
        if end == size and not block.endswith(b"\n"):
            raise ValueError(
                f"Incomplete audit entry at EOF (byte {size}). Preserve the original and restore a verified complete prefix before restart."
            )
        delimiters += block.count(b"\n")
        blocks.append(block)
        end = start
        if size - end > 2 * limit + chunk:
            raise ValueError("Oversized audit tail. Run argus audit verify.")
    log.seek(0, os.SEEK_END)
    try:
        # The first part may be a fragment of an earlier record.
        records = b"".join(reversed(blocks))[:-1].rsplit(b"\n", 2)[-2:]
        previous = GENESIS_HASH
        for index, line in enumerate(records):
            if len(line) > limit:
                raise ValueError
            entry = json.loads(line)
            link = entry["prev_hash"]
            if (
                not isinstance(link, str)
                or len(link) != 64
                or len(bytes.fromhex(link)) != 32
            ):
                raise ValueError
            if (index or delimiters < 3) and link != previous:
                raise ValueError
            _, previous = build_entry(entry, link)
        return previous
    except (ValueError, TypeError, KeyError, RecursionError):
        raise ValueError(
            "Invalid final audit record. Preserve the original and run argus audit verify."
        ) from None


def _check_small_log(log):
    previous = GENESIS_HASH
    resets = 0
    modern = False
    for number, line in enumerate(log, 1):
        if not line.endswith(b"\n"):
            raise ValueError(
                f"Incomplete audit entry on line {number}. Preserve the original and restore a verified complete prefix before restart."
            )
        entry = json.loads(line)
        modern |= "invocation_id" in entry and "timestamp" in entry
        if entry.get("prev_hash") != previous:
            if entry.get("prev_hash") != GENESIS_HASH or modern:
                raise ValueError(f"Broken audit chain on line {number}")
            previous = GENESIS_HASH
            resets += 1
        _, previous = build_entry(entry, previous)
    if resets:
        print(
            f"Legacy audit log contains {resets} genesis resets. Historical breaks remain visible in audit verify.",
            file=sys.stderr,
            flush=True,
        )
    return previous


async def handle_client(reader, writer, log_file, state):
    reply = None
    try:
        data = await asyncio.wait_for(reader.readline(), 5)
        if not data:
            return
        event = json.loads(data)
        if not isinstance(event, dict) or not data.endswith(b"\n"):
            raise ValueError("Invalid record")
        event.setdefault("timestamp", datetime.now(UTC).isoformat())
        event.setdefault("invocation_id", str(uuid4()))
        line, digest = build_entry(event, state["prev_hash"])
        payload = (line + "\n").encode()
        # No await in this section. A failed partial append stops further writes.
        if state.get("failed"):
            raise OSError("Audit writer failed")
        with open(
            log_file,
            "ab",
            opener=lambda path, flags: os.open(path, flags | os.O_NOFOLLOW, 0o600),
        ) as log:
            os.fchmod(log.fileno(), 0o600)
            info = os.fstat(log.fileno())
            if info.st_ino != state.get(
                "inode", info.st_ino
            ) or info.st_size != state.get("size", info.st_size):
                raise OSError("Audit file changed")
            state["failed"] = True
            if log.write(payload) != len(payload):
                raise OSError("Short write")
            log.flush()
            os.fsync(log.fileno())
        state.update(prev_hash=digest, failed=False, size=info.st_size + len(payload))
        reply = b"OK\n"
    except (ValueError, TypeError, OSError, RecursionError, OverflowError) as exc:
        reply = f"ERR:{type(exc).__name__}\n".encode()
    finally:
        with suppress(OSError):
            if reply:
                writer.write(reply)
                await writer.drain()
            writer.close()
            await writer.wait_closed()


async def run_logger(socket_path, log_file, watch=None):
    os.umask(0o077)
    with open(
        log_file,
        "a+b",
        opener=lambda path, flags: os.open(path, flags | os.O_NOFOLLOW, 0o600),
    ) as log:
        fcntl.flock(log, fcntl.LOCK_EX | fcntl.LOCK_NB)
        os.fchmod(log.fileno(), 0o600)
        log.seek(0)
        state = {
            "prev_hash": resume(log),
            "inode": os.fstat(log.fileno()).st_ino,
            "size": log.tell(),
        }
        if os.path.lexists(socket_path):
            if not stat.S_ISSOCK(os.lstat(socket_path).st_mode):
                raise ValueError("Not a socket")
            os.unlink(socket_path)
        server = await asyncio.start_unix_server(
            lambda r, w: handle_client(r, w, log_file, state),
            path=socket_path,
            limit=4 * 1024 * 1024,
        )
        os.chmod(socket_path, 0o600)
        loop = asyncio.get_running_loop()
        closed = asyncio.Event()
        if watch == "--watch-stdin":
            # The parent holds the only write end. SIGKILL also delivers EOF.
            loop.add_reader(0, closed.set)
        try:
            async with server:
                await closed.wait()
        finally:
            if watch:
                loop.remove_reader(0)
            with suppress(FileNotFoundError):
                os.unlink(socket_path)


if __name__ == "__main__":
    asyncio.run(run_logger(*sys.argv[1:]))
