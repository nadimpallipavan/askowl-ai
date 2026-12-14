"""Sign in with Google.

The browser shows Google's own button (Google Identity Services). After the person picks their
account, Google gives the page a signed ID token, which the page sends here. We check it with
Google's public keys: signed by Google, meant for our client ID, not expired, email verified.
No Google password or secret ever passes through AskOwl.
"""

import jwt

from app.core import config

GOOGLE_CERTS = "https://www.googleapis.com/oauth2/v3/certs"
ISSUERS = ["accounts.google.com", "https://accounts.google.com"]
_keys: jwt.PyJWKClient | None = None


class GoogleAuthError(Exception):
    """The message is safe to show."""


def enabled() -> bool:
    return bool(config.GOOGLE_CLIENT_ID)


def _signing_key(token: str):
    global _keys
    if _keys is None:
        _keys = jwt.PyJWKClient(GOOGLE_CERTS, cache_keys=True, lifespan=6 * 3600, timeout=10)
    return _keys.get_signing_key_from_jwt(token).key


def verify(credential: str) -> dict:
    """Return the token's claims (sub, email, name...) or raise GoogleAuthError."""
    if not enabled():
        raise GoogleAuthError("Sign in with Google isn't set up on this server.")
    try:
        key = _signing_key(credential)
        claims = jwt.decode(
            credential,
            key,
            algorithms=["RS256"],
            audience=config.GOOGLE_CLIENT_ID,
            issuer=ISSUERS,
            leeway=60,
            options={"require": ["exp", "iat", "aud", "iss", "sub"]},
        )
    except jwt.PyJWKClientError as e:
        raise GoogleAuthError("Couldn't check the Google sign-in right now. Try again in a minute.") from e
    except jwt.PyJWTError as e:
        raise GoogleAuthError("That Google sign-in didn't work. Please try again.") from e
    if not claims.get("email") or claims.get("email_verified") is not True:
        raise GoogleAuthError("Your Google account's email isn't verified, so it can't be used here.")
    claims["email"] = claims["email"].strip().lower()
    return claims
