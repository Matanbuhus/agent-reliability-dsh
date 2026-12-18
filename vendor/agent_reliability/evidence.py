"""Build a local evidence pack: provenance, hashes, audit/guard status.

This pack is evidence, not a title deed: it records what existed and whether
local integrity checks pass. It intentionally contains no secret values and
no signing private keys.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from . import __version__
from .audit import AuditLog
from .gate import EditGate
from .integrity import IntegrityGuard
from .journal import ErrorJournal

SCHEMA = "agent-reliability.evidence.v1"
_SENSITIVE_RE = re.compile(
    r"(^|/)(\.env(\..*)?|.*\.pem|.*\.key|id_rsa.*|id_ed25519.*|tokens\.json|"
    r"credentials.*|secrets?(\..*)?)$",
    re.IGNORECASE,
)
_SKIP_DIRS = {
    ".git", ".agent_reliability", "node_modules", "__pycache__", ".venv",
    "venv", "dist", "build", ".pytest_cache", "evidence",
}


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _git(root: Path, *args: str, timeout: int = 10) -> Tuple[int, str, str]:
    try:
        r = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout,
        )
        return r.returncode, r.stdout.strip(), r.stderr.strip()
    except Exception as exc:
        return 1, "", str(exc)


def _git_info(root: Path) -> Dict[str, Any]:
    rc, out, err = _git(root, "rev-parse", "--is-inside-work-tree")
    if rc != 0 or out.lower() != "true":
        return {"available": False, "error": err or "not a git work tree"}
    info: Dict[str, Any] = {"available": True}
    rc, head, _ = _git(root, "rev-parse", "HEAD")
    info["head"] = head if rc == 0 else None
    rc, branch, _ = _git(root, "branch", "--show-current")
    info["branch"] = branch if rc == 0 else ""
    rc, status, _ = _git(root, "status", "--porcelain")
    info["dirty"] = bool(status)
    info["dirty_files"] = len([line for line in status.splitlines() if line.strip()]) if rc == 0 else None
    rc, tags, _ = _git(root, "tag", "--list")
    info["tags"] = sorted(tags.splitlines()) if rc == 0 and tags else []
    return info


def _project_files(root: Path, use_git: bool, out_dir: Path, max_files: int) -> Tuple[List[str], List[str], bool, str]:
    """Return relative file paths, skipped sensitive paths, truncated flag, source."""
    skipped: List[str] = []
    truncated = False
    source = "walk"
    candidates: List[str] = []
    if use_git:
        rc, out, _ = _git(root, "ls-files", "-z")
        if rc == 0:
            source = "git"
            candidates = [p for p in out.split("\0") if p]
    if not candidates:
        source = "walk"
        out_resolved = out_dir.resolve()
        for p in sorted(root.rglob("*")):
            if p.is_symlink() or not p.is_file():
                continue
            try:
                rel_path = p.relative_to(root)
            except ValueError:
                continue
            parts = set(rel_path.parts)
            if parts & _SKIP_DIRS:
                continue
            if out_resolved in p.resolve().parents:
                continue
            candidates.append(rel_path.as_posix())
    out: List[str] = []
    for rel in sorted(set(candidates)):
        if _SENSITIVE_RE.search(rel):
            skipped.append(rel)
            continue
        if rel.startswith(".agent_reliability/") or rel == ".agent_reliability":
            continue
        p = root / rel
        if p.is_symlink() or not p.is_file():
            continue
        out.append(rel)
    if len(out) > max_files:
        out = out[:max_files]
        truncated = True
    return out, sorted(skipped), truncated, source


def _agent_state(root: Path, warnings: List[str]) -> Dict[str, Any]:
    base = root / ".agent_reliability"
    state: Dict[str, Any] = {"present": base.exists()}
    if not base.exists():
        warnings.append("agent_reliability state is absent (.agent_reliability)")
        return state

    audit_file = base / "audit" / "actions.jsonl"
    state["audit_file_present"] = audit_file.exists()
    if not audit_file.exists():
        warnings.append("audit log is absent")
    try:
        al = AuditLog(root)
        ok, errs, n = al.verify()
        state["audit"] = {"ok": bool(ok), "records": n, "errors": errs[:50]}
        state["audit_tail"] = al.tail(10)
        if not ok:
            warnings.append("audit verification failed: " + "; ".join(errs[:3]))
    except Exception as exc:
        state["audit"] = {"ok": False, "error": str(exc)}
        warnings.append(f"audit verification error: {exc}")

    manifest = base / "integrity" / "manifest.json"
    chain = base / "integrity" / "history" / "chain.jsonl"
    state["guard_manifest_present"] = manifest.exists()
    state["guard_history_present"] = chain.exists()
    if not manifest.exists():
        warnings.append("guard manifest is absent")
    if not chain.exists():
        warnings.append("guard history is absent")
    try:
        guard = IntegrityGuard(root)
        gv = guard.verify()
        hok, herrs, hn = guard.history_verify()
        state["guard"] = {
            "verify_ok": bool(gv.get("ok")),
            "changed": gv.get("changed", []),
            "missing": gv.get("missing", []),
            "history_ok": bool(hok),
            "history_records": hn,
            "history_errors": herrs[:50],
        }
        if not gv.get("ok"):
            warnings.append("guard verify failed")
        if not hok:
            warnings.append("guard history verification failed: " + "; ".join(herrs[:3]))
    except Exception as exc:
        state["guard"] = {"error": str(exc)}
        warnings.append(f"guard verification error: {exc}")

    try:
        probs = EditGate(root).audit()
        state["gate"] = {"ok": not probs, "problems": probs[:50]}
        if probs:
            warnings.append("edit gate has open/unverified changes")
    except Exception as exc:
        state["gate"] = {"ok": False, "error": str(exc)}
        warnings.append(f"gate audit error: {exc}")

    try:
        state["journal"] = ErrorJournal(root).stats()
    except Exception:
        state["journal"] = None
    return state


def build_evidence(
    root: str | Path,
    out_dir: str | Path,
    use_git: bool = True,
    max_files: int = 5000,
) -> Dict[str, Any]:
    """Write manifest.json, README.md and hashes.sha256 into out_dir.

    Returns the manifest. ``hashes.sha256`` covers the files in the pack
    (manifest and README); project file hashes live in manifest["files"].
    """
    root = Path(root).resolve()
    out = Path(out_dir).resolve()
    if not root.exists() or not root.is_dir():
        raise ValueError(f"root is not a directory: {root}")
    out.mkdir(parents=True, exist_ok=True)
    warnings: List[str] = []
    git_info = _git_info(root) if use_git else {"available": False, "error": "disabled"}
    if use_git and not git_info.get("available"):
        warnings.append("git provenance is unavailable")
    files, skipped, truncated, source = _project_files(root, use_git, out, max_files)
    if truncated:
        warnings.append(f"file list truncated at {max_files}")
    if skipped:
        # Paths only; secret file contents are never included.
        pass

    file_entries: Dict[str, Dict[str, Any]] = {}
    licenses: List[str] = []
    sboms: List[str] = []
    for rel in files:
        p = root / rel
        try:
            file_entries[rel] = {"sha256": _sha256_file(p), "size": p.stat().st_size}
        except OSError:
            continue
        low = rel.lower()
        if Path(rel).name.lower().startswith(("license", "licence", "copying")):
            licenses.append(rel)
        if "sbom" in low or low.endswith((".cdx.json", ".spdx.json")) or Path(rel).name.lower() == "bom.json":
            sboms.append(rel)

    manifest: Dict[str, Any] = {
        "schema": SCHEMA,
        "generated_at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        "tool": {"name": "agent-reliability", "version": __version__},
        "project": {"name": root.name},
        "git": git_info,
        "files": {
            "source": source,
            "count": len(file_entries),
            "hashes": file_entries,
            "skipped_sensitive": skipped,
            "truncated": truncated,
        },
        "licenses": licenses,
        "sboms": sboms,
        "agent_reliability": _agent_state(root, warnings),
        "warnings": warnings,
        "ok": not warnings,
        "note": (
            "Evidence pack, not a legal title document. It records local state and "
            "verification results; ownership and contracts must be established separately."
        ),
    }

    readme = [
        f"# Evidence pack: {root.name}",
        "",
        f"- generated: {manifest['generated_at']}",
        f"- schema: {SCHEMA}",
        f"- tool: agent-reliability {__version__}",
        f"- git HEAD: {git_info.get('head') if git_info.get('available') else 'n/a'}",
        f"- files hashed: {len(file_entries)}",
        f"- licenses: {len(licenses)}, SBOM files: {len(sboms)}",
        "",
        "## Warnings",
        "",
    ]
    readme += [f"- {w}" for w in warnings] if warnings else ["- none"]
    readme += [
        "",
        "## Note",
        "",
        manifest["note"],
        "",
        "Secrets and signing private keys are not included. Sensitive path names are listed only in manifest.files.skipped_sensitive; their contents are never read into this pack.",
        "",
    ]
    (out / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=1), encoding="utf-8"
    )
    (out / "README.md").write_text("\n".join(readme), encoding="utf-8")
    pack_hashes = []
    for name in ("README.md", "manifest.json"):
        pack_hashes.append(f"{_sha256_file(out / name)}  {name}")
    (out / "hashes.sha256").write_text("\n".join(pack_hashes) + "\n", encoding="utf-8")
    return manifest
