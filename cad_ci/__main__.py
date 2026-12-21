"""Compare CAD, test engineering requirements, or publish from a trusted workflow."""
import argparse
from pathlib import Path

from .publish import main as publish
from .review import run


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    compare = commands.add_parser("compare", help="compare two bundle directories")
    compare.add_argument("base", type=Path)
    compare.add_argument("head", type=Path)
    compare.add_argument("output", type=Path)
    compare.add_argument("--cli", help="path of a local SolidCraft executable; screenshot the saved native documents instead of drawing the GLB")
    compare.add_argument("--base-commit")
    compare.add_argument("--head-commit")
    compare.add_argument("--title", default="CAD")
    commands.add_parser("publish", help="post the validated review from a workflow_run on the default branch")
    test = commands.add_parser("test", help="check a bundle against independent gap requirements")
    test.add_argument("bundle", type=Path)
    test.add_argument("requirements", type=Path)
    test.add_argument("--json", action="store_true", help="emit a machine-readable report")
    inspect = commands.add_parser("impact", help="compare three source snapshots without building CAD")
    for role in ("ancestor", "base", "head"):
        inspect.add_argument(role, type=Path)
    args = parser.parse_args(argv)
    if args.command == "test":
        from .checks import pretty
        from .engineering import describe, test_bundle
        try:
            report = test_bundle(args.bundle, args.requirements)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError, OSError, OverflowError) as exc:
            parser.error(str(exc))
        print(pretty(report) if args.json else describe(report), end="")
        if report["blocking"]:
            raise SystemExit(1)
        return
    if args.command == "impact":
        from .checks import Invalid, pretty, read
        from .impact import impact
        try:
            print(pretty(impact(read(args.ancestor), read(args.base), read(args.head))), end="")
        except (Invalid, OSError) as exc:
            parser.error(str(exc))
        return
    if args.command == "publish":
        publish()
        return
    run(args.base, args.head, args.cli, args.output, base_commit=args.base_commit,
        head_commit=args.head_commit, title=args.title)


if __name__ == "__main__":
    main()
