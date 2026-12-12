"""Personal workspace records and a volatile index of operator-published definitions."""

import json
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .store import approved


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Pin(Strict):
    app: str
    pin: bool


class Asset(Strict):
    source: str
    kind: Literal["Dataset", "Guide", "Metric", "Report"]
    owner: str
    body: str


class Project(Strict):
    id: str | None = None
    name: str = Field(min_length=1, max_length=80)
    notes: str = Field(default="", max_length=1200)
    files: list[str] = Field(default_factory=list, max_length=100)
    chats: list[str] = Field(default_factory=list, max_length=100)
    pin: bool = False


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Desk:
    def __init__(self, db, settings):
        self.db = db
        self.settings = settings
        db.execute("""CREATE TABLE IF NOT EXISTS desk (
         principal TEXT, kind TEXT, id TEXT, body TEXT NOT NULL,
         PRIMARY KEY(principal,kind,id))""")
        self.index = sqlite3.connect(":memory:")
        self.index.execute("CREATE VIRTUAL TABLE assets USING fts5(name,details)")
        for name, a in settings.knowledge.items():
            self.index.execute(
                "INSERT INTO assets VALUES(?,?)",
                (
                    name,
                    " ".join(
                        [
                            a.body,
                            a.owner,
                            a.kind,
                            a.source,
                            settings.sources[a.source].domain,
                        ]
                    ),
                ),
            )

    def assets(self, apps, q=""):
        names = self.settings.knowledge.keys()
        words = re.findall(r"\w+", q)[:12]
        if words:
            match = " AND ".join('"' + word + '"*' for word in words)
            names = [
                row[0]
                for row in self.index.execute(
                    "SELECT name FROM assets WHERE assets MATCH ? ORDER BY rank",
                    (match,),
                )
            ]
        return [
            dict(
                name=n, domain=self.settings.sources[a.source].domain, **a.model_dump()
            )
            for n in names
            if (a := self.settings.knowledge[n])
            and apps.get("connector:" + a.source, {}).get("installed")
        ]

    def rows(self, user, kind):
        return [
            json.loads(row[0])
            for row in self.db.execute(
                "SELECT body FROM desk WHERE principal=? AND kind=? ORDER BY rowid DESC",
                (user.principal, kind),
            )
        ]

    def one(self, user, kind, key):
        row = self.db.execute(
            "SELECT body FROM desk WHERE principal=? AND kind=? AND id=?",
            (user.principal, kind, key),
        ).fetchone()
        if not row:
            raise HTTPException(404)
        return json.loads(row[0])

    def save(self, user, kind, value, key=None):
        item = dict(value, id=key or uuid.uuid4().hex, updated=now())
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO desk VALUES(?,?,?,?)",
                (user.principal, kind, item["id"], json.dumps(item)),
            )
        return item

    def project(self, user, apps, data):
        if data.id:
            self.one(user, "project", data.id)
        if set(data.files) - {a["name"] for a in self.assets(apps)}:
            raise HTTPException(403)
        for chat in data.chats:
            if not self.usable(user, apps, self.one(user, "chat", chat)["query"]):
                raise HTTPException(403)
        return self.save(user, "project", data.model_dump(), data.id)

    def usable(self, user, apps, q):
        names = q["sources"]
        if len(names) != len(set(names)) or not approved(self.settings, user, names):
            return False
        if not all(apps.get("connector:" + n, {}).get("installed") for n in names):
            return False
        if q.get("skill") is None:
            return True
        a = apps.get("skill:" + q["skill"])
        return bool(a and a["installed"] and set(a["sources"]) == set(names))

    def state(self, user, apps):
        assets = self.assets(apps)
        names = {a["name"] for a in assets}
        projects = self.rows(user, "project")
        for p in projects:
            p["files"] = [name for name in p["files"] if name in names]
        history = [
            r for r in self.rows(user, "chat") if self.usable(user, apps, r["query"])
        ]
        visible = {r["id"] for r in history}
        for p in projects:
            p["chats"] = [key for key in p["chats"] if key in visible]
        agents = [
            r for r in self.rows(user, "agent") if self.usable(user, apps, r["query"])
        ]
        pins = [
            r["id"]
            for r in self.rows(user, "pin")
            if r["pin"] and apps.get(r["id"], {}).get("installed")
        ]
        runs = [
            r
            for r in self.rows(user, "run")
            if r["chat"] in visible
            or (r.get("query") and self.usable(user, apps, r["query"]))
        ]
        return dict(
            projects=projects,
            knowledge=assets,
            history=history,
            agents=agents,
            runs=runs,
            pins=pins,
        )
