import base64
import hashlib
import unittest
from urllib.parse import parse_qs, urlsplit

from unittest.mock import patch

from fastapi import HTTPException

from jobmate.auth_routes import google_redirect, register_member
from jobmate.google_oidc import GoogleSettings, authorization_url, evaluate_google_access, google_settings, validated_identity
from jobmate.identity import password_hash, password_matches, scrypt_digest
from jobmate.models import MemberRegister
from jobmate.security_routes import OrgAuthPolicyUpdate, _require_admin, remove_member, update_org_policy


class IdentityTests(unittest.TestCase):
    def test_new_hash_and_legacy_hash(self):
        password = "a sufficiently long passphrase"
        stored = password_hash(password)
        self.assertTrue(stored.startswith("scrypt-v2:"))
        self.assertTrue(password_matches(password, stored))
        self.assertFalse(password_matches("incorrect password", stored))
        salt = "7a" * 16
        legacy = f"{salt}:{scrypt_digest(password, salt, 1)}"
        self.assertTrue(password_matches(password, legacy))
        self.assertFalse(password_matches(password, "scrypt-v2:broken"))

    def test_google_link_uses_fixed_callback_state_and_s256(self):
        config = GoogleSettings("client", "secret", "owner@gmail.com",
                                "http://127.0.0.1:18080/api/auth/google/callback")
        url = urlsplit(authorization_url(config, "state", "nonce", "verifier"))
        query = parse_qs(url.query)
        self.assertEqual(url.netloc, "accounts.google.com")
        self.assertEqual(query["redirect_uri"], [config.redirect_uri])
        self.assertEqual(query["scope"], ["openid email"])
        self.assertEqual(query["state"], ["state"])
        self.assertEqual(query["nonce"], ["nonce"])
        self.assertEqual(query["code_challenge_method"], ["S256"])
        challenge = base64.urlsafe_b64encode(hashlib.sha256(b"verifier").digest()).decode().rstrip("=")
        self.assertEqual(query["code_challenge"], [challenge])
        self.assertNotIn("client_secret", query)
        self.assertNotIn("code_verifier", query)

    def test_google_claims_must_be_authoritative_allowed_and_nonce_bound(self):
        settings = GoogleSettings("client", "secret", "owner@gmail.com", "callback")
        claims = {"nonce": "nonce", "email": "owner@gmail.com", "email_verified": True, "sub": "123"}
        self.assertEqual(validated_identity(claims, settings, "nonce"), ("owner@gmail.com", "123"))
        for changes in [{"nonce": "wrong"}, {"nonce": "é"}, {"email_verified": "true"},
                        {"email": "other@gmail.com"}, {"sub": ""}, {"azp": "other"}]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validated_identity({**claims, **changes}, settings, "nonce")
        workspace = GoogleSettings("client", "secret", "owner@example.com", "callback")
        with self.assertRaises(ValueError):
            validated_identity({**claims, "email": "owner@example.com"}, workspace, "nonce")
        result = validated_identity({**claims, "email": "owner@example.com", "hd": "example.com"},
                                    workspace, "nonce")
        self.assertEqual(result, ("owner@example.com", "123"))

    def test_google_settings_supports_unified_vault_client_fallback(self):
        class FakeCursor:
            def __init__(self, row):
                self._row = row

            def fetchone(self):
                return self._row

        class FakeDb:
            def execute(self, sql, params=None):
                if "FROM owner" in sql:
                    return FakeCursor({"email": "owner@gmail.com"})
                return FakeCursor(None)

        with patch.dict("os.environ", {"JOBMATE_GOOGLE_OWNER_EMAIL": "owner@gmail.com"}, clear=True):
            self.assertIsNone(google_settings("http://127.0.0.1:18080"))
            with patch("jobmate.vault.load_secret", return_value=({"client_id": "cid-1", "client_secret": "sec-1"}, {})):
                cfg = google_settings("http://127.0.0.1:18080", db=FakeDb())
                self.assertEqual(cfg.client_id, "cid-1")
                self.assertEqual(cfg.client_secret, "sec-1")
                self.assertEqual(cfg.owner_email, "owner@gmail.com")
                self.assertEqual(cfg.redirect_uri, "http://127.0.0.1:18080/api/auth/google/callback")

    def test_evaluate_google_access_policies(self):
        settings = GoogleSettings("client", "secret", "admin@gmail.com", "callback")
        gmail_claims = {"email": "member@gmail.com", "email_verified": True, "sub": "sub-member", "nonce": "n1", "azp": "client"}
        corp_claims = {
            "email": "alice@acme.io",
            "email_verified": True,
            "hd": "acme.io",
            "sub": "sub-alice",
            "nonce": "n1",
            "azp": "client",
        }
        admin_claims = {"email": "admin@gmail.com", "email_verified": True, "sub": "sub-admin", "nonce": "n1", "azp": "client"}

        self.assertEqual(
            evaluate_google_access(gmail_claims, settings, "n1", {"mode": "open_google"}),
            ("member@gmail.com", "sub-member"),
        )
        self.assertEqual(
            evaluate_google_access(corp_claims, settings, "n1", {"mode": "domain_only", "allowed_domain": "acme.io"}),
            ("alice@acme.io", "sub-alice"),
        )
        with self.assertRaises(ValueError):
            evaluate_google_access(gmail_claims, settings, "n1", {"mode": "domain_only", "allowed_domain": "acme.io"})

        self.assertEqual(
            evaluate_google_access(
                gmail_claims,
                settings,
                "n1",
                {"mode": "invite_only", "allowed_emails": ["member@gmail.com"]},
            ),
            ("member@gmail.com", "sub-member"),
        )
        with self.assertRaises(ValueError):
            evaluate_google_access(
                corp_claims,
                settings,
                "n1",
                {"mode": "invite_only", "allowed_emails": ["member@gmail.com"]},
            )

        self.assertEqual(
            evaluate_google_access(admin_claims, settings, "n1", {"mode": "owner_only"}),
            ("admin@gmail.com", "sub-admin"),
        )
        with self.assertRaises(ValueError):
            evaluate_google_access(gmail_claims, settings, "n1", {"mode": "owner_only"})

    def test_org_policy_admin_guard_and_validation(self):
        class FakeCursor:
            def __init__(self, row):
                self._row = row

            def fetchone(self):
                return self._row

        class MemberDb:
            def execute(self, sql, params=None):
                return FakeCursor({"role": "member"})

        class ContextDb:
            def __init__(self, db):
                self.db = db

            def __enter__(self):
                return self.db

            def __exit__(self, *args):
                return False

        with self.assertRaises(HTTPException) as exc:
            _require_admin(MemberDb(), 2)
        self.assertEqual(exc.exception.status_code, 403)

        with patch("jobmate.security_routes.connect", return_value=ContextDb(MemberDb())):
            with self.assertRaises(HTTPException) as exc2:
                update_org_policy(2, OrgAuthPolicyUpdate(mode="open_google"), request=None)
            self.assertEqual(exc2.exception.status_code, 403)

            with self.assertRaises(HTTPException) as exc3:
                remove_member(2, 3, request=None)
            self.assertEqual(exc3.exception.status_code, 403)

        with self.assertRaises(HTTPException) as bad_domain:
            update_org_policy(1, OrgAuthPolicyUpdate(mode="domain_only", allowed_domain=""), request=None)
        self.assertEqual(bad_domain.exception.status_code, 400)

        with self.assertRaises(HTTPException) as bad_invite:
            update_org_policy(1, OrgAuthPolicyUpdate(mode="invite_only", allowed_emails=[]), request=None)
        self.assertEqual(bad_invite.exception.status_code, 400)

    def test_google_redirect_direct_to_workspace_and_register_policy(self):
        with patch.dict("os.environ", {"JOBMATE_ORIGIN": "http://127.0.0.1:18080"}):
            ok_res = google_redirect("ok")
            self.assertEqual(ok_res.status_code, 303)
            self.assertEqual(ok_res.headers.get("location"), "/workspace/")

            fail_res = google_redirect("failed", "policy_blocked")
            self.assertEqual(fail_res.status_code, 303)
            self.assertEqual(fail_res.headers.get("location"), "/?auth=failed&reason=policy_blocked")

        class FakeCursor:
            def __init__(self, row):
                self._row = row

            def fetchone(self):
                return self._row

        class RestrictedDb:
            def execute(self, sql, params=None):
                if "SELECT count(*)" in sql:
                    return FakeCursor({"c": 1})
                if "org_auth_policy" in sql:
                    return FakeCursor({"mode": "domain_only", "allowed_domain": "acme.io", "allowed_emails": []})
                return FakeCursor(None)

        class ContextDb:
            def __enter__(self):
                return RestrictedDb()

            def __exit__(self, *args):
                return False

        from starlette.responses import Response as StarletteResponse

        with patch("jobmate.auth_routes.connect", return_value=ContextDb()):
            with self.assertRaises(HTTPException) as reg_err:
                register_member(
                    MemberRegister(email="outsider@gmail.com", password="a valid long passphrase", display_name="Outsider"),
                    request=None,
                    response=StarletteResponse(),
                )
            self.assertEqual(reg_err.exception.status_code, 403)
