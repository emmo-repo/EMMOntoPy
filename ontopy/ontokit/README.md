# Implementation notes for the Ontology Toolkit (ontokit)
This sub-directory includes python modules implementing the ontokit tool.

The main tool is implemented in `tools/ontokit`. It simply defines the
general options and imports the arguments from each sub-command.

Each sub-command will be implemented in its own module. These sub-command
modules should at least define two functions (with `<subcmd>` replaced
with the name of the sub-command):

* `<subcmd>_arguments(subparsers)`: This function creates a parser for the
  sub-command by calling `subparsers.add_parser()` and adding the sub-command
  options to this parser.

  Additionally, this function should refer to the implementation of the
  sub-command by calling the `set_defaults(subcommand=<subcmd>_subcommand)`
  method of the sub-command parser.

* `<subcmd>_subcommand(args)`: This function implements the sub-command.
  The `args` argument is a `argparse.Namespace` object with all the
  options.

In the tools/ontokit script the following must be added:

* The sub-command must be imported as
  `from ontopy.ontokit.<subcmd> import <subcmd>_arguments` at the top.

* The `<subcmd>_arguments(subparsers)` function must be called (see under
  '# Add sub-command arguments' in the `main` function).

Notes on setting up workflows with `ontokit setup`:
* `ontokit setup` is primarily developed for documenting EMMO based ontologies
  on GitHub. By default, `ontokit setup` scaffolds GitHub workflows in
  `.github/workflows/`.

* You can scaffold GitLab CI instead with
  `ontokit setup --ci-provider gitlab ...`, which creates `.gitlab-ci.yml`.
  Note that the generated GitLab CI configuration is more basic and may require
  further development to suit your needs, as the primary focus of ontokit setup
  is on GitHub workflows.

* In order for github pages to work correctly the repository must have
  the `gh-pages` branch enabled for github pages in the repository settings.

* The ontology repository must follow the `EMMO` recommendations for
  repository structure as defined in the EMMO documentation.

* The `ontokit setup` command creates a repository level
  `.ontokit_conf.yml` file if missing. This file contains the variables
  `ONTOLOGY_NAME`, `ONTOLOGY_PREFIX`, `ONTOLOGY_IRI`, `GIT_REPOSITORY`,
  `GIT_BASE_URL`
  and `BUILD_DIR` used by generated workflows and by `ontokit docs`.
  `BUILD_DIR` specifies the directory from which ontology files are read
  (and where intermediate build artefacts are placed). It defaults to
  `build` but can be set to `.` to use the root directory directly.
  The generated workflow templates load all these values from
  `.ontokit_conf.yml` at runtime, making this file the single source
  of truth for ontokit configuration.

  Unless given on the command line, the defaults are inferred as follows:
  - `ONTOLOGY_NAME`: the repository name, with a leading `application-`
    or `domain-` removed (e.g. `domain-battery` gives `battery`).
  - `ONTOLOGY_IRI`: the subject of the `<iri> a owl:Ontology` triple in
    `{ONTOLOGY_NAME}.ttl`.
  - `ONTOLOGY_PREFIX`: the value of `vann:preferredNamespacePrefix` in
    `{ONTOLOGY_NAME}.ttl`.  Left empty if not found.


* When running `ontokit setup` with the default provider, a new set of
  `*.yml` files is created in .github/workflows/. These files define the
  workflows for continuous integration and deployment. If there are other
  workflow already present in this directory these will not be overwritten.
  Only the files created by ontokit will be updated. However, care should
  be taken that these workflows do not conflict with any other workflow
  present in the repository.

* The generated workflows (and `.gitlab-ci.yml`) are kept short.  They
  install ontokit from master and run:
  - `ontokit check` (ci_tests.yml): run emmocheck on the ontology.
  - `ontokit pages` (cd_ghpages.yml): build the documentation site in
    `public/`, which the workflow then deploys.
  - `ontokit pages --release --version VERSION` (cd_release.yml): copy the
    published ontologies to `versions/VERSION/` on the GitHub Pages branch.

  All logic lives in `check.py` and `pages.py`, so improvements reach all
  ontology repositories without updating their workflows.

* `ontokit setup` initialises the GitHub Pages branch with
  `ontokit pages --init`, unless `--no-init` is given.  An existing
  `emmocheck_conf.yml` is not overwritten.

Notes on running `ontokit docs`:

* The `ontokit docs` command generates documentation for the ontology and
  places it in the `public` directory.
  It uses the ontology name and IRI defined in the `.ontokit_conf.yml` file to generate the documentation.
  `public` is the directory that should
  be deployed to github pages (as done in the generated `cd_ghpages.yml` workflow).


* The `ontokit docs` command relied on the presence of the `ONTOLOGY_NAME`,
  `ONTOLOGY_PREFIX`, `ONTOLOGY_IRI`, `GIT_REPOSITORY`, `GIT_BASE_URL` and
  `BUILD_DIR`
  variables in the `.ontokit_conf.yml` file. If these
  variables are missing, the command will fail. You can create this file
  manually if you want to use `ontokit docs` without running `ontokit setup`.
  However, `ontokit setup` creates github workflow files as well,
  which might lead to changes in your already existing workflows.

  Note: `GITHUB_REPOSITORY` is still accepted as a legacy alias in existing
  configs, but new configs generated by `ontokit setup` use
  `GIT_REPOSITORY`/`GIT_BASE_URL`.

*  For the main reference index you can control which subsections are included. The default is
  `all`.

  ```yaml
  REFERENCE_SUBSECTIONS: all
  # Or, for a subset:
  # REFERENCE_SUBSECTIONS: classes,annotation_properties,data_properties,object_properties,individuals
  ```

  In the `individuals` subsection the individuals are grouped by their
  class, under headings like "Individuals of class *Person*" (sorted by
  class label), where the class name links to the class.  An individual with several classes is documented under the
  first of them and linked to from the others.

* By default, each module in a reference index starts with a short summary
  taken from the module's own ontology header: its IRI, `owl:versionInfo`
  and the first of `dcterms:abstract`, `dcterms:description` or
  `rdfs:comment`.  The module documenting the top ontology links to the
  About page instead (see below).  Turn this off with:

  ```yaml
  REFERENCE_MODULE_SUMMARY: false
  ```

* `ontokit docs` generates an About page (`about.rst`) with all
  metadata of the top ontology, i.e. all annotations on the ontology
  header such as abstract, creators, contributors, license, version,
  imports and namespace.  Only information contained in the ontology is
  shown, and no annotation is left out: properties that ontokit does not
  know about are shown after the well-known ones, sorted alphabetically.
  The About page is listed first in the navigation and in the "Reference
  Indices" sidebar.  It can be configured with:

  ```yaml
  ABOUT_PAGE: true          # Default is true
  ABOUT_TITLE: About        # Title in the navigation
  # Preferred order of metadata properties (IRIs or CURIEs).  Replaces
  # the default order.  Properties not listed are shown after these.
  ABOUT_ORDER:
    - dcterms:abstract
    - dcterms:creator
    - owl:imports
  # Metadata properties to leave out.
  ABOUT_EXCLUDE:
    - rdfs:comment
  ```

  The default order is defined by `ABOUT_ORDER` in `ontopy/ontodoc_rst.py`.

* Entities or whole modules can be left out of the reference indices,
  e.g. a module with the contributors of the ontology.  They are still
  loaded, so the About page can still use them (like the names of
  creators and contributors):

  ```yaml
  # Entities to leave out, as IRIs or CURIEs.
  REFERENCE_EXCLUDE:
    - https://example.com/myonto/SomeEntity
  # Modules to leave out, given by their IRI, version IRI or name.
  REFERENCE_EXCLUDE_MODULES:
    - https://example.com/myonto/contributors
  ```

  These apply to all reference indices.  A `REFERENCE_INDICES` entry can
  override them with its own `exclude` and `exclude_modules` lists.
  Excluding a module only works when it is documented as a separate
  module (i.e. with `imported`/`--imported`), not for a squashed
  ontology where all modules are merged.  Use `REFERENCE_EXCLUDE` for
  that case.

* The order of the modules in the reference indices can be set with
  `REFERENCE_MODULE_ORDER`.  Modules are given by their IRI, version IRI
  or name.  The listed modules come first, in the given order, followed
  by the remaining modules in their default order.  Combine it with
  `REFERENCE_EXCLUDE_MODULES` to leave modules out:

  ```yaml
  REFERENCE_MODULE_ORDER:
    - https://example.com/myonto/core
    - https://example.com/myonto/units
  REFERENCE_EXCLUDE_MODULES:
    - https://example.com/myonto/contributors
  ```

  A `REFERENCE_INDICES` entry can override it with its own
  `module_order` list.  As for excluding, ordering only applies when the
  modules are documented separately (with `imported`/`--imported`).

* It is also possible to add multiple additional reference indices in
  `.ontokit_conf.yml` with `REFERENCE_INDICES`:

  ```yaml
  REFERENCE_INDICES:
    - title: Combined reference
      ontology_files:
        - modules/moduleA.ttl
        - modules/moduleB.ttl
        - modules/moduleC.ttl
      docfile: combined-reference.rst
      imported: false
      recursive: false
      subsections: all
      module_summary: true
      exclude: []            # Optional, overrides REFERENCE_EXCLUDE
      exclude_modules: []    # Optional, overrides REFERENCE_EXCLUDE_MODULES
      module_order: []       # Optional, overrides REFERENCE_MODULE_ORDER
  ```

  Each entry's `ontology_files` list defines the ontology files included in
  that reference index. The generated `index.rst` will include all configured
  reference indices. Ontology files must already exist at the specified paths;
  ontokit does not create them.

  The previous singular `ontology_file` key is still accepted for
  compatibility, but is deprecated. Replace it with a one-item
  `ontology_files` list; using the old key emits a `DeprecationWarning`.

Notes on running `ontokit bumpversion`:

* `ontokit bumpversion NEW_VERSION` updates the version IRIs, imports,
  `owl:versionInfo` and `owl:priorVersion` in all Turtle files and
  `catalog-v001.xml` files in the repository.  See the `ontokit` section of
  `docs/tools-instructions.md` for a description of what is changed.

* The current version and the base IRIs of the ontology are inferred from
  `owl:versionInfo` and `owl:versionIRI`.  Only IRIs starting with a base IRI
  are changed, which prevents imports of other ontologies from being changed.
  Use `--old-version` and `--iri` when they cannot be inferred.

* The substitutions are made line by line with regular expressions, not by
  parsing the ontology.  This keeps the formatting and comments of the files
  unchanged, but requires e.g. that `owl:priorVersion` is on the same line as
  its value.  Use `--dry-run` and `git diff` to check the result.
