"""More than one source: a package may live in its curator's repository
(tools/sources.py, and what generate.py and follow_profiles.py do with it)."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "tools"))

import follow_profiles as F  # noqa: E402
import generate  # noqa: E402
import sources as S  # noqa: E402

EXAMPLES = REPO.parent / "em-profiles" / "examples"
needs_examples = pytest.mark.skipif(not EXAMPLES.is_dir(), reason="em-profiles is not beside this repository")

OURS = {"repo": S.EM_PROFILES, "path": "profiles", "packages": "*", "curators": "CODEOWNERS"}
THEIRS = {"repo": "curatrice/my-package", "packages": ["esempio-statuaria"], "curators": ["@curatrice"]}
PACKAGE = "esempio-statuaria"


def git(path, *args):
    return subprocess.run(["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@example.org", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


def commit(path, message="x"):
    git(path, "add", "-A")
    git(path, "commit", "--allow-empty", "-m", message)
    return git(path, "rev-parse", "HEAD")


def admit(root, *sources):
    (root / "sources.json").write_text(json.dumps({"sources": list(sources)}), encoding="utf-8")


# -- the two files

def test_the_first_form_of_the_lock_is_read_and_the_new_one_is_written():
    old = S.parse_lock(json.dumps({"em-profiles": "a" * 40}))
    assert [(s.repo, s.path, s.commit) for s in old] == [(S.EM_PROFILES, "profiles", "a" * 40)]
    assert "em-profiles\": " not in S.dumps_lock(old) and S.parse_lock(S.dumps_lock(old)) == old


@pytest.mark.parametrize("change, said", [
    ({"repo": "https://github.com/a/b"}, "owner/name"),
    ({"repo": "a/.."}, "owner/name"),
    ({"path": "../elsewhere"}, "folder of the repository"),
    ({"path": "/etc"}, "folder of the repository"),
    ({"branch": "--upload-pack=x"}, "branch"),
    ({"packages": "*"}, "packages must list"),            # only em-profiles
    ({"curators": "CODEOWNERS"}, "curators must list"),
    ({"curators": ["curatrice"]}, "curators must list"),
])
def test_a_source_written_wrong_is_refused(tmp_path, change, said):
    admit(tmp_path, OURS, {**THEIRS, **change})
    with pytest.raises(S.SourcesError, match=said):
        S.read_sources(tmp_path)


def test_two_sources_cannot_claim_the_same_package(tmp_path):
    admit(tmp_path, OURS, THEIRS, {**THEIRS, "repo": "altro/pacchetto"})
    with pytest.raises(S.SourcesError, match="one id, one place"):
        S.read_sources(tmp_path)
    admit(tmp_path, OURS, THEIRS, {**THEIRS, "repo": "Curatrice/My-Package"})
    with pytest.raises(S.SourcesError, match="twice"):
        S.read_sources(tmp_path)


# -- two invented GitHub repositories, fetched as the workflows do

@pytest.fixture
def world(tmp_path, monkeypatch):
    """em-profiles with one archive (facemesh_fit, the example at hand), a curator's repository with a package, and
    this repository's frame with the index and the first-form lock of em-profiles alone."""
    pytest.importorskip("s3dgraphy.extensions")
    for k in ("GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY"):
        monkeypatch.delenv(k, raising=False)
    hub = tmp_path / "hub"
    emp, cur = hub / S.EM_PROFILES, hub / THEIRS["repo"]
    for r in (emp, cur):
        r.mkdir(parents=True)
        git(r, "init", "-q", "-b", "main")
    shutil.copytree(EXAMPLES / "facemesh_fit", emp / "profiles" / "facemesh_fit")
    shutil.copytree(EXAMPLES / PACKAGE, cur / PACKAGE)
    (cur / "tests").mkdir()
    (cur / "tests" / "conftest.py").write_text("raise SystemExit('the code of a source must not run')\n")
    commit(emp)
    commit(cur)
    root = tmp_path / "em-extensions"
    (root / "plugins").mkdir(parents=True)
    (root / ".github").mkdir()
    (root / ".github" / "CODEOWNERS").write_text("/reviewed.json @editor\n", encoding="utf-8")
    for n in ("blocklist", "reviewed"):
        (root / f"{n}.json").write_text(json.dumps({n: []}), encoding="utf-8")
    admit(root, OURS)
    monkeypatch.setattr(S, "GITHUB", hub.as_uri() + "/")
    monkeypatch.setattr(S, "REPO", root)
    monkeypatch.setattr(generate, "REPO", root)
    into, proposal = tmp_path / "checkouts", tmp_path / "proposal"
    assert S.fetch(root, into) == 0
    (root / "sources.lock.json").write_text(json.dumps({"em-profiles": git(emp, "rev-parse", "HEAD")}), encoding="utf-8")
    res = generate.generate(sources=into, root=root)
    assert res["ok"], res["problems"]

    def follow():
        """What the workflow does, up to the proposal: the exit of the step that fails, or 0."""
        shutil.rmtree(proposal, ignore_errors=True)
        return S.main(["fetch", "--into", str(into)]) or F.main(["moved", "--sources", str(into)]) or \
            F.main(["prepare", "--sources", str(into), "--proposal", str(proposal)])

    return root, emp, cur, into, proposal, follow


def _errors(res):
    return sorted(p["code"] for p in res["problems"] if p["level"] == "error")


@needs_examples
def test_a_source_admitted_then_followed(world, capsys):
    root, emp, cur, into, proposal, follow = world
    admit(root, OURS, THEIRS)
    # admitted, not yet in the lock: the index of today still holds, and it is said
    res = generate.generate(sources=into, root=root, check=True)
    assert res["ok"] and "gen_source_waits" in [p["code"] for p in res["problems"]]
    assert follow() == 0
    out = capsys.readouterr().out
    assert "moved=true" in out and "proposal=true" in out
    assert [e["id"] for e in json.loads((root / "index.json").read_text(encoding="utf-8"))["data"]] == \
        ["esempio-statuaria", "facemesh_fit"]
    heads = {S.EM_PROFILES: git(emp, "rev-parse", "HEAD"), THEIRS["repo"]: git(cur, "rev-parse", "HEAD")}
    lock = json.loads((proposal / "sources.lock.json").read_text(encoding="utf-8"))
    assert {s["repo"]: s["commit"] for s in lock["sources"]} == heads
    assert (proposal / "title.txt").read_text(encoding="utf-8").startswith(
        "The index follows curatrice/my-package: esempio-statuaria 0.1.1 enters")
    text = (proposal / "body.md").read_text(encoding="utf-8")
    ours, theirs = text.split("### curatrice/my-package")
    assert "It has not moved" in ours and "**esempio-statuaria**" in theirs and "A new source" in theirs
    assert all(f"/commit/{h}" in text for h in heads.values())
    # merged: index.yml reads every source at its commit, also when the source has gone on
    commit(cur, "later")
    assert S.main(["fetch", "--lock", "--into", str(into)]) == 0
    assert git(into / THEIRS["repo"], "rev-parse", "HEAD") == heads[THEIRS["repo"]]
    assert generate.generate(sources=into, root=root, check=True)["ok"]


@needs_examples
def test_a_package_that_changes_house_and_nothing_else(world, capsys):
    """The index is the same, byte for byte: what is proposed is the lock."""
    root, emp, cur, into, proposal, follow = world
    shutil.copytree(EXAMPLES / PACKAGE, emp / "profiles" / PACKAGE)
    commit(emp)
    assert follow() == 0
    index = (root / "index.json").read_bytes()
    git(emp, "rm", "-rq", f"profiles/{PACKAGE}")
    commit(emp, "it goes to its curator")
    admit(root, OURS, THEIRS)
    assert follow() == 0
    assert (proposal / "index.json").read_bytes() == index
    assert "where the packages come from" in (proposal / "title.txt").read_text(encoding="utf-8")
    assert f"It brings: {PACKAGE}." in (proposal / "body.md").read_text(encoding="utf-8")
    # once merged, a commit that touches no package is nothing to propose
    commit(cur, "only the README")
    assert follow() == 0 and not proposal.exists()


@needs_examples
def test_a_repository_that_is_the_package(world):
    root, emp, cur, into, proposal, follow = world
    shutil.rmtree(cur / "tests")
    for f in list((cur / PACKAGE).iterdir()):
        f.rename(cur / f.name)
    (cur / PACKAGE).rmdir()
    (cur / ".github").mkdir()
    (cur / ".github" / "x.yml").write_text("x", encoding="utf-8")
    commit(cur, "the root is the package")
    admit(root, OURS, THEIRS)
    assert follow() == 0
    assert "esempio-statuaria" in (proposal / "title.txt").read_text(encoding="utf-8")


@needs_examples
def test_an_id_in_two_sources_is_refused(world, capsys):
    root, emp, cur, into, proposal, follow = world
    admit(root, OURS, THEIRS)
    shutil.copytree(EXAMPLES / PACKAGE, emp / "profiles" / PACKAGE)
    commit(emp, "the same package")
    before = [(root / n).read_bytes() for n in F.FILES]
    assert follow() == 1
    assert "esempio-statuaria: in em-profiles and in curatrice/my-package — one id, one place" in capsys.readouterr().out
    assert not proposal.exists() and [(root / n).read_bytes() for n in F.FILES] == before


@needs_examples
def test_a_broken_source_is_named_and_nothing_is_proposed(world, capsys):
    root, emp, cur, into, proposal, follow = world
    before = [(root / n).read_bytes() for n in F.FILES]
    commit(emp, "em-profiles is well, and has moved")
    # it is not there
    admit(root, OURS, {**THEIRS, "repo": "curatrice/nowhere"})
    assert follow() == 1
    assert "FAIL curatrice/nowhere: it cannot be read" in capsys.readouterr().out
    # its folder is not there
    admit(root, OURS, {**THEIRS, "path": "packages"})
    assert follow() == 1
    assert "not a checkout of curatrice/my-package (no packages/ folder)" in capsys.readouterr().out
    # its package is not valid
    admit(root, OURS, THEIRS)
    good = (cur / PACKAGE / "profile.json").read_text(encoding="utf-8")
    (cur / PACKAGE / "profile.json").write_text("{", encoding="utf-8")
    commit(cur, "broken")
    assert follow() == 1
    assert f"FAIL curatrice/my-package/{PACKAGE}: not built" in capsys.readouterr().out
    # a file that is a link: what it points at is outside the repository
    (cur / PACKAGE / "profile.json").write_text(good, encoding="utf-8")
    (cur / PACKAGE / "README.md").unlink(missing_ok=True)
    (cur / PACKAGE / "README.md").symlink_to("/etc/hosts")
    commit(cur, "a link")
    assert follow() == 1
    assert f"curatrice/my-package: {PACKAGE}/README.md is a symbolic link" in capsys.readouterr().out
    assert not proposal.exists() and [(root / n).read_bytes() for n in F.FILES] == before


@needs_examples
def test_a_source_brings_what_it_may_and_all_of_it(world):
    root, emp, cur, into, proposal, follow = world
    admit(root, OURS, {**THEIRS, "packages": ["another"]})
    assert S.fetch(root, into) == 0
    assert _errors(generate.generate(sources=into, root=root, lock=True)) == ["gen_not_admitted", "gen_not_there"]


@needs_examples
def test_a_source_withdrawn(world, capsys):
    root, emp, cur, into, proposal, follow = world
    admit(root, OURS, THEIRS)
    assert follow() == 0
    admit(root, OURS)
    assert _errors(generate.generate(sources=into, root=root, check=True)) == ["gen_index_differs", "gen_source_gone"]
    capsys.readouterr()
    assert follow() == 0
    assert "moved=true" in capsys.readouterr().out
    text = (proposal / "body.md").read_text(encoding="utf-8")
    assert "no longer among the sources" in text and "**esempio-statuaria** (it was at 0.1.1)" in text


@needs_examples
def test_the_curator_of_a_source_may_review(world):
    """D-6: the curators of a package in its own repository are those of sources.json."""
    from s3dgraphy import extensions as X
    root, emp, cur, into, proposal, follow = world
    admit(root, OURS, THEIRS)
    assert S.fetch(root, into) == 0
    digest = X.review_digest(EXAMPLES / "facemesh_fit")["digest"]
    # the curator's own CODEOWNERS does not count
    (into / THEIRS["repo"] / ".github").mkdir()
    (into / THEIRS["repo"] / ".github" / "CODEOWNERS").write_text(f"/{PACKAGE}/ @altro\n", encoding="utf-8")

    def codes(by):
        (root / "reviewed.json").write_text(json.dumps({"reviewed": [
            {"id": "facemesh_fit", "digest": digest, "on": "2026-12-30", "by": by, "as": f"curator:{PACKAGE}"}]}),
            encoding="utf-8")
        packages = [c for s in S.read_sources(root) for c in generate.community(s, into / s.repo)]
        return [p["code"] for p in generate.review_checks(root, packages)]

    assert codes("@curatrice") == []
    assert codes("@altro") == ["gen_review_not_curator"]
