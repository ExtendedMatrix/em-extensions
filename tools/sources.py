#!/usr/bin/env python3
"""Where the community packages come from: em-profiles, and the repositories
of the curators who keep their package at home (standard library only).

    python tools/sources.py fetch [--into .sources] [--lock]

``sources.json``       the sources the editors admit. Each has ``repo`` (a
    public GitHub repository, ``owner/name``), ``branch`` (default ``main``),
    ``path`` (the folder of the packages, or the folder of the one package;
    ``.`` is the root), ``packages`` (the ids it may bring) and ``curators``
    (their GitHub handles). Only em-profiles, which the editors keep, may say
    ``"*"`` for the packages and ``"CODEOWNERS"`` for the curators.
``sources.lock.json``  what the index is made from: ``repo``, ``path`` and
    ``commit`` of each source. The first form, ``{"em-profiles": commit}``,
    is still read; it is written in the new one.

``fetch`` puts each source in ``.sources/<owner>/<name>``, at the head of its
branch or, with ``--lock``, at the commit of the lock. When one cannot be
read it says which and why, goes on with the others, and the exit is 1.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Dict, List, Optional, Tuple

REPO = Path(__file__).resolve().parents[1]
SOURCES = "sources.json"
LOCK = "sources.lock.json"
EM_PROFILES = "ExtendedMatrix/em-profiles"
GITHUB = "https://github.com/"
HANDLE = re.compile(r"^@[A-Za-z0-9][A-Za-z0-9-]*(/[A-Za-z0-9._-]+)?$")
_REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*/(?!\.{1,2}$)[A-Za-z0-9._-]+$")
_BRANCH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$")
_COMMIT = re.compile(r"^[0-9a-f]{40}$")


class SourcesError(Exception):
    """``sources.json`` or ``sources.lock.json`` cannot be used: the message says why."""


@dataclass(frozen=True)
class Source:
    repo: str
    path: str = "."
    branch: str = "main"
    packages: Optional[Tuple[str, ...]] = None     # None: any (em-profiles)
    curators: Optional[Tuple[str, ...]] = None     # None: its CODEOWNERS (em-profiles)
    commit: Optional[str] = None                   # from the lock

    @property
    def name(self) -> str:
        return short(self.repo)

    def may_bring(self, eid: str) -> bool:
        return self.packages is None or eid in self.packages


def short(repo: str) -> str:
    """How a source is called: ``em-profiles``, or ``owner/name`` in full."""
    return repo.split("/", 1)[1] if repo.startswith("ExtendedMatrix/") else repo


def _read(f: Path) -> object:
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SourcesError(f"{f.name}: {exc}") from exc


def _path(value: object, where: str) -> str:
    p = PurePosixPath(value) if isinstance(value, str) and value else None
    if p is None or p.is_absolute() or ".." in p.parts or "\\" in str(p):
        raise SourcesError(f"{where}: path must be a folder of the repository, not {value!r}")
    return str(p)


def _rows(doc: object, name: str) -> List[Dict]:
    rows = doc.get("sources") if isinstance(doc, dict) else None
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise SourcesError(f'{name}: it must be {{"sources": [...]}}')
    seen = set()
    for r in rows:
        repo = r.get("repo")
        if not isinstance(repo, str) or not _REPO.match(repo):
            raise SourcesError(f"{name}: repo must be a GitHub repository (owner/name), not {repo!r}")
        if repo.lower() in seen:
            raise SourcesError(f"{name}: {repo} is there twice")
        seen.add(repo.lower())
    return rows


def read_sources(root: Path) -> List[Source]:
    """The sources admitted; :class:`SourcesError` when the file is not right."""
    out: List[Source] = []
    homes: Dict[str, str] = {}
    for r in _rows(_read(root / SOURCES), SOURCES):
        repo, where = r["repo"], f"{SOURCES}: {r['repo']}"
        branch = r.get("branch", "main")
        if not isinstance(branch, str) or not _BRANCH.match(branch) or ".." in branch:
            raise SourcesError(f"{where}: branch {branch!r}")
        packages, curators = r.get("packages"), r.get("curators")
        ours = repo == EM_PROFILES
        if ours and packages == "*":
            packages = None
        elif not isinstance(packages, list) or not packages or not all(isinstance(x, str) and x for x in packages):
            raise SourcesError(f"{where}: packages must list the ids it may bring")
        if ours and curators == "CODEOWNERS":
            curators = None
        elif not isinstance(curators, list) or not curators or \
                not all(isinstance(x, str) and HANDLE.match(x) for x in curators):
            raise SourcesError(f"{where}: curators must list GitHub handles (@name)")
        for eid in packages or []:
            if eid in homes:
                raise SourcesError(f"{SOURCES}: {eid} is in {homes[eid]} and in {repo} — one id, one place")
            homes[eid] = repo
        out.append(Source(repo, _path(r.get("path", "."), where), branch,
                          None if packages is None else tuple(packages),
                          None if curators is None else tuple(curators)))
    return out


def parse_lock(text: str) -> List[Source]:
    """The sources of a lock, in either form."""
    try:
        doc = json.loads(text)
    except ValueError as exc:
        raise SourcesError(f"{LOCK}: {exc}") from exc
    if isinstance(doc, dict) and "sources" not in doc and "em-profiles" in doc:
        doc = {"sources": [{"repo": EM_PROFILES, "path": "profiles", "commit": doc["em-profiles"]}]}
    out = []
    for r in _rows(doc, LOCK):
        if not isinstance(r.get("commit"), str) or not _COMMIT.match(r["commit"]):
            raise SourcesError(f"{LOCK}: {r['repo']}: commit must have 40 hexadecimal digits, not {r.get('commit')!r}")
        out.append(Source(r["repo"], _path(r.get("path"), f"{LOCK}: {r['repo']}"), commit=r["commit"]))
    return out


def read_lock(root: Path) -> Optional[List[Source]]:
    """The sources of the lock; None when there is no lock yet."""
    f = root / LOCK
    return parse_lock(f.read_text(encoding="utf-8")) if f.is_file() else None


def dumps_lock(sources: List[Source]) -> str:
    return json.dumps({"sources": [{"repo": s.repo, "path": s.path, "commit": s.commit} for s in sources]},
                      indent=2) + "\n"


def git(path: Path, *args: str) -> Optional[str]:
    try:
        out = subprocess.run(["git", "--no-optional-locks", "-C", str(path), *args], capture_output=True,
                             text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return out.stdout.strip()


def checkout(repo: str, folder: Optional[Path], em_profiles: Optional[Path] = None, beside: Path = None) -> Path:
    """Where the checkout of a source is: em-profiles where it was said, the
    others in ``folder`` as ``fetch`` puts them, or beside this repository."""
    if repo == EM_PROFILES and em_profiles:
        return em_profiles
    return folder / repo if folder else (beside or REPO.parent) / repo.split("/", 1)[1]


def fetch_one(s: Source, into: Path) -> Optional[str]:
    """The source in ``into/<owner>/<name>``; on failure, why."""
    dest = into / s.repo
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    # no question at a terminal, no credentials: a source is public
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    for args in (["init", "-q"],
                 ["-c", "credential.helper=", "fetch", "-q", "--depth", "1", "--no-tags", f"{GITHUB}{s.repo}",
                  s.commit or f"refs/heads/{s.branch}"],
                 ["checkout", "-q", "--detach", "FETCH_HEAD"]):
        try:
            r = subprocess.run(["git", "-C", str(dest), *args], capture_output=True, text=True, env=env, timeout=300)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return str(exc)
        if r.returncode:
            at = f"commit {s.commit[:12]}" if s.commit else f"branch {s.branch}"
            return f"{at}: {(r.stderr or r.stdout).strip()}"
    return None


def tell(text: str) -> None:
    """On the terminal and on the page of the run."""
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text + "\n\n")


def fetch(root: Path, into: Path, lock: bool = False) -> int:
    try:
        wanted = (read_lock(root) or []) if lock else read_sources(root)
    except SourcesError as exc:
        tell(f"FAIL {exc}")
        return 1
    bad = []
    for s in wanted:
        why = fetch_one(s, into)
        if why:
            bad.append(f"FAIL {s.repo}: it cannot be read — {why}")
        else:
            print(f"OK   {s.repo} at {git(into / s.repo, 'rev-parse', 'HEAD')}")
    if bad:
        tell("The sources cannot all be read.\n\n```\n" + "\n".join(bad) + "\n```")
    return 1 if bad else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="The sources of the community packages")
    sub = ap.add_subparsers(dest="step", required=True)
    p = sub.add_parser("fetch", help="a checkout of every source")
    p.add_argument("--into", type=Path, default=REPO / ".sources", help="the folder (default .sources/)")
    p.add_argument("--lock", action="store_true", help="at the commits of sources.lock.json, not at the heads")
    a = ap.parse_args(argv)
    return fetch(REPO, a.into, a.lock)


if __name__ == "__main__":
    sys.exit(main())
