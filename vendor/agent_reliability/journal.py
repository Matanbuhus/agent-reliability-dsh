"""Error journal with an active window and an archive (Knowledge Vault core).

The journal is the agent's external memory of real mistakes: symptom, cause and
the rule that should prevent repeating them.  It keeps at most ``max_active``
rules in the active window (10-20 by default), moves the rest to an archive and
can collapse near-duplicate rules into one.

Knowledge Vault v0.2 adds SQLite FTS5 search, golden-rule export, markdown
export, a template trainer and a git-commit importer.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from .audit import AuditLog
from .redaction import redact_secrets

ACTIVE_MIN = 10
ACTIVE_MAX = 20
SIM_THRESHOLD = 0.5


def _atomic_write_text(path: Path, text: str) -> None:
    """Write via temp file + fsync + os.replace so a crash never leaves a torn index."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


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


def _norm_text(text: str) -> str:
    t = (text or "").replace("ё", "е").replace("Ё", "Е")
    t = re.sub(r"\s+", " ", t)
    return t.strip().lower()


def quote_in_source(quote: str, source_text: str) -> bool:
    """True when quote occurs in source_text after whitespace/case normalization."""
    q = _norm_text(quote)
    return bool(q) and q in _norm_text(source_text)


def _parse_ids(ids) -> List[str]:
    if isinstance(ids, str):
        return [x.strip() for x in ids.split(",") if x.strip()]
    return [str(x).strip() for x in (ids or []) if str(x).strip()]


def _llm_command(command: str, prompt: str, timeout: int = 120) -> str:
    """Run an LLM-agnostic shell command: prompt on stdin, answer on stdout."""
    env = os.environ.copy()
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    try:
        r = subprocess.run(
            command,
            shell=True,
            input=prompt,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=env,
        )
    except subprocess.TimeoutExpired as e:
        raise RuntimeError(f"LLM command timed out after {timeout}s") from e
    if r.returncode != 0:
        raise RuntimeError(f"LLM command failed rc={r.returncode}: {(r.stderr or '')[-400:]}")
    out = (r.stdout or "").strip()
    if not out:
        raise RuntimeError("LLM command returned empty output")
    return out


class ErrorJournal:
    """Markdown + JSON error journal stored under ``<root>/.agent_reliability/journal``."""

    def __init__(self, root: str | Path, meta_dir: str = ".agent_reliability") -> None:
        self.root = Path(root).resolve()
        self.dir = self.root / meta_dir / "journal"
        self.index_json = self.dir / "index.json"
        self.index_md = self.dir / "INDEX.md"
        self.archive_md = self.dir / "ARCHIVE.md"
        self.fts_db = self.dir / "fts.sqlite3"
        self.audit = AuditLog(self.root, meta_dir)

    # ------------------------------------------------------------------ storage
    def _read(self) -> List[Dict[str, Any]]:
        if not self.index_json.exists():
            return []
        with self.index_json.open(encoding="utf-8") as f:
            return json.load(f)

    def _write(self, items: Iterable[Dict[str, Any]]) -> None:
        items = list(items)
        self.dir.mkdir(parents=True, exist_ok=True)
        _atomic_write_text(self.index_json, json.dumps(items, ensure_ascii=False, indent=1))
        self._render_index(items)
        self._render_archive(items)
        try:
            self._reindex(items)
        except Exception:
            # FTS is an acceleration layer; manual storage still works without it.
            pass

    @staticmethod
    def _active(e: Dict[str, Any]) -> bool:
        return bool(e.get("active", True))

    @staticmethod
    def _status(e: Dict[str, Any]) -> str:
        return str(e.get("status") or ("confirmed" if e.get("active", True) else "proposed"))

    def _entry_path(self, e: Dict[str, Any]) -> Path:
        p = self.dir / f"{e.get('id', '')}.md"
        if p.exists():
            return p
        return Path(str(e.get("file", "")))

    def _cause_of(self, e: Dict[str, Any]) -> str:
        cause = str(e.get("cause", "") or "")
        if cause:
            return cause
        try:
            text = self._entry_path(e).read_text(encoding="utf-8", errors="ignore")
            m = re.search(r"\*\*Cause(?:\*\*:|:\*\*)\s*(.+?)(?=\n\*\*Rule|\n*$)", text, re.S)
            if m:
                return m.group(1).strip()
        except OSError:
            pass
        return ""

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
        _atomic_write_text(self.index_md, "\n".join(lines) + "\n")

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
        _atomic_write_text(self.archive_md, "\n".join(lines) + "\n")

    # ------------------------------------------------------------------ FTS index
    def _reindex(self, items: Optional[List[Dict[str, Any]]] = None) -> None:
        items = self._read() if items is None else items
        self.dir.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(str(self.fts_db))
        try:
            con.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS entries USING fts5("
                "id UNINDEXED, cat, symptom, cause, rule, place, active UNINDEXED, date UNINDEXED)"
            )
            con.execute("DELETE FROM entries")
            for e in items:
                con.execute(
                    "INSERT INTO entries (id, cat, symptom, cause, rule, place, active, date) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        e.get("id", ""),
                        e.get("cat", ""),
                        e.get("symptom", ""),
                        self._cause_of(e),
                        e.get("rule", ""),
                        e.get("where", ""),
                        "1" if self._active(e) else "0",
                        e.get("date", ""),
                    ),
                )
            con.commit()
        finally:
            con.close()

    def _ensure_fts(self, items: List[Dict[str, Any]]) -> None:
        fresh = (
            self.fts_db.exists()
            and (not self.index_json.exists() or self.fts_db.stat().st_mtime >= self.index_json.stat().st_mtime)
        )
        if not fresh:
            self._reindex(items)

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
        status_counts = {"proposed": 0, "confirmed": 0, "rejected": 0}
        for e in items:
            st = self._status(e)
            if st in status_counts:
                status_counts[st] += 1
        return {
            "total": len(items),
            "active": active,
            "archived": len(items) - active,
            **status_counts,
        }

    def add(
        self,
        category: str,
        symptom: str,
        cause: str,
        rule: str,
        where: str = "",
        active: bool = True,
        quote: str = "",
        source: str = "",
        status: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not (category and symptom and cause and rule):
            raise ValueError("category, symptom, cause and rule are required")
        if status is None:
            status = "confirmed" if active else "proposed"
        if status not in ("proposed", "confirmed", "rejected"):
            raise ValueError("status must be proposed, confirmed or rejected")
        if status != "confirmed":
            active = False
        category = redact_secrets(str(category))
        symptom = redact_secrets(str(symptom))
        cause = redact_secrets(str(cause))
        rule = redact_secrets(str(rule))
        where = redact_secrets(str(where))
        quote = redact_secrets(str(quote))
        source = redact_secrets(str(source))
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
            "cause": cause,
            "rule": rule,
            "where": where,
            "quote": quote or "",
            "source": source or "",
            "date": today,
            "file": str(self.dir / f"{eid}.md"),
            "active": bool(active),
            "status": status,
            "uses": 0,
            "merged_from": [],
        }
        body = (
            f"### {eid}\n\n"
            f"**Type:** {category}\n**Where:** {where}\n**Source:** {source or '-'}\n"
            f"**Date:** {today}\n**Status:** {status}\n\n"
            f"**Symptom:** {symptom}\n\n**Cause:** {cause}\n\n**Rule:** {rule}\n\n"
            f"**Quote:** {quote or '-'}\n"
        )
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / f"{eid}.md").write_text(body, encoding="utf-8")
        items.append(rec)
        self._enforce_active(items)
        self._write(items)
        self.audit.log("journal_add", eid, {"status": status, "active": bool(active), "category": category})
        return rec

    def add_many(
        self,
        records: Iterable[Dict[str, Any]],
        active: bool = False,
        status: str = "proposed",
    ) -> List[Dict[str, Any]]:
        """Bulk-add records with one index write (atomic) and one FTS reindex.

        Each item needs category, symptom, cause, rule; optional where, quote, source.
        This avoids O(n^2) rewrites when importing thousands of proposed candidates.
        """
        if status not in ("proposed", "confirmed", "rejected"):
            raise ValueError("status must be proposed, confirmed or rejected")
        if status != "confirmed":
            active = False
        items = self._read()
        existing_ids = {e.get("id") for e in items}
        n = len(items) + 1
        today = _dt.date.today().isoformat()
        created: List[Dict[str, Any]] = []
        for raw in records:
            r = dict(raw)
            if not (r.get("category") and r.get("symptom") and r.get("cause") and r.get("rule")):
                raise ValueError("category, symptom, cause and rule are required")
            category = redact_secrets(str(r["category"]))
            symptom = redact_secrets(str(r["symptom"]))
            cause = redact_secrets(str(r["cause"]))
            rule = redact_secrets(str(r["rule"]))
            where = redact_secrets(str(r.get("where", "")))
            quote = redact_secrets(str(r.get("quote", "")))
            source = redact_secrets(str(r.get("source", "")))
            eid = "E-%03d" % n
            while eid in existing_ids:
                n += 1
                eid = "E-%03d" % n
            existing_ids.add(eid)
            rec: Dict[str, Any] = {
                "id": eid, "cat": category, "symptom": symptom, "cause": cause, "rule": rule,
                "where": where, "quote": quote or "", "source": source or "", "date": today,
                "file": str(self.dir / f"{eid}.md"), "active": bool(active), "status": status,
                "uses": 0, "merged_from": [],
            }
            body = (
                f"### {eid}\n\n"
                f"**Type:** {category}\n**Where:** {where}\n**Source:** {source or '-'}\n"
                f"**Date:** {today}\n**Status:** {status}\n\n"
                f"**Symptom:** {symptom}\n\n**Cause:** {cause}\n\n**Rule:** {rule}\n\n"
                f"**Quote:** {quote or '-'}\n"
            )
            self.dir.mkdir(parents=True, exist_ok=True)
            (self.dir / f"{eid}.md").write_text(body, encoding="utf-8")
            items.append(rec)
            created.append(rec)
            self.audit.log("journal_add", eid, {"status": status, "active": bool(active), "category": category})
            n += 1
        if created:
            self._enforce_active(items)
            self._write(items)
        return created

    def confirm(self, ids, confirm: bool = False, activate: bool = True) -> List[Dict[str, Any]]:
        """Confirm proposed records; activation requires explicit confirm=True."""
        if not confirm:
            raise PermissionError("confirmation required: pass confirm=True (CLI --confirm)")
        wanted = set(_parse_ids(ids))
        if not wanted:
            raise ValueError("ids are required")
        items = self._read()
        changed: List[Dict[str, Any]] = []
        for e in items:
            if e["id"] in wanted:
                e["status"] = "confirmed"
                e["confirmed_at"] = _dt.datetime.now().isoformat(timespec="seconds")
                if activate:
                    e["active"] = True
                changed.append(e)
        if changed:
            self._enforce_active(items)
            self._write(items)
            self.audit.log("journal_confirm", ",".join(sorted(wanted)), {"count": len(changed), "activate": activate})
        return changed

    def ready(self, min_uses: int = 2, category: Optional[str] = None) -> List[Dict[str, Any]]:
        """List proposed rules that have enough usage evidence for review.

        This never confirms or activates anything: it only returns candidates
        (``uses >= min_uses`` or an explicit ``verified_on_new_task`` flag) for
        the human confirmation step.
        """
        min_uses = max(0, int(min_uses))
        items = self._read()
        out: List[Dict[str, Any]] = []
        for e in items:
            if self._status(e) != "proposed":
                continue
            if category and e.get("cat") != category:
                continue
            uses = int(e.get("uses", 0) or 0)
            verified = bool(e.get("verified_on_new_task"))
            if uses < min_uses and not verified:
                continue
            row = dict(e)
            reasons = []
            if uses >= min_uses:
                reasons.append(f"uses>={min_uses}")
            if verified:
                reasons.append("verified_on_new_task")
            row["ready_reasons"] = reasons
            out.append(row)
        out.sort(key=lambda e: (
            -int(e.get("uses", 0) or 0),
            str(e.get("last_used") or ""),
            _num(e["id"]),
        ))
        return out

    def use(self, ids, count: int = 1) -> List[Dict[str, Any]]:
        """Increment usage counters for rules (proof they are applied)."""
        wanted = set(_parse_ids(ids))
        if not wanted:
            raise ValueError("ids are required")
        inc = max(0, int(count))
        items = self._read()
        changed: List[Dict[str, Any]] = []
        for e in items:
            if e["id"] in wanted:
                e["uses"] = int(e.get("uses", 0)) + inc
                e["last_used"] = _dt.date.today().isoformat()
                changed.append(e)
        if changed:
            self._write(items)
            self.audit.log("journal_use", ",".join(sorted(wanted)), {"count": len(changed), "increment": inc})
        return changed

    def reject(self, ids) -> List[Dict[str, Any]]:
        """Reject proposed/candidate records and keep them out of the active window."""
        wanted = set(_parse_ids(ids))
        if not wanted:
            raise ValueError("ids are required")
        items = self._read()
        changed: List[Dict[str, Any]] = []
        for e in items:
            if e["id"] in wanted:
                e["status"] = "rejected"
                e["active"] = False
                changed.append(e)
        if changed:
            self._write(items)
            self.audit.log("journal_reject", ",".join(sorted(wanted)), {"count": len(changed)})
        return changed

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
        self.audit.log("journal_compact", "journal", {"merged": merged, "moved": archived, "active": stats["active"]})
        return {
            "total": stats["total"],
            "active": stats["active"],
            "archived": stats["archived"],
            "merged": merged,
            "moved": archived,
        }

    # ------------------------------------------------------------------ Knowledge Vault v0.2
    def search(
        self,
        query: str,
        limit: int = 20,
        include_archived: bool = True,
        category: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Full-text search over symptom / cause / rule / where / category."""
        words = re.findall(r"[A-Za-zА-Яа-яЁё0-9_]+", query or "")
        if not words:
            return []
        items = self._read()
        if not items:
            return []
        by_id = {e["id"]: e for e in items}
        ids: List[str] = []
        try:
            self._ensure_fts(items)
            con = sqlite3.connect(str(self.fts_db))
            try:
                q = " ".join('"%s"' % w.replace('"', '""') for w in words)
                rows = con.execute(
                    "SELECT id FROM entries WHERE entries MATCH ? ORDER BY bm25(entries)", (q,)
                ).fetchall()
                ids = [str(r[0]) for r in rows]
            finally:
                con.close()
        except Exception:
            # Fallback: case-insensitive scan, all words must be present.
            low = [w.lower() for w in words]
            scored = []
            for e in items:
                text = " ".join(
                    str(e.get(k, "")) for k in ("id", "cat", "symptom", "cause", "rule", "where")
                ) + " " + self._cause_of(e)
                tl = text.lower()
                if all(w in tl for w in low):
                    scored.append((sum(tl.count(w) for w in low), e["id"]))
            scored.sort(key=lambda x: (-x[0], _num(x[1])))
            ids = [i for _, i in scored]
        out: List[Dict[str, Any]] = []
        for i in ids:
            e = by_id.get(i)
            if e is None:
                continue
            if not include_archived and not self._active(e):
                continue
            if category and e.get("cat") != category:
                continue
            out.append(e)
            if len(out) >= limit:
                break
        return out

    def rules(self, include_archived: bool = False) -> List[Dict[str, Any]]:
        items = self._read()
        if not include_archived:
            items = [e for e in items if self._active(e)]
        return sorted(items, key=lambda e: _num(e.get("id", "")))

    def rules_markdown(self, include_archived: bool = False) -> str:
        lines = ["# Золотые правила (Knowledge Vault)", ""]
        for e in self.rules(include_archived):
            mark = "" if self._active(e) else " *(архив)*"
            lines.append(f"- **{e['id']}** [{e.get('cat', '')}]: {e.get('rule', '')}{mark}")
        if len(lines) == 2:
            lines.append("_Правил пока нет._")
        return redact_secrets("\n".join(lines) + "\n")

    def export_markdown(self, include_archived: bool = True) -> str:
        items = self._read()
        if not include_archived:
            items = [e for e in items if self._active(e)]
        items = sorted(items, key=lambda e: _num(e.get("id", "")))
        lines = ["# Knowledge Vault — журнал ошибок и правил", ""]
        lines.append(f"*Записей: {len(items)}. Активное окно: {ACTIVE_MIN}-{ACTIVE_MAX}.*")
        lines.append("")
        for e in items:
            status = self._status(e)
            active = "активное" if self._active(e) else "архив"
            lines.append(f"## {e.get('id', '')} — {e.get('cat', '')} — {e.get('date', '')}")
            lines.append("")
            lines.append(f"- **Симптом:** {e.get('symptom', '')}")
            lines.append(f"- **Причина:** {self._cause_of(e)}")
            lines.append(f"- **Правило:** {e.get('rule', '')}")
            if e.get("where"):
                lines.append(f"- **Где:** {e.get('where', '')}")
            if e.get("source"):
                lines.append(f"- **Источник:** {e.get('source', '')}")
            if e.get("quote"):
                lines.append(f"- **Цитата:** {e.get('quote', '')}")
            lines.append(f"- **Статус:** {status} ({active}), использований: {e.get('uses', 0)}")
            lines.append("")
        return redact_secrets("\n".join(lines).rstrip() + "\n")

    def trainer_markdown(
        self,
        limit: int = 10,
        llm_cmd: Optional[str] = None,
        timeout: int = 120,
    ) -> str:
        items = self.rules(include_archived=False)[: max(0, int(limit))]
        lines = ["# Тренажёр по реальным ошибкам (Knowledge Vault)", ""]
        if not items:
            lines.append("_Активных правил пока нет._")
        for n, e in enumerate(items, 1):
            if llm_cmd:
                prompt = (
                    "Ты преподаватель для разработчиков. Составь одно короткое практическое упражнение "
                    "по реальной ошибке из журнала. Не выдумывай фактов вне описания.\n\n"
                    f"Симптом: {e.get('symptom', '')}\n"
                    f"Причина: {self._cause_of(e)}\n"
                    f"Правило: {e.get('rule', '')}\n\n"
                    "Формат ответа: заголовок `## Упражнение`, затем вопрос/фрагмент с ошибкой, "
                    "затем блок `**Ответ:**` с правилом."
                )
                try:
                    block = _llm_command(llm_cmd, prompt, timeout=timeout)
                    lines.append(block.rstrip())
                except Exception as ex:
                    lines.append(
                        f"## Упражнение {n} — {e.get('id', '')} ({e.get('cat', '')})\n\n"
                        f"_LLM недоступна: {ex}; показан шаблон._\n"
                    )
                    lines.extend(self._template_exercise(n, e))
                lines.append("")
                continue
            lines.extend(self._template_exercise(n, e))
            lines.append("")
        return redact_secrets("\n".join(lines).rstrip() + "\n")

    def _template_exercise(self, n: int, e: Dict[str, Any]) -> List[str]:
        out = [
            f"## Упражнение {n} — {e.get('id', '')} ({e.get('cat', '')})",
            "",
            f"**Симптом:** {e.get('symptom', '')}",
            "",
            "**Вопрос:** какое правило предотвращает эту ошибку?",
            "",
            f"**Ответ:** {e.get('rule', '')}",
        ]
        cause = self._cause_of(e)
        if cause:
            out.extend(["", f"**Почему:** {cause}"])
        return out

    def from_chat(
        self,
        path: str | Path,
        limit: int = 200,
        keywords: Optional[Iterable[str]] = None,
        max_per_chat: int = 2,
    ) -> List[Dict[str, Any]]:
        """Import fix-like dialogue snippets from DeepSeek chat JSON exports as archived candidates.

        Expected format: {"title": str, "messages": [str, ...], "id": str} (messages alternate
        user/assistant).  The extraction is heuristic: it finds messages with error/fix keywords
        and takes the following message as the explanation, then extracts a rule-like sentence.
        """
        kws = list(keywords) if keywords else [
            "ошиб", "баг", "не работает", "исправ", "error", "exception", "traceback",
            "bug", "fix", "падает", "crash", "полом", "не запускается", "regress", "регресс",
        ]
        latin = {"fix", "bug", "error", "exception", "traceback", "crash", "regress"}
        parts = []
        for k in kws:
            esc = re.escape(k)
            if k in latin:
                esc = r"(?<![A-Za-z0-9_])" + esc + r"(?:s|es)?(?![A-Za-z0-9_])"
            else:
                esc = r"(?<![A-Za-zА-Яа-яЁё])" + esc
            parts.append(esc)
        pat = re.compile("|".join(parts), re.I)
        p = Path(path)
        files = [p] if p.is_file() else sorted(p.rglob("*.json"))
        existing = {str(e.get("where", "")) for e in self._read()}
        added: List[Dict[str, Any]] = []
        for f in files:
            if len(added) >= limit:
                break
            try:
                data = json.loads(f.read_text(encoding="utf-8", errors="replace"))
            except Exception:
                continue
            if not isinstance(data, dict) or not isinstance(data.get("messages"), list):
                continue
            title = str(data.get("title") or f.stem)
            chat_id = str(data.get("id") or f.stem)
            msgs: List[tuple] = []
            for m in data["messages"]:
                if isinstance(m, str):
                    is_user = (len(msgs) % 2 == 0)
                    msgs.append((m, is_user))
                elif isinstance(m, dict):
                    role = str(m.get("role") or "").lower()
                    is_user = role in ("user", "human") if role else (len(msgs) % 2 == 0)
                    msgs.append((str(m.get("content") or m.get("text") or ""), is_user))
            per = 0
            for i, (m, is_user) in enumerate(msgs):
                if per >= max_per_chat or len(added) >= limit:
                    break
                # only user prompts trigger candidates; assistant replies give the rule
                if not is_user or not pat.search(m):
                    continue
                snip = self._snippet(m, pat)
                nxt = msgs[i + 1][0] if i + 1 < len(msgs) else ""
                text_for_answer = nxt or m
                rule = self._extract_rule(text_for_answer, title)
                cause = f"Из чата «{title}»: {snip[:500]}"
                where = f"{chat_id}#msg{i}"
                if where in existing:
                    continue
                rec = self.add(
                    "chat", snip[:300], cause[:1000], rule[:500], where=where,
                    active=False, quote=snip[:500], source=str(f),
                )
                added.append(rec)
                existing.add(where)
                per += 1
        return added

    @staticmethod
    def _snippet(text: str, pat: re.Pattern) -> str:
        m = pat.search(text)
        if not m:
            return re.sub(r"\s+", " ", text).strip()[:240]
        before = text[: m.start()]
        start = max(before.rfind("\n"), before.rfind(". "), before.rfind("! "), before.rfind("? "))
        tail = text[m.end():]
        ends = [p for p in (tail.find("\n"), tail.find(". "), tail.find("! "), tail.find("? ")) if p >= 0]
        end = m.end() + (min(ends) if ends else min(len(tail), 220))
        seg = re.sub(r"\s+", " ", text[start + 1:end]).strip()
        return seg[:300] or m.group(0)

    @staticmethod
    def _extract_rule(text: str, title: str) -> str:
        parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+|\n+", text or "") if p.strip()]
        markers = ("нужно", "надо", "следует", "используй", "добавь", "исправь", "правило", "не ", "чтобы", "провер")
        for part in parts:
            low = part.lower()
            if 15 <= len(part) <= 400 and any(k in low for k in markers):
                return part
        for part in parts:
            if 15 <= len(part) <= 400:
                return part
        return f"Проверить чат и сформулировать правило: {title}"

    def from_git(
        self,
        repo: str | Path = ".",
        limit: int = 50,
        keywords: Optional[Iterable[str]] = None,
    ) -> List[Dict[str, Any]]:
        """Import fix-like commit messages from git history as archived candidates."""
        kws = list(keywords) if keywords else ["fix", "fixed", "bug", "исправ", "ошиб", "regress", "регресс", "hotfix"]
        pat = re.compile("|".join(re.escape(k) for k in kws), re.I)
        repo_path = str(Path(repo).resolve())
        git = shutil.which("git")
        if not git:
            for cand in (
                r"C:\Program Files\Git\cmd\git.exe",
                r"C:\Program Files (x86)\Git\cmd\git.exe",
            ):
                if Path(cand).exists():
                    git = cand
                    break
        if not git:
            raise RuntimeError("git executable not found")
        try:
            r = subprocess.run(
                [git, "-C", repo_path, "log", "-n", str(int(limit)), "--pretty=format:%h%x1f%s%x1f%b%x1e"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        except FileNotFoundError as e:
            raise RuntimeError("git executable not found") from e
        if r.returncode != 0:
            raise RuntimeError("git log failed: " + (r.stderr or "").strip())
        existing = {str(e.get("where", "")) for e in self._read()}
        added: List[Dict[str, Any]] = []
        for raw in r.stdout.split("\x1e"):
            raw = raw.strip("\r\n")
            if not raw:
                continue
            parts = raw.split("\x1f")
            if len(parts) < 2:
                continue
            sha, subject = parts[0].strip(), parts[1].strip()
            body = parts[2].strip() if len(parts) > 2 else ""
            if sha in existing or not pat.search(subject + "\n" + body):
                continue
            rec = self.add(
                "git",
                subject[:300],
                (body or f"commit {sha}")[:1500],
                f"Проверить и перенести урок из коммита {sha}: {subject[:200]}",
                where=sha,
                active=False,
                quote=subject[:500],
                source=f"git:{sha}",
            )
            added.append(rec)
            existing.add(sha)
        return added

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
            total_uses = 0
            last_used = ""
            for m in members:
                total_uses += int(m.get("uses", 0) or 0)
                last_used = max(last_used, str(m.get("last_used") or ""))
            for other in members[1:]:
                src.extend(other.get("merged_from", []))
                src.append(other["id"])
                if len(str(other.get("rule", ""))) > len(str(primary.get("rule", ""))):
                    primary["rule"] = other["rule"]
                other["active"] = False
                other["merged_into"] = primary["id"]
                merged += 1
            primary["uses"] = total_uses
            if last_used:
                primary["last_used"] = last_used
            primary["merged_from"] = sorted(set(primary.get("merged_from", [])) | set(src), key=_num)
        return merged

    def _enforce_active(self, items: List[Dict[str, Any]], max_active: int = ACTIVE_MAX) -> int:
        active = [e for e in items if self._active(e)]
        if len(active) <= max_active:
            return 0
        # keep most-used / most-recently-used rules; archive low-value/oldest first
        active.sort(key=lambda e: (
            int(e.get("uses", 0) or 0),
            str(e.get("last_used") or e.get("date", "")),
            _num(e["id"]),
        ))
        overflow = active[: len(active) - max_active]
        for e in overflow:
            e["active"] = False
        return len(overflow)
