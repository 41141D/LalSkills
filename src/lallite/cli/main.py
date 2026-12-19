"""`lallite` command line: the user's local control surface (architecture §2.1, §10.2, §12).

Grants, purges, restores and applying imports exist only here, and destructive commands require
a typed confirmation phrase (or --confirm with the exact phrase when not on a terminal)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

import lallite
from lallite.core.errors import LalLiteError


def _print(value: Any) -> None:
    print(json.dumps(value, indent=2, ensure_ascii=False, default=str))


def _confirm(phrase: str, provided: str | None) -> None:
    if provided is not None:
        if provided != phrase:
            raise SystemExit(f"Confirmation did not match. Type exactly: {phrase}")
        return
    if not sys.stdin.isatty():
        raise SystemExit(f'Not a terminal. Re-run with --confirm "{phrase}" to proceed.')
    answer = input(f'Type "{phrase}" to continue: ')
    if answer.strip() != phrase:
        raise SystemExit("Cancelled; nothing was changed.")


def _yes(question: str, assume_yes: bool) -> None:
    if assume_yes:
        return
    if not sys.stdin.isatty():
        raise SystemExit("Not a terminal. Re-run with --yes to proceed.")
    if input(f"{question} [y/N] ").strip().lower() not in ("y", "yes"):
        raise SystemExit("Cancelled; nothing was changed.")


def _app(args):
    from lallite.core.app import LalLite
    return LalLite(args.data_dir)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="lallite", description="LalLite: local, inspectable memory for AI agents.")
    p.add_argument("--version", action="version", version=f"lallite {lallite.__version__}")
    p.add_argument("--data-dir", type=Path, default=None, help="data folder (default: $LALLITE_HOME or per-OS)")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="create the data folder and database")
    sub.add_parser("doctor", help="check the installation")
    sub.add_parser("mcp", help="run the MCP server on stdio (started by your agent)")
    sub.add_parser("profile", help="show the user profile agents see")

    m = sub.add_parser("memory", help="inspect and manage memories").add_subparsers(dest="sub", required=True)
    ml = m.add_parser("list")
    ml.add_argument("--status", action="append", choices=["active", "superseded", "retracted", "deleted"])
    ml.add_argument("--query")
    ml.add_argument("--limit", type=int, default=50)
    m.add_parser("show").add_argument("id")
    ma = m.add_parser("add", help="add a memory you state yourself")
    ma.add_argument("content")
    ma.add_argument("--kind", default="fact", choices=["fact", "preference", "goal", "constraint", "event", "note"])
    ma.add_argument("--key")
    ma.add_argument("--sensitive", action="store_true")
    for name in ("delete", "restore", "reinstate"):
        m.add_parser(name).add_argument("id")
    me = m.add_parser("retract")
    me.add_argument("id")
    me.add_argument("--reason", required=True)

    c = sub.add_parser("conflicts").add_subparsers(dest="sub", required=True)
    c.add_parser("list")
    cr = c.add_parser("resolve")
    cr.add_argument("id")
    cr.add_argument("resolution", choices=["resolved_a", "resolved_b", "resolved_both_valid", "dismissed"])
    cr.add_argument("--note")

    e = sub.add_parser("entity").add_subparsers(dest="sub", required=True)
    e.add_parser("list").add_argument("--all", action="store_true")
    e.add_parser("show").add_argument("id")
    ea = e.add_parser("add")
    ea.add_argument("type", choices=["person", "organization", "place", "technology", "topic", "document"])
    ea.add_argument("name")
    ea.add_argument("--alias", action="append", default=[])
    er = e.add_parser("rename")
    er.add_argument("id")
    er.add_argument("name")
    eal = e.add_parser("alias")
    eal.add_argument("id")
    eal.add_argument("--add", action="append", default=[])
    eal.add_argument("--remove", action="append", default=[])
    em = e.add_parser("merge")
    em.add_argument("from_id")
    em.add_argument("into_id")
    em.add_argument("--yes", action="store_true")
    ed = e.add_parser("delete")
    ed.add_argument("id")
    ed.add_argument("--cascade", action="store_true")
    ed.add_argument("--confirm")
    ers = e.add_parser("restore")
    ers.add_argument("id")
    ers.add_argument("--with-cascade", action="store_true")

    w = sub.add_parser("workspace", help="grant or revoke folder access").add_subparsers(dest="sub", required=True)
    w.add_parser("list")
    wg = w.add_parser("grant", help="grant a pending request id, or a folder path")
    wg.add_argument("target")
    wg.add_argument("--scope", choices=["metadata", "content"])
    wg.add_argument("--expires")
    wg.add_argument("--yes", action="store_true")
    wg.add_argument("--no-project", action="store_true", help="don't register the folder as a project")
    w.add_parser("deny").add_argument("id")
    w.add_parser("revoke").add_argument("id")
    wx = w.add_parser("exclude")
    wx.add_argument("id")
    wx.add_argument("patterns", nargs="+")

    pr = sub.add_parser("project").add_subparsers(dest="sub", required=True)
    pr.add_parser("list")
    pa = pr.add_parser("add")
    pa.add_argument("path")
    pa.add_argument("--name")
    pr.add_parser("scan").add_argument("id")

    sub.add_parser("index").add_subparsers(dest="sub", required=True).add_parser("compact")

    ex = sub.add_parser("export")
    ex.add_argument("--include-deleted", action="store_true")
    ex.add_argument("--out", type=Path)

    im = sub.add_parser("import").add_subparsers(dest="sub", required=True)
    ij = im.add_parser("jsonl")
    ij.add_argument("file", type=Path)
    ij.add_argument("--dry-run", action="store_true")
    ij.add_argument("--yes", action="store_true")
    il = im.add_parser("legacy")
    il.add_argument("--db", type=Path, required=True)
    il.add_argument("--dry-run", action="store_true")
    il.add_argument("--yes", action="store_true")

    b = sub.add_parser("backup").add_subparsers(dest="sub", required=True)
    b.add_parser("create")
    br = b.add_parser("restore")
    br.add_argument("file", type=Path)
    br.add_argument("--confirm")

    pu = sub.add_parser("purge", help="permanently delete (asks for a typed confirmation)")
    pus = pu.add_subparsers(dest="sub", required=True)
    pm = pus.add_parser("memory")
    pm.add_argument("ids", nargs="+")
    pm.add_argument("--with-shared-evidence", action="store_true")
    pm.add_argument("--confirm")
    pd = pus.add_parser("deleted")
    pd.add_argument("--before")
    pd.add_argument("--confirm")
    pe = pus.add_parser("entity")
    pe.add_argument("id")
    pe.add_argument("--cascade", action="store_true")
    pe.add_argument("--include-merged", action="store_true")
    pe.add_argument("--strip-aliases", action="store_true")
    pe.add_argument("--confirm")
    pv = pus.add_parser("evidence")
    pv.add_argument("ids", nargs="+")
    pv.add_argument("--confirm")
    pal = pus.add_parser("all")
    pal.add_argument("--include-permissions", action="store_true")
    pal.add_argument("--confirm")

    o = sub.add_parser("observer", help="optional file observer").add_subparsers(dest="sub", required=True)
    os_ = o.add_parser("start")
    os_.add_argument("--detach", action="store_true")
    for name in ("stop", "status", "resume"):
        o.add_parser(name)
    o.add_parser("pause").add_argument("--minutes", type=int, default=60)
    o.add_parser("run", help=argparse.SUPPRESS)
    return p


def run(args) -> Any:   # noqa: C901 - a flat dispatcher reads best here
    cmd, sub = args.cmd, getattr(args, "sub", None)
    if cmd == "mcp":
        from lallite.mcp_server.server import run as run_mcp
        run_mcp(args.data_dir)
        return None
    if cmd == "observer" and sub in ("start", "run"):
        from lallite.observer.runner import start
        return start(args.data_dir, detach=getattr(args, "detach", False))
    app = _app(args)
    s, mem = app.store, app.memories
    try:
        if cmd == "init":
            return {"data_dir": str(s.data_dir), "schema_version": s.schema_version(), "fts": s.fts_mode}
        if cmd == "doctor":
            import importlib.util
            import shutil
            import sqlite3
            def has(name: str) -> bool:
                try:
                    return importlib.util.find_spec(name) is not None
                except (ImportError, ValueError):
                    return False
            return {"lallite": lallite.__version__, "python": sys.version.split()[0], "data_dir": str(s.data_dir),
                    "sqlite": sqlite3.sqlite_version, "fts": s.fts_mode, "files_fts": s.files_fts_mode,
                    "integrity_ok": s.integrity_ok(), "git": bool(shutil.which("git")),
                    "mcp_sdk": has("mcp"), "observer_installed": has("watchdog")}
        if cmd == "profile":
            from lallite.core import user_model
            return user_model.profile(s, {})
        if cmd == "memory":
            if sub == "list":
                a = {"statuses": args.status or ["active"], "limit": min(args.limit, 50)}
                if args.query:
                    a["query"] = args.query
                return [{k: i[k] for k in ("id", "status", "origin", "confidence", "kind", "key", "content")}
                        for i in mem.search(a, agent=False)["items"]]
            if sub == "show":
                return mem.get(args.id, agent=False)
            if sub == "add":
                a = {"content": args.content, "kind": args.kind, "origin": "user_stated"}
                if args.key:
                    a["key"] = args.key
                if args.sensitive:
                    a["sensitivity"] = "sensitive"
                return mem.create(a, actor="cli", agent_id="cli")["data"]["memory"]
            if sub == "delete":
                return mem.delete({"id": args.id}, actor="cli")["data"]
            if sub == "restore":
                return mem.restore(args.id)
            if sub == "reinstate":
                return mem.reinstate(args.id)
            if sub == "retract":
                cur = mem.get(args.id, agent=False)
                return mem.update({"operation": "retract", "id": args.id, "expected_version": cur["version"],
                                   "reason": args.reason}, actor="cli", agent_id="cli")["data"]
        if cmd == "conflicts":
            if sub == "list":
                return mem.conflicts()
            mem.resolve_conflict(args.id, args.resolution, args.note)
            return {"resolved": args.id}
        if cmd == "entity":
            g = app.graph
            if sub == "list":
                return [{k: r[k] for k in ("id", "type", "name", "status")} for r in g.list(args.all)]
            if sub == "show":
                return g.show(args.id)
            if sub == "add":
                return {"id": g.add(args.type, args.name, args.alias)}
            if sub == "rename":
                g.rename(args.id, args.name)
                return {"renamed": args.id}
            if sub == "alias":
                g.alias(args.id, args.add, args.remove)
                return g.show(args.id)
            if sub == "merge":
                _yes(f"Merge {args.from_id} into {args.into_id}? This cannot be undone.", args.yes)
                g.merge(args.from_id, args.into_id)
                return {"merged": args.from_id, "into": args.into_id}
            if sub == "delete":
                preview = g.delete_preview(args.id)
                n = len(preview["R-SUBJ"]) + len(preview["R-REL"])
                if n and args.cascade:
                    print(f"{len(preview['R-SUBJ'])} memories are about this entity; {len(preview['R-REL'])} "
                          f"memories (subjects: {preview['r_rel_subjects']}) assert relationships to it. "
                          "All will be soft-deleted.", file=sys.stderr)
                    _confirm(f"delete {n + 1} items", args.confirm)
                return g.delete(args.id, cascade=args.cascade,
                                expected={"R-SUBJ": preview["R-SUBJ"], "R-REL": preview["R-REL"]})
            if sub == "restore":
                return g.restore(args.id, args.with_cascade)
        if cmd == "workspace":
            pm = app.perms
            if sub == "list":
                return [{k: r[k] for k in ("id", "root_path", "scope", "status", "requested_by", "request_reason",
                                           "expires_at")} for r in pm.listing()]
            if sub == "grant":
                row = s.one("SELECT * FROM permissions WHERE id=?", (args.target,))
                where = row["root_path"] if row else os.path.realpath(args.target)
                scope = args.scope or (row["scope"] if row else "metadata")
                print(f"Grant {scope} access to {where}" + (f" (requested by {row['requested_by']}: "
                                                            f"{row['request_reason']})" if row else ""),
                      file=sys.stderr)
                _yes("Grant?", args.yes)
                granted = pm.grant(args.target, args.scope, args.expires)
                out = {"permission": granted}
                if not args.no_project:
                    pid = app.projects.register(granted["root_path"])
                    out["project_id"] = pid
                    out["scan"] = app.projects.scan(pid)
                return out
            if sub == "deny":
                return pm.deny(args.id)
            if sub == "revoke":
                return pm.revoke(args.id)
            if sub == "exclude":
                pm.set_exclusions(args.id, args.patterns)
                return {"excluded": args.patterns}
        if cmd == "project":
            if sub == "list":
                return app.projects.list({})
            if sub == "add":
                pid = app.projects.register(args.path, args.name)
                return {"project_id": pid, "scan": app.projects.scan(pid)}
            if sub == "scan":
                return app.projects.scan(args.id)
        if cmd == "index":
            return app.projects.compact_index()
        if cmd == "export":
            from lallite.core.portability import export
            return export(s, actor="cli", include_deleted=args.include_deleted, dest=args.out)
        if cmd == "import":
            from lallite.core import portability
            if sub == "jsonl":
                plan = portability.import_jsonl(s, args.file, dry_run=True)
                if args.dry_run:
                    return plan
                _print(plan)
                _yes("Apply this import?", args.yes)
                return portability.import_jsonl(s, args.file, dry_run=False)
            plan = portability.legacy_import(s, args.db, dry_run=True)
            if args.dry_run or plan.get("already_imported"):
                return plan
            _print(plan)
            _yes("Import these legacy memories?", args.yes)
            return portability.legacy_import(s, args.db, dry_run=False)
        if cmd == "backup":
            if sub == "create":
                return {"backup": str(s.backup())}
            _confirm("restore backup", args.confirm)
            s.restore(args.file)
            return {"restored_from": str(args.file)}
        if cmd == "purge":
            return _purge(app, args)
        if cmd == "observer":
            from lallite.observer import control
            if sub == "status":
                return app.observer_status()
            if sub == "stop":
                return control.request_stop(s)
            if sub == "pause":
                return control.pause(s, args.minutes)
            if sub == "resume":
                return control.resume(s)
    finally:
        app.close()
    raise SystemExit(f"unknown command {cmd} {sub or ''}")


def _purge(app, args) -> Any:
    from lallite.core import evidence as ev
    from lallite.core.portability import purge_all
    s, mem, sub = app.store, app.memories, args.sub
    warn = ("Note: migration backups and earlier exports may still contain purged data. "
            "Delete files in the backups folder if you need them gone too.")
    if sub == "memory":
        shared = mem.shared_evidence_preview(args.ids)
        if shared and not args.with_shared_evidence:
            print(f"{shared} evidence rows are shared with other records and will be kept "
                  "(use --with-shared-evidence to purge them too).", file=sys.stderr)
        _confirm(f"purge {len(args.ids)} items", args.confirm)
        out = mem.purge(args.ids, args.with_shared_evidence)
    elif sub == "deleted":
        sql = "SELECT id FROM memories WHERE status='deleted'" + (" AND deleted_at < ?" if args.before else "")
        ids = [r[0] for r in s.q(sql, (args.before,) if args.before else ())]
        if not ids:
            return {"purged": 0}
        _confirm(f"purge {len(ids)} items", args.confirm)
        out = mem.purge(ids)
    elif sub == "entity":
        _confirm("purge 1 items", args.confirm)
        out = app.graph.purge(args.id, args.cascade, args.include_merged, args.strip_aliases)
    elif sub == "evidence":
        linked = sum(s.one("SELECT count(*) FROM evidence_links WHERE evidence_id=?", (e,))[0] for e in args.ids)
        print(f"{linked} records will lose this provenance (links remain, pointing to a purged tombstone).",
              file=sys.stderr)
        _confirm(f"purge {len(args.ids)} items", args.confirm)
        with s.write() as c:
            for eid in args.ids:
                if not c.execute("SELECT 1 FROM evidence WHERE id=?", (eid,)).fetchone():
                    raise LalLiteError("NOT_FOUND", f"no evidence {eid}")
                ev.purge_evidence_row(c, eid, s.clock.now())
            s.audit("cli", "purge.evidence", count=len(args.ids), ids=args.ids)
        out = {"purged": len(args.ids)}
    else:
        print("This permanently deletes every memory, entity, project and evidence record.", file=sys.stderr)
        _confirm("purge everything", args.confirm)
        out = purge_all(s, observer_running=app.observer_status()["running"],
                        include_permissions=args.include_permissions)
    print(warn, file=sys.stderr)
    return out


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = run(args)
    except LalLiteError as exc:
        _print({"ok": False, "error": exc.to_dict()})
        return 1
    if result is not None:
        _print(result)
    return 0
