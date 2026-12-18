"""Command line interface: python -m agent_reliability ..."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .gate import EditGate
from .integrity import IntegrityGuard
from .journal import ErrorJournal

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def _out(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def _emit(text: str, output: str) -> None:
    if output:
        p = Path(output)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        print(str(p))
    else:
        print(text, end="" if text.endswith("\n") else "\n")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="agent-reliability")
    sub = ap.add_subparsers(dest="cmd", required=True)

    # ---- journal (Knowledge Vault)
    j = sub.add_parser("journal", help="error journal / knowledge vault")
    jsub = j.add_subparsers(dest="jcmd", required=True)
    jcmds = ("add", "load", "compact", "search", "rules", "export", "trainer", "from-git", "from-chat",
             "confirm", "use", "reject", "ready")
    for name in jcmds:
        p = jsub.add_parser(name)
        p.add_argument("--root", default=".")
        if name == "add":
            p.add_argument("--cat", required=True)
            p.add_argument("--symptom", required=True)
            p.add_argument("--cause", required=True)
            p.add_argument("--rule", required=True)
            p.add_argument("--where", default="")
            p.add_argument("--quote", default="")
            p.add_argument("--source", default="")
            p.add_argument("--status", default="proposed", choices=["proposed", "confirmed", "rejected"])
            p.add_argument("--confirm", action="store_true")
        elif name == "confirm":
            p.add_argument("--ids", required=True)
            p.add_argument("--confirm", action="store_true")
            p.add_argument("--no-activate", action="store_true")
        elif name == "use":
            p.add_argument("--ids", required=True)
            p.add_argument("--count", type=int, default=1)
        elif name == "reject":
            p.add_argument("--ids", required=True)
        elif name == "ready":
            p.add_argument("--min-uses", type=int, default=2)
            p.add_argument("--cat", default="")
        elif name == "load":
            p.add_argument("--cat", default="")
            p.add_argument("--all", action="store_true")
        elif name == "compact":
            p.add_argument("--max-active", type=int, default=20)
            p.add_argument("--threshold", type=float, default=0.5)
        elif name == "search":
            p.add_argument("--query", required=True)
            p.add_argument("--cat", default="")
            p.add_argument("--limit", type=int, default=20)
            p.add_argument("--active-only", action="store_true")
        elif name == "rules":
            p.add_argument("--all", action="store_true")
            p.add_argument("--output", default="")
        elif name == "export":
            p.add_argument("--active-only", action="store_true")
            p.add_argument("--output", default="")
        elif name == "trainer":
            p.add_argument("--limit", type=int, default=10)
            p.add_argument("--output", default="")
            p.add_argument("--llm-cmd", default="")
            p.add_argument("--timeout", type=int, default=120)
        elif name == "from-git":
            p.add_argument("--repo", default=".")
            p.add_argument("--limit", type=int, default=50)
        elif name == "from-chat":
            p.add_argument("--path", required=True)
            p.add_argument("--limit", type=int, default=200)
            p.add_argument("--max-per-chat", type=int, default=2)

    # ---- read-only web view
    w = sub.add_parser("web", help="read-only Knowledge Vault web view")
    w.add_argument("--root", default=".")
    w.add_argument("--host", default="127.0.0.1")
    w.add_argument("--port", type=int, default=8765)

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
        if name == "rollback":
            p.add_argument("--confirm", action="store_true")

    # ---- audit
    au = sub.add_parser("audit", help="append-only action audit log")
    ausub = au.add_subparsers(dest="acmd", required=True)
    apv = ausub.add_parser("verify")
    apv.add_argument("--root", default=".")
    apt = ausub.add_parser("tail")
    apt.add_argument("--root", default=".")
    apt.add_argument("--n", type=int, default=20)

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
            p.add_argument("--confirm", action="store_true")

    # ---- keys / seal / security profile
    kp = sub.add_parser("keys", help="Ed25519 signing keys")
    ksub = kp.add_subparsers(dest="kcmd", required=True)
    kg = ksub.add_parser("generate")
    kg.add_argument("--out", required=True)
    kg.add_argument("--public", default="")

    sp = sub.add_parser("seal", help="AES-256-GCM seal a file/directory")
    sp.add_argument("--source", required=True)
    sp.add_argument("--out", required=True)
    sp.add_argument("--password-file", required=True)
    up = sub.add_parser("unseal", help="unseal a file/directory")
    up.add_argument("--source", required=True)
    up.add_argument("--out", required=True)
    up.add_argument("--password-file", required=True)
    sc = sub.add_parser("security", help="security profile")
    scsub = sc.add_subparsers(dest="scmd", required=True)
    scs = scsub.add_parser("show")
    scs.add_argument("--root", default=".")
    sci = scsub.add_parser("init")
    sci.add_argument("--root", default=".")
    sci.add_argument("--profile", default="standard", choices=["explore", "standard", "strict"])

    # ---- evidence pack (hashes, git provenance, audit/guard status)
    ev = sub.add_parser("evidence", help="build a local evidence pack (manifest + hashes + README)")
    ev.add_argument("--root", default=".")
    ev.add_argument("--out", required=True)
    ev.add_argument("--no-git", action="store_true", help="do not query git provenance")
    ev.add_argument("--max-files", type=int, default=5000)

    # ---- agent financial policy (spec validation only; no wallet integration)
    fp = sub.add_parser("finance-policy", help="validate an agent financial-action policy")
    fpsub = fp.add_subparsers(dest="fcmd", required=True)
    fpc = fpsub.add_parser("check")
    fpc.add_argument("--file", required=True)
    fpc.add_argument("--strict", action="store_true", help="exit 1 on warnings too")

    # ---- project start templates
    pr = sub.add_parser("project", help="project start templates (brief, rules, acceptance)")
    prsub = pr.add_subparsers(dest="pcmd", required=True)
    pri = prsub.add_parser("init")
    pri.add_argument("--out", required=True)
    pri.add_argument("--force", action="store_true")

    # ---- financial ledger (dry-run accounting; no wallet integration)
    fl = sub.add_parser("finance-ledger", help="financial ledger dry-run / waterfall summary")
    flsub = fl.add_subparsers(dest="flcmd", required=True)
    fld = flsub.add_parser("dry-run")
    fld.add_argument("--policy", required=True)
    fld.add_argument("--events", required=True)
    fld.add_argument("--out", default="")
    fls = flsub.add_parser("summary")
    fls.add_argument("--policy", required=True)
    fls.add_argument("--ledger", required=True)
    fls.add_argument("--out", default="")
    flh = flsub.add_parser("import-hyperliquid")
    flh.add_argument("--address", required=True)
    flh.add_argument("--out", required=True)
    flh.add_argument("--policy", required=True)
    flh.add_argument("--url", default="")

    a = ap.parse_args(argv)

    if a.cmd in ("keys", "seal", "unseal", "security"):
        try:
            if a.cmd == "keys":
                from .signing import generate_keypair
                pp, pub = generate_keypair(a.out, a.public or None)
                _out({"private": str(pp), "public": str(pub)})
            elif a.cmd == "seal":
                from .sealing import seal_path
                _out({"sealed": str(seal_path(a.source, a.out, a.password_file))})
            elif a.cmd == "unseal":
                from .sealing import unseal_path
                _out({"restored": str(unseal_path(a.source, a.out, a.password_file))})
            else:
                from .security import init_profile, load_security
                if a.scmd == "init":
                    path = init_profile(a.root, a.profile)
                    _out({"written": str(path), "config": load_security(a.root)})
                else:
                    _out(load_security(a.root))
        except Exception as e:
            print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return 1
        return 0

    if a.cmd == "finance-policy":
        from .finance_policy import validate_policy
        try:
            data = json.loads(Path(a.file).read_text(encoding="utf-8"))
            res = validate_policy(data)
        except Exception as e:
            print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return 1
        _out(res)
        return 0 if res["ok"] and (not a.strict or not res["warnings"]) else 1

    if a.cmd == "project":
        from .project import init_project
        try:
            _out(init_project(a.out, force=a.force))
            return 0
        except Exception as e:
            print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return 1

    if a.cmd == "finance-ledger":
        try:
            policy = json.loads(Path(a.policy).read_text(encoding="utf-8"))
            if a.flcmd == "import-hyperliquid":
                from .hyperliquid_import import import_hyperliquid
                summary = import_hyperliquid(a.address, a.out, policy, url=a.url or "https://api.hyperliquid.xyz/info")
                _out(summary)
                return 0 if (summary.get("reconciliation") or {}).get("ok") else 2
            from .financial_ledger import load_events, simulate
            source = a.events if a.flcmd == "dry-run" else a.ledger
            events = load_events(source)
            summary = simulate(policy, events)
            if a.out:
                out = Path(a.out)
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
            _out(summary)
            return 0
        except Exception as e:
            print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return 1

    root = Path(a.root).resolve()

    if a.cmd == "evidence":
        from .evidence import build_evidence
        try:
            manifest = build_evidence(
                root, a.out, use_git=not a.no_git, max_files=a.max_files
            )
            _out({
                "out": str(Path(a.out).resolve()),
                "ok": manifest["ok"],
                "warnings": manifest["warnings"],
                "files": manifest["files"]["count"],
            })
            return 0
        except Exception as e:
            print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return 1

    if a.cmd == "web":
        from .web import serve

        serve(root, a.host, a.port)
        return 0

    if a.cmd == "journal":
        jr = ErrorJournal(root)
        if a.jcmd == "add":
            if a.status == "confirmed" and not a.confirm:
                print(json.dumps({"ok": False, "error": "confirmed journal_add requires --confirm (human approval)"}, ensure_ascii=False))
                return 1
            _out(jr.add(a.cat, a.symptom, a.cause, a.rule, a.where,
                        quote=a.quote, source=a.source, status=a.status))
        elif a.jcmd == "confirm":
            try:
                _out({"confirmed": jr.confirm(a.ids, confirm=a.confirm, activate=not a.no_activate)})
            except PermissionError as e:
                print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
                return 1
        elif a.jcmd == "use":
            _out({"updated": jr.use(a.ids, a.count)})
        elif a.jcmd == "reject":
            _out({"rejected": jr.reject(a.ids)})
        elif a.jcmd == "ready":
            rows = jr.ready(a.min_uses, a.cat or None)
            _out({"min_uses": a.min_uses, "count": len(rows), "ready": rows})
        elif a.jcmd == "load":
            _out({"stats": jr.stats(), "rules": jr.load(a.cat or None, a.all)})
        elif a.jcmd == "compact":
            _out(jr.compact(a.max_active, a.threshold))
        elif a.jcmd == "search":
            results = jr.search(
                a.query,
                limit=a.limit,
                include_archived=not a.active_only,
                category=a.cat or None,
            )
            _out({"query": a.query, "count": len(results), "results": results})
        elif a.jcmd == "rules":
            _emit(jr.rules_markdown(a.all), a.output)
        elif a.jcmd == "export":
            _emit(jr.export_markdown(include_archived=not a.active_only), a.output)
        elif a.jcmd == "trainer":
            _emit(jr.trainer_markdown(a.limit, llm_cmd=a.llm_cmd or None, timeout=a.timeout), a.output)
        elif a.jcmd == "from-git":
            repo = Path(a.repo)
            if not repo.is_absolute():
                repo = (root / repo).resolve()
            try:
                added = jr.from_git(repo, a.limit)
            except RuntimeError as e:
                print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
                return 1
            _out({"imported": len(added), "entries": added})
        elif a.jcmd == "from-chat":
            p = Path(a.path)
            if not p.is_absolute():
                p = (root / p).resolve()
            try:
                added = jr.from_chat(p, limit=a.limit, max_per_chat=a.max_per_chat)
            except RuntimeError as e:
                print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
                return 1
            _out({"imported": len(added), "entries": added})
        return 0

    if a.cmd == "gate":
        gate = EditGate(root)
        if a.gcmd == "begin":
            _out(gate.begin(a.file))
        elif a.gcmd == "verify":
            _out(gate.verify(a.file, run=a.run, cwd=a.cwd or None, timeout=a.timeout))
        elif a.gcmd == "rollback":
            try:
                _out({"restored": str(gate.rollback(a.file, confirm=a.confirm))})
            except PermissionError as e:
                print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
                return 1
        elif a.gcmd == "status":
            _out(gate.status())
        else:
            probs = gate.audit()
            _out({"ok": not probs, "problems": probs})
            return 0 if not probs else 1
        return 0

    if a.cmd == "audit":
        from .audit import AuditLog

        al = AuditLog(root)
        if a.acmd == "verify":
            ok, errs, n = al.verify()
            _out({"ok": ok, "records": n, "errors": errs})
            return 0 if ok else 1
        _out({"records": al.tail(a.n)})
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
        try:
            _out({"restored": guard.history_restore(a.index, a.to, confirm=a.confirm)})
        except PermissionError as e:
            print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
