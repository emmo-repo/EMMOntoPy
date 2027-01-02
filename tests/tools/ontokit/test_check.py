"""Tests for the `ontokit check` sub-command."""

import subprocess
import sys

ONTOLOGY = """\
@prefix : <https://example.org/demo#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix skos: <http://www.w3.org/2004/02/skos/core#> .

<https://example.org/demo> a owl:Ontology .

skos:prefLabel a owl:AnnotationProperty .

:MyClass a owl:Class ;
    skos:prefLabel "MyClass"@en .
"""


def make_repo(root):
    """Create a minimal ontology repository in `root`."""
    (root / ".ontokit_conf.yml").write_text(
        "ONTOLOGY_NAME: demo\n", encoding="utf8"
    )
    (root / "demo.ttl").write_text(ONTOLOGY, encoding="utf8")


def test_check(tmp_path):
    """`ontokit check` should run emmocheck on {ONTOLOGY_NAME}.ttl."""
    from ontopy.testutils import get_tool_module

    ontokit = get_tool_module("ontokit")
    make_repo(tmp_path)

    # MyClass has no description, so test_description fails
    assert ontokit.main(["check", str(tmp_path)]) == 1
    assert ontokit.main(["check", str(tmp_path), "-s", "test_*", "-v"]) == 0

    # emmocheck configuration is found in .github/
    (tmp_path / ".github").mkdir()
    conffile = tmp_path / ".github" / "emmocheck_conf.yml"
    conffile.write_text("skip:\n  - test_description\n", encoding="utf8")
    assert ontokit.main(["check", str(tmp_path)]) == 0
    assert (
        ontokit.main(
            ["check", str(tmp_path), "--enable=test_description", "-i"]
        )
        == 1
    )

    # Explicit configuration file
    other = tmp_path / "other.yml"
    other.write_text("{}\n", encoding="utf8")
    assert ontokit.main(["check", str(tmp_path), "-c", str(other)]) == 1


def test_check_errors(tmp_path):
    """Missing configuration or ontology should give non-zero status."""
    from ontopy.testutils import get_tool_module, rootdir

    ontokit = get_tool_module("ontokit")
    assert ontokit.main(["check", str(tmp_path)]) == 1

    (tmp_path / ".ontokit_conf.yml").write_text(
        "ONTOLOGY_NAME: demo\n", encoding="utf8"
    )
    assert ontokit.main(["check", str(tmp_path)]) == 1

    # The exit status is also returned from the command line
    proc = subprocess.run(
        [sys.executable, str(rootdir / "tools" / "ontokit"), "check"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1
    assert "Missing ontology file" in proc.stderr
