"""Module for the ontokit setup sub-command."""

# pylint: disable=fixme

import re
import shutil
import subprocess  # nosec
from glob import glob
from pathlib import Path

from ontopy.ontokit.config import (
    create_config,
    get_config_path,
    load_config,
    missing_required_variables,
    print_config,
    update_config,
)


def _infer_repository(root, remote, provider):
    """Infer repository path from git remote URL.

    Returns `owner/repo` for GitHub remotes and `group[/subgroup]/repo`
    for GitLab remotes.
    """
    # pylint: disable=too-many-return-statements
    cmd = ["git", "-C", str(root), "remote", "get-url", remote]
    proc = subprocess.run(  # nosec
        cmd,
        check=False,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return None

    remote_url = proc.stdout.strip()
    patterns = (
        r"^git@[^:]+:(?P<path>.+?)(?:\.git)?$",
        r"^https://[^/]+/(?P<path>.+?)(?:\.git)?/?$",
        r"^ssh://git@[^/]+/(?P<path>.+?)(?:\.git)?/?$",
    )
    path = None
    for pattern in patterns:
        match = re.match(pattern, remote_url)
        if match:
            path = match.group("path").strip("/")
            break

    if not path:
        return None

    segments = [segment for segment in path.split("/") if segment]
    if provider == "github":
        if len(segments) != 2:
            return None
        return "/".join(segments)

    if provider == "gitlab":
        if len(segments) < 2:
            return None
        return "/".join(segments)

    return None


def _default_ontology_name(repo_name):
    """Return default ontology name inferred from the repository name.

    Repositories named `application-<NAME>` or `domain-<NAME>` give
    `<NAME>`.  Otherwise the repository name itself is returned.
    """
    match = re.match(r"^(?:application|domain)-(?P<name>.+)$", repo_name)
    return match.group("name") if match else repo_name


def _infer_ontology_iri_and_prefix(ttlfile):
    """Infer ontology IRI and prefix from the turtle file `ttlfile`.

    The IRI is the subject of the `<iri> a owl:Ontology` triple and the
    prefix is the value of `vann:preferredNamespacePrefix`.

    Returns a `(iri, prefix)` tuple.  Values that cannot be inferred
    are None.
    """
    # pylint: disable=import-outside-toplevel
    from rdflib import Graph, Namespace, OWL, RDF

    vann = Namespace("http://purl.org/vocab/vann/")

    ttlfile = Path(ttlfile)
    if not ttlfile.exists():
        return None, None

    graph = Graph()
    try:
        graph.parse(ttlfile, format="turtle")
    except Exception:  # pylint: disable=broad-exception-caught
        return None, None

    iri = next(graph.subjects(RDF.type, OWL.Ontology), None)
    if iri is None:
        return None, None
    prefix = graph.value(iri, vann.preferredNamespacePrefix)
    if prefix is None:
        prefix = next(graph.objects(None, vann.preferredNamespacePrefix), None)
    return str(iri), str(prefix) if prefix is not None else None


def _infer_git_base_url(root, remote):
    """Infer Git server host from git remote URL."""
    cmd = ["git", "-C", str(root), "remote", "get-url", remote]
    proc = subprocess.run(  # nosec
        cmd,
        check=False,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return None

    remote_url = proc.stdout.strip()
    patterns = (
        r"^git@(?P<host>[^:]+):.+$",
        r"^https?://(?P<host>[^/]+)/.+$",
        r"^ssh://git@(?P<host>[^/]+)/.+$",
    )
    for pattern in patterns:
        match = re.match(pattern, remote_url)
        if match:
            return match.group("host")
    return None


def setup_arguments(subparsers):
    """Define arguments for the setup sub-command."""
    parser = subparsers.add_parser(
        "setup",
        help=(
            "Set up a repository with CI/CD workflows (GitHub by default), "
            "including "
            "publishing of squashed and inferred ontologies, generation of "
            "documentation, releases, etc..."
        ),
    )
    parser.set_defaults(subcommand=setup_subcommand)
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Show Python traceback on error.",
    )
    parser.add_argument(
        "root",
        metavar="PATH",
        help="Root folder of repository to setup.",
    )
    parser.add_argument(
        "--ontology-name",
        "-n",
        metavar="NAME",
        help=(
            "Name of the ontology.  By default it is inferred from the "
            "repository name (from --remote, or the base name of the `root` "
            "folder), with a leading `application-` or `domain-` removed."
        ),
    )
    parser.add_argument(
        "--ontology-prefix",
        "-p",
        metavar="PREFIX",
        help=(
            "Prefix for the ontology.  By default it is inferred from "
            "vann:preferredNamespacePrefix in the turtle file "
            "`{ONTOLOGY_NAME}.ttl`."
        ),
    )
    parser.add_argument(
        "--ontology-iri",
        "-i",
        metavar="IRI",
        help=(
            "IRI for the ontology.  By default it is inferred from the "
            "`<iri> a owl:Ontology` triple in the turtle file "
            "`{ONTOLOGY_NAME}.ttl`."
        ),
    )
    parser.add_argument(
        "--ci-provider",
        choices=("github", "gitlab"),
        default="github",
        help="CI provider to scaffold workflows for [github]. "
        "Note: ontokit setup is primarily designed for GitHub "
        "and some features may not work as expected with GitLab. "
        "Users are free to further develop the generated CI "
        "configuration to suit their needs.",
    )
    parser.add_argument(
        "--github-pages-branch",
        default="gh-pages",
        metavar="NAME",
        help="Name of the GitHub Pages branch [gh-pages]",
    )
    parser.add_argument(
        "--remote",
        default="origin",
        metavar="NAME",
        help="Remote git repository [origin]",
    )
    parser.add_argument(
        "--github-repository",
        "-g",
        metavar="OWNER/REPO",
        help=(
            "Repository in the form OWNER/REPO or GROUP/SUBGROUP/REPO. "
            "If omitted, inferred from --remote."
        ),
    )
    parser.add_argument(
        "--git-base-url",
        metavar="HOST",
        help=(
            "Git server base host (for example github.com, gitlab.com, "
            "git.company.com). If omitted, inferred from --remote."
        ),
    )
    parser.add_argument(
        "--no-init",
        action="store_true",
        help="Do not try to initialise GitHub Pages branch.",
    )


def setup_subcommand(
    args,
):  # pylint: disable=too-many-locals,too-many-statements,too-many-branches
    """Implements the setup sub-command."""

    thisdir = Path(__file__).resolve().parent
    srcdir = thisdir / "setuptemplates"
    ci_provider = args.ci_provider

    root = Path(args.root).resolve()
    github_dir = root / ".github"
    gitlab_dir = root / ".gitlab"

    config_path = get_config_path(root)
    existing = load_config(config_path) if config_path.exists() else {}

    git_repository = args.github_repository or _infer_repository(
        root, args.remote, ci_provider
    )
    repo_name = git_repository.rsplit("/", 1)[-1] if git_repository else ""

    ontology_name = (
        args.ontology_name
        or str(existing.get("ONTOLOGY_NAME") or "").strip()
        or _default_ontology_name(repo_name or root.name)
    )
    ontology_prefix = args.ontology_prefix
    ontology_iri = args.ontology_iri
    if not ontology_prefix or not ontology_iri:
        inferred_iri, inferred_prefix = _infer_ontology_iri_and_prefix(
            root / f"{ontology_name}.ttl"
        )
        ontology_iri = ontology_iri or inferred_iri
        ontology_prefix = ontology_prefix or inferred_prefix
    git_base_url = args.git_base_url or _infer_git_base_url(root, args.remote)
    if not git_base_url:
        git_base_url = "github.com" if ci_provider == "github" else "gitlab.com"

    defaults = {
        "ONTOLOGY_NAME": ontology_name,
        "ONTOLOGY_PREFIX": ontology_prefix,
        "ONTOLOGY_IRI": ontology_iri,
        "GIT_REPOSITORY": git_repository,
        "GIT_BASE_URL": git_base_url,
        "BUILD_DIR": "build",
        "REFERENCE_SUBSECTIONS": "all",
        "REFERENCE_IMPORTED": "false",
        "REFERENCE_RECURSIVE": "true",
        "REFERENCE_IRI_REGEX": f"{ontology_iri}#",
    }
    if config_path.exists():
        config = load_config(config_path)
        config, added = update_config(config_path, config, defaults)
        if added:
            print(
                f"Updated ontokit configuration at {config_path} "
                f"(added: {', '.join(added)}):"
            )
        else:
            print(f"Loaded existing ontokit configuration from {config_path}:")
    else:
        config = create_config(config_path, defaults)
        print(f"Created ontokit configuration at {config_path}:")
    print_config(config)

    missing = missing_required_variables(config)
    if missing:
        required = ", ".join(missing)
        raise ValueError(
            "Missing required variables in "
            f"{config_path}: {required}. "
            "Please update the file and rerun `ontokit setup`, or provide "
            "them with the --ontology-prefix and --ontology-iri options."
        )

    if ci_provider == "github":
        workflows_dir = github_dir / "workflows"
        scripts_dir = github_dir / "scripts"
        workflows_dir.mkdir(mode=0o755, parents=True, exist_ok=True)
        ci_root_dir = github_dir
    else:
        scripts_dir = gitlab_dir / "scripts"
        gitlab_dir.mkdir(mode=0o755, parents=True, exist_ok=True)
        ci_root_dir = gitlab_dir

    ontology_name = config["ONTOLOGY_NAME"]
    ontology_prefix = config["ONTOLOGY_PREFIX"]
    ontology_iri = config["ONTOLOGY_IRI"]
    git_repository = config["GIT_REPOSITORY"]

    def ignore(src, names):
        """Return file names to ignore when copying."""
        # pylint: disable=unused-argument
        ignored = [
            name
            for name in names
            if name.endswith(("~", ".pyc"))
            or name in ("__init__.py", "__pycache__")
        ]
        if ci_provider == "gitlab" and Path(src) == srcdir / "scripts":
            ignored.append("init_ghpages.sh")
        return ignored

    shutil.copy(srcdir / "emmocheck_conf.yml", ci_root_dir)
    shutil.copytree(
        srcdir / "scripts",
        scripts_dir,
        ignore=ignore,
        dirs_exist_ok=True,
    )

    if ci_provider == "github":
        for fname in glob(str(srcdir / "workflows" / "*.yml")):
            outfile = workflows_dir / Path(fname).name
            shutil.copy(fname, outfile)
    else:
        shutil.copy(srcdir / "gitlab-ci.yml", root / ".gitlab-ci.yml")

    # Initialise github pages branch
    if ci_provider == "github" and not args.no_init:
        cmd = [
            "bash",
            str(scripts_dir / "init_ghpages.sh"),
            f"--ghpages={args.github_pages_branch}",
            f"--ontology-name={ontology_name}",
            f"--ontology-prefix={ontology_prefix}",
            f"--ontology-iri={ontology_iri}",
            f"--remote={args.remote}",
        ]
        status = subprocess.call(cmd, cwd=root)  # nosec
        if status:
            raise RuntimeError(
                f"init_ghpages.sh failed with exit status {status}. "
                "Use --no-init to skip initialisation of the GitHub Pages "
                "branch."
            )
