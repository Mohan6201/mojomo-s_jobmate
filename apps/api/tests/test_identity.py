import base64
import hashlib
import unittest
from urllib.parse import parse_qs, urlsplit

from jobmate.google_oidc import GoogleSettings, authorization_url, validated_identity
from jobmate.identity import password_hash, password_matches, scrypt_digest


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
