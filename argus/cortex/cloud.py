"""Optional nonproduction adapters. Never include upstream payloads in errors."""

import json
import subprocess
from fastapi import HTTPException


def unavailable():
    return HTTPException(503, "Approved service unavailable")


def command(args):
    try:
        return subprocess.run(
            args, capture_output=True, check=True, text=True, timeout=40
        ).stdout
    except (OSError, subprocess.SubprocessError):
        raise unavailable() from None


def query(profile, warehouse, sql):
    payload = dict(
        statement=sql,
        warehouse_id=warehouse,
        format="JSON_ARRAY",
        disposition="INLINE",
        wait_timeout="20s",
        on_wait_timeout="CANCEL",
    )
    raw = command(
        [
            "databricks",
            "api",
            "post",
            "/api/2.0/sql/statements",
            "--profile",
            profile,
            "--json",
            json.dumps(payload),
            "-o",
            "json",
        ]
    )
    try:
        response = json.loads(raw)
        meta = response["manifest"]
        if (
            response["status"]["state"] != "SUCCEEDED"
            or meta.get("truncated")
            or meta["total_row_count"] != 2
            or meta["total_chunk_count"] != 1
        ):
            raise unavailable()
        rows = response["result"]["data_array"]
        if not isinstance(rows, list) or not all(isinstance(row, list) for row in rows):
            raise unavailable()
        return rows
    except (KeyError, AttributeError, TypeError, ValueError):
        raise unavailable() from None
