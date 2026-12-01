"""Module for the ontokit docs sub-command."""

# pylint: disable=fixme

import shutil
import warnings
from pathlib import Path

from sphinx.cmd.build import main as sphinx_main

from ontopy.ontodoc_rst import OntologyDocumentation
from ontopy.ontology import get_ontology
from ontopy.ontokit.config import (
    get_config_path,
    load_config,
    missing_required_variables,
)


def _as_bool(value, key, default=None):
    """Interpret a configuration value as a boolean.

    Strings like "true"/"false" are accepted, since `ontokit setup` writes
    boolean settings as strings.  A missing or empty value gives `default`.
    """
    if isinstance(value, bool):
        return value
    if default is not None and (
        value is None or (isinstance(value, str) and not value.strip())
    ):
        return default
    if isinstance(value, str) and value.strip().lower() in (
        "true",
        "yes",
        "on",
        "1",
    ):
        return True
    if isinstance(value, str) and value.strip().lower() in (
        "false",
        "no",
        "off",
        "0",
    ):
        return False
    raise ValueError(f"{key} in .ontokit_conf.yml must be true or false.")


def _as_str_list(value, key):
    """Validate that a configuration value is a list of strings."""
    if value is None:
        return None
    if not isinstance(value, list) or any(
        not isinstance(item, str) or not item.strip() for item in value
    ):
        raise ValueError(
            f"{key} in .ontokit_conf.yml must be a list of IRIs or CURIEs."
        )
    return value


def docs_arguments(subparsers):
    """Define arguments for the docs sub-command."""
    parser = subparsers.add_parser(
        "docs",
        help=("Create the html documentation for the ontology."),
    )
    parser.set_defaults(subcommand=docs_subcommand)

    parser.add_argument(
        "--debug",
        action="store_true",
        help="Show Python traceback on error.",
    )

    parser.add_argument(
        "root",
        metavar="PATH",
        help="Root folder of repository to create html documentation for."
        "Should be the same as used in the setup command.",
    )

    parser.add_argument(
        "--imported",
        "-i",
        action="store_true",
        help=(
            "Include imported ontologies in the reference index.  Default "
            "is False.  REFERENCE_IMPORTED in .ontokit_conf.yml takes "
            "precedence."
        ),
    )

    parser.add_argument(
        "--recursive",
        "-r",
        action="store_true",
        help=(
            "Whether to recursively import all imported ontologies. "
            "Implies `imported=True`."
        ),
    )

    parser.add_argument(
        "--iri-regex",
        "-x",
        help=(
            "A regular expression that the IRI of documented entities "
            "should match."
        ),
    )

    parser.add_argument(
        "--outfile",
        "-o",
        metavar="FILE",
        help="Output file for the generated documentation (reStructuredText)."
        "Default is 'docs/index.rst'.",
    )

    parser.add_argument(
        "--ontology-file",
        "-f",
        metavar="FILE",
        help=(
            "Path to the ontology file to document in the auto-generated "
            "reference index, relative to the root directory. Default is "
            "'build/ontology_name.ttl', where 'ontology_name' is "
            "the value of ONTOLOGY_NAME in the configuration file."
        ),
    )

    parser.add_argument(
        "--docs-dir",
        metavar="DIR",
        help=(
            "Documentation directory to include in the generated "
            "documentation. "
            "Typically the README.md which is included as the landing page "
            "of the documentation links to the docs dir and its contents. "
            "If not provided, the README.md will be included in the "
            "documentation, but the docs dir will not be included."
        ),
    )


# pylint: disable=too-many-locals,too-many-statements,too-many-branches
def docs_subcommand(args):
    """Implements the docs sub-command."""
    root = Path(args.root).resolve()
    config_path = get_config_path(root)
    if not config_path.exists():
        raise FileNotFoundError(
            f"The ontokit configuration file {config_path} does not exist. "
            "Please run ontokit setup first."
        )

    config = load_config(config_path)
    print(config)
    git_repository = config.get("GIT_REPOSITORY") or config.get(
        "GITHUB_REPOSITORY"
    )
    if git_repository and not config.get("GIT_REPOSITORY"):
        config = dict(config)
        config["GIT_REPOSITORY"] = git_repository

    missing = [
        key
        for key in missing_required_variables(config)
        if key != "GITHUB_REPOSITORY"
    ]
    if not git_repository and "GIT_REPOSITORY" not in missing:
        missing.append("GIT_REPOSITORY")
    if missing:
        required = ", ".join(missing)
        raise ValueError(
            "Missing required variables in "
            f"{config_path}: {required}. "
            "Please update the file and rerun `ontokit docs`."
        )

    ontology_name = config.get("ONTOLOGY_NAME")
    git_base_url = config.get("GIT_BASE_URL", "github.com")
    build_dir = config.get("BUILD_DIR", "build")
    reference_indices = config.get("REFERENCE_INDICES", [])
    primary_subsections = config.get("REFERENCE_SUBSECTIONS", "all")
    primary_imported = _as_bool(
        config.get("REFERENCE_IMPORTED"), "REFERENCE_IMPORTED", args.imported
    )
    primary_recursive = _as_bool(
        config.get("REFERENCE_RECURSIVE"),
        "REFERENCE_RECURSIVE",
        args.recursive,
    )
    primary_iri_regex = config.get("REFERENCE_IRI_REGEX", args.iri_regex)
    primary_module_summary = _as_bool(
        config.get("REFERENCE_MODULE_SUMMARY"),
        "REFERENCE_MODULE_SUMMARY",
        True,
    )
    about_page = _as_bool(config.get("ABOUT_PAGE"), "ABOUT_PAGE", True)
    about_title = str(config.get("ABOUT_TITLE") or "About")
    about_order = _as_str_list(config.get("ABOUT_ORDER"), "ABOUT_ORDER")
    about_exclude = _as_str_list(config.get("ABOUT_EXCLUDE"), "ABOUT_EXCLUDE")
    reference_exclude = _as_str_list(
        config.get("REFERENCE_EXCLUDE"), "REFERENCE_EXCLUDE"
    )
    reference_exclude_modules = _as_str_list(
        config.get("REFERENCE_EXCLUDE_MODULES"), "REFERENCE_EXCLUDE_MODULES"
    )

    docs_dir = root / args.docs_dir if args.docs_dir else None
    if docs_dir is None:
        default_docs_dir = root / "docs"
        if default_docs_dir.is_dir():
            docs_dir = default_docs_dir

    # Path to ontology file
    if args.ontology_file:
        ontofile = root / args.ontology_file
    else:
        ontofile = (
            root / build_dir / f"{ontology_name}.ttl"
        )  # INFERRED as default?
    onto = get_ontology(ontofile).load()
    od = OntologyDocumentation(
        onto,
        imported=primary_imported,
        recursive=primary_recursive,
        iri_regex=primary_iri_regex,
        subsections=primary_subsections,
        module_summary=primary_module_summary,
        about=about_page,
        about_title=about_title,
        about_order=about_order,
        about_exclude=about_exclude,
        exclude=reference_exclude,
        exclude_modules=reference_exclude_modules,
    )

    # Optional additional reference indices provided by .ontokit_conf.yml
    if reference_indices and not isinstance(reference_indices, list):
        raise ValueError(
            "REFERENCE_INDICES in .ontokit_conf.yml must be a list."
        )

    for ref in reference_indices:
        if not isinstance(ref, dict):
            raise ValueError("Each REFERENCE_INDICES entry must be a mapping.")
        if "ontology_files" in ref and "ontology_file" in ref:
            raise ValueError(
                "Each REFERENCE_INDICES entry must define only one of "
                "'ontology_files' or the deprecated 'ontology_file'."
            )
        if "ontology_files" in ref:
            ref_ontology_files = ref["ontology_files"]
            if (
                not isinstance(ref_ontology_files, list)
                or not ref_ontology_files
                or any(
                    not isinstance(filename, str) or not filename.strip()
                    for filename in ref_ontology_files
                )
            ):
                raise ValueError(
                    "Each REFERENCE_INDICES 'ontology_files' value must be "
                    "a non-empty list of file paths."
                )
        elif "ontology_file" in ref:
            warnings.warn(
                "REFERENCE_INDICES 'ontology_file' is deprecated; use "
                "'ontology_files' with a list of paths instead.",
                DeprecationWarning,
                stacklevel=2,
            )
            ref_ontology_files = [ref["ontology_file"]]
            if not isinstance(ref_ontology_files[0], str) or not (
                ref_ontology_files[0].strip()
            ):
                raise ValueError(
                    "Each REFERENCE_INDICES entry must define a non-empty "
                    "'ontology_file'."
                )
        else:
            raise ValueError(
                "Each REFERENCE_INDICES entry must define 'ontology_files'."
            )
        ref_ontologies = [
            get_ontology(root / filename).load()
            for filename in ref_ontology_files
        ]
        od.add_reference(
            ref_ontologies,
            imported=_as_bool(
                ref.get("imported"),
                "REFERENCE_INDICES 'imported'",
                args.imported,
            ),
            recursive=_as_bool(
                ref.get("recursive"), "REFERENCE_INDICES 'recursive'", False
            ),
            iri_regex=ref.get("iri_regex", args.iri_regex),
            title=ref.get("title", "Reference Index"),
            docfile=ref.get("docfile"),
            subsections=ref.get("subsections", "all"),
            module_summary=_as_bool(
                ref.get("module_summary"),
                "REFERENCE_INDICES 'module_summary'",
                True,
            ),
            exclude=(
                _as_str_list(ref["exclude"], "REFERENCE_INDICES 'exclude'")
                if "exclude" in ref
                else reference_exclude
            ),
            exclude_modules=(
                _as_str_list(
                    ref["exclude_modules"],
                    "REFERENCE_INDICES 'exclude_modules'",
                )
                if "exclude_modules" in ref
                else reference_exclude_modules
            ),
        )

    if not args.outfile:
        docfile = root / build_dir / f"{ontology_name}.rst"
    else:
        docfile = root / Path(args.outfile)
    indexfile = docfile.with_name("index.rst")
    conffile = docfile.with_name("conf.py")
    # Write all configured reference indices.
    od.write_reference_docs(outdir=docfile.parent, overwrite=True)
    od.write_index_template(
        indexfile=indexfile,
        docfile=docfile,
        overwrite=True,
        docs_dir=docs_dir,
    )
    od.write_conf_template(
        conffile=conffile,
        docfile=docfile,
        overwrite=True,
        github_repository=git_repository,
        git_base_url=git_base_url,
    )
    (root / build_dir / "_static").mkdir(parents=True, exist_ok=True)

    css_source = docs_dir / "custom.css" if docs_dir else None
    if css_source and css_source.exists():
        od.copy_css_file(source=css_source)
    else:
        od.copy_css_file()
    od.copy_js_file()  # Use default collapsible-TOC JS file

    if docs_dir:
        # Copy repository docs into the build dir so Sphinx consumes the
        # latest landing pages and markdown content on every run.
        dst_docs_dir = root / build_dir / docs_dir.name
        if dst_docs_dir.exists():
            shutil.rmtree(dst_docs_dir)
        shutil.copytree(docs_dir, dst_docs_dir)

    public_dir = "public"

    def build_docs(src, out):
        # Equivalent to: sphinx-build -b html build/ public/
        args = ["-b", "html", src, out]
        code = sphinx_main(args)
        if code != 0:
            raise RuntimeError(f"sphinx-build failed with exit code {code}")

    # Remove public dir if it exists
    path_public_dir = root / public_dir
    if path_public_dir.exists() and path_public_dir.is_dir():
        shutil.rmtree(path_public_dir)
    build_docs(build_dir, public_dir)
