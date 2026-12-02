"""Command-line entry points; cases contain data, never executable building code."""
import argparse
import json

from .evidence import ingest_photos


def main():
    parser = argparse.ArgumentParser(prog="photo-survey")
    commands = parser.add_subparsers(dest="command", required=True)
    intake = commands.add_parser("ingest")
    intake.add_argument("--case", required=True)
    intake.add_argument("--max-dimension", type=int, default=2400)
    intake.add_argument("photos", nargs="+")
    sfm = commands.add_parser("reconstruct")
    sfm.add_argument("--case", required=True)
    sfm.add_argument("--features", type=int, default=16000)
    sfm.add_argument("--threads", type=int, default=6)
    address = commands.add_parser("search-address")
    address.add_argument("query")
    address.add_argument("--out", required=True)
    maps = commands.add_parser("fetch-map")
    maps.add_argument("--case", required=True)
    maps.add_argument("--latitude", type=float, required=True)
    maps.add_argument("--longitude", type=float, required=True)
    maps.add_argument("--radius", type=float, default=45)
    maps.add_argument("--no-heights", action="store_true")
    inspect = commands.add_parser("inspect-map")
    inspect.add_argument("--case", required=True)
    evaluate = commands.add_parser("evaluate")
    evaluate.add_argument("--case", required=True)
    evaluate.add_argument("--recipe")
    report = commands.add_parser("report")
    report.add_argument("--case", required=True)
    replay = commands.add_parser("bundle")
    replay.add_argument("--case", required=True)
    replay.add_argument("--out", required=True)
    verify = commands.add_parser("verify-replay")
    verify.add_argument("archive")
    verify.add_argument("--out")
    args = parser.parse_args()
    if args.command == "ingest":
        result = ingest_photos(args.photos, args.case, args.max_dimension)
        print(json.dumps(dict(photos=len(result["photos"]), signature=result["input_signature"])))
    elif args.command == "reconstruct":
        from .sfm import reconstruct
        result = reconstruct(args.case, args.features, args.threads)
        print(json.dumps({"components": [{k:v for k,v in c.items() if k not in ("cameras",)} for c in result["components"]],
                          "unregistered": result["unregistered_images"]}, indent=2))
    elif args.command == "search-address":
        from .geodata import search_address
        print(json.dumps(search_address(args.query, args.out), ensure_ascii=False, indent=2))
    elif args.command == "fetch-map":
        from .geodata import fetch_snapshot
        result = fetch_snapshot(args.case, args.latitude, args.longitude, args.radius, not args.no_heights)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.command == "inspect-map":
        from .geodata import inspect_snapshot
        print(json.dumps(inspect_snapshot(args.case), ensure_ascii=False, indent=2))
    elif args.command == "evaluate":
        from .survey import evaluate
        result = evaluate(args.case, args.recipe)
        print(json.dumps(dict(signature=result["signature"], scenarios=[dict(id=s["id"],status=s["status"],
            checks=s["checks"], views={k:v["segments_m"] for k,v in s["views"].items()}) for s in result["scenarios"]]),
                         ensure_ascii=False, indent=2))
    elif args.command == "report":
        from .report import build_report
        print(build_report(args.case))
    elif args.command == "bundle":
        from .replay import export_replay
        print(json.dumps(export_replay(args.case,args.out),indent=2))
    elif args.command == "verify-replay":
        from .replay import verify_replay
        print(json.dumps(verify_replay(args.archive,args.out),indent=2))


if __name__ == "__main__":
    main()
