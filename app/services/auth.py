"""A single, optional password. The session is a signed cookie, so there is nothing to save."""
import hashlib
import hmac
import threading
import time

COOKIE = "vidfetch"
DAYS = 90
TRIES, WINDOW = 10, 60  # failed attempts per minute


class Auth:
    def __init__(self, password: str, now=time.time):
        self.required = bool(password)
        self._now = now
        # Slow on purpose. Changing the password closes every session.
        self._key = self._derive(password) if password else b""
        self._failed = []
        self._lock = threading.Lock()

    @staticmethod
    def _derive(password):
        return hashlib.scrypt(password.encode(), salt=b"vidfetch-session", n=2**14, r=8, p=1)

    def _sign(self, expires):
        return hmac.new(self._key, str(expires).encode(), hashlib.sha256).hexdigest()

    def blocked(self) -> bool:
        with self._lock:
            self._failed = [at for at in self._failed if self._now() - at < WINDOW]
            return len(self._failed) >= TRIES

    def login(self, password: str) -> str | None:
        if self.blocked():
            return None
        if not hmac.compare_digest(self._derive(password), self._key):
            with self._lock:
                self._failed.append(self._now())
            return None
        expires = int(self._now()) + DAYS * 86400
        return f"{expires}.{self._sign(expires)}"

    def valid(self, token: str | None) -> bool:
        expires, _, sign = (token or "").partition(".")
        return (
            expires.isdecimal() and expires.isascii()
            and hmac.compare_digest(sign.encode(), self._sign(expires).encode())
            and int(expires) > self._now()
        )
