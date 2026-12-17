"""Compare source snapshots or CAD bundles, or publish from a trusted workflow."""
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
    inspect = commands.add_parser("impact", help="compare three source snapshots without building CAD")
    for role in ("ancestor", "base", "head"):
        inspect.add_argument(role, type=Path)
    args = parser.parse_args(argv)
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
