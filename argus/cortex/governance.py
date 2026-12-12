"""Application approval is an additional gate within operator-assigned eligibility."""

from types import SimpleNamespace
from typing import Literal

from fastapi import Depends, HTTPException
from pydantic import Field, StrictBool

from .desk import Strict
from .identity import User

GLOBAL = SimpleNamespace(principal="policy")


class Access(Strict):
    source: str
    reason: str = Field(min_length=1, max_length=300)


class Grant(Strict):
    id: str


class Decision(Grant):
    approve: StrictBool


class Policy(Strict):
    domain: str
    provider: Literal["off", "azure", "local"]


def mount(app, settings, subject, check, catalog):
    def admin(user: User = Depends(subject)):
        check()
        if not user.admin:
            raise HTTPException(403)
        return user

    @app.post("/requests")
    async def request(data: Access, user: User = Depends(subject)):
        item = catalog(user).get("connector:" + data.source, {})
        if not item.get("locked"):
            raise HTTPException(403)
        repo = app.state.desk
        if any(
            x["principal"] == user.principal
            and x["source"] == data.source
            and x["status"] == "pending"
            for x in repo.rows(GLOBAL, "request")
        ):
            raise HTTPException(409)
        return repo.save(
            GLOBAL,
            "request",
            dict(**data.model_dump(), principal=user.principal, status="pending"),
        )

    @app.get("/admin")
    async def overview(user: User = Depends(admin)):
        repo = app.state.desk
        domains = sorted({s.domain for s in settings.sources.values()})
        policies = {r["id"]: r["provider"] for r in repo.rows(GLOBAL, "model")}
        return dict(
            grants=[
                r for r in repo.rows(GLOBAL, "request") if r["status"] == "approved"
            ],
            requests=[
                r for r in repo.rows(GLOBAL, "request") if r["status"] == "pending"
            ],
            activity=repo.rows(GLOBAL, "audit")[:100],
            members=len(settings.entra.users) if settings.entra else 1,
            domains=[
                dict(
                    name=d,
                    count=sum(s.domain == d for s in settings.sources.values()),
                    provider=policies.get(d, settings.model.provider),
                )
                for d in domains
            ],
            models=sorted({"off", settings.model.provider}),
        )

    @app.post("/admin/decision")
    async def decide(data: Decision, user: User = Depends(admin)):
        repo = app.state.desk
        r = repo.one(GLOBAL, "request", data.id)
        if r["status"] != "pending":
            raise HTTPException(409)
        if settings.entra and user.principal == r["principal"]:
            raise HTTPException(403)
        if r["source"] not in settings.sources:
            raise HTTPException(404)
        r["status"] = "approved" if data.approve else "declined"
        return record(repo, user, r)

    @app.post("/admin/revoke")
    async def revoke(data: Grant, user: User = Depends(admin)):
        repo = app.state.desk
        r = repo.one(GLOBAL, "request", data.id)
        if r["status"] != "approved":
            raise HTTPException(409)
        r["status"] = "revoked"
        return record(repo, user, r)

    def record(repo, user, r):
        repo.save(GLOBAL, "request", r, r["id"])
        return repo.save(
            GLOBAL,
            "audit",
            dict(
                actor=user.principal,
                event=r["status"] + " · " + r["source"],
                request=r["id"],
            ),
        )

    @app.post("/admin/model")
    async def policy(data: Policy, user: User = Depends(admin)):
        if data.provider not in {"off", settings.model.provider} or not any(
            s.domain == data.domain for s in settings.sources.values()
        ):
            raise HTTPException(403)
        repo = app.state.desk
        repo.save(GLOBAL, "model", dict(provider=data.provider), data.domain)
        return repo.save(
            GLOBAL,
            "audit",
            dict(actor=user.principal, event=data.domain + " · " + data.provider),
        )
