"""Password hashing with scrypt from the Python standard library.

scrypt is a memory-hard key-derivation function: every guess costs about
16 MB of memory and real CPU time, which makes offline guessing of a leaked
hash slow and expensive. Each password gets its own random 16-byte salt, so
two officials with the same password get different hashes.

Stored format: ``scrypt$<n>$<r>$<p>$<salt hex>$<hash hex>``. The parameters
travel with the hash, so they can be raised later without breaking old ones.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

N, R, P = 2**14, 8, 1
SALT_BYTES = 16
KEY_BYTES = 32
MIN_PASSWORD_LENGTH = 10
_MAXMEM = 64 * 1024 * 1024


def hash_password(password: str) -> str:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Passwords need at least {MIN_PASSWORD_LENGTH} characters.")
    salt = secrets.token_bytes(SALT_BYTES)
    key = hashlib.scrypt(
        password.encode(), salt=salt, n=N, r=R, p=P, dklen=KEY_BYTES, maxmem=_MAXMEM
    )
    return f"scrypt${N}${R}${P}${salt.hex()}${key.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """Constant-time check of a password against a stored hash."""
    try:
        scheme, n, r, p, salt_hex, key_hex = stored.split("$")
        if scheme != "scrypt":
            return False
        expected = bytes.fromhex(key_hex)
        key = hashlib.scrypt(
            password.encode(),
            salt=bytes.fromhex(salt_hex),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(expected),
            maxmem=_MAXMEM,
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(key, expected)


#: Checked when the username doesn't exist, so a wrong username takes as long
#: as a wrong password and response time doesn't reveal which accounts exist.
DUMMY_HASH = hash_password("not-a-real-password-" + secrets.token_hex(8))
