"""Password hashing, sessions, API-key encryption and login throttling."""
import base64
import hashlib
import hmac
import os
import secrets
import time
from collections import defaultdict

from cryptography.fernet import Fernet, InvalidToken

from . import db
from .config import SESSION_DAYS, data_dir


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return base64.b64encode(salt).decode() + "$" + base64.b64encode(dk).decode()


def verify_password(password: str, stored: str) -> bool:
    salt, dk = (base64.b64decode(x) for x in stored.split("$"))
    return hmac.compare_digest(hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1), dk)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(user_id: int, remember: bool) -> str:
    token = secrets.token_urlsafe(32)
    ttl = SESSION_DAYS * 86400 if remember else 86400
    db.execute("DELETE FROM sessions WHERE expires < ?", (time.time(),))
    db.execute("INSERT INTO sessions VALUES (?,?,?)", (_digest(token), user_id, time.time() + ttl))
    return token


def session_user(token: str):
    if not token:
        return None
    return db.one(
        "SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=? AND s.expires>?",
        (_digest(token), time.time()))


def end_session(token: str):
    db.execute("DELETE FROM sessions WHERE token_hash=?", (_digest(token),))


def _fernet() -> Fernet:
    env = os.getenv("DATAPILOT_SECRET")
    if env:
        return Fernet(base64.urlsafe_b64encode(hashlib.sha256(env.encode()).digest()))
    path = data_dir() / "secret.key"
    if not path.exists():
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            os.write(fd, Fernet.generate_key())
            os.close(fd)
        except FileExistsError:
            pass
    return Fernet(path.read_bytes())


def encrypt(text: str) -> str:
    return _fernet().encrypt(text.encode()).decode()


def decrypt(blob: str) -> str:
    try:
        return _fernet().decrypt(blob.encode()).decode()
    except InvalidToken:
        raise ValueError("This saved API key can't be decrypted (the server secret changed). Remove it and add it again.")


_attempts = defaultdict(list)


def throttled(key: str, limit=8, window=300) -> bool:
    now = time.time()
    _attempts[key] = [t for t in _attempts[key] if now - t < window]
    return len(_attempts[key]) >= limit


def record_failure(key: str):
    _attempts[key].append(time.time())


def clear_failures(key: str):
    _attempts.pop(key, None)
