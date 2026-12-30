#!/usr/bin/env python3
"""The index follows em-profiles by itself: the steps of
``.github/workflows/follow-profiles.yml``, here so that they can be tried on
any machine.

    python tools/follow_profiles.py moved   --em-profiles PATH
    python tools/follow_profiles.py prepare --em-profiles PATH --proposal DIR
    python tools/follow_profiles.py open    --proposal DIR [--again]

``moved``    is the checkout of em-profiles at another commit than
             ``sources.lock.json``? (standard library only)
``prepare``  runs ``tools/generate.py --lock``. When the generator refuses, its
             messages are shown and the exit is 1. A version already in the
             index that comes back with another content is refused too: the
             generator sees one index at a time, here there are two. When the
             index changes, DIR gets the two files, the title and the text of
             the pull request. When it does not, or on a refusal, the two
             files of this repository are left as they were.
``open``     commits the two files on the branch ``follow/em-profiles``, from
             the commit checked out, and opens the pull request or updates the
             one already open. A proposal the editor closed without merging is
             not opened again for the same em-profiles commit, unless
             ``--again``. Needs ``git`` and ``gh``; it runs no code of the
             packages (standard library only).

Nothing here merges: the editor does.
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

import generate  # noqa: E402

BRANCH = "follow/em-profiles"
INDEX = "index.json"
FILES = (INDEX, generate.LOCK)
PROFILES_URL = "https://github.com/ExtendedMatrix/em-profiles"
BOT = ("github-actions[bot]", "41898282+github-actions[bot]@users.noreply.github.com")


def output(name: str, value: str) -> None:
    """A step output of the workflow; on a person's machine, a printed line."""
    print(f"{name}={value}")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"{name}={value}\n")


def tell(text: str) -> None:
    """On the terminal and on the page of the run."""
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text + "\n\n")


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
                       "reused: give it a new version in em-profiles")
    return out


def title(ch: Dict[str, List]) -> str:
    bits = [f"{i} {a} → {b}" for i, a, b in ch["moved"]] + [f"{i} {v} enters" for i, v in ch["enter"]] + \
           [f"{i} leaves" for i, _v in ch["leave"]] + [f"{i} {v}, its entry" for i, v in ch["other"]]
    text = "The index follows em-profiles: " + ("; ".join(bits) or "the lists")
    return text if len(text) <= 120 else f"The index follows em-profiles: {len(bits)} packages change"


def body(ch: Dict[str, List], before: Optional[str], head: str) -> str:
    out = ["em-profiles has moved, and this is the index that follows it. When the editor merges this pull "
           "request, the packages are signed and published.", ""]
    for key, heading, line in (
            ("moved", "Packages with a new version", lambda x: f"- **{x[0]}**: from {x[1]} to {x[2]}"),
            ("enter", "Packages that enter the index", lambda x: f"- **{x[0]}** {x[1]}"),
            ("leave", "Packages that leave the index", lambda x: f"- **{x[0]}** (it was at {x[1]})"),
            ("other", "Same version, something else in the entry changes", lambda x: f"- **{x[0]}** {x[1]}")):
        if ch[key]:
            out += [f"### {heading}", "", *[line(x) for x in ch[key]], ""]
    if not any(ch.values()):
        out += ["No package changes; the rest of the index does.", ""]
    out += [f"The em-profiles commit: {PROFILES_URL}/commit/{head}"]
    if before:
        out += ["", f"What changed there since the last index: {PROFILES_URL}/compare/{before}...{head}"]
    out += ["", "**Checks.** Before opening this pull request the workflow ran `tools/generate.py --check` and "
            "`pytest -q` on these two files, and both passed. GitHub does not start the checks of a pull request "
            "opened by a workflow until somebody approves them: «Approve workflows to run», below, runs them again.",
            "", f"Do not work on the branch `{BRANCH}`: it is written again when em-profiles moves. To refuse this "
            "proposal, close it: it comes back only with a new commit in em-profiles."]
    return "\n".join(out) + "\n"


# -- the three steps -------------------------------------------------------

def moved(em_profiles: Path) -> int:
    head = generate.git(em_profiles, "rev-parse", "HEAD")
    if not head:
        print(f"FAIL {em_profiles}: not a git checkout", file=sys.stderr)
        return 1
    same = head == generate.read_lock(generate.REPO).get("em-profiles")
    output("moved", "false" if same else "true")
    tell(f"em-profiles is at {head[:12]}: " + ("the index already follows it." if same else "the index is behind."))
    return 0


def prepare(em_profiles: Path, proposal: Path) -> int:
    root = generate.REPO
    before = {n: (root / n).read_bytes() for n in FILES}

    def put_back() -> None:
        for n, data in before.items():
            (root / n).write_bytes(data)

    said = io.StringIO()
    try:
        with contextlib.redirect_stdout(said):
            code = generate.main(["--em-profiles", str(em_profiles), "--lock"])
    except BaseException:
        print(said.getvalue(), end="")
        put_back()
        raise
    print(said.getvalue(), end="")
    old = json.loads(before[INDEX])
    if code:
        refusals = [x for x in said.getvalue().splitlines() if x.startswith("FAIL")]
    else:
        new = json.loads((root / INDEX).read_text(encoding="utf-8"))
        refusals = [f"FAIL {x}" for x in reused(old, new)]
    if code or refusals:
        put_back()
        tell("No pull request: the index cannot follow em-profiles.\n\n```\n" + "\n".join(refusals) + "\n```")
        return 1
    if (root / INDEX).read_bytes() == before[INDEX]:
        put_back()
        output("proposal", "false")
        tell("em-profiles has moved, but the index is the same: nothing to propose.")
        return 0
    head = generate.read_lock(root)["em-profiles"]
    ch = changes(old, new)
    proposal.mkdir(parents=True, exist_ok=True)
    for n in FILES:
        shutil.copy(root / n, proposal / n)
    (proposal / "title.txt").write_text(title(ch) + "\n", encoding="utf-8")
    (proposal / "body.md").write_text(body(ch, json.loads(before[generate.LOCK]).get("em-profiles"), head),
                                      encoding="utf-8")
    output("proposal", "true")
    tell(title(ch))
    return 0


def run(*args: str) -> str:
    """A command of ``git`` or ``gh``; on an error, its own words."""
    r = subprocess.run(args, cwd=str(generate.REPO), capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"{' '.join(args[:3])}: {(r.stderr or r.stdout).strip()}")
    return r.stdout.strip()


def open_pr(proposal: Path, again: bool = False) -> int:
    root = generate.REPO
    head = json.loads((proposal / generate.LOCK).read_text(encoding="utf-8"))["em-profiles"]
    name = (proposal / "title.txt").read_text(encoding="utf-8").strip()
    text = (proposal / "body.md").resolve()
    # a fork may have a branch of the same name: only this repository's own count
    prs = [p for p in json.loads(run("gh", "pr", "list", "--head", BRANCH, "--state", "all", "--limit", "100",
                                     "--json", "number,state,body,url,isCrossRepository"))
           if not p["isCrossRepository"]]
    current = next((p for p in prs if p["state"] == "OPEN"), None)
    refused = next((p for p in prs if p["state"] == "CLOSED" and f"/commit/{head}" in p["body"]), None)
    if refused and not current and not again:
        tell(f"The editor closed {refused['url']} for this em-profiles commit: not opened again.")
        return 0

    run("git", "switch", "-C", BRANCH)
    for n in FILES:
        shutil.copy(proposal / n, root / n)
    run("git", "add", *FILES)
    run("git", "-c", f"user.name={BOT[0]}", "-c", f"user.email={BOT[1]}", "commit",
        "-m", name, "-m", f"em-profiles at {head}")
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
    ap = argparse.ArgumentParser(description="The index follows em-profiles: a pull request, never a merge")
    sub = ap.add_subparsers(dest="step", required=True)
    for step in ("moved", "prepare", "open"):
        p = sub.add_parser(step)
        if step != "open":
            p.add_argument("--em-profiles", type=Path, required=True, help="a checkout of ExtendedMatrix/em-profiles")
        if step != "moved":
            p.add_argument("--proposal", type=Path, required=True, help="the folder of the proposal")
        if step == "open":
            p.add_argument("--again", action="store_true", help="also when the editor closed the same proposal")
    a = ap.parse_args(argv)
    if a.step == "moved":
        return moved(a.em_profiles)
    if a.step == "prepare":
        return prepare(a.em_profiles, a.proposal)
    try:
        return open_pr(a.proposal, a.again)
    except RuntimeError as exc:
        tell(f"FAIL {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
