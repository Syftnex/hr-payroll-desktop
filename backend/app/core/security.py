"""Password hashing (PBKDF2-HMAC-SHA256, stdlib) and session tokens.

No passlib/argon2 in the locked environment; hashlib.pbkdf2_hmac with a
per-password salt and 600k iterations is the maintained stdlib option.
Session tokens are random; only their SHA-256 hash is stored.
"""

import hashlib
import hmac
import secrets

_ITERATIONS = 600_000


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITERATIONS)
    return f"pbkdf2_sha256${_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, iterations, salt_hex, digest_hex = stored.split("$")
        # Bound parameters from storage so a tampered hash cannot turn
        # verification into a denial of service.
        count = int(iterations)
        if scheme != "pbkdf2_sha256" or not 1 <= count <= 2_000_000:
            return False
        salt = bytes.fromhex(salt_hex)
        if len(salt) != 16 or len(bytes.fromhex(digest_hex)) != 32:
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, count)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest.hex(), digest_hex)


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
