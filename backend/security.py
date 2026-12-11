"""JWT authentication, bcrypt password hashing, RBAC and log data-masking."""
import logging
import os
import re
import datetime as dt
from functools import wraps
from logging.handlers import RotatingFileHandler

import bcrypt
import jwt
from flask import current_app, g, request

from .errors import ApiError


# ---------- passwords (bcrypt) ----------
def hash_password(plain: str) -> str:
    rounds = current_app.config["BCRYPT_ROUNDS"]
    return bcrypt.hashpw(plain.encode(), bcrypt.gensalt(rounds)).decode()


def check_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode(), hashed.encode())
    except ValueError:
        return False


# ---------- JWT ----------
def make_token(user) -> str:
    now = dt.datetime.now(dt.timezone.utc)
    payload = {"sub": str(user["id"]), "role": user["role"], "iat": now,
               "exp": now + dt.timedelta(hours=current_app.config["JWT_HOURS"])}
    return jwt.encode(payload, current_app.config["SECRET_KEY"], algorithm="HS256")


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, current_app.config["SECRET_KEY"], algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise ApiError(401, "TOKEN_EXPIRED", "Your session expired. Please log in again.")
    except jwt.InvalidTokenError:
        raise ApiError(401, "TOKEN_INVALID", "Invalid login token.")


# ---------- RBAC ----------
def require_auth(*roles):
    """@require_auth()            -> any logged-in user
       @require_auth('admin')     -> only these roles"""
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            header = request.headers.get("Authorization", "")
            if not header.startswith("Bearer "):
                raise ApiError(401, "AUTH_REQUIRED", "Please log in first.")
            claims = decode_token(header[7:])
            if roles and claims["role"] not in roles:
                logging.getLogger("norsam.audit").warning(
                    "RBAC denied user=%s role=%s path=%s", claims["sub"], claims["role"], request.path)
                raise ApiError(403, "FORBIDDEN", "You do not have permission for this action.")
            g.uid, g.role = int(claims["sub"]), claims["role"]
            return fn(*a, **kw)
        return wrapper
    return deco


# ---------- data masking in logs ----------
_PATTERNS = [
    (re.compile(r"eyJ[\w-]+\.[\w-]+\.[\w-]+"), "[JWT]"),
    (re.compile(r'(?i)("?(?:password|token|apikey|authorization|receipt_data|id_data)"?\s*[:=]\s*)("[^"]*"|\S+)'), r'\1"***"'),
    (re.compile(r"([\w.%+-])[\w.%+-]*@([\w-]+(?:\.[\w-]+)+)"), r"\1***@\2"),
    (re.compile(r"(?<!\d)(\+?63|0)(9\d{2})\d{3}(\d{4})(?!\d)"), r"\1\2***\3"),
]


def mask(text: str) -> str:
    for rx, repl in _PATTERNS:
        text = rx.sub(repl, text)
    return text


class MaskingFilter(logging.Filter):
    def filter(self, record):
        record.msg = mask(record.getMessage())
        record.args = ()
        return True


def setup_logging(log_dir: str):
    os.makedirs(log_dir, exist_ok=True)
    root = logging.getLogger("norsam")
    root.setLevel(logging.INFO)
    if root.handlers:
        return root
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    for h in (logging.StreamHandler(), RotatingFileHandler(os.path.join(log_dir, "app.log"), maxBytes=1_000_000, backupCount=3)):
        h.setFormatter(fmt)
        h.addFilter(MaskingFilter())
        root.addHandler(h)
    return root
