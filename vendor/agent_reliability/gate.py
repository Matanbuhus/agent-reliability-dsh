"""Verification gate for edits to source files.

Rule: a change is not "done" until it has a backup, compiles (for Python) and
passes an optional real command.  A failed gate keeps the record open so an
audit can catch it later.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from .audit import AuditLog


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


class EditGate:
    """Backup -> edit -> verify -> audit/rollback for files under ``root``."""

    def __init__(self, root: str | Path, meta_dir: str = ".agent_reliability") -> None:
        self.root = Path(root).resolve()
        self.meta_dir = meta_dir
        self.dir = self.root / meta_dir / "gate"
        self.state_file = self.dir / "state.json"
        self.backups = self.dir / "backups"
        self.policy_file = self.root / meta_dir / "gate_policy.json"
        self.audit_log = AuditLog(self.root, meta_dir)

    # ------------------------------------------------------------------ state
    def _load(self) -> Dict[str, Any]:
        if not self.state_file.exists():
            return {}
        with self.state_file.open(encoding="utf-8") as f:
            return json.load(f)

    def _save(self, state: Dict[str, Any]) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        with self.state_file.open("w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=1)

    def _path(self, file: Union[str, Path]) -> Path:
        p = Path(file)
        if not p.is_absolute():
            p = self.root / p
        return p.resolve()

    def _key(self, file: Union[str, Path]) -> str:
        p = self._path(file)
        try:
            return p.relative_to(self.root).as_posix()
        except ValueError:
            # match the DSH hook key for files outside the workspace root
            return p.as_posix()

    # ------------------------------------------------------------------ commands
    def begin(self, file: Union[str, Path]) -> Dict[str, Any]:
        path = self._path(file)
        if not path.exists():
            raise FileNotFoundError(path)
        self.backups.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S") + "_%06d" % (int(time.time() * 1_000_000) % 1_000_000)
        backup = self.backups / f"{path.name}.{stamp}.bak"
        shutil.copy2(path, backup)
        st = self._load()
        key = self._key(path)
        rec = {
            "file": key,
            "backup": str(backup),
            "begun": _dt.datetime.now().isoformat(timespec="seconds"),
            "hash_before": _sha(path),
            "verified": False,
            "verified_at": None,
            "verified_ts": None,
            "ok": None,
            "run": None,
        }
        st[key] = rec
        self._save(st)
        self.audit_log.log("gate_begin", key, {"backup": str(backup), "hash_before": rec["hash_before"]})
        return rec

    def verify(
        self,
        file: Union[str, Path],
        run: str = "",
        cwd: Optional[Union[str, Path]] = None,
        timeout: int = 600,
    ) -> Dict[str, Any]:
        path = self._path(file)
        st = self._load()
        key = self._key(path)
        rec = st.get(key)
        if rec is None:
            raise RuntimeError(f"gate is not open for {key}; call begin() first")
        if not path.exists():
            raise FileNotFoundError(path)
        if run:
            allowed = self._verify_allowed_commands()
            if allowed and not any(re.search(pat, run) for pat in allowed):
                self.audit_log.log("gate_verify_blocked", key, {"run": run})
                raise PermissionError(f"verify command is not allowed by gate_policy.json: {run}")
        checks: List[Dict[str, Any]] = []
        r = subprocess.run(
            [sys.executable, "-m", "py_compile", str(path)],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        checks.append({"name": "py_compile", "rc": r.returncode, "out": (r.stdout + r.stderr)[-400:]})
        if run:
            rr = subprocess.run(
                run,
                shell=isinstance(run, str),
                cwd=str(cwd or self.root),
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            checks.append(
                {
                    "name": "run: " + run,
                    "rc": rr.returncode,
                    "out": ((rr.stdout or "") + (rr.stderr or ""))[-800:],
                }
            )
        ok = all(c["rc"] == 0 for c in checks)
        now = _dt.datetime.now()
        rec.update(
            {
                "verified": ok,
                "verified_at": now.isoformat(timespec="seconds"),
                "verified_ts": now.timestamp(),
                "ok": ok,
                "run": run,
                "hash_after": _sha(path),
            }
        )
        self._save(st)
        self.audit_log.log(
            "gate_verify", key,
            {"ok": ok, "run": run, "checks": [{"name": c["name"], "rc": c["rc"]} for c in checks]},
        )
        return {"ok": ok, "key": key, "checks": checks}

    def _verify_allowed_commands(self) -> List[str]:
        if not self.policy_file.exists():
            return []
        try:
            data = json.loads(self.policy_file.read_text(encoding="utf-8"))
        except Exception as e:
            raise RuntimeError(f"invalid gate policy file: {e}") from e
        if not isinstance(data, dict):
            raise RuntimeError("invalid gate policy file: expected object")
        allowed = data.get("allowed_verify_commands") or []
        if not isinstance(allowed, list):
            raise RuntimeError("gate policy allowed_verify_commands must be a list")
        return [str(x) for x in allowed if str(x).strip()]

    def rollback(self, file: Union[str, Path], confirm: bool = False) -> Path:
        if not confirm:
            raise PermissionError("rollback requires explicit confirmation: pass confirm=True (CLI --confirm)")
        path = self._path(file)
        st = self._load()
        key = self._key(path)
        rec = st.get(key)
        if not rec or not Path(rec["backup"]).exists():
            raise RuntimeError(f"no backup for {key}")
        shutil.copy2(rec["backup"], path)
        st.pop(key, None)
        self._save(st)
        self.audit_log.log("gate_rollback", key, {"backup": rec["backup"]})
        return path

    def audit(self) -> List[Dict[str, str]]:
        """Return problems: open gates or files changed after a successful verify."""
        st = self._load()
        problems: List[Dict[str, str]] = []
        for key, rec in st.items():
            path = self._path(key)
            if rec.get("ok") is True and rec.get("verified_ts") is not None:
                if path.exists() and path.stat().st_mtime > float(rec["verified_ts"]) + 1.0:
                    problems.append({"file": key, "issue": "modified after successful verify"})
            else:
                problems.append({"file": key, "issue": "gate is open (ok=%s)" % rec.get("ok")})
        return problems

    def status(self) -> Dict[str, Any]:
        return self._load()
