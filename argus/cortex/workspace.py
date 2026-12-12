import asyncio
import logging
import re
import uuid
from contextlib import asynccontextmanager, suppress
from datetime import datetime
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .connectors import adapters, retrieve
from .desk import Asset, Desk, Pin, Project
from .governance import GLOBAL, mount
from .identity import Entra, User, verifier
from .providers import Model, summarize
from .store import Change, Library, Skill, approved


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Ask(Strict):
    skill: str | None = None
    language: Literal["en", "fr"] = "en"
    question: str = Field(default="Summarize the findings", max_length=400)
    term: str = Field(pattern=r"^[\p{L}\p{N}][\p{L}\p{N} -]{0,79}$")
    sources: list[str] = Field(min_length=1, max_length=8)


class Agent(Strict):
    name: str = Field(min_length=1, max_length=60)
    id: str | None = None
    query: Ask
    cadence: Literal["Manual", "Every Monday", "Every weekday", "Every Friday"] = (
        "Manual"
    )
    active: bool = False


class Source(Strict):
    kind: str
    approval_required: bool = False
    installed_by_default: bool = True
    owner: str = ""
    description: str = ""
    endpoint: str = ""
    statement: str = ""
    dataset: str = Field(default="", pattern="^[A-Za-z0-9-]+$")
    warehouse: str = Field(default="", pattern="^[A-Za-z0-9-]+$")
    scheme: Literal["Bearer", "Basic"] = "Bearer"
    timeout: float = Field(default=6, gt=0, le=30)
    credential_env: str = Field(default="", pattern=r"^[A-Z0-9_]*$")

    @model_validator(mode="after")
    def valid(self):
        if self.kind != "sample":
            if self.kind == "databricks" and (
                not self.warehouse
                or not self.statement.upper().startswith("SELECT ")
                or ";" in self.statement
                or ":term" not in self.statement
            ):
                raise ValueError("Registered read required")
            if self.kind == "powerbi" and (
                not self.dataset or not self.statement.upper().startswith("EVALUATE ")
            ):
                raise ValueError("Registered measure required")
            if (
                self.kind not in adapters and self.kind not in ("powerbi", "databricks")
            ) or not re.fullmatch(
                r"https://[a-z0-9.-]+(?::[0-9]+)?(?:/[a-zA-Z0-9_-]+)*", self.endpoint
            ):
                raise ValueError("Register an HTTPS endpoint")
        return self

    audience: list[str]
    domain: str
    inference: list[Literal["local", "azure"]] = []
    titles: list[str] = ["Northwind · Renewal review"]


class Settings(Strict):
    sources: dict[str, Source]
    knowledge: dict[str, Asset] = {}
    skills: dict[str, Skill] = {}

    @model_validator(mode="after")
    def valid_skills(self):
        if self.scheduler and self.entra:
            raise ValueError("Shared scheduling requires delegation")
        if any(a.source not in self.sources for a in self.knowledge.values()):
            raise ValueError("Unregistered asset")
        for skill in self.skills.values():
            if (
                len(set(skill.sources)) != len(skill.sources)
                or set(skill.sources) - self.sources.keys()
            ):
                raise ValueError("Invalid skill dependencies")
        return self

    entra: Entra | None = None
    model: Model = Model()
    operator_admin: bool = False
    scheduler: bool = False
    role: str = "sales"

    combinations: dict[str, list[list[str]]] = {}


def build(
    config,
    *,
    library=":memory:",
    transport=None,
    withdraw=Path("runs/cortex.withdrawn"),
):
    settings = Settings.model_validate(config)
    verify = verifier(settings.entra) if settings.entra else None

    def subject(request: Request):
        if verify:
            return verify(request.headers.get("authorization", ""))
        return User(
            role=settings.role,
            admin=settings.operator_admin,
            credentials={
                name: src.credential_env for name, src in settings.sources.items()
            },
        )

    def catalog(user):
        check()
        apps = app.state.library.catalog(user, settings)
        repo = app.state.desk
        requests = {}
        for r in repo.rows(GLOBAL, "request"):
            if r["principal"] == user.principal:
                requests.setdefault(r["source"], r["status"])
        policies = {p["id"]: p["provider"] for p in repo.rows(GLOBAL, "model")}
        for key, a in list(apps.items()):
            if a["kind"] == "skill":
                if not a["ready"]:
                    a["installed"] = False
                if any(apps["connector:" + n]["locked"] for n in a["sources"]):
                    del apps[key]
                    continue
            else:
                src = settings.sources[a["name"]]
                a["domain"] = src.domain
                state = requests.get(a["name"])
                a["pending"] = state == "pending"
                a["locked"] = src.approval_required and state != "approved"
                if a["locked"]:
                    a["ready"] = a["installed"] = False
            if any(
                policies.get(settings.sources[n].domain, settings.model.provider)
                != settings.model.provider
                for n in a["sources"]
            ):
                a["inference"] = False
        return apps

    def enabled(apps, name):
        return apps.get("connector:" + name, {}).get("installed", False)

    @asynccontextmanager
    async def lifespan(app):
        async with httpx.AsyncClient(
            transport=transport,
            trust_env=False,
            follow_redirects=False,
            timeout=8,
            limits=httpx.Limits(max_connections=32, max_keepalive_connections=16),
        ) as client:
            app.state.http = client
            app.state.slot = asyncio.Semaphore(16)
            app.state.library = Library(library)
            app.state.desk = Desk(app.state.library.db, settings)
            task = asyncio.create_task(ticker()) if settings.scheduler else None
            try:
                yield
            finally:
                if task:
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task
                app.state.desk.index.close()
                app.state.library.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    if not settings.entra:
        app.add_middleware(
            TrustedHostMiddleware,
            allowed_hosts=["localhost", "127.0.0.1", "testserver"],
        )

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return JSONResponse({"detail": "Invalid request"}, 422)

    @app.middleware("http")
    async def audit(request, call_next):
        ref = uuid.uuid4().hex
        response = await call_next(request)
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Decision-ID": ref,
                "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; form-action 'self'; object-src 'none'; base-uri 'none'",
            }
        )
        logging.getLogger("cortex").info(
            "decision=%s status=%s", ref, response.status_code
        )
        return response

    @app.get("/ui/{asset}")
    async def ui(asset: str):
        if asset not in {"iris.css", "design.js", "client.js"}:
            raise HTTPException(404)
        return FileResponse(Path(__file__).with_name(asset))

    @app.get("/iris")
    @app.get("/store")
    @app.get("/")
    async def home():
        return FileResponse(Path(__file__).with_name("workspace.html"))

    def check():
        try:
            withdraw.stat()
        except FileNotFoundError:
            return
        except OSError:
            pass
        raise HTTPException(503, "Serving suspended")

    @app.get("/store/apps")
    async def store(user: User = Depends(subject)):
        return list(catalog(user).values())

    @app.put("/store/apps")
    async def install(change: Change, user: User = Depends(subject)):
        item = catalog(user).get(change.id)
        if not item:
            raise HTTPException(404)
        if change.installed and not item["ready"]:
            raise HTTPException(409)
        if not change.installed:
            app.state.desk.save(user, "pin", {"pin": False}, change.id)
        app.state.library.save(user, change)
        return list(catalog(user).values())

    @app.get("/capabilities")
    async def capabilities(user: User = Depends(subject)):
        apps = catalog(user)
        sources = [n for n in settings.sources if enabled(apps, n)]
        suggested = sources[:1]
        for group in settings.combinations.get(user.role, []):
            if group and all(
                n in sources and settings.sources[n].kind == "sample" for n in group
            ):
                suggested = group
                break
        return {
            "groups": [
                g
                for g in settings.combinations.get(user.role, [])
                if g and all(n in sources for n in g)
            ],
            "suggested": suggested,
            "provider": settings.model.provider,
            "mode": "SYNTHETIC"
            if all(settings.sources[n].kind == "sample" for n in sources)
            else "CONNECTED",
            "sources": sources,
        }

    @app.post("/ask")
    async def ask(query: Ask, user: User = Depends(subject)):
        apps = catalog(user)
        if not approved(settings, user, query.sources):
            raise HTTPException(403)
        if len(set(query.sources)) != len(query.sources):
            raise HTTPException(400)

        def authorize(current):
            if not all(enabled(current, n) for n in query.sources):
                raise HTTPException(403)
            if query.skill is not None:
                skill = current.get("skill:" + query.skill)
                if (
                    not skill
                    or not skill["installed"]
                    or set(skill["sources"]) != set(query.sources)
                ):
                    raise HTTPException(403)
                query.question = skill["instruction"]

        authorize(apps)
        results = await asyncio.gather(
            *(
                retrieve(
                    app.state.http,
                    app.state.slot,
                    n,
                    settings.sources[n],
                    query.term,
                    user.credentials.get(n, ""),
                )
                for n in query.sources
            )
        )
        missing = [n for n, r in zip(query.sources, results) if r is None]
        if len(missing) == len(results):
            raise HTTPException(503, "No available sources")
        hits = [item for result in results if result for item in result]
        current = catalog(user)
        authorize(current)
        model = settings.model
        answer = None
        if (
            hits
            and not missing
            and all(current["connector:" + n]["inference"] for n in query.sources)
        ):
            answer = await summarize(app.state.http, model, query, hits)
        latest = catalog(user)
        authorize(latest)
        if not all(latest["connector:" + n]["inference"] for n in query.sources):
            answer = None
        return {
            "instruction": query.question if query.skill is not None else None,
            "unavailable": missing,
            "provider": model.provider,
            "summary": answer,
            "evidence": hits,
        }

    @app.post("/conversations")
    async def conversation(query: Ask, user: User = Depends(subject)):
        request = query.model_dump()
        result = await ask(query, user)
        item = app.state.desk.save(user, "chat", dict(query=request))
        return dict(result, chat=item["id"])

    @app.put("/pins")
    async def pin(data: Pin, user: User = Depends(subject)):
        if not catalog(user).get(data.app, {}).get("installed"):
            raise HTTPException(403)
        return app.state.desk.save(user, "pin", {"pin": data.pin}, data.app)

    @app.post("/agents")
    async def agent(data: Agent, user: User = Depends(subject)):
        if data.active and (not settings.scheduler or data.cadence == "Manual"):
            raise HTTPException(403)
        repo = app.state.desk
        if not repo.usable(user, catalog(user), data.query.model_dump()):
            raise HTTPException(403)
        if data.id:
            repo.one(user, "agent", data.id)
        return repo.save(user, "agent", data.model_dump(), data.id)

    @app.post("/agents/{key}/run")
    async def execute(key: str, user: User = Depends(subject)):
        check()
        repo = app.state.desk
        saved = repo.one(user, "agent", key)
        try:
            result = await conversation(Ask.model_validate(saved["query"]), user)
        except HTTPException as exc:
            if exc.status_code == 503:
                repo.save(
                    user,
                    "run",
                    dict(
                        name=saved["name"],
                        query=saved["query"],
                        status="Failed",
                        chat=None,
                        count=0,
                        unavailable=[],
                    ),
                )
            raise
        repo.save(
            user,
            "run",
            dict(
                name=saved["name"],
                chat=result["chat"],
                status="Partial" if result["unavailable"] else "Complete",
                count=len(result["evidence"]),
                unavailable=result["unavailable"],
            ),
        )
        return result

    @app.get("/knowledge")
    async def knowledge(q: str = "", user: User = Depends(subject)):
        return app.state.desk.assets(catalog(user), q[:256])

    @app.get("/desk")
    async def desk(user: User = Depends(subject)):
        return dict(
            app.state.desk.state(user, catalog(user)),
            admin=user.admin,
            role=user.role,
            scheduler=settings.scheduler,
        )

    @app.post("/projects")
    async def save_project(data: Project, user: User = Depends(subject)):
        return app.state.desk.project(user, catalog(user), data)

    async def scheduled(now):
        if not settings.scheduler or now.hour != 9 or now.weekday() >= 5:
            return
        repo = app.state.desk
        user = subject(None)
        last = {r["id"]: r["date"] for r in repo.rows(user, "schedule")}
        for agent in repo.rows(user, "agent"):
            days = {"Every Monday": [0], "Every Friday": [4], "Every weekday": range(5)}
            if not agent["active"] or now.weekday() not in days.get(
                agent["cadence"], []
            ):
                continue
            key = agent["id"]
            date = now.date().isoformat()
            if last.get(key) == date:
                continue
            repo.save(user, "schedule", dict(date=date), key)
            try:
                await execute(key, user)
            except HTTPException as exc:
                logging.getLogger("cortex").warning(
                    "Scheduled run status=%d", exc.status_code
                )

    app.state.scheduled = scheduled

    async def ticker():
        zone = ZoneInfo("America/Toronto")
        while True:
            try:
                await scheduled(datetime.now(zone))
            except Exception:
                logging.getLogger("cortex").error("Scheduler cycle failed")
            await asyncio.sleep(30)

    mount(app, settings, subject, check, catalog)
    return app
