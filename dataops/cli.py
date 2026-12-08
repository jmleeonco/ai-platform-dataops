"""Command line: python -m dataops <command> ...

  plan DIR --dataset dataset.json [--group-by dir|file] [--modality CT|MR]   inventory + plan (new run)
  validate RUN                       re-validate plan.json after an edit (bumps the revision when it changed)
  prepare RUN                        freeze artifacts (copy DICOM / convert NIfTI, hash, manifest)
  verify RUN                         re-hash artifacts
  echo                               C-ECHO the configured LOCAL SCP (default OS_LJM@10.101.1.107:4001)
  send-local RUN [--dry-run]         C-STORE the frozen artifacts to the configured LOCAL SCP
  register RUN                       write the run's records to the management DB
  ingest DIR --dataset ... [--send-local] [--register]   plan + prepare (+ send + register) in one go
  runs | show RUN                    list runs / print a run summary
  db-migrate | db-status             apply / show schema migrations (management DB and pseudonym map DB)
  deid-map-save RUN|all              write original <-> pseudonym of pseudonymised runs to the map DB
  serve                              local HTML app (default http://127.0.0.1:8096)
  worker [--once]                    run queued browser jobs (analyze / pilot / publish)
  analyze DIR [--wait]               agent analysis -> report + plan (queued as a job; --wait runs it here)
  pilot RUN                          freeze the plan's pilot subjects and send them to the LOCAL SCP
  approve RUN --by NAME --confirm DATASET_NAME   record approval after a fully received pilot
  publish RUN [--dry-run]            approved run: full freeze -> Central SCP -> DB (needs DATAOPS_CENTRAL_*)
  purge RUN [--yes]                  delete the run's image files on this host, keep its record (§78.6)
  catalog-import XLSX [--sheet latest] [--dry-run]   import the audited dataset list into the catalogue (§78.7)
  catalog-scan [--sizes --budget S --max-rate N]     list the NAS roots (read only) and recompute availability;
                                     --sizes walks matched folders for file count / size (off-hours, throttled)
  catalog-report                     counts per availability / commercial use, list-vs-scan differences
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import db as dbmod
from .config import load_settings
from .inventory import inventory
from .legacy import sender
from .local_send import destination, send_local
from .plan import build_plan, validate_plan
from .prepare import prepare, verify_artifacts
from .runs import Run, RunError, list_runs, new_run_id


def _names_cmd(args, settings) -> int:
    """name-register / names (policy v1.0, §136). A name a dataset already carries in Central is never replaced."""
    from . import db as dbmod
    from . import naming
    with dbmod.connection(settings.db) as conn:
        if args.cmd == "names":
            _print(naming.all_names(conn))
            return 0
        meta = {f: getattr(args, f) for f in naming.META_FIELDS if f != "source" and getattr(args, f, None)}
        dataset_uuid = input_root = None
        case_ids = {}
        if args.run:
            run = Run(settings.runs_dir, args.run)
            plan = run.load("plan.json") or {}
            dataset_uuid, input_root = run.meta["dataset_uuid"], run.meta["input_root"]
            if (plan.get("dataset") or {}).get("dataset_name") not in (None, args.name):
                raise RunError(f"run {run.id}의 plan 데이터셋명이 {plan['dataset']['dataset_name']!r} 입니다")
            case_ids = plan.get("case_ids") or {}
        held = [n for n in naming.all_names(conn) if naming.key(n["name"]) != naming.key(args.name)
                and ((args.entry and n.get("catalog_entry_id") == args.entry)
                     or (dataset_uuid and n.get("dataset_uuid") == dataset_uuid))]
        if held:
            raise RunError(f"이 데이터셋은 이미 {held[0]['name']!r} 로 등록되어 있습니다 (이름은 하나; Central 전송 뒤에는 못 바꿈)")
        row = naming.register(conn, args.name, title=args.title, source=args.source, aliases=args.alias,
                              catalog_entry_id=args.entry, dataset_uuid=dataset_uuid, input_root=input_root,
                              by=args.by, note=args.note, **meta)
        if case_ids:
            naming.record_case_ids(conn, args.name, case_ids, args.run)
        _print({**row, "case_ids_recorded": len(case_ids)})
    return 0


def _print(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def cmd_plan(args, settings) -> Run:
    dataset = json.loads(Path(args.dataset).read_text(encoding="utf-8-sig"))
    root = Path(args.dir).resolve()
    inv = inventory(root)
    run_id = new_run_id()
    options = {"nifti_group_by": args.group_by, "modality_override": args.modality}
    plan = build_plan(inv, dataset, run_id, options)
    run = Run.create(settings.runs_dir, plan["dataset"]["dataset_uuid"], str(root), run_id)
    run.save("inventory.json", inv)
    _, errors = validate_plan(plan, inv)
    meta = run.store_plan(plan, errors, "planned")
    active = [s for s in plan["series"] if not s.get("excluded")]
    print(f"run {run.id}: {meta['status']} (revision {meta['revision']})")
    print(f"  files {inv['counts']}, skipped dirs {inv['skipped_dirs']}")
    print(f"  subjects {len(plan['subjects'])}, studies {len(plan['studies'])}, series {len(active)}, "
          f"skipped files {len(plan['skipped'])}")
    for e in errors:
        print(f"  ! {e}")
    print(f"  plan: {run.path('plan.json')}")
    return run


def cmd_validate(args, settings):
    run = Run(settings.runs_dir, args.run)
    with run.lock():
        plan, errors = validate_plan(run.load("plan.json"), run.load("inventory.json"))
        meta = run.store_plan(plan, errors, "revalidated")
    print(f"run {run.id}: {meta['status']} (revision {meta['revision']})")
    for e in errors:
        print(f"  ! {e}")
    return 1 if errors else 0


def cmd_register(args, settings):
    if not settings.db_configured:
        raise RunError("DB 설정 없음 (~/.config/ai-platform-dataops/env 또는 DATAOPS_DB_* 환경변수)")
    run = Run(settings.runs_dir, args.run)
    with run.lock(), dbmod.connection(settings.db) as conn:
        status = dbmod.migration_status(conn)
        if status["pending"] or status["changed"]:
            raise RunError(f"DB schema가 최신이 아닙니다 ({status}) — `python -m dataops db-migrate` 먼저")
        if settings.deid_map_configured:
            with dbmod.connection(settings.deid_map_db) as map_conn:
                stats = dbmod.register_run(conn, run, map_conn)
        else:
            stats = dbmod.register_run(conn, run)
    _print({"run": run.id, "registered": stats})


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m dataops", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("plan", "ingest"):
        sp = sub.add_parser(name)
        sp.add_argument("dir")
        sp.add_argument("--dataset", required=True, help="dataset metadata JSON (see examples/dataset.json)")
        sp.add_argument("--group-by", choices=["dir", "file"], default="dir", help="NIfTI subject grouping")
        sp.add_argument("--modality", choices=["CT", "MR"], help="force NIfTI modality (recorded as plan option)")
        if name == "ingest":
            sp.add_argument("--send-local", action="store_true")
            sp.add_argument("--register", action="store_true")
    for name in ("validate", "prepare", "verify", "register", "show"):
        sub.add_parser(name).add_argument("run")
    sl = sub.add_parser("send-local")
    sl.add_argument("run")
    sl.add_argument("--dry-run", action="store_true")
    sub.add_parser("echo")
    sub.add_parser("runs")
    sub.add_parser("db-migrate")
    sub.add_parser("db-status")
    sub.add_parser("deid-map-save").add_argument("run", help="run id, or all")
    sub.add_parser("import-legacy", help="copy the existing DB's LAB datasets and enc maps (values only)") \
        .add_argument("--dry-run", action="store_true")
    dp = sub.add_parser("import-deploy", help="register /mnt/deploy/data training bundles (files, DB, Central C-FIND)")
    dp.add_argument("--dry-run", action="store_true")
    dp.add_argument("--rescan", action="store_true", help="read the bundle folders again instead of the cache")
    wk = sub.add_parser("worker")
    wk.add_argument("--once", action="store_true")
    an = sub.add_parser("analyze")
    an.add_argument("dir")
    an.add_argument("--wait", action="store_true")
    sub.add_parser("pilot").add_argument("run")
    ap = sub.add_parser("approve")
    ap.add_argument("run")
    ap.add_argument("--by", required=True)
    ap.add_argument("--confirm", required=True)
    ap.add_argument("--note", default="")
    pb = sub.add_parser("publish")
    pb.add_argument("run")
    pb.add_argument("--dry-run", action="store_true")
    pg = sub.add_parser("purge", help="delete a run's image files on this host (metadata kept)")
    pg.add_argument("run")
    pg.add_argument("--yes", action="store_true", help="do not ask")
    pg.add_argument("--by", default="cli")
    pg.add_argument("--reason", default="manual (cli)")
    pv_ = sub.add_parser("previews", help="샘플 보기 cache (§102): size; --purge deletes every preview")
    pv_.add_argument("--purge", action="store_true")
    sv = sub.add_parser("serve")
    sv.add_argument("--host")
    sv.add_argument("--port", type=int)
    pc = sub.add_parser("prefix-check", help="check a PatientID prefix against the company naming rule")
    pc.add_argument("prefix")
    pc.add_argument("--commercial", choices=["Y", "N", "U"], default="U")
    ci = sub.add_parser("catalog-import", help="import the audited dataset list (xlsx) into the catalogue")
    ci.add_argument("xlsx")
    ci.add_argument("--sheet", default="latest")
    ci.add_argument("--dry-run", action="store_true")
    ci.add_argument("--no-scan", action="store_true", help="do not list the NAS roots afterwards")
    ci.add_argument("--by", default="cli")
    cs = sub.add_parser("catalog-scan", help="list the NAS roots (read only); --sizes: file count / size walk")
    cs.add_argument("--sizes", action="store_true")
    cs.add_argument("--budget", type=int, default=3 * 3600, help="seconds the size walk may take (default 3 h)")
    cs.add_argument("--max-rate", type=float, default=1000.0, help="directory entries per second (default 1000)")
    cs.add_argument("--by", default="cli")
    sub.add_parser("catalog-report", help="catalogue counts and list-vs-scan differences")
    nc = sub.add_parser("name-check", help="check a dataset name against the naming policy v1.1 (§136, §136.1)")
    nc.add_argument("name")
    nr = sub.add_parser("name-register", help="register a dataset name (policy v1.0) with its facts and aliases")
    nr.add_argument("name")
    nr.add_argument("--title", required=True, help="the dataset's full title (header (0012,0021))")
    nr.add_argument("--source", required=True, help="provider or repository, e.g. TCIA (header (0012,0010))")
    nr.add_argument("--alias", action="append", default=[], help="another name for the search (repeatable)")
    nr.add_argument("--entry", type=int, help="the catalogue entry id it names")
    nr.add_argument("--run", help="an intake run of this dataset: links its dataset and keeps its case-ID map")
    for f in ("institution", "country", "licence", "commercial-use", "disclosure", "real-synthetic", "role", "region",
              "modality"):
        nr.add_argument(f"--{f}")
    nr.add_argument("--note", default="")
    nr.add_argument("--by", default="cli")
    sub.add_parser("names", help="list the registered dataset names")
    rs = sub.add_parser("roi-stats", help="A-DO-ROIQ: compute the automatic ROI numbers of a dataset (reads files only)")
    rs.add_argument("dataset_uuid")
    args = p.parse_args(argv)
    if args.cmd == "name-check":              # format only; uniqueness is checked against the DB at registration
        from .naming import name_problems, origin_of, patient_id
        problems = name_problems(args.name)
        print("\n".join(problems) if problems else f"ok: {origin_of(args.name)} data, PatientID = PatientName = "
              f"{patient_id(args.name, '<original case ID>')}")
        return 1 if problems else 0
    if args.cmd == "prefix-check":            # needs no settings or DB
        from .plan import prefix_problems
        problems = prefix_problems(args.prefix, args.commercial)
        print("\n".join(problems) if problems else f"ok: PatientID = PatientName = {args.prefix}_<case ID>")
        return 1 if problems else 0
    settings = load_settings()
    try:
        if args.cmd in ("name-register", "names"):
            return _names_cmd(args, settings)
        if args.cmd in ("plan", "ingest"):
            run = cmd_plan(args, settings)
            if args.cmd == "ingest":
                if run.meta["status"] != "PLANNED":
                    print("plan에 해결할 항목이 있어 중단합니다 (plan.json 수정 후 validate → prepare).")
                    return 1
                m = prepare(run)
                print(f"prepared {len(m['instances'])} instances, manifest {m['manifest_sha256'][:16]}…")
                if args.send_local:
                    _print(send_local(run, settings.local_scp))
                if args.register:
                    cmd_register(argparse.Namespace(run=run.id), settings)
        elif args.cmd == "validate":
            return cmd_validate(args, settings)
        elif args.cmd == "prepare":
            m = prepare(Run(settings.runs_dir, args.run))
            print(f"prepared {len(m['instances'])} instances, manifest {m['manifest_sha256']}")
        elif args.cmd == "verify":
            problems = verify_artifacts(Run(settings.runs_dir, args.run))
            print("artifacts intact" if not problems else "\n".join(problems))
            return 1 if problems else 0
        elif args.cmd == "echo":
            ok, msg = sender.echo(destination(settings.local_scp))
            print(f"{settings.local_scp.key}: {msg}")
            return 0 if ok else 1
        elif args.cmd == "send-local":
            _print(send_local(Run(settings.runs_dir, args.run), settings.local_scp, dry_run=args.dry_run))
        elif args.cmd == "register":
            cmd_register(args, settings)
        elif args.cmd == "runs":
            from .retention import footprint, mb
            total = 0
            for m in list_runs(settings.runs_dir):
                fp = footprint(settings.runs_dir / m["run_id"])
                total += fp["bytes"]
                img = f"images {mb(fp['bytes'])} ({fp['files']} files)" if fp["files"] else \
                    ("images purged" if m.get("images_purged") else "no images")
                print(f"{m['run_id']}  {m['status'] or '-':14} rev {m['revision']}  {img:32} {m.get('dataset_name') or ''}")
            print(f"local image footprint: {mb(total)}")
        elif args.cmd == "previews":
            from . import preview
            from .retention import mb
            u = preview.usage(settings.preview_dir)
            print(f"{settings.preview_dir}: {u['datasets']} datasets, {mb(u['bytes'])} "
                  f"(cap {mb(settings.preview_cap_bytes)})")
            if args.purge:
                print(f"purged {preview.purge(settings.preview_dir)} datasets")
        elif args.cmd == "purge":
            from .retention import footprint, mb, purge_images
            run = Run(settings.runs_dir, args.run)
            fp = footprint(run.dir)
            print(f"{run.id} ({run.meta['status']}): {fp['files']} image files, {mb(fp['bytes'])}")
            if fp["files"] and not args.yes:
                if not sys.stdin.isatty():
                    raise RunError("확인 없이 지우지 않습니다 — --yes")
                if input("delete them? [y/N] ").strip().lower() != "y":
                    print("kept")
                    return 1
            _print(purge_images(run, args.reason, args.by))
        elif args.cmd == "show":
            run = Run(settings.runs_dir, args.run)
            meta = run.meta
            meta.pop("events")
            _print({"run": meta, "plan_errors": run.load("plan_errors.json", []),
                    "registration": (run.load("registration.json") or {}).get("last")})
        elif args.cmd in ("db-migrate", "db-status"):
            if not settings.db_configured:
                raise RunError("DB 설정 없음")
            with dbmod.connection(settings.db) as conn:
                if args.cmd == "db-migrate":
                    print("applied:", dbmod.migrate(conn) or "nothing (up to date)")
                _print(dbmod.migration_status(conn) | {"counts": dbmod.table_counts(conn)})
            if settings.deid_map_configured:
                d = dbmod.DEIDMAP_MIGRATIONS_DIR
                with dbmod.connection(settings.deid_map_db) as conn:
                    if args.cmd == "db-migrate":
                        print("deid map applied:", dbmod.migrate(conn, d) or "nothing (up to date)")
                    _print({"deid_map_db": settings.deid_map_db["name"]} | dbmod.migration_status(conn, d)
                           | {"counts": dbmod.table_counts(conn, dbmod.DEID_TABLES)})
            else:
                print("deid map DB: not configured (DATAOPS_DEIDMAP_DB_USER / _PASSWORD)")
        elif args.cmd == "roi-stats":
            from . import roi_review
            if not settings.db_configured:
                raise RunError("DB 설정 없음")
            with dbmod.connection(settings.db) as conn:
                _print(roi_review.compute(settings, conn, args.dataset_uuid))
        elif args.cmd == "import-legacy":
            from .legacy_import import run_import
            if not settings.db_configured:
                raise RunError("DB 설정 없음")
            _print(run_import(settings, dry_run=args.dry_run))
        elif args.cmd == "import-deploy":
            from .deploy_import import run_import as run_deploy_import
            if not settings.db_configured:
                raise RunError("DB 설정 없음")
            _print(run_deploy_import(settings, rescan=args.rescan, dry_run=args.dry_run))
        elif args.cmd in ("catalog-import", "catalog-scan", "catalog-report"):
            from . import catalogue
            if not settings.db_configured:
                raise RunError("DB 설정 없음")
            with dbmod.connection(settings.db) as conn:
                if args.cmd == "catalog-import":
                    rep = catalogue.import_list(conn, Path(args.xlsx), args.sheet, by=args.by, dry_run=args.dry_run)
                    rep.pop("headers", None)
                    rep["changed"] = len(rep["changed"])
                    _print(rep)
                    if not args.dry_run and not args.no_scan:
                        _print({k: v for k, v in catalogue.scan(conn, by=args.by).items()
                                if k != "internal_entries_added"})
                elif args.cmd == "catalog-scan":
                    if args.sizes:
                        _print(catalogue.size_walk(conn, budget_s=args.budget, max_rate=args.max_rate, by=args.by))
                    else:
                        _print(catalogue.scan(conn, by=args.by))
                else:
                    _print(catalogue.summary(conn))
        elif args.cmd == "deid-map-save":
            from .jobs import save_deid_map
            ids = [r["run_id"] for r in list_runs(settings.runs_dir)] if args.run == "all" else [args.run]
            for rid in ids:
                run = Run(settings.runs_dir, rid)
                with run.lock():
                    stats = save_deid_map(settings, run, print)
                if stats is not None:
                    _print({"run": rid, "deid_map": stats})
        elif args.cmd == "worker":
            from .jobs import worker
            worker(settings, once=args.once)
        elif args.cmd == "analyze":
            from .jobs import run_job, start_analysis
            run, job = start_analysis(settings, str(Path(args.dir).resolve()), "cli")
            print(f"run {run.id}, job {job['id']}")
            if args.wait:
                job = run_job(settings, job)
                print(job["status"], job.get("error") or job.get("result"))
                return 0 if job["status"] == "done" else 1
        elif args.cmd == "pilot":
            run = Run(settings.runs_dir, args.run)
            m = prepare(run, "pilot", print)
            print(f"pilot frozen: {len(m['instances'])} instances")
            _print(send_local(run, settings.local_scp, scope="pilot"))
        elif args.cmd == "approve":
            from .publish import approve
            _print(approve(Run(settings.runs_dir, args.run), args.by, args.confirm, args.note))
        elif args.cmd == "publish":
            from .publish import publish_central
            from .publish import central_ready
            ok, why = central_ready(settings.central)
            if not ok:
                raise RunError(why)
            run = Run(settings.runs_dir, args.run)
            if run.meta["status"] == "APPROVED" and not args.dry_run:
                m = prepare(run, "full", print)
                print(f"full freeze: {len(m['instances'])} instances")
            _print(publish_central(run, settings, dry_run=args.dry_run))
            if not args.dry_run and settings.db_configured:
                cmd_register(argparse.Namespace(run=run.id), settings)
                from .retention import purge_if_final
                purge_if_final(run, print)
        elif args.cmd == "serve":
            import uvicorn
            from .web.app import create_app
            uvicorn.run(create_app(settings, warm_views=True), host=args.host or settings.bind_host,
                        port=args.port or settings.port, log_level="info")
    except (RunError, dbmod.DbError, ValueError) as e:
        print(f"오류: {e}", file=sys.stderr)
        return 2
    return 0
