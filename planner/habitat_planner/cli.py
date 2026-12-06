"""Command line:  habitat-plan build plan.json --out package/   |   habitat-plan publish package/ --server URL --email E"""

from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

from .builder import Plan, build
from .package import NotReady, write_package
from .publish import PublishError, publish_package
from .readiness import check


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="habitat-plan", description="HABITAT Insights Planning Engine")
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build", help="generate plots, run readiness checks and write a project package")
    b.add_argument("plan", type=Path, help="plan configuration (JSON)")
    b.add_argument("--out", type=Path, required=True, help="folder for the project package")
    b.add_argument("--check-only", action="store_true", help="run the checks without writing the package")
    p = sub.add_parser("publish", help="publish a project package to a server")
    p.add_argument("package", type=Path)
    p.add_argument("--server", required=True, help="e.g. http://192.168.1.20:8000")
    p.add_argument("--email", required=True)
    args = parser.parse_args(argv)

    if args.command == "build":
        try:
            bundle = build(Plan.from_config(args.plan))
        except (ValueError, OSError, KeyError) as exc:
            print(f"Cannot build the project: {exc}", file=sys.stderr)
            return 2
        readiness = check(bundle)
        print("\n".join(readiness.lines()))
        print("\n".join(bundle.design_notes))
        if args.check_only:
            return 0 if readiness.ready else 1
        try:
            out = write_package(bundle, readiness, args.out)
        except NotReady:
            print("\nNot ready: fix the errors above, then build again.", file=sys.stderr)
            return 1
        print(f"\nProject package written to {out}")
        return 0

    password = getpass.getpass(f"Password for {args.email}: ")
    try:
        result = publish_package(args.package, args.server, args.email, password)
    except (PublishError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f"Published {result['project_id']} version {result['version']} ({result['plots_added']} new plots)")
    for w in result.get("warnings", []):
        print(f"WARNING {w}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
