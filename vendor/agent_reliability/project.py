"""Initialize a project with brief, agent rules and acceptance checklist."""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any, Dict, List

TEMPLATES = ("PROJECT_BRIEF.md", "AGENT_RULES.md", "ACCEPTANCE_CHECKLIST.md")


def init_project(out_dir: str | Path, force: bool = False) -> Dict[str, Any]:
    """Copy project templates into out_dir without silently overwriting files."""
    out = Path(out_dir).resolve()
    template_dir = Path(__file__).with_name("templates")
    missing = [name for name in TEMPLATES if not (template_dir / name).exists()]
    if missing:
        raise FileNotFoundError(f"project template(s) missing: {', '.join(missing)}")
    conflicts = [name for name in TEMPLATES if (out / name).exists()] if out.exists() else []
    if conflicts and not force:
        raise ValueError(
            "refusing to overwrite existing project files: "
            + ", ".join(conflicts)
            + " (use --force to overwrite)"
        )
    out.mkdir(parents=True, exist_ok=True)
    written: List[str] = []
    for name in TEMPLATES:
        shutil.copyfile(template_dir / name, out / name)
        written.append(name)
    return {"out": str(out), "files": written, "force": bool(force)}
