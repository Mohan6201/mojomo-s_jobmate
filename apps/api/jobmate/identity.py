import hashlib
import hmac
import re
import secrets

PASSWORD_VERSION = "scrypt-v2"


def normalize_email(value: str) -> str:
    value = value.strip().lower()
    if len(value) > 254 or not re.fullmatch(r"[^\s@]+@[^\s@.]+(?:\.[^\s@.]+)+", value):
        raise ValueError("Enter a valid email address")
    return value


def scrypt_digest(password, salt, parallelism):
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=32768, r=8,
                          p=parallelism, maxmem=64 * 1024 * 1024).hex()


def password_hash(password):
    salt = secrets.token_hex(16)
    return f"{PASSWORD_VERSION}:{salt}:{scrypt_digest(password, salt, 3)}"


def password_matches(password, expected):
    fields = expected.split(":")
    if len(fields) == 2:
        salt, digest = fields
        parallelism = 1
    elif len(fields) == 3 and fields[0] == PASSWORD_VERSION:
        _, salt, digest = fields
        parallelism = 3
    else:
        return False
    if not re.fullmatch(r"[0-9a-f]{32}", salt) or not re.fullmatch(r"[0-9a-f]{128}", digest):
        return False
    return hmac.compare_digest(scrypt_digest(password, salt, parallelism), digest)
