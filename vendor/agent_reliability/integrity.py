"""Manifest snapshots and hash-chained version history for agent memory files.

No git required: every snapshot stores file hashes, unique content blobs and a
chain link computed from the previous link plus the snapshot payload.  Changing
a file or chain record without re-deriving the whole chain is detected.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from .audit import AuditLog

_SKIP_DIRS = {"__pycache__", ".git", "node_modules"}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _payload(rec: Dict[str, Any]) -> str:
    return json.dumps({k: v for k, v in rec.items() if k != "chain"}, sort_keys=True, ensure_ascii=False)


class IntegrityGuard:
    """Protect a set of watched files with manifest snapshots and history."""

    def __init__(
        self,
        root: str | Path,
        watch: Optional[List[str]] = None,
        meta_dir: str = ".agent_reliability",
    ) -> None:
        self.root = Path(root).resolve()
        self.meta_base = self.root / meta_dir
        self.meta = self.meta_base / "integrity"
        self.manifest_file = self.meta / "manifest.json"
        self.hist = self.meta / "history"
        self.chain_file = self.hist / "chain.jsonl"
        self.blobs = self.hist / "blobs"
        self.audit = AuditLog(self.root, meta_dir)
        if watch is None:
            if self.manifest_file.exists():
                watch = self._load_manifest().get("watch", [])
            else:
                watch = []
        self.watch = [w.replace("\\", "/").rstrip("/") or "." for w in watch]
        if not self.watch:
            raise ValueError("watch list is empty: pass watch=['path', ...]")

    # ------------------------------------------------------------------ manifest
    def _load_manifest(self) -> Dict[str, Any]:
        if not self.manifest_file.exists():
            return {"files": {}, "watch": self.watch}
        with self.manifest_file.open(encoding="utf-8") as f:
            return json.load(f)

    def _meta_rel(self) -> str:
        try:
            return self.meta.relative_to(self.root).as_posix()
        except ValueError:
            return ""

    def _iter_files(self, watch: List[str]) -> List[Path]:
        meta_base = self.meta_base.resolve()
        out: List[Path] = []
        for spec in watch:
            base = (self.root / spec).resolve()
            if base.is_file():
                out.append(base)
                continue
            if not base.is_dir():
                continue
            for dirpath, dirnames, filenames in __import__("os").walk(base):
                dp = Path(dirpath)
                dirnames[:] = [
                    d for d in dirnames
                    if d not in _SKIP_DIRS and (dp / d).resolve() != meta_base
                    and meta_base not in (dp / d).resolve().parents
                ]
                for fn in filenames:
                    if fn.endswith(".pyc"):
                        continue
                    p = dp / fn
                    try:
                        p.resolve().relative_to(meta_base)
                        continue
                    except ValueError:
                        pass
                    out.append(p)
        # unique, stable order
        uniq = sorted(set(out), key=lambda p: p.relative_to(self.root).as_posix())
        return uniq

    def _collect(self, watch: List[str]) -> Dict[str, str]:
        files: Dict[str, str] = {}
        for p in self._iter_files(watch):
            rel = p.relative_to(self.root).as_posix()
            files[rel] = _sha(p.read_bytes())
        return files

    def snapshot(self, watch: Optional[List[str]] = None) -> Dict[str, Any]:
        w = [x.replace("\\", "/").rstrip("/") or "." for x in (watch or self.watch)]
        files = self._collect(w)
        manifest = {
            "version": 1,
            "created": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
            "root": str(self.root),
            "watch": w,
            "files": files,
        }
        self.meta.mkdir(parents=True, exist_ok=True)
        with self.manifest_file.open("w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=1)
        self.watch = w
        self.audit.log("guard_snapshot", "manifest", {"files": len(files), "watch": w})
        return manifest

    def verify(self) -> Dict[str, Any]:
        manifest = self._load_manifest()
        files = manifest.get("files", {})
        current = self._collect(manifest.get("watch", self.watch))
        changed = sorted(k for k in files if k in current and files[k] != current[k])
        missing = sorted(k for k in files if k not in current)
        added = sorted(k for k in current if k not in files)
        return {"ok": not changed and not missing, "changed": changed, "missing": missing, "added": added}

    # ------------------------------------------------------------------ history
    def _read_chain(self) -> List[Dict[str, Any]]:
        if not self.chain_file.exists():
            return []
        recs: List[Dict[str, Any]] = []
        with self.chain_file.open(encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    recs.append(json.loads(line))
        return recs

    def history_save(self, note: str = "", watch: Optional[List[str]] = None) -> Optional[Dict[str, Any]]:
        if watch is None:
            manifest = self._load_manifest() if self.manifest_file.exists() else {"watch": self.watch}
            watch = manifest.get("watch", self.watch)
        files = self._collect(watch)
        recs = self._read_chain()
        if recs and recs[-1].get("files") == files and not note:
            return None
        prev = recs[-1]["chain"] if recs and "chain" in recs[-1] else "0" * 64
        self.blobs.mkdir(parents=True, exist_ok=True)
        for rel, h in files.items():
            blob = self.blobs / h[:2] / h
            if not blob.exists():
                blob.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(self.root / rel, blob)
        rec: Dict[str, Any] = {
            "index": len(recs),
            "time": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
            "note": note,
            "files": files,
            "prev": prev,
        }
        rec["chain"] = _sha((prev + _payload(rec)).encode("utf-8"))
        self.hist.mkdir(parents=True, exist_ok=True)
        with self.chain_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")
        self.audit.log("guard_history_save", "history", {"index": rec.get("index"), "files": len(files)})
        return rec

    def history_verify(self) -> Tuple[bool, List[str], int]:
        errors: List[str] = []
        recs: List[Dict[str, Any]] = []
        if not self.chain_file.exists():
            return True, [], 0
        with self.chain_file.open(encoding="utf-8") as f:
            for i, line in enumerate(f):
                line = line.strip()
                if not line:
                    continue
                try:
                    recs.append(json.loads(line))
                except Exception as e:
                    errors.append(f"record {i}: not JSON: {e}")
        prev = "0" * 64
        for i, rec in enumerate(recs):
            chain = _sha((prev + _payload(rec)).encode("utf-8"))
            if rec.get("chain") != chain:
                errors.append(f"record {i}: chain hash mismatch")
            if rec.get("prev") != prev:
                errors.append(f"record {i}: prev mismatch")
            for rel, h in (rec.get("files") or {}).items():
                blob = self.blobs / h[:2] / h
                if not blob.exists():
                    errors.append(f"record {i}: missing blob for {rel}")
                elif _sha(blob.read_bytes()) != h:
                    errors.append(f"record {i}: blob hash mismatch for {rel}")
            prev = rec.get("chain", "")
        return not errors, errors, len(recs)

    def history_list(self) -> List[Dict[str, Any]]:
        return [
            {"index": r.get("index"), "time": r.get("time"), "note": r.get("note"), "files": len(r.get("files") or {})}
            for r in self._read_chain()
        ]

    def history_restore(self, index: int, to_dir: Union[str, Path], confirm: bool = False) -> int:
        if not confirm:
            raise PermissionError("history restore requires explicit confirmation: pass confirm=True (CLI --confirm)")
        recs = self._read_chain()
        rec = next((r for r in recs if r.get("index") == index), None)
        if rec is None:
            raise ValueError(f"no history record with index {index}")
        out = Path(to_dir)
        count = 0
        for rel, h in (rec.get("files") or {}).items():
            relp = Path(rel)
            if relp.is_absolute() or ".." in relp.parts:
                raise ValueError(f"unsafe path in history: {rel}")
            blob = self.blobs / h[:2] / h
            if not blob.exists():
                raise FileNotFoundError(f"missing blob for {rel}")
            dst = out / relp
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(blob, dst)
            count += 1
        self.audit.log("guard_history_restore", str(out), {"index": index, "files": count})
        return count
