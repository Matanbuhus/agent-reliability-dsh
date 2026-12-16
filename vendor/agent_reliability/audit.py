"""Append-only, hash-chained audit log of security-relevant actions."""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import signing
from .redaction import redact_secrets

GENESIS = "0" * 64


def _redact_obj(value: Any) -> Any:
    if isinstance(value, str):
        return redact_secrets(value)
    if isinstance(value, list):
        return [_redact_obj(v) for v in value]
    if isinstance(value, tuple):
        return [_redact_obj(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _redact_obj(v) for k, v in value.items()}
    return value


class AuditLog:
    """Append-only JSONL action log with prev-hash chain and a head anchor."""

    def __init__(self, root: str | Path, meta_dir: str = ".agent_reliability", private_key_path: Optional[str | Path] = None) -> None:
        self.root = Path(root).resolve()
        self.dir = self.root / meta_dir / "audit"
        self.file = self.dir / "actions.jsonl"
        self.head_file = self.dir / "head.json"
        self.public_key_file = self.dir / "public_key.pem"
        kp = private_key_path or signing.default_key_path()
        if not kp:
            try:
                from .security import load_security
                cfg = load_security(self.root)
                val = (cfg.get("audit") or {}).get("signing_key")
                if val:
                    p = Path(str(val))
                    kp = p if p.is_absolute() else (self.root / p)
            except Exception:
                pass
        self.private_key_path = Path(kp) if kp else None

    @staticmethod
    def _canon(obj: Any) -> str:
        return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))

    @classmethod
    def _chain_hash(cls, prev: str, body: Dict[str, Any]) -> str:
        payload = cls._canon(body)
        return hashlib.sha256((prev + "|" + payload).encode("utf-8")).hexdigest()

    def _read_records(self) -> List[Dict[str, Any]]:
        if not self.file.exists():
            return []
        recs: List[Dict[str, Any]] = []
        with self.file.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    recs.append(json.loads(line))
        return recs

    def _read_head(self) -> Optional[Dict[str, Any]]:
        if not self.head_file.exists():
            return None
        try:
            return json.loads(self.head_file.read_text(encoding="utf-8"))
        except Exception:
            return None

    def head(self) -> Dict[str, Any]:
        h = self._read_head()
        if h:
            return h
        recs = self._read_records()
        if recs:
            last = recs[-1]
            return {"seq": last.get("seq"), "hash": last.get("hash")}
        return {"seq": -1, "hash": GENESIS}

    def log(self, action: str, target: str = "", details: Optional[Dict[str, Any]] = None, actor: str = "local") -> Dict[str, Any]:
        self.dir.mkdir(parents=True, exist_ok=True)
        h = self._read_head()
        if h is not None:
            prev, seq = str(h.get("hash") or GENESIS), int(h.get("seq", -1)) + 1
        else:
            recs = self._read_records()
            if recs:
                prev, seq = str(recs[-1].get("hash") or GENESIS), int(recs[-1].get("seq", -1)) + 1
            else:
                prev, seq = GENESIS, 0
        body: Dict[str, Any] = {
            "seq": seq,
            "ts": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
            "actor": redact_secrets(str(actor)),
            "action": redact_secrets(str(action)),
            "target": redact_secrets(str(target)),
            "details": _redact_obj(details or {}),
        }
        rec = dict(body)
        rec["prev"] = prev
        rec["hash"] = self._chain_hash(prev, body)
        if self.private_key_path and self.private_key_path.exists():
            if not signing.AVAILABLE:
                raise RuntimeError("signing key configured but cryptography is not installed")
            rec["sig"] = signing.sign_bytes(rec["hash"].encode("utf-8"), self.private_key_path)
            pub_pem = signing.public_key_pem(self.private_key_path)
            self.public_key_file.write_bytes(pub_pem)
            rec["key_id"] = signing.key_id(pub_pem)
        with self.file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")
        self.head_file.write_text(
            json.dumps({"seq": seq, "hash": rec["hash"], "updated_at": rec["ts"]}, ensure_ascii=False),
            encoding="utf-8",
        )
        return rec

    def verify(self) -> Tuple[bool, List[str], int]:
        errors: List[str] = []
        recs: List[Dict[str, Any]] = []
        if not self.file.exists():
            if self._read_head() is not None:
                errors.append("head exists without actions.jsonl")
            return not errors, errors, 0
        try:
            recs = self._read_records()
        except Exception as e:
            return False, [f"not JSON: {e}"], 0
        prev = GENESIS
        for i, rec in enumerate(recs):
            body = {k: v for k, v in rec.items() if k not in ("prev", "hash", "sig", "key_id")}
            if rec.get("seq") != i:
                errors.append(f"record {i}: seq mismatch")
            if rec.get("prev") != prev:
                errors.append(f"record {i}: prev mismatch")
            expected = self._chain_hash(prev, body)
            if rec.get("hash") != expected:
                errors.append(f"record {i}: hash mismatch")
            prev = str(rec.get("hash") or "")
        h = self._read_head()
        if h is None:
            errors.append("head anchor missing")
        else:
            if recs:
                if h.get("seq") != recs[-1].get("seq") or h.get("hash") != recs[-1].get("hash"):
                    errors.append("head anchor mismatch")
            elif h.get("seq") != -1 and h.get("hash") != GENESIS:
                errors.append("head anchor mismatch")
        first_signed = next((i for i, r in enumerate(recs) if r.get("sig")), None)
        if first_signed is not None:
            if not signing.AVAILABLE:
                errors.append("signed audit records present but cryptography is not installed")
            elif not self.public_key_file.exists():
                errors.append("signed audit records present but public_key.pem is missing")
            else:
                for i in range(first_signed, len(recs)):
                    r = recs[i]
                    if not r.get("sig"):
                        errors.append(f"record {i}: missing signature")
                        continue
                    if not signing.verify_signature(str(r.get("hash", "")).encode("utf-8"), str(r["sig"]), self.public_key_file):
                        errors.append(f"record {i}: signature mismatch")
        return not errors, errors, len(recs)

    def tail(self, n: int = 20) -> List[Dict[str, Any]]:
        recs = self._read_records()
        return recs[-max(0, int(n)):] if n else []
