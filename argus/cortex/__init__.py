"""Cortex synthetic trade review."""

import logging
import re
import sqlite3
import uuid
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from typing import Literal, NotRequired, TypedDict

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from argus.security.exceptions import PermissionDeniedError
from argus.security.permission.enforcer import PermissionEnforcer

from . import cloud

SQL = """SELECT '2026-W40' AS week, 1000000 AS sales, 300000 AS profit, 3 AS stockout_pct, 'closed' AS state
UNION ALL SELECT '2026-W41', 1100000, 286000, 7, 'closed'
ORDER BY week"""


class Question(BaseModel):
    language: Literal["en", "fr"] = "en"
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=350)


def local():
    with closing(sqlite3.connect(":memory:")) as db:
        return db.execute(SQL).fetchall()


class Review(TypedDict):
    weeks: list[str]
    release: str
    owner: str
    scope: str
    changes: dict[str, Decimal | None]
    answer: NotRequired[str]
    origin: NotRequired[str]
    basis: NotRequired[list[dict[str, int]]]


def compare(rows) -> Review:
    old, new = rows
    prior_sales, prior_profit, prior_stockout = map(Decimal, old[1:4])
    sales, profit, stockout = map(Decimal, new[1:4])
    effect = (
        (sales - prior_sales) * prior_profit / prior_sales
        if prior_sales and sales
        else None
    )
    changes = dict(
        sales_pct=(sales - prior_sales) * 100 / prior_sales if prior_sales else None,
        profit_cad=profit - prior_profit,
        stockout_pp=stockout - prior_stockout,
        margin_bps=(profit / sales - prior_profit / prior_sales) * 10000
        if sales and prior_sales
        else None,
        sales_effect_cad=effect,
        rate_effect_cad=profit - prior_profit - effect if effect is not None else None,
    )
    return Review(
        changes=changes,
        weeks=[old[0], new[0]],
        release="demo-v1",
        scope="Ontario · Retail · Office",
        owner="Finance / Sales / Supply Chain",
    )


def choose_tool(body, resource, deployment):
    q = body.question.casefold()
    if resource:
        tool = cloud.classify(resource, deployment, body.question)
        if tool == "unknown":
            raise HTTPException(400, "Choose trade review or stockouts")
    elif q.strip(" ?. !") in (
        "promotion",
        "profit",
        "sales",
        "margin",
        "ventes",
        "marge",
        "bénéfice",
        "did the promotion earn more",
        "la promotion a-t-elle rapporté davantage",
        "compare sales",
        "compare profit",
    ):
        tool = "trade"
    elif q.strip(" ?. !") in (
        "stockouts",
        "compare stockouts",
        "ruptures de stock",
        "comparer les ruptures de stock",
    ):
        tool = "stock"
    else:
        raise HTTPException(400, "Choose trade review or stockouts")
    return tool


def validate_release(rows):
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


def present_result(result: Review, tool, body):
    stock = tool == "stock"
    change = result["changes"]["stockout_pp" if stock else "profit_cad"]
    if change is None:
        raise HTTPException(503, "Missing comparison")
    direction = 0 if change == 0 else (1 if change > 0 else 2)
    if body.language == "fr":
        metric = "Le taux de rupture" if stock else "Le bénéfice brut"
        verb = ["est stable", "a augmenté", "a diminué"][direction]
        result["answer"] = (
            f"{metric} {verb} entre les deux semaines. Ces écarts ne prouvent pas de lien causal."
        )
    else:
        metric = "The stockout rate" if stock else "Gross profit"
        verb = ["was flat", "rose", "fell"][direction]
        result["answer"] = (
            f"{metric} {verb} between the two weeks. This comparison cannot establish causation."
        )
    return result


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
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
    )

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return JSONResponse({"detail": "Invalid request"}, 422)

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
        tool = choose_tool(body, resource, deployment)
        try:
            grants.enforce(role, tool)
        except PermissionDeniedError:
            raise HTTPException(403, "Access denied") from None
        rows = cloud.query(profile, warehouse, SQL) if warehouse else source()
        validate_release(rows)
        result = compare(rows)
        if tool == "stock":
            result["changes"] = {"stockout_pp": result["changes"]["stockout_pp"]}
            result["owner"] = "Supply Chain"
        result["origin"] = "Azure Databricks" if warehouse else "SQLite"
        if tool == "trade":
            result["basis"] = [
                dict(
                    sales_cad=int(row[1]),
                    profit_cad=int(row[2]),
                    stockout_pct=int(row[3]),
                )
                for row in rows
            ]
        return present_result(result, tool, body)

    return app
