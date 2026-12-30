#!/usr/bin/env python3
"""The index follows its sources by itself — em-profiles and the repositories
of the curators, all those of ``sources.json``: the steps of
``.github/workflows/follow-profiles.yml``, here so that they can be tried on
any machine.

    python tools/sources.py fetch --into DIR
    python tools/follow_profiles.py moved   --sources DIR
    python tools/follow_profiles.py prepare --sources DIR --proposal DIR
    python tools/follow_profiles.py open    --proposal DIR [--again]

``moved``    is a source at another commit than ``sources.lock.json``, or
             admitted and not yet there? (standard library only)
``prepare``  runs ``tools/generate.py --lock``. When the generator refuses, its
             messages are shown and the exit is 1. A version already in the
             index that comes back with another content is refused too: the
             generator sees one index at a time, here there are two. When the
             index changes, or the list of the sources, DIR gets the two files, the title and the text of
             the pull request. When it does not, or on a refusal, the two
             files of this repository are left as they were.
``open``     commits the two files on the branch ``follow/em-profiles``, from
             the commit checked out, and opens the pull request or updates the
             one already open. A proposal the editor closed without merging is
             not opened again for the same commits of the sources, unless
             ``--again``. Needs ``git`` and ``gh``; it runs no code of the
             packages (standard library only).

Nothing here merges: the editor does.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

import generate  # noqa: E402
import sources as S  # noqa: E402
from sources import tell  # noqa: E402

BRANCH = "follow/em-profiles"     # the name of when the source was one: a pull request may be open on it
INDEX = "index.json"
FILES = (INDEX, S.LOCK)
BOT = ("github-actions[bot]", "41898282+github-actions[bot]@users.noreply.github.com")


def output(name: str, value: str) -> None:
    """A step output of the workflow; on a person's machine, a printed line."""
    print(f"{name}={value}")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"{name}={value}\n")


# -- what changes, from one index to the next ------------------------------

def _versions(index: Dict) -> Dict[str, str]:
    """id → its version (more than one only if the index lists more)."""
    out: Dict[str, set] = {}
    for e in index.get("data") or []:
        out.setdefault(e["id"], set()).add(e["version"])
    return {i: ", ".join(sorted(v)) for i, v in out.items()}


def changes(old: Dict, new: Dict) -> Dict[str, List]:
    was, now = _versions(old), _versions(new)

    def entries(index: Dict, eid: str) -> List[Dict]:
        return [e for e in index.get("data") or [] if e["id"] == eid]

    both = sorted(set(was) & set(now))
    return {
        "moved": [(i, was[i], now[i]) for i in both if was[i] != now[i]],
        "enter": [(i, now[i]) for i in sorted(set(now) - set(was))],
        "leave": [(i, was[i]) for i in sorted(set(was) - set(now))],
        "other": [(i, now[i]) for i in both if was[i] == now[i] and entries(old, i) != entries(new, i)],
    }


def reused(old: Dict, new: Dict) -> List[str]:
    """The versions already in the index that come back with another content."""
    def contents(index: Dict) -> Dict[tuple, str]:
        out = {}
        for e in index.get("data") or []:
            platforms = tuple(e.get("platforms") or ())
            out[(e["id"], "", e["version"], platforms)] = e.get("content_hash")
            for name, s in (e.get("sections") or {}).items():
                out[(e["id"], name, s.get("version"), platforms)] = s.get("digest")
        return out

    was, now = contents(old), contents(new)
    out = []
    for key in sorted(now, key=str):
        eid, section, version, _platforms = key
        if key in was and was[key] != now[key]:
            what = f"[{section}] {version}" if section else version
            out.append(f"{eid}: {what} is already in the index with another content — a version is never "
                       "reused: give it a new version in its repository")
    return out


def news(before: List[S.Source], after: List[S.Source]) -> List[Tuple[S.Source, str, Optional[S.Source]]]:
    """Every source now or before, what happened to it (``moved``, ``new``,
    ``still``, ``gone``) and how it was."""
    was = {s.repo: s for s in before}
    out = []
    for s in after:
        old = was.pop(s.repo, None)
        out.append((s, "new" if not old else "still" if (old.commit, old.path) == (s.commit, s.path) else "moved", old))
    return out + [(s, "gone", s) for s in was.values()]


def title(ch: Dict[str, List], sources: List) -> str:
    bits = [f"{i} {a} → {b}" for i, a, b in ch["moved"]] + [f"{i} {v} enters" for i, v in ch["enter"]] + \
           [f"{i} leaves" for i, _v in ch["leave"]] + [f"{i} {v}, its entry" for i, v in ch["other"]]
    who = ", ".join(s.name for s, what, _old in sources if what != "still") or "its sources"
    text = f"The index follows {who}: " + (
        "; ".join(bits) or ("the lists" if all(what in ("moved", "still") for _s, what, _old in sources) else
                            "where the packages come from"))
    if len(text) <= 120:
        return text
    text = f"The index follows {who}: {len(bits)} packages change"
    return text if len(text) <= 120 else f"The index follows its sources: {len(bits)} packages change"


def body(ch: Dict[str, List], sources: List, homes: Dict[str, str]) -> str:
    """The text of the pull request: source by source, then what leaves.
    ``homes``: the id of a package → the repository it comes from."""
    lines = {}
    for i, a, b in ch["moved"]:
        lines[i] = f"- **{i}**: from {a} to {b}"
    for i, v in ch["enter"]:
        lines[i] = f"- **{i}** {v} enters the index"
    for i, v in ch["other"]:
        lines[i] = f"- **{i}** {v}: same version, something else in its entry changes"
    out = ["A source of the packages has moved, and this is the index that follows. When the editor merges this pull request, the packages are "
           "signed and published.", ""]
    for s, what, old in sources:
        url = f"{S.GITHUB}{s.repo}"
        out += [f"### {s.name}", ""]
        if what == "gone":
            out += ["It is no longer among the sources (`sources.json`).", ""]
            continue
        commit = f"{url}/commit/{s.commit}"
        if what == "still":
            out += [f"It has not moved: {commit}"]
        elif what == "new":
            brings = ", ".join(sorted(i for i, repo in homes.items() if repo == s.repo))
            out += [f"A new source, read here for the first time. It brings: {brings}. Its commit: {commit}"]
        else:
            out += [f"Its commit now: {commit}", "",
                    f"What changed there since the last index: {url}/compare/{old.commit}...{s.commit}"]
        mine = [lines.pop(i) for i in sorted(lines) if homes.get(i) == s.repo]
        out += ["", *(mine or ([] if what == "still" else ["No entry of its packages changes."])), ""]
    if lines:
        out += ["### Plugins of this repository", "", *[lines[i] for i in sorted(lines)], ""]
    if ch["leave"]:
        out += ["### Packages that leave the index", "", *[f"- **{i}** (it was at {v})" for i, v in ch["leave"]], ""]
    out += ["**Checks.** Before opening this pull request the workflow ran `tools/generate.py --check` and "
            "`pytest -q` on these two files, and both passed. GitHub does not start the checks of a pull request "
            "opened by a workflow until somebody approves them: «Approve workflows to run», below, runs them again.",
            "", f"Do not work on the branch `{BRANCH}`: it is written again when a source moves. To refuse this "
            "proposal, close it: it comes back only with a new commit in one of the sources."]
    return "\n".join(out) + "\n"


# -- the three steps -------------------------------------------------------

def moved(sources: Optional[Path], em_profiles: Optional[Path]) -> int:
    root = generate.REPO
    try:
        admitted, locked = S.read_sources(root), {s.repo: s for s in S.read_lock(root) or []}
    except S.SourcesError as exc:
        tell(f"FAIL {exc}")
        return 1
    said, behind, bad = [], False, []
    for s in admitted:
        place = S.checkout(s.repo, sources, em_profiles, beside=root.parent)
        head, old = S.git(place, "rev-parse", "HEAD"), locked.pop(s.repo, None)
        if not head:
            bad.append(f"FAIL {s.repo}: {place} is not a git checkout")
            continue
        same = bool(old) and (old.commit, old.path) == (head, s.path)
        behind = behind or not same
        said.append(f"{s.name} is at {head[:12]}: " + ("the index already follows it." if same else
                    "the index is behind." if old else "a new source."))
    if bad:
        tell("\n".join(bad))
        return 1
    said += [f"{s.name} is no longer among the sources." for s in locked.values()]
    output("moved", "true" if behind or locked else "false")
    tell("\n\n".join(said))
    return 0


def prepare(sources: Optional[Path], em_profiles: Optional[Path], proposal: Path) -> int:
    root = generate.REPO
    before = {n: (root / n).read_bytes() for n in FILES}

    def put_back() -> None:
        for n, data in before.items():
            (root / n).write_bytes(data)

    try:
        res = generate.generate(em_profiles, sources=sources, root=root, lock=True)
        generate.report(res)
        old = json.loads(before[INDEX])
        new = json.loads((root / INDEX).read_text(encoding="utf-8"))
        was = S.parse_lock(before[S.LOCK].decode("utf-8"))
        now = S.read_lock(root) or []
    except S.SourcesError as exc:
        put_back()
        tell(f"FAIL {exc}")
        return 1
    except BaseException:
        put_back()
        raise
    refusals = [p["en"] for p in res["problems"] if p["level"] == "error"] if not res["ok"] else reused(old, new)
    if refusals:
        put_back()
        tell("No pull request: the index cannot follow its sources.\n\n```\n" +
             "\n".join(f"FAIL {x}" for x in refusals) + "\n```")
        return 1
    # a source that enters, leaves or changes folder is proposed also when the index stays the same:
    # the lock must say where the packages come from
    if (root / INDEX).read_bytes() == before[INDEX] and \
            {(s.repo, s.path) for s in was} == {(s.repo, s.path) for s in now}:
        put_back()
        output("proposal", "false")
        tell("The sources have moved, but the index is the same: nothing to propose.")
        return 0
    ch, what = changes(old, new), news(was, now)
    proposal.mkdir(parents=True, exist_ok=True)
    for n in FILES:
        shutil.copy(root / n, proposal / n)
    (proposal / "title.txt").write_text(title(ch, what) + "\n", encoding="utf-8")
    homes = {b["id"]: b["source"] for b in res["built"] if b["source"]}
    (proposal / "body.md").write_text(body(ch, what, homes), encoding="utf-8")
    output("proposal", "true")
    tell(title(ch, what))
    return 0


def run(*args: str) -> str:
    """A command of ``git`` or ``gh``; on an error, its own words."""
    r = subprocess.run(args, cwd=str(generate.REPO), capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"{' '.join(args[:3])}: {(r.stderr or r.stdout).strip()}")
    return r.stdout.strip()


def open_pr(proposal: Path, again: bool = False) -> int:
    root = generate.REPO
    at = S.parse_lock((proposal / S.LOCK).read_text(encoding="utf-8"))
    name = (proposal / "title.txt").read_text(encoding="utf-8").strip()
    text = (proposal / "body.md").resolve()
    # a fork may have a branch of the same name: only this repository's own count
    prs = [p for p in json.loads(run("gh", "pr", "list", "--head", BRANCH, "--state", "all", "--limit", "100",
                                     "--json", "number,state,body,url,isCrossRepository"))
           if not p["isCrossRepository"]]
    current = next((p for p in prs if p["state"] == "OPEN"), None)
    refused = next((p for p in prs if p["state"] == "CLOSED"
                    and all(f"/commit/{s.commit}" in p["body"] for s in at)), None)
    if refused and not current and not again:
        tell(f"The editor closed {refused['url']} for these commits of the sources: not opened again.")
        return 0

    run("git", "switch", "-C", BRANCH)
    for n in FILES:
        shutil.copy(proposal / n, root / n)
    run("git", "add", *FILES)
    run("git", "-c", f"user.name={BOT[0]}", "-c", f"user.email={BOT[1]}", "commit",
        "-m", name, "-m", "\n".join(f"{s.name} at {s.commit}" for s in at))
    same = False
    if run("git", "ls-remote", "origin", f"refs/heads/{BRANCH}"):
        run("git", "fetch", "--depth", "1", "origin", f"refs/heads/{BRANCH}")
        same = run("git", "rev-parse", "FETCH_HEAD^{tree}") == run("git", "rev-parse", "HEAD^{tree}")
    if current and same:
        tell(f"{current['url']} already proposes this index.")
        return 0
    # also when the content is the same: a branch left by an earlier pull request starts again from main
    run("git", "push", "--force", "origin", f"HEAD:refs/heads/{BRANCH}")
    if current:
        run("gh", "api", "-X", "PATCH", f"repos/{{owner}}/{{repo}}/pulls/{current['number']}",
            "-f", f"title={name}", "-F", f"body=@{text}")
        tell(f"Updated {current['url']}: {name}")
        return 0
    try:
        url = run("gh", "pr", "create", "--base", "main", "--head", BRANCH, "--title", name,
                  "--body-file", str(text))
    except RuntimeError as exc:
        if "not permitted to create" in str(exc):
            raise RuntimeError(f"{exc}\nThe branch {BRANCH} is ready, but GitHub does not let the workflows of this "
                               "repository open pull requests. An owner switches it on, in the organization and then "
                               "here: Settings ▸ Actions ▸ General ▸ Allow GitHub Actions to create and approve "
                               "pull requests.") from exc
        raise
    tell(f"Opened {url}: {name}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="The index follows its sources: a pull request, never a merge")
    sub = ap.add_subparsers(dest="step", required=True)
    for step in ("moved", "prepare", "open"):
        p = sub.add_parser(step)
        if step != "open":
            p.add_argument("--sources", type=Path, help="the checkouts made by tools/sources.py fetch")
            p.add_argument("--em-profiles", type=Path, help="a checkout of ExtendedMatrix/em-profiles, if elsewhere")
        if step != "moved":
            p.add_argument("--proposal", type=Path, required=True, help="the folder of the proposal")
        if step == "open":
            p.add_argument("--again", action="store_true", help="also when the editor closed the same proposal")
    a = ap.parse_args(argv)
    if a.step == "moved":
        return moved(a.sources, a.em_profiles)
    if a.step == "prepare":
        return prepare(a.sources, a.em_profiles, a.proposal)
    try:
        return open_pr(a.proposal, a.again)
    except (RuntimeError, S.SourcesError) as exc:
        tell(f"FAIL {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
