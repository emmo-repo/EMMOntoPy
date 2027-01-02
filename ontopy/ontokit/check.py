"""Module for the ontokit check sub-command."""

from pathlib import Path

from ontopy.ontokit.config import read_config

# Locations searched for the emmocheck configuration file, relative to
# the repository root.
EMMOCHECK_CONFIG_FILES = (
    ".github/emmocheck_conf.yml",
    ".gitlab/emmocheck_conf.yml",
    "emmocheck_conf.yml",
)


def check_arguments(subparsers):
    """Define arguments for the check sub-command."""
    parser = subparsers.add_parser(
        "check",
        help=(
            "Check the ontology `{ONTOLOGY_NAME}.ttl` against the EMMO "
            "conventions with emmocheck."
        ),
    )
    parser.set_defaults(subcommand=check_subcommand)
    parser.add_argument(
        "root",
        metavar="PATH",
        nargs="?",
        default=".",
        help="Root folder of the ontology repository [.]",
    )
    parser.add_argument(
        "--configfile",
        "-c",
        metavar="FILE",
        help=(
            "emmocheck configuration file.  By default the first existing of "
            + ", ".join(EMMOCHECK_CONFIG_FILES)
            + " in the repository root is used."
        ),
    )
    parser.add_argument(
        "--check-imported",
        "-i",
        action="store_true",
        help="Also check imported ontologies.",
    )
    parser.add_argument(
        "--skip",
        "-s",
        metavar="PATTERN",
        action="append",
        default=[],
        help=(
            "Shell pattern matching tests to skip.  May be provided multiple "
            "times."
        ),
    )
    parser.add_argument(
        "--enable",
        "-e",
        metavar="PATTERN",
        action="append",
        default=[],
        help=(
            "Shell pattern matching tests to enable.  May be provided "
            "multiple times."
        ),
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Show the result of each test.",
    )


def find_emmocheck_config(root):
    """Return path to the emmocheck configuration file in `root`, or None."""
    for name in EMMOCHECK_CONFIG_FILES:
        path = Path(root) / name
        if path.exists():
            return path
    return None


def check_subcommand(args):
    """Implements the check sub-command.  Returns the exit status."""
    # pylint: disable=import-outside-toplevel
    from emmopy.emmocheck import main as emmocheck_main

    root = Path(args.root).resolve()
    config = read_config(root, required=("ONTOLOGY_NAME",))
    ttlfile = root / f"{config['ONTOLOGY_NAME']}.ttl"
    if not ttlfile.exists():
        raise FileNotFoundError(f"Missing ontology file: {ttlfile}")

    configfile = args.configfile or find_emmocheck_config(root)

    argv = []
    if configfile:
        argv.append(f"--configfile={configfile}")
    if args.check_imported:
        argv.append("--check-imported")
    if args.verbose:
        argv.append("--verbose")
    argv.extend(f"--skip={pattern}" for pattern in args.skip)
    argv.extend(f"--enable={pattern}" for pattern in args.enable)
    argv.append(str(ttlfile))

    print(f"Running: emmocheck {' '.join(argv)}")
    return emmocheck_main(argv)
