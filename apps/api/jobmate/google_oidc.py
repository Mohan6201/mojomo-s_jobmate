from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import hmac
import os
from urllib.parse import urlencode

from .identity import normalize_email

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
CALLBACK_PATH = "/api/auth/google/callback"


@dataclass(frozen=True)
class GoogleSettings:
    client_id: str
    client_secret: str
    owner_email: str
    redirect_uri: str


def google_settings(origin: str):
    client_id = os.getenv("JOBMATE_GOOGLE_CLIENT_ID", "").strip()
    secret = os.getenv("JOBMATE_GOOGLE_CLIENT_SECRET", "").strip()
    email = os.getenv("JOBMATE_GOOGLE_OWNER_EMAIL", "").strip()
    if not any((client_id, secret, email)):
        return None
    if not all((client_id, secret, email)):
        raise RuntimeError("Set all three JOBMATE_GOOGLE settings or leave them all blank")
    return GoogleSettings(client_id, secret, normalize_email(email), origin + CALLBACK_PATH)


def authorization_url(settings, state, nonce, verifier):
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).decode("ascii")
    return AUTH_URL + "?" + urlencode({
        "client_id": settings.client_id, "redirect_uri": settings.redirect_uri,
        "response_type": "code", "scope": "openid email", "state": state, "nonce": nonce,
        "code_challenge": challenge.rstrip("="), "code_challenge_method": "S256",
        "prompt": "select_account",
    })


def validated_identity(claims, settings, nonce):
    actual_nonce = claims.get("nonce")
    if not isinstance(actual_nonce, str) or not hmac.compare_digest(actual_nonce.encode(), nonce.encode()):
        raise ValueError("Invalid ID-token nonce")
    email = normalize_email(claims.get("email", "") if isinstance(claims.get("email"), str) else "")
    hosted_domain = claims.get("hd")
    authoritative = email.endswith("@gmail.com") or (
        isinstance(hosted_domain, str) and email.rsplit("@", 1)[-1] == hosted_domain.lower()
    )
    if claims.get("email_verified") is not True or email != settings.owner_email or not authoritative:
        raise ValueError("This Google account is not authorized")
    if claims.get("azp", settings.client_id) != settings.client_id:
        raise ValueError("Invalid authorized party")
    subject = claims.get("sub")
    if not isinstance(subject, str) or not 1 <= len(subject) <= 255:
        raise ValueError("Invalid Google account ID")
    return email, subject


def exchange_identity(settings, code, flow):
    import requests
    from google.auth import exceptions
    from google.auth.transport.requests import Request
    from google.oauth2 import id_token

    try:
        result = requests.post(
            TOKEN_URL,
            data={"grant_type": "authorization_code", "code": code, "client_id": settings.client_id,
                  "client_secret": settings.client_secret, "redirect_uri": settings.redirect_uri,
                  "code_verifier": flow["verifier"]},
            timeout=8, allow_redirects=False,
        )
        if result.status_code != 200:
            raise ValueError("Token exchange failed")
        token = result.json().get("id_token")
        if not isinstance(token, str) or not 1 <= len(token) <= 16_384:
            raise ValueError("Invalid token exchange response")
        with requests.Session() as session:
            transport = Request(session=session)
            claims = id_token.verify_oauth2_token(token, lambda *args, **kwargs:
                transport(*args, **{**kwargs, "timeout": 8}), settings.client_id)
        return validated_identity(claims, settings, flow["nonce"])
    except (requests.RequestException, exceptions.GoogleAuthError, AttributeError) as exc:
        raise ValueError("Google sign-in could not be verified") from exc
