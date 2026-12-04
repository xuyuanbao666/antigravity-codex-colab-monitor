"""Profile-isolated adapter for Google Colab OAuth and private CLI APIs.

Based on the MIT-licensed Colab Monitor auth_adapter.py. Account binding is
persistent; logging out never changes the profile's identity or another token.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
from importlib import resources
from typing import Any, Optional
from urllib.parse import urljoin

import keyring
import requests
from google.auth.transport.requests import AuthorizedSession, Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from colab_cli.auth import PUBLIC_SCOPES, REMOTE_REDIRECT_URI
from colab_cli.client import (
    ACCEPT_JSON_HEADER, COLAB_CLIENT_AGENT_HEADER, Client, Prod, TUN_ENDPOINT,
    XSSI_PREFIX, shape_display_label,
)
from account_profile import PROFILE, keyring_service, service_for, validate_profile
from settings import get_data_dir
from profile_state import StateStore

logger = logging.getLogger("colab-monitor.auth")
_auth_lock = threading.RLock()
_pending_flow: Optional[InstalledAppFlow] = None
_identity_cache: Optional[tuple[str, str, Optional[str]]] = None
_TOKEN = "oauth_token"
_ACCOUNT = "account_id"
__all__ = ["Client", "Prod", "StateStore", "shape_display_label", "load_oauth_client_config",
           "load_credentials_silent", "get_user_email", "fetch_raw_ccu_info", "create_colab_client",
           "begin_oauth_flow", "complete_oauth_flow", "sign_out"]


def load_oauth_client_config() -> dict[str, Any]:
    override_path = os.path.expanduser("~/.colab-cli-oauth-config.json")
    if os.path.exists(override_path):
        with open(override_path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    config_res = resources.files("colab_cli").joinpath("oauth_config.json")
    if config_res.is_file():
        return json.loads(config_res.read_text(encoding="utf-8"))
    raise FileNotFoundError("Could not find Colab OAuth client configuration.")


def _identity(creds: Credentials) -> tuple[str, Optional[str]]:
    global _identity_cache
    if not creds.token:
        raise RuntimeError("Google OAuth access token unavailable.")
    fingerprint = hashlib.sha256(creds.token.encode()).hexdigest()
    with _auth_lock:
        if _identity_cache and _identity_cache[0] == fingerprint:
            return _identity_cache[1], _identity_cache[2]
        try:
            resp = requests.get("https://www.googleapis.com/oauth2/v2/userinfo",
                                headers={"Authorization": f"Bearer {creds.token}"}, timeout=10)
            resp.raise_for_status()
            data = resp.json()
            account = data.get("id")
            if not isinstance(account, str) or not account:
                raise ValueError("Missing Google account ID")
            email = data.get("email")
            _identity_cache = (fingerprint, account, email if isinstance(email, str) else None)
            return _identity_cache[1], _identity_cache[2]
        except Exception:
            # Do not return the previous account's email or expose OAuth errors.
            raise RuntimeError("Unable to verify Google account identity; check authorization and network.") from None


def load_credentials_silent() -> tuple[Optional[Credentials], Optional[str]]:
    with _auth_lock:
        try:
            service = keyring_service()
            token_json = keyring.get_password(service, _TOKEN)
            if not token_json:
                return None, None
            pinned_id = keyring.get_password(service, _ACCOUNT)
            if not pinned_id:
                return None, "Profile has no verified account binding; reauthorize locally."
            creds = Credentials.from_authorized_user_info(json.loads(token_json), PUBLIC_SCOPES)
            refreshed = False
            if not creds.valid:
                if not creds.refresh_token:
                    return None, "Authorization expired; sign in again."
                creds.refresh(Request())
                refreshed = True
            if _identity(creds)[0] != pinned_id:
                return None, "Account mismatch. Refusing to use credentials for this profile."
            if refreshed:
                keyring.set_password(service, _TOKEN, creds.to_json())
            return creds, None
        except Exception:
            logger.warning("Profile authorization unavailable; credentials were not exposed.")
            return None, "Unable to load/refresh verified authorization. Reauthorize locally."


def get_user_email(creds: Credentials) -> Optional[str]:
    try:
        return _identity(creds)[1]
    except RuntimeError:
        return None


def fetch_raw_ccu_info(session: AuthorizedSession) -> dict[str, Any]:
    env = Prod()
    url = urljoin(env.domain, f"{TUN_ENDPOINT}/ccu-info")
    resp = session.get(url, params={"authuser": "0"}, headers={
        ACCEPT_JSON_HEADER["key"]: ACCEPT_JSON_HEADER["value"],
        COLAB_CLIENT_AGENT_HEADER["key"]: COLAB_CLIENT_AGENT_HEADER["value"],
    }, timeout=10)
    if not resp.ok:
        raise RuntimeError(f"HTTP {resp.status_code}: {resp.reason}")
    text = resp.text
    if text.startswith(XSSI_PREFIX):
        text = text[len(XSSI_PREFIX):]
    return json.loads(text)


def create_colab_client(creds: Credentials) -> tuple[AuthorizedSession, Client]:
    session = AuthorizedSession(creds)
    return session, Client(Prod(), session)


def begin_oauth_flow() -> str:
    global _pending_flow
    with _auth_lock:
        flow = InstalledAppFlow.from_client_config(load_oauth_client_config(), PUBLIC_SCOPES)
        flow.redirect_uri = REMOTE_REDIRECT_URI
        auth_url, _ = flow.authorization_url(prompt="select_account consent", token_usage="remote")
        _pending_flow = flow
        return auth_url


def complete_oauth_flow(code: str) -> None:
    global _pending_flow
    cleaned = (code or "").strip()
    if not cleaned:
        raise ValueError("Paste the Google authorization code locally.")
    with _auth_lock:
        flow, _pending_flow = _pending_flow, None
        if flow is None:
            raise RuntimeError("Start a new Google authorization flow first.")
        try:
            flow.fetch_token(code=cleaned)
            creds = flow.credentials
            account, _ = _identity(creds)
            service = keyring_service()
            # Serialize binding across named workers. The same Google identity
            # must not masquerade as two independent quota pools in this root.
            from filelock import FileLock
            profiles_root = get_data_dir().parent
            with FileLock(str(profiles_root / ".binding.lock"), timeout=10):
                previous = keyring.get_password(service, _ACCOUNT)
                if previous and previous != account:
                    raise RuntimeError("This profile is bound to another Google account. Create a new profile instead.")
                for other in profiles_root.iterdir():
                    if other.name == PROFILE or other.is_symlink() or not other.is_dir():
                        continue
                    try:
                        other_name = validate_profile(other.name)
                    except ValueError:
                        continue
                    if keyring.get_password(service_for(other, other_name), _ACCOUNT) == account:
                        raise RuntimeError(f"This Google account is already bound to profile {other_name}.")
                if not previous:
                    keyring.set_password(service, _ACCOUNT, account)
                keyring.set_password(service, _TOKEN, creds.to_json())
        except RuntimeError:
            raise
        except Exception:
            raise RuntimeError("Authorization or secure credential storage failed. Start authorization again.") from None


def sign_out() -> None:
    global _pending_flow, _identity_cache
    with _auth_lock:
        service = keyring_service()
        try:
            if keyring.get_password(service, _TOKEN):
                creds, error = load_credentials_silent()
                if creds is None:
                    raise RuntimeError("Cannot verify active runtimes. Reauthorize, stop them, then sign out.")
                _, client = create_colab_client(creds)
                if client.list_assignments():
                    raise RuntimeError("Active Colab runtimes remain. Stop them explicitly before signing out.")
                keyring.delete_password(service, _TOKEN)
        except RuntimeError:
            raise
        except Exception:
            raise RuntimeError("Unable to verify runtimes or remove credentials; sign-out not confirmed.") from None
        _pending_flow = None
        _identity_cache = None
