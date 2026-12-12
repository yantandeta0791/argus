"""Compare serial and concurrent HTTP requests with a deterministic synthetic vendor."""

import argparse
import asyncio
import os
import statistics
import time

import httpx
from fastapi.testclient import TestClient

from argus.cortex.workspace import build


async def vendor(request):
    await asyncio.sleep(0.04)
    return httpx.Response(
        200, json={"items": [{"id": "synthetic", "title": "Northwind"}]}
    )


def measure(seconds):
    names = ["a", "b", "c", "d"]
    os.environ["CORTEX_BENCH_FAKE"] = "fixture"
    cfg = dict(
        sources={
            n: dict(
                kind="plugin",
                domain=n,
                audience=["sales"],
                endpoint="https://fixture.invalid",
                credential_env="CORTEX_BENCH_FAKE",
            )
            for n in names
        },
        combinations={"sales": [names]},
    )
    serial = []
    parallel = []

    def run(group):
        start = time.perf_counter()
        for selection in group:
            response = client.post(
                "/ask", json=dict(term="Northwind", sources=selection)
            )
            if response.status_code != 200 or len(response.json()["evidence"]) != len(
                selection
            ):
                raise RuntimeError("Incomplete response")
        return 1000 * (time.perf_counter() - start)

    def report(values):
        return f"n={len(values)} p50={statistics.median(values):.1f} p95={statistics.quantiles(values, n=100, method='inclusive')[94]:.1f} ms"

    with TestClient(build(cfg, transport=httpx.MockTransport(vendor))) as client:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline or len(serial) < 10:
            serial.append(run([[name] for name in names]))
            parallel.append(run([names]))
            if len(serial) % 200 == 0:
                print("Running", report(parallel), flush=True)
    print("Four sequential requests", report(serial))
    print("One parallel request", report(parallel))
    print(
        f"Median speedup {statistics.median(serial) / statistics.median(parallel):.2f}x, zero incomplete responses"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=int, default=3)
    measure(parser.parse_args().seconds)
