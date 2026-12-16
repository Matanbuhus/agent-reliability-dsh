"""Optional Ed25519 signing for audit/integrity artifacts.

Requires the optional ``cryptography`` package.  Set
``AGENT_RELIABILITY_SIGNING_KEY`` to a PEM Ed25519 private key path, or pass the
path explicitly.  When no key is configured the rest of the toolkit remains
stdlib-only and unsigned.
"""
from __future__ import annotations

import base64
import hashlib
import os
from pathlib import Path
from typing import Optional, Tuple

try:  # optional dependency
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

    AVAILABLE = True
except Exception:  # pragma: no cover - exercised only without the extra
    AVAILABLE = False


class SigningError(RuntimeError):
    pass


def generate_keypair(private_path: str | Path, public_path: Optional[str | Path] = None) -> Tuple[Path, Path]:
    if not AVAILABLE:
        raise SigningError("cryptography is required for signing; pip install 'agent-reliability-core[signing]'")
    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key()
    pp = Path(private_path)
    pp.parent.mkdir(parents=True, exist_ok=True)
    pp.write_bytes(
        priv.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    pubp = Path(public_path) if public_path else pp.with_suffix(".pub.pem")
    pubp.parent.mkdir(parents=True, exist_ok=True)
    pubp.write_bytes(
        pub.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    )
    return pp, pubp


def default_key_path() -> Optional[str]:
    return os.environ.get("AGENT_RELIABILITY_SIGNING_KEY") or None


def _load_private(path: str | Path):
    if not AVAILABLE:
        raise SigningError("cryptography is required for signing")
    key = serialization.load_pem_private_key(Path(path).read_bytes(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise SigningError("signing key must be an Ed25519 private key")
    return key


def _load_public(path: str | Path):
    if not AVAILABLE:
        raise SigningError("cryptography is required for verification")
    key = serialization.load_pem_public_key(Path(path).read_bytes())
    if not isinstance(key, Ed25519PublicKey):
        raise SigningError("public key must be an Ed25519 public key")
    return key


def public_key_pem(private_path: str | Path) -> bytes:
    key = _load_private(private_path)
    return key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )


def key_id(public_pem: bytes) -> str:
    return hashlib.sha256(public_pem).hexdigest()[:16]


def sign_bytes(data: bytes, private_key_path: str | Path) -> str:
    key = _load_private(private_key_path)
    return base64.b64encode(key.sign(data)).decode("ascii")


def verify_signature(data: bytes, signature_b64: str, public_key_path: str | Path) -> bool:
    if not AVAILABLE:
        raise SigningError("cryptography is required for verification")
    try:
        key = _load_public(public_key_path)
        key.verify(base64.b64decode(signature_b64.encode("ascii")), data)
        return True
    except Exception:
        return False
