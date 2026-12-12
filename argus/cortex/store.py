"""Operator-published apps. A preference can narrow current access only."""

import sqlite3

from pydantic import BaseModel, ConfigDict, Field, StrictBool


class Skill(BaseModel):
    model_config = ConfigDict(extra="forbid")
    owner: str
    description: str
    instruction: str = Field(min_length=1, max_length=400)
    audience: list[str]
    sources: list[str] = Field(min_length=1, max_length=8)


def approved(settings, user, sources):
    return len(sources) == 1 or any(
        set(sources) == set(group) for group in settings.combinations.get(user.role, [])
    )


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    installed: StrictBool


class Library:
    def __init__(self, path):
        self.db = sqlite3.connect(path, timeout=0.1)
        self.db.execute("""CREATE TABLE IF NOT EXISTS apps (
            principal TEXT, app TEXT, enabled INTEGER NOT NULL,
            PRIMARY KEY (principal, app))""")

    def close(self):
        self.db.close()

    def save(self, user, change):
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO apps VALUES(?,?,?)",
                (user.principal, change.id, change.installed),
            )

    def catalog(self, user, settings):
        prefs = dict(
            self.db.execute(
                "SELECT app, enabled FROM apps WHERE principal=?", (user.principal,)
            )
        )
        apps = {}
        for name, src in settings.sources.items():
            if user.role not in src.audience or (
                src.kind != "sample" and not user.credentials.get(name)
            ):
                continue
            key = "connector:" + name
            apps[key] = dict(
                id=key,
                name=name,
                kind="connector",
                adapter=src.kind,
                owner=src.owner or src.domain.title(),
                description=src.description or f"Search {src.domain} records.",
                sources=[name],
                installed=bool(prefs.get(key, src.installed_by_default)),
                ready=True,
                inference=settings.model.provider in src.inference,
            )
        for name, skill in settings.skills.items():
            if user.role not in skill.audience or not approved(
                settings, user, skill.sources
            ):
                continue
            deps = [apps.get("connector:" + n) for n in skill.sources]
            if not all(deps):
                continue
            key = "skill:" + name
            apps[key] = dict(
                id=key,
                name=name,
                kind="skill",
                owner=skill.owner,
                description=skill.description,
                sources=skill.sources,
                instruction=skill.instruction,
                installed=bool(prefs.get(key, False)),
                ready=all(x["installed"] for x in deps),
                inference=all(x["inference"] for x in deps),
            )
        return apps
