import base64, hashlib, os
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_KEY = None


def _key():
    global _KEY
    if _KEY is None:
        raw = os.getenv("FIELD_ENCRYPTION_KEY", "")
        if raw: _KEY = base64.b64decode(raw)
        else:
            _KEY = AESGCM.generate_key(bit_length=256)
            p = os.path.expanduser("~/.ai-workbench/keys/field.key")
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f: f.write(_KEY)
    return _KEY


def encrypt(plain):
    if plain is None: return None
    nonce = os.urandom(12)
    ct = AESGCM(_key()).encrypt(nonce, plain.encode("utf-8"), None)
    return base64.b64encode(nonce + ct).decode()


def decrypt(token):
    if not token: return None
    raw = base64.b64decode(token)
    return AESGCM(_key()).decrypt(raw[:12], raw[12:], None).decode("utf-8")


def hash_id(value, salt=""):
    return hashlib.sha256((salt + value).encode()).hexdigest()


def mask_id(value):
    return "***" if not value or len(value) < 6 else value[:3] + "*" * (len(value) - 6) + value[-3:]


def mask_phone(value):
    return "***" if not value or len(value) < 7 else value[:3] + "****" + value[-4:]


def mask_email(value):
    if not value or "@" not in value: return "***"
    n, d = value.split("@", 1)
    return (n[:1] + "***@" + d) if n else "***@" + d
