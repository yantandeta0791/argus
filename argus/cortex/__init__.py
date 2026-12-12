"""Cortex synthetic trade review."""

from decimal import Decimal
import sqlite3
from fastapi import FastAPI
from pydantic import BaseModel, ConfigDict, Field

SQL = """SELECT '2026-W40' AS week, 1000000 AS sales, 300000 AS profit, 3 AS stockout_pct, 'closed' AS state
UNION ALL SELECT '2026-W41', 1100000, 286000, 7, 'closed'
ORDER BY week"""


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=350)


def local():
    with sqlite3.connect(":memory:") as db:
        return db.execute(SQL).fetchall()


def compare(rows):
    old, new = rows
    s, p, o = map(Decimal, old[1:4])
    t, q, n = map(Decimal, new[1:4])
    effect = (t - s) * p / s
    changes = dict(
        sales_pct=(t - s) * 100 / s,
        profit_cad=q - p,
        stockout_pp=n - o,
        margin_bps=(q / t - p / s) * 10000,
        sales_effect_cad=effect,
        rate_effect_cad=q - p - effect,
    )
    return dict(
        changes=changes,
        weeks=[old[0], new[0]],
        release="demo-v1",
        scope="Ontario · Retail · Office",
        owner="Finance / Sales / Supply Chain",
        answer="Compare the two closed weeks. These changes do not prove causation.",
    )


def create_app():
    app = FastAPI()

    @app.post("/review")
    def review(body: Question):
        return compare(local())

    return app
