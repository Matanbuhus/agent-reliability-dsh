"""Command line interface: python -m agent_reliability ..."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .gate import EditGate
from .integrity import IntegrityGuard
from .journal import ErrorJournal


def _out(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="agent-reliability")
    sub = ap.add_subparsers(dest="cmd", required=True)

    # ---- journal
    j = sub.add_parser("journal", help="error journal")
    jsub = j.add_subparsers(dest="jcmd", required=True)
    for name in ("add", "load", "compact"):
        p = jsub.add_parser(name)
        p.add_argument("--root", default=".")
        if name == "add":
            p.add_argument("--cat", required=True)
            p.add_argument("--symptom", required=True)
            p.add_argument("--cause", required=True)
            p.add_argument("--rule", required=True)
            p.add_argument("--where", default="")
        elif name == "load":
            p.add_argument("--cat", default="")
            p.add_argument("--all", action="store_true")
        else:
            p.add_argument("--max-active", type=int, default=20)
            p.add_argument("--threshold", type=float, default=0.5)

    # ---- gate
    g = sub.add_parser("gate", help="edit verification gate")
    gsub = g.add_subparsers(dest="gcmd", required=True)
    for name in ("begin", "verify", "rollback", "status", "audit"):
        p = gsub.add_parser(name)
        p.add_argument("--root", default=".")
        if name in ("begin", "verify", "rollback"):
            p.add_argument("--file", required=True)
        if name == "verify":
            p.add_argument("--run", default="")
            p.add_argument("--cwd", default="")
            p.add_argument("--timeout", type=int, default=600)

    # ---- guard
    u = sub.add_parser("guard", help="integrity snapshots + history")
    usub = u.add_subparsers(dest="ucmd", required=True)
    for name in ("snapshot", "verify", "history-save", "history-verify", "history-list", "history-restore"):
        p = usub.add_parser(name)
        p.add_argument("--root", default=".")
        if name in ("snapshot", "history-save"):
            p.add_argument("--watch", action="append", default=[])
        if name == "history-save":
            p.add_argument("--note", default="")
        if name == "history-restore":
            p.add_argument("--index", type=int, required=True)
            p.add_argument("--to", required=True)

    a = ap.parse_args(argv)
    root = Path(a.root).resolve()

    if a.cmd == "journal":
        jr = ErrorJournal(root)
        if a.jcmd == "add":
            _out(jr.add(a.cat, a.symptom, a.cause, a.rule, a.where))
        elif a.jcmd == "load":
            _out({"stats": jr.stats(), "rules": jr.load(a.cat or None, a.all)})
        else:
            _out(jr.compact(a.max_active, a.threshold))
        return 0

    if a.cmd == "gate":
        gate = EditGate(root)
        if a.gcmd == "begin":
            _out(gate.begin(a.file))
        elif a.gcmd == "verify":
            _out(gate.verify(a.file, run=a.run, cwd=a.cwd or None, timeout=a.timeout))
        elif a.gcmd == "rollback":
            _out({"restored": str(gate.rollback(a.file))})
        elif a.gcmd == "status":
            _out(gate.status())
        else:
            probs = gate.audit()
            _out({"ok": not probs, "problems": probs})
            return 0 if not probs else 1
        return 0

    # guard
    watch = [w for w in a.watch] if hasattr(a, "watch") and a.watch else None
    guard = IntegrityGuard(root, watch=watch) if watch else IntegrityGuard(root)
    if a.ucmd == "snapshot":
        _out(guard.snapshot())
    elif a.ucmd == "verify":
        res = guard.verify()
        _out(res)
        return 0 if res["ok"] else 1
    elif a.ucmd == "history-save":
        _out({"saved": guard.history_save(a.note, watch)})
    elif a.ucmd == "history-verify":
        ok, errs, n = guard.history_verify()
        _out({"ok": ok, "records": n, "errors": errs})
        return 0 if ok else 1
    elif a.ucmd == "history-list":
        _out(guard.history_list())
    elif a.ucmd == "history-restore":
        _out({"restored": guard.history_restore(a.index, a.to)})
    return 0


if __name__ == "__main__":
    sys.exit(main())
