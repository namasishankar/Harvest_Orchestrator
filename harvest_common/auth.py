"""Client authentication providers for the gateway (spec §5.6).

Only the bearer-token provider is FUNCTIONAL. OAuth2 client-credentials and
operator SSO are SCAFFOLDED STUBS: the provider interface, the selection factory,
and the gateway wiring all exist so a production deployment can drop in a real
implementation, but the stubs are not functional — if selected they refuse
requests with HTTP 501 rather than pretending to authenticate anyone.

Selection (env):
    HARVEST_AUTH_MODE = none | token | oauth2 | sso   (default: token if
    HARVEST_API_TOKEN is set, else none)
"""

from __future__ import annotations

import os


class AuthProvider:
    mode: str = "none"
    functional: bool = True

    def authorize(self, headers: dict[bytes, bytes]) -> bool:
        """Return True if the request is allowed. Stubs raise NotImplementedError."""
        raise NotImplementedError


class NoAuth(AuthProvider):
    mode = "none"

    def authorize(self, headers: dict[bytes, bytes]) -> bool:
        return True


class BearerTokenAuth(AuthProvider):
    """Functional: require ``Authorization: Bearer <token>`` (spec §5.6)."""

    mode = "token"

    def __init__(self, token: str):
        self.token = token

    def authorize(self, headers: dict[bytes, bytes]) -> bool:
        return headers.get(b"authorization", b"").decode() == f"Bearer {self.token}"


class OAuth2ClientCredentialsAuth(AuthProvider):
    """STUB — OAuth2 client-credentials (spec §5.6). Not functional."""

    mode = "oauth2"
    functional = False

    def __init__(self, **config):
        self.config = config  # token_url, client_id, scopes, ... (unused)

    def authorize(self, headers: dict[bytes, bytes]) -> bool:
        raise NotImplementedError(
            "OAuth2 client-credentials auth is a scaffolded stub — not implemented"
        )


class OperatorSSOAuth(AuthProvider):
    """STUB — operator SSO for the dashboard (spec §5.6). Not functional."""

    mode = "sso"
    functional = False

    def authorize(self, headers: dict[bytes, bytes]) -> bool:
        raise NotImplementedError(
            "Operator SSO auth is a scaffolded stub — not implemented"
        )


def get_auth_provider() -> AuthProvider:
    mode = os.environ.get("HARVEST_AUTH_MODE")
    token = os.environ.get("HARVEST_API_TOKEN")
    if mode == "oauth2":
        return OAuth2ClientCredentialsAuth()
    if mode == "sso":
        return OperatorSSOAuth()
    if mode == "token" or (mode is None and token):
        if not token:
            raise RuntimeError("HARVEST_AUTH_MODE=token requires HARVEST_API_TOKEN")
        return BearerTokenAuth(token)
    return NoAuth()
