import argparse
import logging
from pathlib import Path

import uvicorn

from . import create_app


def main():
    parser = argparse.ArgumentParser(
        description="Synthetic Cortex pilot · single operator"
    )
    parser.add_argument(
        "--role", choices=("director", "operations"), default="director"
    )
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--withdraw", type=Path, default=Path("runs/cortex.withdrawn"))
    parser.add_argument("--profile", help="Databricks CLI profile")
    parser.add_argument("--warehouse", help="Databricks SQL warehouse ID")
    parser.add_argument("--resource", help="Approved Azure OpenAI resource name")
    parser.add_argument("--deployment", help="Approved chat deployment")
    options = vars(parser.parse_args())
    port = options.pop("port")
    logging.basicConfig(level=logging.INFO)
    uvicorn.run(
        create_app(**options),
        host="127.0.0.1",
        port=port,
        access_log=False,
        proxy_headers=False,
    )


if __name__ == "__main__":
    main()
