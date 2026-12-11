"""Module for the ontokit bumpversion sub-command.

Bump the version number of an ontology stored in a repository.

The version number of an EMMO-based ontology appears in several places:

* the `owl:versionIRI` of the ontology and its modules, e.g.
  `<https://w3id.org/emmo/domain/animal/0.1.0/vertebrates>`,
* the `owl:versionInfo` annotation, e.g. `"0.1.0"`,
* the `owl:imports` between the modules of the ontology,
* the `owl:priorVersion` annotation,
* the `catalog-v001.xml` files mapping the IRIs to local files.

The `bump_version()` function updates all of these in the Turtle files and
catalog files in the repository.

Only IRIs starting with one of the base IRIs of the ontology are changed.
The base IRIs are inferred from the `owl:versionIRI` annotations (or given
explicitly). Hence, imports of other ontologies are left unchanged, even
if they happen to have the same version number.
"""

import os
import re
import subprocess  # nosec
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from typing import Iterable, List, Optional, Set, Union

# Directories to skip when looking for files.  Hidden directories (like
# .git and .github) are always skipped.
EXCLUDE_DIRS = {"build", "dist", "public", "site", "venv", "node_modules"}

# Names of catalog files to update, in addition to all Turtle files.
CATALOG_FILES = {"catalog-v001.xml"}

VERSIONINFO_RE = re.compile(r"""(?:owl:|owl#)versionInfo>?\s+"([^"]+)\"""")
VERSIONIRI_RE = re.compile(r"(?:owl:|owl#)versionIRI>?\s+<([^>]+)>")
PRIORVERSION_RE = re.compile(r"(?:owl:|owl#)priorVersion\b")

# Characters that may follow a version number in an IRI.
_IRI_END = r"""(?=[/#>"'\s]|$)"""


def bumpversion_arguments(subparsers):
    """Define arguments for the bumpversion sub-command."""
    parser = subparsers.add_parser(
        "bumpversion",
        help="Bump the version number of the ontology in a repository.",
        description=(
            "Bump the version number of the ontology in a repository. "
            "Updates version IRIs, owl:versionInfo, owl:priorVersion and "
            "imports of the ontology modules in all Turtle files and in "
            "catalog-v001.xml files."
        ),
    )
    parser.set_defaults(subcommand=bumpversion_subcommand)
    parser.add_argument(
        "new_version",
        metavar="NEW_VERSION",
        help="The new version number.",
    )
    parser.add_argument(
        "--old-version",
        "-o",
        metavar="VERSION",
        help=(
            "The current version number.  By default it is inferred from "
            "owl:versionInfo in the Turtle files."
        ),
    )
    parser.add_argument(
        "--root",
        "-r",
        metavar="PATH",
        help=(
            "Root directory of the repository.  Default is the root of the "
            "git repository of the current directory, or the current "
            "directory if it is not in a git repository."
        ),
    )
    parser.add_argument(
        "--iri",
        "-i",
        metavar="IRI",
        action="append",
        default=[],
        help=(
            "Base IRI of the ontology, i.e. the part of the version IRI "
            "before the version number.  Only IRIs starting with a base "
            "IRI are updated.  May be given multiple times.  By default it "
            "is inferred from owl:versionIRI in the Turtle files."
        ),
    )
    parser.add_argument(
        "--dry-run",
        "-n",
        action="store_true",
        help="Only show which files would be changed.",
    )


def bumpversion_subcommand(args):
    """Implements the bumpversion sub-command."""
    bump_version(
        new_version=args.new_version,
        old_version=args.old_version,
        root=args.root,
        base_iris=args.iri,
        dry_run=args.dry_run,
    )


def get_rootdir(path: "Union[str, Path]" = ".") -> Path:
    """Return the root directory of the git repository containing `path`.

    If `path` is not in a git repository, `path` is returned.
    """
    try:
        output = subprocess.check_output(  # nosec
            ["git", "rev-parse", "--show-toplevel"],
            cwd=path,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.CalledProcessError):
        return Path(path).resolve()
    return Path(output.decode().rstrip())


def find_files(root: "Union[str, Path]") -> "List[Path]":
    """Return a sorted list of Turtle and catalog files under `root`.

    Hidden directories and directories in `EXCLUDE_DIRS` are skipped.
    """
    files = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d
            for d in dirnames
            if not d.startswith(".") and d not in EXCLUDE_DIRS
        )
        for fname in sorted(filenames):
            if fname.endswith(".ttl") or fname in CATALOG_FILES:
                files.append(Path(dirpath) / fname)
    return files


def _read(filename: "Union[str, Path]") -> str:
    """Return the content of `filename`, keeping its line endings."""
    with open(filename, "rt", encoding="utf-8", newline="") as f:
        return f.read()


def get_version(filename: "Union[str, Path]") -> "Optional[str]":
    """Return the version number in `owl:versionInfo` of `filename`.

    Returns None if `filename` has no `owl:versionInfo`.
    """
    match = VERSIONINFO_RE.search(_read(filename))
    return match.group(1) if match else None


def get_base_iris(
    files: "Iterable[Union[str, Path]]", version: str
) -> "Set[str]":
    """Return the base IRIs of the version IRIs in `files`.

    The base IRI is the part of the version IRI before `version`, e.g.
    the base IRI of `https://w3id.org/emmo/domain/animal/0.1.0/vertebrates`
    is `https://w3id.org/emmo/domain/animal` if `version` is "0.1.0".
    Version IRIs not containing `version` are ignored.
    """
    regex = re.compile(f"^(.+?)/{re.escape(version)}(?=[/#]|$)")
    bases = set()
    for filename in files:
        for iri in VERSIONIRI_RE.findall(_read(filename)):
            if match := regex.match(iri):
                bases.add(match.group(1))
    return bases


def _summarise(items: "List[str]", maxitems: int = 3) -> str:
    """Return a comma-separated string of at most `maxitems` items."""
    if len(items) <= maxitems:
        return ", ".join(items)
    return f"{', '.join(items[:maxitems])} and {len(items) - maxitems} more"


def infer_version(files: "Iterable[Union[str, Path]]") -> str:
    """Return the version number given by `owl:versionInfo` in `files`.

    Raises ValueError if no version number is found, or if the files
    give different version numbers.
    """
    versions = {}
    for filename in files:
        if version := get_version(filename):
            versions.setdefault(version, []).append(Path(filename).name)
    if not versions:
        raise ValueError(
            "Cannot infer the current version: no owl:versionInfo found.  "
            "Please give it with --old-version."
        )
    if len(versions) > 1:
        found = "; ".join(
            f"{version!r} in {_summarise(fnames)}"
            for version, fnames in sorted(versions.items())
        )
        raise ValueError(
            f"Cannot infer the current version, since owl:versionInfo "
            f"differs between files: {found}.  "
            f"Please give it with --old-version."
        )
    return versions.popitem()[0]


def bump_text(
    text: str,
    new_version: str,
    old_version: str,
    base_iris: "Iterable[str]",
) -> str:
    """Return `text` with the version bumped from `old_version` to
    `new_version`.

    Arguments:
        text: Content of a Turtle or catalog file.
        new_version: The new version number.
        old_version: The current version number.
        base_iris: Base IRIs of the ontology.  Only IRIs starting with a
            base IRI followed by `/old_version` are changed.

    The following is changed:

    * IRIs `<base>/<old_version>...` become `<base>/<new_version>...`.

    If `text` has an `owl:versionIRI` of the form `<base>/<old_version>...`,
    i.e. it is a module of the ontology, also:

    * `owl:versionInfo "<old_version>"` becomes
      `owl:versionInfo "<new_version>"`.
    * `owl:priorVersion` is set to `old_version`, both if it is given as
      a literal or as an IRI starting with a base IRI.  It must be on the
      same line as its value.
    """
    bases = "|".join(
        re.escape(base) for base in sorted(base_iris, key=len, reverse=True)
    )
    iri_re = re.compile(f"({bases})/{re.escape(old_version)}{_IRI_END}")
    prior_iri_re = re.compile(f"({bases})/[^/#<>\"'\\s]+{_IRI_END}")
    old_literal = f'"{old_version}"'
    is_module = bool(bases) and any(
        iri_re.match(iri) for iri in VERSIONIRI_RE.findall(text)
    )

    lines = []
    for line in text.splitlines(keepends=True):
        if is_module and PRIORVERSION_RE.search(line):
            line = re.sub(r'"[^"]*"', f'"{old_version}"', line)
            line = prior_iri_re.sub(rf"\1/{old_version}", line)
        else:
            if bases:
                line = iri_re.sub(rf"\1/{new_version}", line)
            if is_module and VERSIONINFO_RE.search(line):
                line = line.replace(old_literal, f'"{new_version}"')
        lines.append(line)
    return "".join(lines)


def bumpfile(
    filename: "Union[str, Path]",
    new_version: str,
    old_version: str,
    base_iris: "Iterable[str]",
    dry_run: bool = False,
) -> bool:
    """Bump the version number in `filename`.

    See `bump_text()` for the arguments and what is changed.
    If `dry_run` is true, `filename` is not written.

    Returns true if `filename` is (or would be) changed.
    """
    text = _read(filename)
    newtext = bump_text(text, new_version, old_version, base_iris)
    if newtext == text:
        return False
    if not dry_run:
        with open(filename, "wt", encoding="utf-8", newline="") as f:
            f.write(newtext)
    return True


def bump_version(
    new_version: str,
    old_version: "Optional[str]" = None,
    root: "Optional[Union[str, Path]]" = None,
    base_iris: "Optional[Iterable[str]]" = None,
    dry_run: bool = False,
) -> "List[Path]":
    """Bump the version number of the ontology in a repository.

    All Turtle files and catalog files under `root` are updated, except
    for files in hidden directories and in `EXCLUDE_DIRS`.  See
    `bump_text()` for what is changed.

    Arguments:
        new_version: The new version number.
        old_version: The current version number.  By default it is
            inferred from `owl:versionInfo` in the Turtle files.
        root: Root directory of the repository.  By default the root of
            the git repository of the current directory.
        base_iris: Base IRIs of the ontology, i.e. the part of the version
            IRIs before the version number.  By default they are inferred
            from `owl:versionIRI` in the Turtle files.
        dry_run: If true, no files are changed.

    Returns:
        List of files that are (or would be, with `dry_run`) changed.
    """
    root = get_rootdir() if root is None else Path(root)
    files = find_files(root)
    ttlfiles = [f for f in files if f.suffix == ".ttl"]

    if not old_version:
        old_version = infer_version(ttlfiles)
    if new_version == old_version:
        raise ValueError(f"The version is already {new_version}.")

    if not base_iris:
        base_iris = get_base_iris(ttlfiles, old_version)
    if not base_iris:
        raise ValueError(
            f"Cannot infer the base IRI of the ontology: no owl:versionIRI "
            f"contains version {old_version!r}.  Please give it with --iri."
        )

    prefix = "Would bump" if dry_run else "Bumping"
    print(f"{prefix} version {old_version} -> {new_version}")
    print(f"  base IRIs: {', '.join(sorted(base_iris))}")

    changed = []
    for filename in files:
        if bumpfile(filename, new_version, old_version, base_iris, dry_run):
            changed.append(filename)
            print(f"  {filename.relative_to(root)}")
    if not changed:
        print("  no files changed")
    return changed
