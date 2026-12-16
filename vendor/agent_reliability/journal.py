"""Error journal with an active window and an archive.

The journal is the agent's external memory of real mistakes: symptom, cause and
the rule that should prevent repeating them.  It keeps at most ``max_active``
rules in the active window (10-20 by default), moves the rest to an archive and
can collapse near-duplicate rules into one.
"""
from __future__ import annotations

import datetime as _dt
import json
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

ACTIVE_MIN = 10
ACTIVE_MAX = 20
SIM_THRESHOLD = 0.5


def _tokens(text: str) -> set:
    words = re.findall(r"[a-zа-яё0-9]{4,}", (text or "").lower())
    return {w for w in words if not w.isdigit()}


def _similarity(a: Dict[str, Any], b: Dict[str, Any]) -> float:
    ta = _tokens(str(a.get("symptom", "")) + " " + str(a.get("rule", "")))
    tb = _tokens(str(b.get("symptom", "")) + " " + str(b.get("rule", "")))
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / float(len(ta | tb))


def _num(eid: str) -> int:
    digits = re.sub(r"\D", "", str(eid))
    return int(digits) if digits else 0


class ErrorJournal:
    """Markdown + JSON error journal stored under ``<root>/.agent_reliability/journal``."""

    def __init__(self, root: str | Path, meta_dir: str = ".agent_reliability") -> None:
        self.root = Path(root).resolve()
        self.dir = self.root / meta_dir / "journal"
        self.index_json = self.dir / "index.json"
        self.index_md = self.dir / "INDEX.md"
        self.archive_md = self.dir / "ARCHIVE.md"

    # ------------------------------------------------------------------ storage
    def _read(self) -> List[Dict[str, Any]]:
        if not self.index_json.exists():
            return []
        with self.index_json.open(encoding="utf-8") as f:
            return json.load(f)

    def _write(self, items: Iterable[Dict[str, Any]]) -> None:
        items = list(items)
        self.dir.mkdir(parents=True, exist_ok=True)
        with self.index_json.open("w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=1)
        self._render_index(items)
        self._render_archive(items)

    @staticmethod
    def _active(e: Dict[str, Any]) -> bool:
        return bool(e.get("active", True))

    def _render_index(self, items: List[Dict[str, Any]]) -> None:
        active = [e for e in items if self._active(e)]
        lines = [
            "# Error journal — active rules",
            "",
            f"*Active: {len(active)} (window {ACTIVE_MIN}-{ACTIVE_MAX}). Archive: ARCHIVE.md.*",
            "",
            "| ID | Type | Symptom | Rule |",
            "|---|---|---|---|",
        ]
        for e in active:
            lines.append(
                "| %s | %s | %s | %s |"
                % (e["id"], e.get("cat", ""), e.get("symptom", ""), e.get("rule", ""))
            )
        self.index_md.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def _render_archive(self, items: List[Dict[str, Any]]) -> None:
        archived = [e for e in items if not self._active(e)]
        lines = [
            "# Error journal — archive",
            "",
            f"*Archived: {len(archived)}. Restored with load(all=True).*",
            "",
            "| ID | Type | Symptom | Rule | Status |",
            "|---|---|---|---|---|",
        ]
        for e in archived:
            status = "merged into %s" % e["merged_into"] if e.get("merged_into") else "archived"
            lines.append(
                "| %s | %s | %s | %s | %s |"
                % (e["id"], e.get("cat", ""), e.get("symptom", ""), e.get("rule", ""), status)
            )
        self.archive_md.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # ------------------------------------------------------------------ public
    def load(self, category: Optional[str] = None, all: bool = False) -> List[Dict[str, Any]]:
        items = self._read()
        if not all:
            items = [e for e in items if self._active(e)]
        if category:
            items = [e for e in items if e.get("cat") == category]
        return items

    def stats(self) -> Dict[str, int]:
        items = self._read()
        active = sum(1 for e in items if self._active(e))
        return {"total": len(items), "active": active, "archived": len(items) - active}

    def add(
        self,
        category: str,
        symptom: str,
        cause: str,
        rule: str,
        where: str = "",
    ) -> Dict[str, Any]:
        if not (category and symptom and cause and rule):
            raise ValueError("category, symptom, cause and rule are required")
        items = self._read()
        n = len(items) + 1
        eid = "E-%03d" % n
        while any(e["id"] == eid for e in items):
            n += 1
            eid = "E-%03d" % n
        today = _dt.date.today().isoformat()
        rec: Dict[str, Any] = {
            "id": eid,
            "cat": category,
            "symptom": symptom,
            "rule": rule,
            "where": where,
            "date": today,
            "file": str(self.dir / f"{eid}.md"),
            "active": True,
            "merged_from": [],
        }
        body = (
            f"### {eid}\n\n"
            f"**Type:** {category}\n**Where:** {where}\n**Date:** {today}\n\n"
            f"**Symptom:** {symptom}\n\n**Cause:** {cause}\n\n**Rule:** {rule}\n"
        )
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / f"{eid}.md").write_text(body, encoding="utf-8")
        items.append(rec)
        self._enforce_active(items)
        self._write(items)
        return rec

    def compact(
        self,
        max_active: int = ACTIVE_MAX,
        threshold: float = SIM_THRESHOLD,
    ) -> Dict[str, int]:
        if not (ACTIVE_MIN <= max_active <= ACTIVE_MAX):
            raise ValueError(f"max_active must be in {ACTIVE_MIN}..{ACTIVE_MAX}")
        items = self._read()
        for e in items:
            e.setdefault("active", True)
        merged = self._collapse_similar(items, threshold)
        archived = self._enforce_active(items, max_active)
        self._write(items)
        stats = self.stats()
        return {
            "total": stats["total"],
            "active": stats["active"],
            "archived": stats["archived"],
            "merged": merged,
            "moved": archived,
        }

    # ------------------------------------------------------------------ helpers
    def _collapse_similar(self, items: List[Dict[str, Any]], threshold: float) -> int:
        active = [e for e in items if self._active(e)]
        parent = {e["id"]: e["id"] for e in active}

        def find(x: str) -> str:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for i in range(len(active)):
            for j in range(i + 1, len(active)):
                a, b = active[i], active[j]
                if a.get("cat") != b.get("cat"):
                    continue
                if _similarity(a, b) >= threshold:
                    ra, rb = find(a["id"]), find(b["id"])
                    if ra != rb:
                        parent[rb] = ra
        groups: Dict[str, List[Dict[str, Any]]] = {}
        for e in active:
            groups.setdefault(find(e["id"]), []).append(e)
        merged = 0
        for members in groups.values():
            if len(members) < 2:
                continue
            members.sort(key=lambda e: _num(e["id"]))
            primary = members[0]
            src: List[str] = []
            for other in members[1:]:
                src.extend(other.get("merged_from", []))
                src.append(other["id"])
                if len(str(other.get("rule", ""))) > len(str(primary.get("rule", ""))):
                    primary["rule"] = other["rule"]
                other["active"] = False
                other["merged_into"] = primary["id"]
                merged += 1
            primary["merged_from"] = sorted(set(primary.get("merged_from", [])) | set(src), key=_num)
        return merged

    def _enforce_active(self, items: List[Dict[str, Any]], max_active: int = ACTIVE_MAX) -> int:
        active = [e for e in items if self._active(e)]
        if len(active) <= max_active:
            return 0
        active.sort(key=lambda e: (str(e.get("date", "")), _num(e["id"])))
        overflow = active[: len(active) - max_active]
        for e in overflow:
            e["active"] = False
        return len(overflow)
