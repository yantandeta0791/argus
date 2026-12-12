import argparse
import logging
import os
import tomllib
from pathlib import Path

import uvicorn

from .workspace import build


def application(raw, shared=False, library=":memory:"):
    try:
        config = tomllib.loads(raw)
        if shared and not config.get("entra"):
            raise ValueError()
        return build(config, library=library)
    except ValueError:
        raise ValueError(
            "Invalid configuration. Shared mode requires Entra settings."
        ) from None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path)
    parser.add_argument("--shared", action="store_true")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument(
        "--library", default=":memory:", help="Private SQLite file for app preferences"
    )
    args = parser.parse_args()
    raw = (
        args.config.read_text() if args.config else os.environ.get("CORTEX_CONFIG", "")
    )
    app = application(raw, args.shared, args.library)
    logging.basicConfig(level=logging.WARNING)
    logging.getLogger("cortex").setLevel(logging.INFO)
    uvicorn.run(
        app,
        host="0.0.0.0" if args.shared else "127.0.0.1",
        port=args.port,
        access_log=False,
        proxy_headers=False,
        limit_concurrency=100,
    )


if __name__ == "__main__":
    main()
