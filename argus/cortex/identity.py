"""Tenant-specific API tokens. Never accept identity via a request body."""

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field


class User(BaseModel):
    model_config = ConfigDict(extra="forbid")
    admin: bool = False
    role: str
    credentials: dict[str, str] = {}
    principal: str = "standalone"


class Entra(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tenant: str = Field(pattern="^[A-Za-z0-9-]+$")
    client: str
    audience: str
    users: dict[str, User]


def verifier(cfg):
    import jwt

    issuer = f"https://login.microsoftonline.com/{cfg.tenant}/v2.0"
    jwks = jwt.PyJWKClient(
        f"https://login.microsoftonline.com/{cfg.tenant}/discovery/v2.0/keys", timeout=5
    )

    def verify(header):
        try:
            scheme, token = header.split(" ", 1)
            if scheme.lower() != "bearer" or len(token) > 16384:
                raise ValueError()
            claims = jwt.decode(
                token,
                jwks.get_signing_key_from_jwt(token).key,
                algorithms=["RS256"],
                audience=cfg.audience,
                issuer=issuer,
                options={"require": ["exp", "iat", "nbf", "tid", "azp", "oid", "scp"]},
            )
            if (
                claims["tid"] != cfg.tenant
                or claims["azp"] != cfg.client
                or "Cortex.Read" not in claims["scp"].split()
            ):
                raise ValueError()
        except (jwt.PyJWTError, ValueError, TypeError, AttributeError):
            raise HTTPException(401, "Valid delegated access required") from None
        user = cfg.users.get(claims["oid"])
        if not user:
            raise HTTPException(403)
        return user.model_copy(
            update={"principal": f"{cfg.tenant}:{cfg.audience}:{claims['oid']}"}
        )

    return verify
