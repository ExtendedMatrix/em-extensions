"""The index that follows em-profiles by itself (tools/follow_profiles.py)."""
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


def git(path, *args):
    return subprocess.run(["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@example.org", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


def commit(path, message="x"):
    git(path, "add", "-A")
    git(path, "commit", "--allow-empty", "-m", message)
    return git(path, "rev-parse", "HEAD")


def entry(eid, version, content="a", **more):
    return dict(id=eid, version=version, content_hash=content,
                sections={"data": {"version": version, "digest": content}}, **more)


@pytest.fixture
def frame(tmp_path, monkeypatch):
    """This repository's frame at the lock (in its first form) of an empty em-profiles, both under git."""
    for k in ("GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY"):
        monkeypatch.delenv(k, raising=False)
    emp = tmp_path / "em-profiles"
    (emp / "profiles").mkdir(parents=True)
    (emp / "profiles" / "README.md").write_text("x", encoding="utf-8")
    git(tmp_path, "init", "-q", "-b", "main", str(emp))
    head = commit(emp)
    root = tmp_path / "em-extensions"
    (root / "plugins").mkdir(parents=True)
    for n in ("blocklist.json", "reviewed.json"):
        shutil.copy(REPO / n, root / n)
    (root / "sources.json").write_text(json.dumps({"sources": [
        {"repo": S.EM_PROFILES, "path": "profiles", "packages": "*", "curators": "CODEOWNERS"}]}), encoding="utf-8")
    (root / ".gitignore").write_text("dist/\n", encoding="utf-8")
    (root / "index.json").write_text('{"version": "v1", "blocklist": [], "data": []}', encoding="utf-8")
    (root / "sources.lock.json").write_text(json.dumps({"em-profiles": head}, indent=2) + "\n", encoding="utf-8")
    git(tmp_path, "init", "-q", "-b", "main", str(root))
    commit(root)
    monkeypatch.setattr(generate, "REPO", root)
    return root, emp, tmp_path / "proposal"


# -- what changes, in words

def test_what_changes_is_said_in_plain_words():
    old = {"data": [entry("a", "0.1.0"), entry("b", "1.0"), entry("c", "2.0"), entry("d", "3.0")]}
    new = {"data": [entry("a", "0.2.0", "z"), entry("c", "2.0", reviewed={"by": "@x"}), entry("d", "3.0"),
                    entry("e", "0.1.0")]}
    ch = F.changes(old, new)
    assert ch == {"moved": [("a", "0.1.0", "0.2.0")], "enter": [("e", "0.1.0")], "leave": [("b", "1.0")],
                  "other": [("c", "2.0")]}
    emp = [S.Source(S.EM_PROFILES, "profiles", commit=n * 40) for n in "12"]
    what = F.news(emp[:1], emp[1:])
    assert F.title(ch, what) == "The index follows em-profiles: a 0.1.0 → 0.2.0; e 0.1.0 enters; b leaves; c 2.0, its entry"
    text = F.body(ch, what, {i: S.EM_PROFILES for i in "ace"})
    assert "**a**: from 0.1.0 to 0.2.0" in text and "commit/" + "2" * 40 in text
    assert "compare/" + "1" * 40 + "..." + "2" * 40 in text
    many = dict(ch, enter=[(f"package-{n}", "0.1.0") for n in range(20)])
    assert F.title(many, what) == "The index follows em-profiles: 23 packages change"


def test_a_version_already_in_the_index_never_changes_content():
    old = {"data": [entry("a", "0.1.0")]}
    assert F.reused(old, {"data": [entry("a", "0.1.0"), entry("b", "0.1.0", "z")]}) == []
    assert F.reused(old, {"data": [entry("a", "0.2.0", "z")]}) == []
    said = F.reused(old, {"data": [entry("a", "0.1.0", "z")]})
    assert len(said) == 2 and "[data] 0.1.0" in said[1]


# -- the three cases: at the lock, ahead with a valid package, a package refused

def test_at_the_lock_nothing_happens(frame, capsys):
    root, emp, _ = frame
    assert F.main(["moved", "--em-profiles", str(emp)]) == 0
    assert "moved=false" in capsys.readouterr().out
    commit(emp, "a change")
    assert F.main(["moved", "--em-profiles", str(emp)]) == 0
    assert "moved=true" in capsys.readouterr().out


@needs_examples
def test_ahead_with_a_valid_package(frame, capsys):
    pytest.importorskip("s3dgraphy.extensions")
    root, emp, proposal = frame
    # the first index, then a commit of em-profiles that touches no package: nothing to propose
    assert generate.main(["--em-profiles", str(emp)]) == 0
    lock = (root / "sources.lock.json").read_bytes()
    commit(emp, "only the guide")
    assert F.main(["prepare", "--em-profiles", str(emp), "--proposal", str(proposal)]) == 0
    assert "proposal=false" in capsys.readouterr().out and not proposal.exists()
    assert (root / "sources.lock.json").read_bytes() == lock
    # a package enters
    package = emp / "profiles" / "esempio-statuaria"
    shutil.copytree(EXAMPLES / "esempio-statuaria", package)
    head = commit(emp, "a package")
    assert F.main(["prepare", "--em-profiles", str(emp), "--proposal", str(proposal)]) == 0
    assert "proposal=true" in capsys.readouterr().out
    assert json.loads((proposal / "sources.lock.json").read_text(encoding="utf-8")) == {
        "sources": [{"repo": S.EM_PROFILES, "path": "profiles", "commit": head}]}
    data = json.loads((proposal / "index.json").read_text(encoding="utf-8"))["data"]
    assert [e["id"] for e in data] == ["esempio-statuaria"]
    assert "esempio-statuaria" in (proposal / "title.txt").read_text(encoding="utf-8")
    assert head in (proposal / "body.md").read_text(encoding="utf-8")
    assert generate.main(["--em-profiles", str(emp), "--check"]) == 0
    # the package changes and keeps its version: refused, and the files stay as they were
    before = [(root / n).read_bytes() for n in F.FILES]
    capsys.readouterr()
    profile = package / "profile.json"
    doc = json.loads(profile.read_text(encoding="utf-8"))
    doc["description"]["en"] = "Another description."
    profile.write_text(json.dumps(doc), encoding="utf-8")
    commit(emp, "the same version, another content")
    assert F.main(["prepare", "--em-profiles", str(emp), "--proposal", str(proposal)]) == 1
    assert "never reused" in capsys.readouterr().out
    assert [(root / n).read_bytes() for n in F.FILES] == before


@needs_examples
def test_a_package_refused_fails_with_the_generator_s_message(frame, capsys):
    pytest.importorskip("s3dgraphy.extensions")
    root, emp, proposal = frame
    before = [(root / n).read_bytes() for n in F.FILES]
    shutil.copytree(EXAMPLES / "esempio-statuaria", emp / "profiles" / "esempio-statuaria")
    (emp / "profiles" / "esempio-statuaria" / "profile.json").write_text("{", encoding="utf-8")
    commit(emp, "a broken package")
    assert F.main(["prepare", "--em-profiles", str(emp), "--proposal", str(proposal)]) == 1
    assert "FAIL profiles/esempio-statuaria: not built" in capsys.readouterr().out
    assert not proposal.exists() and [(root / n).read_bytes() for n in F.FILES] == before


# -- the pull request: git is real (a bare origin), gh is played

@pytest.fixture
def github(frame, tmp_path, monkeypatch):
    root, emp, proposal = frame
    origin = tmp_path / "origin.git"
    git(tmp_path, "init", "-q", "--bare", str(origin))
    git(root, "remote", "add", "origin", str(origin))
    git(root, "push", "-q", "origin", "main")
    prs, calls, real = [], [], F.run

    def run(*args):
        if args[0] != "gh":
            return real(*args)
        calls.append(args[1:3])
        if args[1:3] == ("pr", "list"):
            return json.dumps(prs)
        if args[1:3] == ("pr", "create"):
            text = Path(args[args.index("--body-file") + 1]).read_text(encoding="utf-8")
            prs.insert(0, {"number": len(prs) + 1, "state": "OPEN", "body": text, "url": f"pr/{len(prs) + 1}",
                           "isCrossRepository": False})
            return prs[0]["url"]
        assert args[1:4] == ("api", "-X", "PATCH")
        return ""

    monkeypatch.setattr(F, "run", run)

    def propose(sha, content="a", *more):
        git(root, "switch", "-q", "main")   # as the workflow: always from main
        proposal.mkdir(exist_ok=True)
        (proposal / "index.json").write_text(content, encoding="utf-8")
        (proposal / "sources.lock.json").write_text(json.dumps({"em-profiles": sha}), encoding="utf-8")
        (proposal / "title.txt").write_text("a title\n", encoding="utf-8")
        (proposal / "body.md").write_text(f"https://example.org/commit/{sha}\n", encoding="utf-8")
        calls.clear()
        return F.main(["open", "--proposal", str(proposal), *more])

    return root, origin, prs, calls, propose


def test_one_pull_request_opened_then_updated_never_doubled(github):
    root, origin, prs, calls, propose = github
    assert propose("1" * 40) == 0
    assert len(prs) == 1 and calls == [("pr", "list"), ("pr", "create")]
    assert git(origin, "diff", "--name-only", "main", F.BRANCH).split() == list(F.FILES)
    first = git(origin, "rev-parse", F.BRANCH)
    # an hour later, the same: nothing is written
    assert propose("1" * 40) == 0
    assert calls == [("pr", "list")] and git(origin, "rev-parse", F.BRANCH) == first
    # em-profiles moves again: the same pull request, one commit over main
    assert propose("2" * 40, "b") == 0
    assert calls == [("pr", "list"), ("api", "-X")] and len(prs) == 1
    assert git(origin, "rev-list", "--count", f"main..{F.BRANCH}") == "1"
    assert git(origin, "show", f"{F.BRANCH}:index.json") == "b"


def test_a_proposal_the_editor_closed_stays_closed(github):
    root, origin, prs, calls, propose = github
    # a fork's pull request from a branch of the same name is not ours
    prs.append({"number": 9, "state": "OPEN", "body": "", "url": "pr/9", "isCrossRepository": True})
    assert propose("1" * 40) == 0 and calls[-1] == ("pr", "create")
    prs[0]["state"] = "CLOSED"
    assert propose("1" * 40) == 0 and calls == [("pr", "list")]
    assert propose("2" * 40, "b") == 0 and calls[-1] == ("pr", "create")
    prs[0]["state"] = "CLOSED"
    assert propose("2" * 40, "b", "--again") == 0 and calls[-1] == ("pr", "create")


def test_a_proposal_closed_comes_back_when_any_source_moves(github):
    root, origin, prs, calls, propose = github
    proposal = root.parent / "proposal"

    def two(ours, theirs):
        git(root, "switch", "-q", "main")
        proposal.mkdir(exist_ok=True)
        lock = [S.Source(S.EM_PROFILES, "profiles", commit=ours), S.Source("a/b", commit=theirs)]
        (proposal / "index.json").write_text(ours + theirs, encoding="utf-8")
        (proposal / "sources.lock.json").write_text(S.dumps_lock(lock), encoding="utf-8")
        (proposal / "title.txt").write_text("a title\n", encoding="utf-8")
        (proposal / "body.md").write_text(
            F.body({"moved": [], "enter": [], "leave": [], "other": []}, F.news([], lock), {}), encoding="utf-8")
        calls.clear()
        return F.main(["open", "--proposal", str(proposal)])

    assert two("1" * 40, "2" * 40) == 0 and calls[-1] == ("pr", "create")
    prs[0]["state"] = "CLOSED"
    assert two("1" * 40, "2" * 40) == 0 and calls == [("pr", "list")]
    assert two("1" * 40, "3" * 40) == 0 and calls[-1] == ("pr", "create") and len(prs) == 2


def test_when_github_does_not_let_workflows_open_pull_requests(github, monkeypatch, capsys):
    root, origin, prs, calls, propose = github
    played = F.run

    def run(*args):
        if args[1:3] == ("pr", "create"):
            raise RuntimeError("gh pr create: GitHub Actions is not permitted to create or approve pull requests")
        return played(*args)

    monkeypatch.setattr(F, "run", run)
    assert propose("1" * 40) == 1
    assert "Settings ▸ Actions ▸ General" in capsys.readouterr().out
    monkeypatch.setattr(F, "run", played)     # switched on: the next hour opens it
    assert propose("1" * 40) == 0 and len(prs) == 1
