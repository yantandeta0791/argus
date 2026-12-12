"""Cortex synthetic trade review."""

from decimal import Decimal
import sqlite3
import re
from . import cloud
from pathlib import Path
from typing import Literal
from fastapi.responses import FileResponse
import logging
import uuid
from fastapi.responses import JSONResponse
from fastapi import FastAPI, HTTPException
from argus.security.permission.enforcer import PermissionEnforcer
from argus.security.exceptions import PermissionDeniedError
from pydantic import BaseModel, ConfigDict, Field

SQL = """SELECT '2026-W40' AS week, 1000000 AS sales, 300000 AS profit, 3 AS stockout_pct, 'closed' AS state
UNION ALL SELECT '2026-W41', 1100000, 286000, 7, 'closed'
ORDER BY week"""


class Question(BaseModel):
    language: Literal["en", "fr"] = "en"
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=350)


def local():
    with sqlite3.connect(":memory:") as db:
        return db.execute(SQL).fetchall()


def compare(rows):
    old, new = rows
    s, p, o = map(Decimal, old[1:4])
    t, q, n = map(Decimal, new[1:4])
    effect = (t - s) * p / s if s and t else None
    changes = dict(
        sales_pct=(t - s) * 100 / s if s else None,
        profit_cad=q - p,
        stockout_pp=n - o,
        margin_bps=(q / t - p / s) * 10000 if t and s else None,
        sales_effect_cad=effect,
        rate_effect_cad=q - p - effect if effect is not None else None,
    )
    return dict(
        changes=changes,
        weeks=[old[0], new[0]],
        release="demo-v1",
        scope="Ontario · Retail · Office",
        owner="Finance / Sales / Supply Chain",
        answer="Compare the two closed weeks. These changes do not prove causation.",
    )


def create_app(
    resource=None,
    deployment=None,
    warehouse=None,
    profile=None,
    role="director",
    source=local,
    withdraw=Path("runs/cortex.withdrawn"),
):
    if bool(resource) != bool(deployment) or (
        resource and not re.fullmatch("[a-zA-Z0-9-]+", resource)
    ):
        raise ValueError("Provide an Azure resource name and deployment together")
    if bool(warehouse) != bool(profile):
        raise ValueError("Provide profile and warehouse together")
    grants = PermissionEnforcer(
        {
            "rules": [
                {"role": r, "tool": tool}
                for r, tool in [
                    ("director", "trade"),
                    ("director", "stock"),
                    ("operations", "stock"),
                ]
            ]
        }
    )
    app = FastAPI()

    @app.middleware("http")
    async def decision(request, call_next):
        def blocked():
            try:
                withdraw.stat()
            except FileNotFoundError:
                return False
            except OSError:
                return True
            return True

        if request.url.path != "/review":
            return await call_next(request)
        ref = uuid.uuid4().hex
        response = None if blocked() else await call_next(request)
        if response is None or blocked():
            response = JSONResponse({"detail": "Release unavailable"}, 503)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Decision-ID"] = ref
        logging.getLogger("cortex").info(
            "decision=%s role=%s status=%s", ref, role, response.status_code
        )
        return response

    @app.get("/")
    def home():
        return FileResponse(Path(__file__).with_name("index.html"))

    @app.post("/review")
    def review(body: Question):
        q = body.question.casefold()
        if resource:
            tool = cloud.classify(resource, deployment, body.question)
            if tool == "unknown":
                raise HTTPException(400, "Choose trade review or stockouts")
        elif any(
            term in q
            for term in (
                "promotion",
                "sales",
                "profit",
                "margin",
                "ventes",
                "marge",
                "bénéfice",
            )
        ):
            tool = "trade"
        elif "stockout" in q or "rupture" in q:
            tool = "stock"
        else:
            raise HTTPException(400, "Choose trade review or stockouts")
        try:
            grants.enforce(role, tool)
        except PermissionDeniedError:
            raise HTTPException(403, "Access denied") from None
        rows = cloud.query(profile, warehouse, SQL) if warehouse else source()
        if len(rows) != 2 or any(
            len(row) != 5 or row[0] != week or row[4] != "closed"
            for row, week in zip(rows, ("2026-W40", "2026-W41"))
        ):
            raise HTTPException(503, "Invalid release")
        for row in rows:
            if (
                any(not re.fullmatch(r"-?[0-9]{1,12}", str(v)) for v in row[1:4])
                or not 0 <= int(row[3]) <= 100
            ):
                raise HTTPException(503, "Invalid measure")
        result = compare(rows)
        if tool == "stock":
            result["changes"] = {"stockout_pp": result["changes"]["stockout_pp"]}
            result["owner"] = "Supply Chain"
        result["origin"] = "Azure Databricks" if warehouse else "SQLite"
        if body.language == "fr":
            result["answer"] = (
                "Comparaison de deux semaines clôturées. Ces écarts ne prouvent pas de lien causal."
            )
        return result

    return app
