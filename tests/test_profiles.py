"""Offline tests: simulate Google OAuth and keyring; no network or GPU calls."""
import importlib
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

KIT = Path(__file__).resolve().parents[1]
SERVER = KIT / "server"
sys.path.insert(0, str(SERVER))
sys.path.insert(0, str(KIT))


class Credentials:
    def __init__(self, token, valid=True):
        self.token = token
        self.valid = valid
        self.refresh_token = "fake-refresh"
    @classmethod
    def from_authorized_user_info(cls, info, scopes):
        return cls(info["token"], info.get("valid", True))
    def to_json(self):
        return json.dumps({"token": self.token, "valid": self.valid})
    def refresh(self, request):
        self.valid = True


class Flow:
    @classmethod
    def from_client_config(cls, config, scopes):
        return cls()
    def authorization_url(self, **kw):
        self.prompt = kw["prompt"]
        return "https://example.invalid/oauth", "state"
    def fetch_token(self, code):
        self.credentials = Credentials(code)


class Response:
    def __init__(self, token):
        self.token = token
    def raise_for_status(self):
        if self.token == "bad":
            raise RuntimeError("simulated failure")
    def json(self):
        return {"id": self.token.split(":")[0], "email": self.token.split(":")[0] + "@example.invalid"}


class Store:
    def __init__(self, path):
        self.path = path


class Client:
    active = []
    def __init__(self, *args): pass
    def list_assignments(self): return self.active


class Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.data = {}
        self.prefs = {}
        def module(name, **kw):
            m = types.ModuleType(name)
            m.__dict__.update(kw)
            return m
        modules = {
            "keyring": module("keyring", get_password=lambda service, key: self.data.get((service, key)), set_password=lambda service, key, val: self.data.__setitem__((service, key), val), delete_password=lambda service, key: self.data.pop((service, key))),
            "requests": module("requests", get=lambda url, headers, **kw: Response(headers["Authorization"].split(" ", 1)[1])),
            "google": module("google"), "google.auth": module("google.auth"), "google.auth.transport": module("google.auth.transport"),
            "google.auth.transport.requests": module("google.auth.transport.requests", AuthorizedSession=lambda c: object(), Request=object),
            "google.oauth2": module("google.oauth2"), "google.oauth2.credentials": module("google.oauth2.credentials", Credentials=Credentials),
            "google_auth_oauthlib": module("google_auth_oauthlib"), "google_auth_oauthlib.flow": module("google_auth_oauthlib.flow", InstalledAppFlow=Flow),
            "colab_cli": module("colab_cli"), "colab_cli.auth": module("colab_cli.auth", PUBLIC_SCOPES=[], REMOTE_REDIRECT_URI="https://example.invalid/redirect"),
            "colab_cli.client": module("colab_cli.client", ACCEPT_JSON_HEADER={}, COLAB_CLIENT_AGENT_HEADER={}, Client=Client, Prod=object, TUN_ENDPOINT="", XSSI_PREFIX="", shape_display_label=lambda v: v),
            "colab_cli.state": module("colab_cli.state", StateStore=Store),
            "settings": module("settings", set_data_dir=lambda p: self.prefs.__setitem__("data", p), get_data_dir=lambda: self.prefs["data"]),
        }
        self.modules = patch.dict(sys.modules, modules)
        self.modules.start()
        self.addCleanup(self.modules.stop)
        self.env = patch.dict(os.environ, {"COLAB_MONITOR_PROFILE":"alpha"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(self.temp.cleanup)
        Client.active = []
        self.switch("alpha")

    def switch(self, alias):
        # Separate module initialization simulates independent worker processes.
        os.environ["COLAB_MONITOR_PROFILE"] = alias
        for m in ("account_profile", "profile_state", "auth_adapter", "configure_profiles"):
            sys.modules.pop(m, None)
        self.profile = importlib.import_module("account_profile")
        self.path = self.profile.configure_profile(self.root)
        self.auth = importlib.import_module("auth_adapter")
        self.auth.load_oauth_client_config = lambda: {}

    def login(self, token):
        self.auth.begin_oauth_flow()
        self.auth.complete_oauth_flow(token)

    def test_two_accounts_tokens_state_and_logout(self):
        self.login("userA:1")
        service_a = self.profile.keyring_service()
        path_a = self.auth.StateStore().path
        self.switch("beta")
        self.assertIsNone(self.auth.load_credentials_silent()[0])
        self.login("userB:1")
        self.assertNotEqual(service_a, self.profile.keyring_service())
        self.assertNotEqual(path_a, self.auth.StateStore().path)
        self.assertEqual(self.auth.get_user_email(self.auth.load_credentials_silent()[0]), "userB@example.invalid")
        self.auth.sign_out()
        self.assertIsNone(self.auth.load_credentials_silent()[0])
        self.switch("alpha")
        self.assertEqual(self.auth.load_credentials_silent()[0].token, "userA:1")

    def test_refuse_rebinding(self):
        self.login("userA:1")
        with self.assertRaisesRegex(RuntimeError, "bound to another"):
            self.login("userB:1")
        self.assertEqual(self.auth.load_credentials_silent()[0].token, "userA:1")
        self.auth.sign_out()
        with self.assertRaisesRegex(RuntimeError, "bound to another"):
            self.login("userB:2")
        self.login("userA:2")
        self.assertEqual(self.auth.load_credentials_silent()[0].token, "userA:2")

    def test_duplicate_identity_rejected(self):
        self.login("userA:1")
        self.switch("beta")
        with self.assertRaisesRegex(RuntimeError, "already bound"):
            self.login("userA:2")
        self.assertIsNone(self.auth.load_credentials_silent()[0])

    def test_logout_with_live_runtime_is_blocked(self):
        self.login("userA:1")
        Client.active = [object()]
        with self.assertRaisesRegex(RuntimeError, "Active Colab"):
            self.auth.sign_out()
        self.assertIsNotNone(self.auth.load_credentials_silent()[0])

    def test_tampered_token_is_not_used(self):
        self.login("userA:1")
        self.data[(self.profile.keyring_service(), "oauth_token")] = Credentials("userB:1").to_json()
        c, err = self.auth.load_credentials_silent()
        self.assertIsNone(c)
        self.assertIn("Account mismatch", err)

    def test_identity_failure_never_returns_previous_email(self):
        self.login("userA:1")
        self.assertIsNone(self.auth.get_user_email(Credentials("bad")))

    def test_refresh_writes_only_profile_keyring(self):
        self.login("userA:1")
        service = self.profile.keyring_service()
        self.data[(service, "oauth_token")] = Credentials("userA:1", False).to_json()
        self.assertTrue(self.auth.load_credentials_silent()[0].valid)
        self.assertTrue(json.loads(self.data[(service, "oauth_token")])["valid"])

    def test_invalid_alias_and_process_lock(self):
        for name in ["../beta", "a/b", "ALPHA", "", "con", "x" * 33]:
            with self.assertRaises(ValueError):
                self.profile.validate_profile(name)
        from filelock import Timeout
        with self.profile.process_lock(self.path):
            with self.assertRaises(Timeout):
                with self.profile.process_lock(self.path):
                    pass
        with self.profile.process_lock(self.path):
            pass

    def test_configs_have_separate_workers(self):
        sys.path.insert(0, str(KIT))
        import configure_profiles
        config = configure_profiles.build_config(["alpha", "beta"])["mcpServers"]
        self.assertEqual(set(config), {"colab-alpha", "colab-beta"})
        self.assertEqual(config["colab-alpha"]["args"][-1], "alpha")
        self.assertEqual(config["colab-beta"]["args"][-1], "beta")
        with self.assertRaises(ValueError):
            configure_profiles.build_config(["alpha", "alpha"])
        self.assertEqual(configure_profiles.codex_args("beta")[-2:], ["--profile", "beta"])

        python = self.root / "Python Runtime" / "python.exe"
        data_root = self.root / "Codex Profile Data"
        registration = configure_profiles.codex_args("beta", python=python, data_root=data_root)
        self.assertEqual(registration, [
            "codex", "mcp", "add", "colab-beta", "--", str(python),
            str(SERVER / "profile_entry.py"), "--profile", "beta", "--data-root", str(data_root),
        ])
        worker = configure_profiles.build_config(
            ["alpha"], python=python, data_root=data_root
        )["mcpServers"]["colab-alpha"]
        self.assertEqual(worker["command"], str(python))
        self.assertEqual(worker["args"][-4:], ["--profile", "alpha", "--data-root", str(data_root)])


if __name__ == "__main__":
    unittest.main()
