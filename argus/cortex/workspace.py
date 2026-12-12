import asyncio
import logging
import re
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .connectors import adapters, retrieve
from .identity import Entra, User, verifier
from .providers import Model, summarize


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Ask(Strict):
    language: Literal["en", "fr"] = "en"
    question: str = Field(default="Summarize the findings", max_length=400)
    term: str = Field(pattern=r"^[\p{L}\p{N}][\p{L}\p{N} -]{0,79}$")
    sources: list[str] = Field(min_length=1, max_length=8)


class Source(Strict):
    kind: str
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
    entra: Entra | None = None
    model: Model = Model()
    role: str = "sales"

    combinations: dict[str, list[list[str]]] = {}


def build(config, *, transport=None, withdraw=Path("runs/cortex.withdrawn")):
    settings = Settings.model_validate(config)
    verify = verifier(settings.entra) if settings.entra else None

    def subject(request: Request):
        if verify:
            return verify(request.headers.get("authorization", ""))
        return User(
            role=settings.role,
            credentials={
                name: src.credential_env for name, src in settings.sources.items()
            },
        )

    def allowed(user, name):
        src = settings.sources.get(name)
        return (
            src
            and user.role in src.audience
            and (src.kind == "sample" or bool(user.credentials.get(name)))
        )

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
            yield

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
                "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; object-src 'none'; base-uri 'none'",
            }
        )
        logging.getLogger("cortex").info(
            "decision=%s status=%s", ref, response.status_code
        )
        return response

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

    @app.get("/capabilities")
    async def capabilities(user: User = Depends(subject)):
        check()
        return {
            "provider": settings.model.provider,
            "mode": "SYNTHETIC"
            if all(s.kind == "sample" for s in settings.sources.values())
            else "CONNECTED",
            "sources": [
                name for name, src in settings.sources.items() if allowed(user, name)
            ],
        }

    @app.post("/ask")
    async def ask(query: Ask, user: User = Depends(subject)):
        check()
        if len(query.sources) > 1 and not any(
            set(query.sources) == set(group)
            for group in settings.combinations.get(user.role, [])
        ):
            raise HTTPException(403)
        if len(set(query.sources)) != len(query.sources):
            raise HTTPException(400)
        for name in query.sources:
            if not allowed(user, name):
                raise HTTPException(403)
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
        check()
        model = settings.model
        answer = None
        if (
            hits
            and not missing
            and all(
                model.provider in settings.sources[n].inference for n in query.sources
            )
        ):
            answer = await summarize(app.state.http, model, query, hits)
        check()
        return {
            "unavailable": missing,
            "provider": model.provider,
            "summary": answer,
            "evidence": hits,
        }

    return app
