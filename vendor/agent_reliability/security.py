"""Security profile configuration (`.agent_reliability/security.json`).

Profiles:
- explore  — agent explores freely in reversible workspace zones; no extra approval gate.
- standard — current balanced defaults (destructive approval via DSH, protected state).
- strict   — approval + protected paths + MCP allowlist (must be configured) + limits.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Dict

DEFAULTS: Dict[str, Any] = {
    "profile": "standard",
    "approval": {"require_human": True},
    "protected_paths": [".agent_reliability/**"],
    "mcp": {"allowlist": [], "pin": True},
    "limits": {"max_timeout": 600},
    "audit": {"sign": False},
    "encryption": {"enabled": False},
}


def _merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _apply_profile(cfg: Dict[str, Any]) -> Dict[str, Any]:
    p = cfg.get("profile", "standard")
    if p == "explore":
        cfg.setdefault("approval", {})["require_human"] = False
        cfg["protected_paths"] = []
        cfg.setdefault("mcp", {})["pin"] = False
    elif p == "strict":
        cfg.setdefault("approval", {})["require_human"] = True
        cfg["protected_paths"] = [".agent_reliability/**", "AGENTS.md", "SECURITY.md"]
        cfg.setdefault("mcp", {})["pin"] = True
    return cfg


def security_path(root: str | Path) -> Path:
    return Path(root).resolve() / ".agent_reliability" / "security.json"


def load_security(root: str | Path) -> Dict[str, Any]:
    p = security_path(root)
    cfg = copy.deepcopy(DEFAULTS)
    if p.exists():
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                cfg = _merge(cfg, raw)
        except Exception:
            pass
    return _apply_profile(cfg)


def save_security(root: str | Path, cfg: Dict[str, Any]) -> Path:
    p = security_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
    return p


def init_profile(root: str | Path, profile: str = "standard") -> Path:
    if profile not in ("explore", "standard", "strict"):
        raise ValueError("profile must be explore, standard or strict")
    cfg = copy.deepcopy(DEFAULTS)
    cfg["profile"] = profile
    return save_security(root, _apply_profile(cfg))
