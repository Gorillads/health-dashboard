"""Glue between config, the OAuth module and the client: where tokens live, and the
browser sign-in used by `hd google auth` (a one-shot loopback server on 127.0.0.1)."""

from __future__ import annotations

import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from healthdash.adapters.google_health import oauth
from healthdash.config import Config, get_secrets

TOKEN_FILE = "google_token.json"


def token_store(cfg: Config) -> oauth.TokenStore:
    return oauth.TokenStore(cfg.paths.data_dir / TOKEN_FILE)


def client_info() -> oauth.ClientInfo:
    path = get_secrets().google_oauth_client_file
    if not path:
        raise oauth.OAuthError("GOOGLE_OAUTH_CLIENT_FILE is not set. Add the path of the "
                               "client JSON from Google Cloud to .env (see README).")
    return oauth.load_client(Path(path))


def configured() -> bool:
    return bool(get_secrets().google_oauth_client_file)


def manager(cfg: Config) -> oauth.TokenManager:
    return oauth.TokenManager(client_info(), token_store(cfg))


class PendingAuth:
    """state -> PKCE verifier for sign-ins started from the dashboard. One at a time."""

    def __init__(self):
        self._lock = threading.Lock()
        self._pending: dict[str, tuple[str, str]] = {}

    def start(self, redirect_uri: str) -> str:
        client = client_info()
        state = secrets.token_urlsafe(24)
        verifier, challenge = oauth.pkce_pair()
        with self._lock:
            self._pending = {state: (verifier, redirect_uri)}
        return oauth.auth_url(client, redirect_uri, state, challenge)

    def finish(self, state: str, code: str, store: oauth.TokenStore) -> dict:
        with self._lock:
            entry = self._pending.pop(state, None)
        if entry is None:
            raise oauth.OAuthError("sign-in state did not match; start again")
        verifier, redirect_uri = entry
        tok = oauth.exchange_code(client_info(), code, redirect_uri, verifier)
        store.save(tok)
        return tok


def run_loopback_auth(cfg: Config, open_browser: bool = True, timeout: float = 300) -> dict:
    """Sign in from the command line: open the browser, catch the redirect on a random port."""
    result: dict = {}
    pending = PendingAuth()
    store = token_store(cfg)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            q = parse_qs(urlparse(self.path).query)
            if "code" not in q and "error" not in q:
                self.send_response(404)
                self.end_headers()
                return
            try:
                if "error" in q:
                    raise oauth.OAuthError(f"Google returned: {q['error'][0]}")
                result["token"] = pending.finish(q.get("state", [""])[0], q["code"][0], store)
                msg, code = "Connected. You can close this tab.", 200
            except oauth.OAuthError as e:
                result["error"] = str(e)
                msg, code = f"Sign-in failed: {e}", 400
            self.send_response(code)
            self.send_header("content-type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(msg.encode())

        def log_message(self, *a):  # keep the code out of the console
            pass

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    srv.timeout = timeout
    url = pending.start(f"http://127.0.0.1:{srv.server_port}/")
    print("Opening Google sign-in in your browser. If it does not open, paste this URL:")
    print(url)
    if open_browser:
        webbrowser.open(url)
    srv.handle_request()
    srv.server_close()
    if "error" in result:
        raise oauth.OAuthError(result["error"])
    if "token" not in result:
        raise oauth.OAuthError("no answer from the browser within the time limit")
    return result["token"]
