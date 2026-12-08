"""Google OAuth 2.0 for the Google Health API: installed-app flow with PKCE and a loopback
redirect to 127.0.0.1, so no secret ever leaves this PC.

Docs (checked 2026-12-08): https://developers.google.com/health/setup
- All Google Health scopes are Restricted. An unverified app works for up to 100 test users.
- In "Testing" publishing status Google returns refresh_token_expires_in = 604799 (7 days):
  sign in again weekly, or see the README for "In production" (unverified) status.

The client file is the JSON downloaded from Google Cloud (type "Desktop app"). Its path goes
in .env as GOOGLE_OAUTH_CLIENT_FILE. Tokens are stored in data/google_token.json.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode

import httpx

from healthdash.logging_setup import register_secret

AUTH_URI = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URI = "https://oauth2.googleapis.com/token"
_P = "https://www.googleapis.com/auth/googlehealth."
SCOPES = (
    _P + "activity_and_fitness.readonly",              # steps, calories burned
    _P + "health_metrics_and_measurements.readonly",   # resting heart rate, HRV
    _P + "sleep.readonly",
)
EXPIRY_MARGIN = timedelta(seconds=60)


class OAuthError(Exception):
    pass


class ReauthRequired(OAuthError):
    """The refresh token is missing, expired or revoked: the user must sign in again."""

    def __init__(self, why: str):
        super().__init__(f"Google sign-in needed ({why}). Run 'hd google auth' or click "
                         "'Connect Google' on the dashboard.")


@dataclass(frozen=True)
class ClientInfo:
    client_id: str
    client_secret: str
    token_uri: str = TOKEN_URI
    auth_uri: str = AUTH_URI


def load_client(path: Path) -> ClientInfo:
    """Read the client JSON from Google Cloud ("installed" for Desktop app, or "web")."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise OAuthError(f"GOOGLE_OAUTH_CLIENT_FILE not found: {path}") from None
    except json.JSONDecodeError:
        raise OAuthError(f"GOOGLE_OAUTH_CLIENT_FILE is not valid JSON: {path}") from None
    body = raw.get("installed") or raw.get("web")
    if not body or not body.get("client_id") or not body.get("client_secret"):
        raise OAuthError("client file has no 'installed' or 'web' client_id/client_secret; "
                         "download it from Google Cloud > Credentials")
    register_secret(body["client_secret"])
    return ClientInfo(body["client_id"], body["client_secret"],
                      body.get("token_uri", TOKEN_URI), body.get("auth_uri", AUTH_URI))


# ---- PKCE / auth URL ---------------------------------------------------------------------
def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    return verifier, challenge.rstrip(b"=").decode()


def auth_url(client: ClientInfo, redirect_uri: str, state: str, challenge: str) -> str:
    return client.auth_uri + "?" + urlencode({
        "client_id": client.client_id, "redirect_uri": redirect_uri,
        "response_type": "code", "scope": " ".join(SCOPES),
        "access_type": "offline", "prompt": "consent",   # always get a fresh refresh token
        "include_granted_scopes": "true",
        "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
    })


# ---- token storage -----------------------------------------------------------------------
class TokenStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    def load(self) -> dict | None:
        if not self.path.exists():
            return None
        tok = json.loads(self.path.read_text(encoding="utf-8"))
        for k in ("access_token", "refresh_token"):
            if tok.get(k):
                register_secret(tok[k])
        return tok

    def save(self, tok: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(tok, indent=2), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:  # pragma: no cover - Windows ignores most mode bits
            pass
        tmp.replace(self.path)

    def delete(self) -> None:
        self.path.unlink(missing_ok=True)


def status(tok: dict | None, now: datetime | None = None) -> dict:
    """What the dashboard and `hd status` show. Never contains token values."""
    now = now or datetime.now(UTC)
    if not tok or not tok.get("refresh_token"):
        return {"connected": False, "refresh_expires_at": None, "days_left": None}
    exp = tok.get("refresh_expires_at")
    if exp:
        left = (datetime.fromisoformat(exp) - now).total_seconds() / 86400
        return {"connected": left > 0, "refresh_expires_at": exp,
                "days_left": round(left, 1)}
    return {"connected": True, "refresh_expires_at": None, "days_left": None}


def _token_record(body: dict, now: datetime, old: dict | None = None) -> dict:
    for k in ("access_token", "refresh_token"):
        if body.get(k):
            register_secret(body[k])
    rec = dict(old or {})
    rec["access_token"] = body["access_token"]
    rec["expires_at"] = (now + timedelta(seconds=int(body.get("expires_in", 3600)))).isoformat()
    if body.get("refresh_token"):
        rec["refresh_token"] = body["refresh_token"]
        rec["obtained_at"] = now.isoformat()
        rexp = body.get("refresh_token_expires_in")
        rec["refresh_expires_at"] = ((now + timedelta(seconds=int(rexp))).isoformat()
                                     if rexp else None)
    if body.get("scope"):
        rec["scope"] = body["scope"]
    return rec


def _post_token(client: ClientInfo, data: dict, transport) -> dict:
    with httpx.Client(transport=transport, timeout=30) as h:
        try:
            r = h.post(client.token_uri, data=data)
        except httpx.TransportError as e:
            raise OAuthError(f"token endpoint unreachable ({type(e).__name__})") from None
    try:
        body = r.json()
    except ValueError:
        body = {}
    if r.status_code != 200:
        err = body.get("error", f"HTTP {r.status_code}")
        if err in ("invalid_grant", "unauthorized_client"):
            raise ReauthRequired(err)
        # error_description from Google never contains tokens
        raise OAuthError(f"token request failed: {err} {body.get('error_description', '')}"
                         .strip())
    return body


def exchange_code(client: ClientInfo, code: str, redirect_uri: str, verifier: str, *,
                  transport: httpx.BaseTransport | None = None,
                  now: datetime | None = None) -> dict:
    body = _post_token(client, {
        "code": code, "client_id": client.client_id, "client_secret": client.client_secret,
        "redirect_uri": redirect_uri, "grant_type": "authorization_code",
        "code_verifier": verifier}, transport)
    if not body.get("refresh_token"):
        raise OAuthError("Google returned no refresh token; try again (consent is forced)")
    granted = set((body.get("scope") or "").split())
    missing = [s.removeprefix(_P) for s in SCOPES if granted and s not in granted]
    rec = _token_record(body, now or datetime.now(UTC))
    rec["missing_scopes"] = missing
    return rec


class TokenManager:
    """Hands out a valid access token, refreshing and persisting as needed."""

    def __init__(self, client: ClientInfo, store: TokenStore, *,
                 transport: httpx.BaseTransport | None = None, now=lambda: datetime.now(UTC)):
        self.client, self.store, self.transport, self.now = client, store, transport, now
        self._tok = store.load()

    def access_token(self, force_refresh: bool = False) -> str:
        tok = self._tok
        if not tok or not tok.get("refresh_token"):
            raise ReauthRequired("not connected")
        now = self.now()
        if tok.get("refresh_expires_at") and datetime.fromisoformat(tok["refresh_expires_at"]) <= now:
            raise ReauthRequired("sign-in expired")
        fresh = (tok.get("access_token") and tok.get("expires_at")
                 and datetime.fromisoformat(tok["expires_at"]) - EXPIRY_MARGIN > now)
        if fresh and not force_refresh:
            return tok["access_token"]
        body = _post_token(self.client, {
            "client_id": self.client.client_id, "client_secret": self.client.client_secret,
            "refresh_token": tok["refresh_token"], "grant_type": "refresh_token"},
            self.transport)
        self._tok = _token_record(body, now, tok)
        self.store.save(self._tok)
        return self._tok["access_token"]
