"""Encryption at rest for stored credentials."""

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from provenquery.config import env
from provenquery.errors import SourceError


def _fernet() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.scrypt(env().secret_key.encode(), salt=b"provenquery-credentials", n=2**14, r=8, p=1, dklen=32)))


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    try:
        return _fernet().decrypt(value.encode()).decode()
    except InvalidToken as e:
        raise SourceError("A stored credential cannot be decrypted. PQ_SECRET_KEY has changed, enter the credential again") from e
