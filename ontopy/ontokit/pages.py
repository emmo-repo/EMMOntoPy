"""Module for the ontokit pages sub-command.

Without options, `ontokit pages` builds the content of the documentation
site in the `public/` folder: squashed and inferred ontologies,
documentation generated with `ontokit docs`, Widoco and `keywords`, as
well as a JSON-LD context.  Deploying `public/` is left to the CI system.

With `--init`, the GitHub Pages branch is initialised with the squashed
ontology and its dependencies.

With `--release`, the ontologies published on the GitHub Pages branch are
copied to `versions/VERSION/` on the same branch.

Both `--init` and `--release` work in a temporary git worktree, so they
neither change the current branch nor require a clean working tree.
"""

import os
import re
import shutil
import subprocess  # nosec
import tempfile
from argparse import Namespace
from contextlib import contextmanager
from pathlib import Path

from ontopy.ontokit.config import read_config

ROBOT_URL = (
    "https://github.com/ontodev/robot/releases/download/v1.9.6/robot.jar"
)
WIDOCO_URL = (
    "https://github.com/dgarijo/Widoco/releases/download/v1.4.25/"
    "widoco-1.4.25-jar-with-dependencies_JDK-17.jar"
)
EMMO_NAMESPACE = "emmo:https://w3id.org/emmo#"

# Build steps that can be skipped with --skip
SKIPPABLE_STEPS = ("inferred", "keywords", "widoco", "docs", "context")

# Branch names for which versioned documentation is published
VERSION_REGEX = r"^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$"


def pages_arguments(subparsers):
    """Define arguments for the pages sub-command."""
    parser = subparsers.add_parser(
        "pages",
        help=(
            "Build the documentation site for the ontology in public/.  "
            "With --init or --release, update the GitHub Pages branch "
            "instead."
        ),
    )
    parser.set_defaults(subcommand=pages_subcommand)
    parser.add_argument(
        "root",
        metavar="PATH",
        nargs="?",
        default=".",
        help="Root folder of the ontology repository [.]",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--release",
        action="store_true",
        help=(
            "Copy the ontologies published on the GitHub Pages branch to "
            "versions/VERSION/ on that branch and push it.  See --version."
        ),
    )
    mode.add_argument(
        "--init",
        action="store_true",
        help=(
            "Initialise the GitHub Pages branch with the squashed ontology "
            "and its dependencies (if they are not already there) and push "
            "it."
        ),
    )
    parser.add_argument(
        "--version",
        metavar="VERSION",
        default="",
        help=(
            "Version to publish with --release.  Defaults to the tag being "
            "built in CI (GITHUB_REF_NAME or CI_COMMIT_TAG) or the tag of "
            "the current commit.  A leading 'v' is removed."
        ),
    )
    parser.add_argument(
        "--skip",
        metavar="STEP",
        action="append",
        default=[],
        choices=SKIPPABLE_STEPS,
        help=(
            "Build step to skip.  May be given multiple times.  Choices: "
            + ", ".join(SKIPPABLE_STEPS)
            + "."
        ),
    )
    parser.add_argument(
        "--ref",
        metavar="BRANCH",
        help=(
            "Name of the branch being built.  If it is a version number, "
            "like 1.2.3, the documentation is also published under "
            "public/versions/BRANCH/.  Default: GITHUB_REF_NAME, "
            "CI_COMMIT_BRANCH or the current git branch."
        ),
    )
    parser.add_argument(
        "--ghpages-branch",
        default="gh-pages",
        metavar="NAME",
        help="Name of the GitHub Pages branch [gh-pages].",
    )
    parser.add_argument(
        "--remote",
        default="origin",
        metavar="REMOTE",
        help=(
            "Name or URL of the remote repository that the GitHub Pages "
            "branch is fetched from and pushed to [origin]."
        ),
    )


def pages_subcommand(args):
    """Implements the pages sub-command."""
    root = Path(args.root).resolve()
    if args.release:
        config = read_config(root, required=("ONTOLOGY_NAME",))
        release(
            root,
            config,
            version=args.version,
            branch=args.ghpages_branch,
            remote=args.remote,
        )
    elif args.init:
        config = read_config(root)
        init_ghpages(
            root, config, branch=args.ghpages_branch, remote=args.remote
        )
    else:
        config = read_config(root)
        ref = args.ref if args.ref is not None else _current_ref(root)
        build_pages(root, config, skip=args.skip, ref=ref)
    return 0


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------
@contextmanager
def _chdir(path):
    """Context manager temporarily changing the working directory."""
    cwd = os.getcwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(cwd)


def _run(cmd, **kwargs):
    """Print and run command `cmd`.  Raises an exception on failure."""
    cmd = [str(c) for c in cmd]
    print("+ " + " ".join(cmd), flush=True)
    return subprocess.run(cmd, check=True, **kwargs)  # nosec


def _require_executable(name, hint):
    """Raise RuntimeError if executable `name` cannot be found."""
    if not shutil.which(name):
        raise RuntimeError(f"Cannot find `{name}`. {hint}")


def _cache_dir():
    """Return directory for caching downloaded tools."""
    if os.environ.get("ONTOKIT_CACHE_DIR"):
        return Path(os.environ["ONTOKIT_CACHE_DIR"])
    xdg = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg) if xdg else Path.home() / ".cache"
    return base / "ontokit"


def get_jar(url):
    """Return path to the jar file at `url`.

    The file is downloaded to the cache directory (`$ONTOKIT_CACHE_DIR` or
    `~/.cache/ontokit`) if it is not already there.
    """
    import requests  # pylint: disable=import-outside-toplevel

    path = _cache_dir() / url.rsplit("/", 1)[-1]
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        print(f"Downloading {url}", flush=True)
        response = requests.get(url, timeout=600)
        response.raise_for_status()
        tmpfile = path.with_name(path.name + ".part")
        tmpfile.write_bytes(response.content)
        tmpfile.replace(path)
    return path


def _git(
    cwd, *args, check=True, capture=False, env=None, input_text=None
):  # pylint: disable=too-many-arguments
    """Run git command with arguments `args` in directory `cwd`."""
    cmd = ["git", "-C", str(cwd)] + [str(a) for a in args]
    if not capture:
        print("+ " + " ".join(cmd), flush=True)
    return subprocess.run(  # nosec
        cmd,
        check=check,
        capture_output=capture,
        text=True,
        env=env,
        input=input_text,
    )


def _current_ref(root):
    """Return name of the branch being built."""
    for var in ("GITHUB_REF_NAME", "CI_COMMIT_BRANCH"):
        if os.environ.get(var):
            return os.environ[var]
    proc = _git(root, "branch", "--show-current", check=False, capture=True)
    return proc.stdout.strip() if proc.returncode == 0 else ""


def _current_tag(root):
    """Return name of the tag being built, or an empty string."""
    if os.environ.get("GITHUB_REF_TYPE") == "tag" and os.environ.get(
        "GITHUB_REF_NAME"
    ):
        return os.environ["GITHUB_REF_NAME"]
    if os.environ.get("CI_COMMIT_TAG"):
        return os.environ["CI_COMMIT_TAG"]
    proc = _git(
        root,
        "describe",
        "--tags",
        "--exact-match",
        check=False,
        capture=True,
    )
    return proc.stdout.strip() if proc.returncode == 0 else ""


def _git_env(root, name):
    """Return environment for committing.

    If no git identity is configured (as is typical in CI), the commit
    is made as `name <name@emmc.eu>`.
    """
    env = dict(os.environ)
    has_name = _git(root, "config", "user.name", check=False, capture=True)
    has_email = _git(root, "config", "user.email", check=False, capture=True)
    if not (has_name.stdout.strip() and has_email.stdout.strip()):
        for role in ("AUTHOR", "COMMITTER"):
            env.setdefault(f"GIT_{role}_NAME", name)
            env.setdefault(f"GIT_{role}_EMAIL", f"{name}@emmc.eu")
    return env


@contextmanager
def ghpages_worktree(root, branch, remote, env=None):
    """Context manager yielding a temporary worktree of the GitHub Pages
    branch, checked out from `remote` in detached state.

    If `branch` does not exist on `remote`, the worktree starts from a
    new, empty root commit.
    """
    exists = (
        _git(
            root,
            "ls-remote",
            "--exit-code",
            "--heads",
            remote,
            branch,
            check=False,
            capture=True,
        ).returncode
        == 0
    )
    tmpdir = Path(tempfile.mkdtemp(prefix="ontokit-pages-"))
    worktree = tmpdir / branch
    try:
        if exists:
            _git(root, "fetch", remote, f"refs/heads/{branch}")
            commit = "FETCH_HEAD"
        else:
            print(f"-- Creating new branch {branch!r}")
            tree = _git(
                root, "mktree", capture=True, input_text=""
            ).stdout.strip()
            commit = _git(
                root,
                "commit-tree",
                tree,
                "-m",
                f"Initialise {branch}",
                capture=True,
                env=env,
            ).stdout.strip()
        _git(root, "worktree", "add", "--detach", worktree, commit)
        yield worktree
    finally:
        _git(root, "worktree", "remove", "--force", worktree, check=False)
        _git(root, "worktree", "prune", check=False)
        shutil.rmtree(tmpdir, ignore_errors=True)


def _commit_and_push(worktree, message, branch, remote, env=None):
    """Commit all changes in `worktree` and push them to `branch`."""
    _git(worktree, "add", "--all")
    if _git(worktree, "diff", "--cached", "--quiet", check=False).returncode:
        _git(worktree, "commit", "-m", message, env=env)
        _git(worktree, "push", remote, f"HEAD:refs/heads/{branch}")
    else:
        print(f"-- No changes on {branch!r}; nothing to push.")


def _squash(root, config, src, dst, dependencies=False):
    """Create squashed ontology `dst` from `src` with ontoconvert."""
    _require_executable("ontoconvert", "Please install EMMOntoPy.")
    iri = config["ONTOLOGY_IRI"]
    cmd = [
        "ontoconvert",
        "-saw" if dependencies else "-sawe",
        f"--namespace={EMMO_NAMESPACE}",
        f"--namespace={config['ONTOLOGY_PREFIX']}:{iri}#",
    ]
    if not dependencies:
        cmd.extend([f"--base-iri={iri}#", f"--iri={iri}"])
    _run(cmd + [src, dst], cwd=root)


# ----------------------------------------------------------------------
# ontokit pages
# ----------------------------------------------------------------------
def build_pages(
    root, config, skip=(), ref=""
):  # pylint: disable=too-many-locals,too-many-statements,too-many-branches
    """Build the documentation site for the ontology in `root`/public.

    Arguments:
        root: Root folder of the ontology repository.
        config: The ontokit configuration.
        skip: Sequence of build steps to skip.  See `SKIPPABLE_STEPS`.
        ref: Name of the branch being built.  If it is a version number,
            the documentation is also published under
            public/versions/`ref`/.
    """
    # pylint: disable=import-outside-toplevel
    from ontopy.ontokit.context import context_subcommand
    from ontopy.ontokit.docs import docs_subcommand

    root = Path(root).resolve()
    name = config["ONTOLOGY_NAME"]
    iri = config["ONTOLOGY_IRI"]
    namespaces = [
        f"--namespace={EMMO_NAMESPACE}",
        f"--namespace={config['ONTOLOGY_PREFIX']}:{iri}#",
    ]

    ttlfile = root / f"{name}.ttl"
    if not ttlfile.exists():
        raise FileNotFoundError(f"Missing ontology file: {ttlfile}")

    for step in skip:
        print(f"-- Skipping {step}")
    if not {"inferred", "widoco"}.issubset(skip):
        _require_executable(
            "java",
            "Java is needed to create the inferred ontology and Widoco "
            "documentation.  Install Java or skip these steps with "
            "`--skip inferred --skip widoco`.",
        )
    if "keywords" not in skip:
        _require_executable(
            "keywords",
            'Please install tripper with `pip install "tripper[datadoc]"` '
            "or skip this step with `--skip keywords`.",
        )

    build = root / config["BUILD_DIR"]
    build.mkdir(parents=True, exist_ok=True)
    public = root / "public"

    # Squashed ontologies
    deps = root / f"{name}-dependencies.ttl"
    if deps.exists():
        _squash(root, config, deps, build / deps.name, dependencies=True)
    else:
        print(f"-- No {deps.name} (skipping dependencies)")
    _squash(root, config, ttlfile, build / f"{name}.ttl")

    # Ontology used for generating documentation
    docfile = build / f"{name}-doc.ttl"
    _run(
        [
            "ontoconvert",
            "-awe",
            *namespaces,
            f"--base-iri={iri}#",
            f"--iri={iri}",
            "--copy-annotation=elucidation-->"
            "http://purl.org/dc/terms/description",
            "--copy-annotation=prefLabel-->"
            "http://www.w3.org/2000/01/rdf-schema#label",
            ttlfile,
            docfile,
        ],
        cwd=root,
    )

    # Inferred ontology
    if "inferred" not in skip:
        with tempfile.TemporaryDirectory() as tmpdir:
            reasoned = Path(tmpdir) / f"{name}-inferred.ttl"
            _run(
                [
                    "java",
                    "-jar",
                    get_jar(ROBOT_URL),
                    "reason",
                    "--reasoner",
                    "HermiT",
                    "--remove-redundant-subclass-axioms",
                    "true",
                    "--preserve-annotated-axioms",
                    "true",
                    "--exclude-owl-thing",
                    "true",
                    "--exclude-duplicate-axioms",
                    "true",
                    "--input",
                    build / f"{name}.ttl",
                    "--output",
                    reasoned,
                ],
                cwd=root,
            )
            _run(
                [
                    "ontoconvert",
                    f"--iri={iri}/inferred",
                    reasoned,
                    build / f"{name}-inferred.ttl",
                ],
                cwd=root,
            )

    # Markdown documentation of all keywords
    if "keywords" not in skip:
        _run(
            [
                "keywords",
                "-i",
                docfile,
                "--write-kw-md",
                build / f"{name}_kw.md",
                f"--namespace-filter={iri}#",
                "--redefine=allow",
            ],
            cwd=root,
        )

    # Widoco documentation
    if "widoco" not in skip:
        widoco = build / "widoco"
        _run(
            [
                "java",
                "-jar",
                get_jar(WIDOCO_URL),
                "-ontFile",
                docfile,
                "-outFolder",
                widoco,
                "-getOntologyMetadata",
                "-oops",
                "-rewriteAll",
                "-saveConfig",
                widoco / "widoco.conf",
                "-webVowl",
                "-licensius",
                "-includeAnnotationProperties",
            ],
            cwd=root,
        )

    # Sphinx documentation (recreates public/)
    if "docs" not in skip:
        print("-- Generating documentation with `ontokit docs`", flush=True)
        with _chdir(root):
            docs_subcommand(
                Namespace(
                    root=str(root),
                    imported=False,
                    recursive=False,
                    iri_regex=iri,
                    outfile=None,
                    ontology_file=None,
                    docs_dir=None,
                )
            )
    public.mkdir(exist_ok=True)
    (public / ".nojekyll").touch()

    for fname in ("README.md", "LICENSE", ".ontokit_conf.yml"):
        if (root / fname).exists():
            shutil.copy(root / fname, public)

    # JSON-LD context
    if "context" not in skip:
        print("-- Generating JSON-LD context", flush=True)
        (public / "context").mkdir(exist_ok=True)
        context_subcommand(
            Namespace(
                input=str(build / f"{name}.ttl"),
                output=str(public / "context" / "context.json"),
                include_imported=True,
                indent=2,
                namespace=[],
                include_namespace=[f"{iri}#"],
            )
        )

    # Ontologies and Widoco documentation
    for path in build.glob("*.ttl"):
        shutil.copy(path, public)
    if (build / "widoco").exists():
        shutil.copytree(build / "widoco", public / "widoco", dirs_exist_ok=True)

    # Versioned documentation for version branches
    if ref and re.match(VERSION_REGEX, ref):
        print(f"-- Publishing versioned documentation for {ref}", flush=True)
        versiondir = public / "versions" / ref
        if versiondir.exists():
            shutil.rmtree(versiondir)
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir) / "public"
            shutil.copytree(public, tmp)
            shutil.copytree(tmp, versiondir)

    print(f"-- Documentation site created in {public}")


# ----------------------------------------------------------------------
# ontokit pages --init
# ----------------------------------------------------------------------
def init_ghpages(root, config, branch="gh-pages", remote="origin"):
    """Initialise the GitHub Pages branch.

    The squashed ontology and its dependencies (if
    `{ONTOLOGY_NAME}-dependencies.ttl` exists) are added to `branch` on
    `remote` unless they already exist there.
    """
    root = Path(root).resolve()
    name = config["ONTOLOGY_NAME"]
    ttlfile = root / f"{name}.ttl"
    if not ttlfile.exists():
        raise FileNotFoundError(f"Missing ontology file: {ttlfile}")
    deps = root / f"{name}-dependencies.ttl"

    env = _git_env(root, name)
    with ghpages_worktree(root, branch, remote, env=env) as worktree:
        for src, dependencies in ((ttlfile, False), (deps, True)):
            if dependencies and not src.exists():
                print(f"-- No {src.name} (skipping dependencies)")
                continue
            if (worktree / src.name).exists():
                print(f"-- {src.name} exists on {branch!r}")
            else:
                print(f"-- Adding squashed {src.name} to {branch!r}")
                _squash(
                    root,
                    config,
                    src,
                    worktree / src.name,
                    dependencies=dependencies,
                )
        _commit_and_push(
            worktree,
            "Added squashed ontology and dependencies",
            branch,
            remote,
            env=env,
        )


# ----------------------------------------------------------------------
# ontokit pages --release
# ----------------------------------------------------------------------
def release(root, config, version="", branch="gh-pages", remote="origin"):
    """Publish a release on the GitHub Pages branch.

    The README and the squashed, dependencies and inferred ontologies on
    `branch` are copied to `versions/{version}/` and pushed to `remote`.
    """
    root = Path(root).resolve()
    name = config["ONTOLOGY_NAME"]
    version = version or _current_tag(root)
    if not version:
        raise ValueError(
            "Cannot infer the release version.  Please provide it with "
            "`--version VERSION`."
        )
    version = version[1:] if re.match(r"^v[0-9]", version) else version

    env = _git_env(root, name)
    with ghpages_worktree(root, branch, remote, env=env) as worktree:
        if not (worktree / f"{name}.ttl").exists():
            raise FileNotFoundError(
                f"{name}.ttl does not exist on {branch!r}.  Has the "
                "documentation been published?"
            )
        versiondir = worktree / "versions" / version
        versiondir.mkdir(parents=True, exist_ok=True)
        for fname in (
            "README.md",
            f"{name}.ttl",
            f"{name}-dependencies.ttl",
            f"{name}-inferred.ttl",
        ):
            if (worktree / fname).exists():
                shutil.copy(worktree / fname, versiondir)
            else:
                print(f"-- {fname} does not exist on {branch!r} (skipping)")
        _commit_and_push(
            worktree, f"Release version {version}", branch, remote, env=env
        )
