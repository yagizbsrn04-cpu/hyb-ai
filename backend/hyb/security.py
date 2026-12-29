"""Password hashing, session tokens, credential encryption and outbound URL checks."""
import asyncio
import base64
import hashlib
import ipaddress
import secrets
import socket
from urllib.parse import urlsplit

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .config import get_settings
from .errors import AppError

_hasher = PasswordHasher()
# Verified against when the account does not exist, so both paths cost the same.
_DUMMY = _hasher.hash(secrets.token_hex(16))


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(stored: str | None, password: str) -> bool:
    try:
        return _hasher.verify(stored or _DUMMY, password) and stored is not None
    except (VerificationError, InvalidHashError):
        return False


def new_token() -> tuple[str, str]:
    token = secrets.token_urlsafe(32)
    return token, hash_token(token)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _fernet() -> Fernet:
    secret = get_settings().secret_key.get_secret_value().encode()
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"hyb-credential-v1").derive(secret)
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    try:
        return _fernet().decrypt(value.encode()).decode()
    except InvalidToken:
        raise AppError(
            "The stored credential cannot be decrypted. HYB_SECRET_KEY has changed; enter the key again.",
            code="credential_unreadable",
        ) from None


def is_public_ip(ip: str) -> bool:
    addr = ipaddress.ip_address(ip)
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return addr.is_global and not addr.is_multicast


async def resolve_host(host: str, port: int) -> list[str]:
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError):
        raise AppError(f"The host {host} could not be found.", code="host_not_found") from None
    return list(dict.fromkeys(str(i[4][0]) for i in infos))


async def check_url(url: str, *, allow_private: bool) -> list[str]:
    """Validate an outbound URL and return the addresses it resolves to."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise AppError("The address must start with http:// or https://.", code="bad_url")
    if parts.username or parts.password:
        raise AppError("The address must not contain a user name or password.", code="bad_url")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        raise AppError("The address has an invalid port.", code="bad_url") from None
    ips = await resolve_host(parts.hostname, port)
    if not allow_private and not all(is_public_ip(ip) for ip in ips):
        raise AppError("Addresses on a private network are not allowed here.", code="private_address")
    return ips
