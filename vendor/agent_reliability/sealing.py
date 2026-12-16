"""AES-256-GCM + PBKDF2 sealing for journal/audit exports (optional cryptography)."""
from __future__ import annotations

import io
import os
import tarfile
from pathlib import Path
from typing import Union

try:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

    AVAILABLE = True
except Exception:  # pragma: no cover
    AVAILABLE = False

MAGIC = b"ARSEAL1\n"
ITERATIONS = 200_000


class SealingError(RuntimeError):
    pass


def _require() -> None:
    if not AVAILABLE:
        raise SealingError("cryptography is required for seal/unseal; pip install 'agent-reliability-core[signing]'")


def _derive(password: bytes, salt: bytes) -> bytes:
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=ITERATIONS)
    return kdf.derive(password)


def seal_bytes(data: bytes, password: Union[str, bytes]) -> bytes:
    _require()
    pw = password.encode("utf-8") if isinstance(password, str) else password
    salt = os.urandom(16)
    nonce = os.urandom(12)
    ct = AESGCM(_derive(pw, salt)).encrypt(nonce, data, None)
    return MAGIC + salt + nonce + ct


def unseal_bytes(blob: bytes, password: Union[str, bytes]) -> bytes:
    _require()
    if not blob.startswith(MAGIC):
        raise SealingError("not a sealed agent-reliability file")
    pw = password.encode("utf-8") if isinstance(password, str) else password
    body = blob[len(MAGIC):]
    if len(body) < 28:
        raise SealingError("truncated sealed file")
    salt, nonce, ct = body[:16], body[16:28], body[28:]
    try:
        return AESGCM(_derive(pw, salt)).decrypt(nonce, ct, None)
    except Exception as e:
        raise SealingError("unseal failed: wrong password or corrupted file") from e


def _read_password(password_file: Union[str, Path]) -> str:
    return Path(password_file).read_text(encoding="utf-8").strip()


def seal_path(source: Union[str, Path], out_file: Union[str, Path], password_file: Union[str, Path]) -> Path:
    src = Path(source)
    if not src.exists():
        raise FileNotFoundError(src)
    if src.is_dir():
        bio = io.BytesIO()
        with tarfile.open(fileobj=bio, mode="w:gz") as tf:
            tf.add(str(src), arcname=src.name)
        data = bio.getvalue()
    else:
        data = src.read_bytes()
    sealed = seal_bytes(data, _read_password(password_file))
    out = Path(out_file)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(sealed)
    return out


def unseal_path(sealed_file: Union[str, Path], out_path: Union[str, Path], password_file: Union[str, Path]) -> Path:
    data = unseal_bytes(Path(sealed_file).read_bytes(), _read_password(password_file))
    out = Path(out_path)
    if data[:2] == b"\x1f\x8b":
        out.mkdir(parents=True, exist_ok=True)
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
            for m in tf.getmembers():
                p = Path(m.name)
                if p.is_absolute() or ".." in p.parts:
                    raise SealingError(f"unsafe path in archive: {m.name}")
            tf.extractall(out)
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    return out
