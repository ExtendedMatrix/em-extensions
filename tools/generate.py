#!/usr/bin/env python3
"""Generate the index of the EM extensions, as the CI does.

    python tools/generate.py [--em-profiles PATH] [--sources DIR]
                             [--base-url URL] [--out DIR]
                             [--check] [--lock] [--lang en|it] [--json]

1. The archives come from the community packages of the sources in
   ``sources.lock.json``, each a checkout at the commit named there
   (ExtendedMatrix/em-profiles, ``profiles/<id>/``, and the repositories of
   the curators admitted in ``sources.json``: see ``tools/sources.py``), and
   from the plugins of this repository (``plugins/<id>/``, code without
   data). One id, one place. A curator's repository brings the packages
   ``sources.json`` names, all of them and no other.
2. Each folder is built with ``s3dgraphy.extensions.build`` (deterministic:
   the same folder gives the same bytes) into ``--out`` (``dist/``).
3. ``s3dgraphy.extensions.server_generate`` lists them in
   ``dist/index.json`` and ``dist/index.html``, in the form of Blender's
   Extension Listing API v1, with ``archive_url`` under ``--base-url`` and the
   ``blocklist.json`` and ``reviewed.json`` of this repository. It refuses
   what the one validator of the EM tools refuses, and what only a repository
   sees (a version reused, a vocabulary copied from its owner, a cycle).
4. ``dist/index.json`` is copied to ``index.json`` at the root, which is
   committed: a pull request shows the change of the index, hash by hash, to
   whoever reviews it. ``--check`` writes nothing at the root and fails when
   the committed index is not the one these sources give.

5. ``reviewed.json`` (row X4) is checked against decision D-6: a review is
   written by the **editor** (``"as": "editor"``, an owner of
   ``/reviewed.json`` in this repository's CODEOWNERS) or by a **curator of
   a package that requires the plugin** (``"as": "curator:<package>"``, an
   owner of ``/profiles/<package>/`` in em-profiles' CODEOWNERS or, for a
   package that lives in its curator's repository, one of the ``curators`` of
   that source in ``sources.json``; the package requiring the id — or being
   it, for a mixed package's own code); ``by`` is
   the GitHub handle (``@name``) CODEOWNERS knows; an author of a plugin of
   ``plugins/`` does not review it alone. Add a line with
   ``python -m s3dgraphy.extensions review add <archive> --reviewed . --by @you --as …``.

6. The signature (row X8): with ``--sign`` the archives and the index of
   ``dist/`` get their minisign ``.minisig`` (the secret key's text in the
   environment variable ``EM_EXTENSIONS_SIGNING_KEY``, a secret of the CI;
   ``--sign-key FILE`` on a curator's machine). When ``minisign.pub`` is
   committed at the root, ``--sign`` without a key is an error, and the
   signatures are verified with that public key before anything is
   published. The committed ``index.json`` is never signed itself: the
   signatures live beside it in ``dist/`` (``--check`` stays the same bytes).

``--lock`` reads every source of ``sources.json`` at the commit of its
checkout and writes those commits into ``sources.lock.json`` (refused when the
packages there have changes not committed). Without it, a source admitted and
not yet in the lock waits, and is said. Exit 1 on any error; warnings never
fail.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sources as S  # noqa: E402
from sources import LOCK, git  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
BASE_URL = "https://extensions.extendedmatrix.org/"
#: X8 · the public key committed here, and where the CI's secret key comes from
PUBLIC_KEY = "minisign.pub"
KEY_ENV = "EM_EXTENSIONS_SIGNING_KEY"

#: this repository's own problems, in the two languages of the EM tools
MESSAGES = {
    "gen_no_profiles": ("{path}: not a checkout of {source} (no {folder}/ folder)",
                        "{path}: non è una copia di {source} (manca la cartella {folder}/)"),
    "gen_sources": ("{why}", "le fonti non si leggono: {why}"),
    "gen_source_gone": ("{source} is in sources.lock.json, but sources.json does not admit it: --lock",
                        "{source} è in sources.lock.json, ma sources.json non la ammette: --lock"),
    "gen_source_waits": ("{source} is admitted, and not yet in sources.lock.json: its packages wait",
                         "{source} è ammessa, ma non è ancora in sources.lock.json: i suoi pacchetti aspettano"),
    "gen_lock_differs": ("{source} is at {head}, sources.lock.json says {lock}: check out {lock}, or --lock",
                         "{source} è a {head}, sources.lock.json dice {lock}: porta la copia a {lock}, oppure --lock"),
    "gen_lock_dirty": ("{source} has changes not committed in {folder}/: commit them before --lock",
                       "{source} ha modifiche non committate in {folder}/: committale prima di --lock"),
    "gen_no_commit": ("{path}: the commit of {source} cannot be read (not a git checkout)",
                      "{path}: non si legge il commit di {source} (non è una copia git)"),
    "gen_not_admitted": ("{where}: sources.json does not admit the package {id} from {source}",
                         "{where}: sources.json non ammette il pacchetto {id} da {source}"),
    "gen_not_there": ("{source}: the package {id}, which sources.json expects there, is not there",
                      "{source}: manca il pacchetto {id}, che sources.json aspetta lì"),
    "gen_source_no_data": ("{where}: a plugin without data is not a community package: it goes to plugins/",
                           "{where}: un plugin senza dati non è un pacchetto di comunità: va in plugins/"),
    "gen_source_link": ("{source}: {file} is a symbolic link: put the file itself there",
                        "{source}: {file} è un collegamento simbolico: metti lì il file vero"),
    "gen_prefix_twice": ("{id}: the prefix {prefix} is already used by {other}",
                         "{id}: il prefisso {prefix} è già usato da {other}"),
    "gen_build": ("{where}: not built — {why}", "{where}: non costruito — {why}"),
    "gen_plugin_folder": ("plugins/{folder}: the folder must be named as the plugin id ({id})",
                          "plugins/{folder}: la cartella deve chiamarsi come l'id del plugin ({id})"),
    "gen_plugin_data": ("plugins/{folder}: an archive with data is a community package: it goes to em-profiles",
                        "plugins/{folder}: un archivio con dati è un pacchetto di comunità: va in em-profiles"),
    "gen_plugin_owners": ("plugins/{folder}: no line for /plugins/{folder}/ in .github/CODEOWNERS (its authors review it)",
                          "plugins/{folder}: manca la riga /plugins/{folder}/ in .github/CODEOWNERS (lo rivedono i suoi autori)"),
    "gen_id_twice": ("{id}: in {a} and in {b} — one id, one place",
                     "{id}: in {a} e in {b} — un id, un posto"),
    "gen_index_differs": ("index.json is not the index of these sources: run tools/generate.py and commit it",
                          "index.json non è l'indice di queste sorgenti: lancia tools/generate.py e committalo"),
    # X8 · the signature
    "gen_sign_no_key": ("--sign: no secret key ({env} is empty and no --sign-key): {pub} is committed, so the index must be signed",
                        "--sign: nessuna chiave segreta ({env} è vuota e manca --sign-key): {pub} è committata, quindi l'indice va firmato"),
    "gen_sign_unsigned": ("--sign: no secret key and no {pub} committed: the index is published unsigned",
                          "--sign: nessuna chiave segreta e nessuna {pub} committata: l'indice si pubblica senza firma"),
    "gen_sign_failed": ("the signature: {why}", "la firma: {why}"),
    "gen_sign_other_key": ("signed with the key {got}, but {pub} is the key {want}: the public key and the CI's secret do not match",
                           "firmato con la chiave {got}, ma {pub} è la chiave {want}: la chiave pubblica e il segreto della CI non vanno insieme"),
    # X4 · who may review (decision D-6)
    "gen_review_by": ("reviewed.json: {id}: by must be a GitHub handle (@name), not {by!r}",
                      "reviewed.json: {id}: by dev'essere un nome GitHub (@nome), non {by!r}"),
    "gen_review_as": ("reviewed.json: {id}: as must be editor or curator:<package>, not {as_!r}",
                      "reviewed.json: {id}: as dev'essere editor o curator:<pacchetto>, non {as_!r}"),
    "gen_review_not_editor": ("reviewed.json: {id}: {by} is not an owner of /reviewed.json in CODEOWNERS",
                              "reviewed.json: {id}: {by} non è tra i titolari di /reviewed.json in CODEOWNERS"),
    "gen_review_no_package": ("reviewed.json: {id}: the package {package} is in none of the sources",
                              "reviewed.json: {id}: il pacchetto {package} non è in nessuna fonte"),
    "gen_review_not_curator": ("reviewed.json: {id}: {by} is not a curator of {package} ({where})",
                               "reviewed.json: {id}: {by} non è un curatore di {package} ({where})"),
    "gen_review_not_required": ("reviewed.json: {id}: {package} does not require it: its curators do not review it",
                                "reviewed.json: {id}: {package} non lo richiede: non lo rivedono i suoi curatori"),
    "gen_review_self": ("reviewed.json: {id}: {by} is an author of plugins/{id}/: a second reader reviews it",
                        "reviewed.json: {id}: {by} è un autore di plugins/{id}/: lo rivede un secondo lettore"),
}


def say(code: str, lang: str, **params) -> str:
    en, it = MESSAGES[code]
    return (it if lang.startswith("it") else en).format(**params)


def problem(code: str, level: str = "error", **params) -> Dict:
    return {"code": code, "level": level, "en": say(code, "en", **params), "it": say(code, "it", **params)}


def folders(root: Path) -> List[Path]:
    """The archives of a folder: its sub-folders with an envelope or a profile."""
    if not root.is_dir():
        return []
    return sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")
                  and ((p / "em-extension.toml").is_file() or (p / "profile.json").is_file()))


def plugin_checks(root: Path, opened: Dict[Path, object]) -> List[Dict]:
    owners = ((root / ".github" / "CODEOWNERS").read_text(encoding="utf-8").split()
              if (root / ".github" / "CODEOWNERS").is_file() else [])
    out = []
    for path, pkg in opened.items():
        folder = path.name
        if pkg.id and pkg.id != folder:
            out.append(problem("gen_plugin_folder", folder=folder, id=pkg.id))
        if pkg.has_data:
            out.append(problem("gen_plugin_data", folder=folder))
        if f"/plugins/{folder}/" not in owners:
            out.append(problem("gen_plugin_owners", folder=folder))
    return out


def codeowners(root: Path) -> Dict[str, List[str]]:
    """``/path/`` → its owners, from ``.github/CODEOWNERS`` (comments skipped)."""
    f = root / ".github" / "CODEOWNERS"
    out: Dict[str, List[str]] = {}
    if not f.is_file():
        return out
    for line in f.read_text(encoding="utf-8").splitlines():
        parts = line.split("#", 1)[0].split()
        if len(parts) >= 2:
            out[parts[0]] = [p for p in parts[1:] if p.startswith("@")]
    return out


@dataclass
class Community:
    """A community package in its source: where it is, and whose it is."""
    id: str
    path: Path
    where: str
    source: S.Source
    checkout: Path
    pkg: object = None

    def curators(self) -> List[str]:
        if self.source.curators is not None:
            return list(self.source.curators)
        return codeowners(self.checkout).get(f"/{self.source.path}/{self.path.name}/") or []

    def curators_file(self) -> str:
        return S.SOURCES if self.source.curators is not None else f"{self.source.name} CODEOWNERS"


def community(s: S.Source, checkout: Path) -> List[Community]:
    """The packages of a source: the sub-folders of its folder, or the folder
    itself when it is one package (a repository that is the package)."""
    from s3dgraphy.profiles.package import open_package

    base = checkout / s.path
    alone = (base / "em-extension.toml").is_file() or (base / "profile.json").is_file()
    out = []
    for p in [base] if alone else folders(base):
        rel = p.relative_to(checkout).as_posix()
        where = "/".join(x for x in ("" if s.repo == S.EM_PROFILES else s.repo, "" if rel == "." else rel) if x)
        try:
            pkg = open_package(p)
        except Exception:    # the build says what is wrong with the package
            pkg = None
        out.append(Community(str(pkg.id) if pkg and pkg.id else p.name, p, where, s, checkout, pkg))
    return out


def community_checks(read: List[S.Source], packages: List[Community], plugins: Dict[Path, object]) -> List[Dict]:
    """One id and one prefix, one place; each source brings what it may bring."""
    out: List[Dict] = []
    homes: Dict[str, str] = {}
    prefixes: Dict[str, Community] = {}
    for eid, home in [(c.id, c.source.name) for c in packages] + \
                     [(str(p.id), "plugins/") for p in plugins.values() if p.id]:
        if homes.setdefault(eid, home) != home:
            out.append(problem("gen_id_twice", id=eid, a=homes[eid], b=home))
    for c in packages:
        prefix = (getattr(c.pkg, "profile", None) or {}).get("prefix")
        if prefix:
            other = prefixes.setdefault(prefix, c)
            if other.source != c.source and other.id != c.id:
                out.append(problem("gen_prefix_twice", id=c.id, prefix=prefix, other=other.id))
        if c.source.packages is None:
            continue        # em-profiles: its own CI has looked at the rest
        if not c.source.may_bring(c.id):
            out.append(problem("gen_not_admitted", where=c.where, id=c.id, source=c.source.name))
        if c.pkg is not None and c.pkg.envelope and not c.pkg.has_data:
            out.append(problem("gen_source_no_data", where=c.where))
    for s in read:
        there = {c.id for c in packages if c.source == s}
        out += [problem("gen_not_there", source=s.name, id=eid) for eid in s.packages or () if eid not in there]
    return out


def review_checks(root: Path, packages: List[Community]) -> List[Dict]:
    """X4 · every line of ``reviewed.json`` against decision D-6 (see the head)."""
    f = root / "reviewed.json"
    try:
        doc = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}
    except ValueError:
        return []   # the library says it (index_list_unreadable)
    rows = doc.get("reviewed") if isinstance(doc, dict) else doc
    ours = codeowners(root)
    homes = {c.id: c for c in packages}
    editors = set(ours.get("/reviewed.json") or [])
    out = []
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        rid, by, as_ = str(r.get("id")), str(r.get("by") or ""), str(r.get("as") or "")
        if not S.HANDLE.match(by):
            out.append(problem("gen_review_by", id=rid, by=by))
            continue
        if as_ == "editor":
            if by not in editors:
                out.append(problem("gen_review_not_editor", id=rid, by=by))
            continue
        if not as_.startswith("curator:") or not as_[len("curator:"):]:
            out.append(problem("gen_review_as", id=rid, as_=as_))
            continue
        pkg = as_[len("curator:"):]
        home = homes.get(pkg)
        if home is None:
            out.append(problem("gen_review_no_package", id=rid, package=pkg))
            continue
        if by not in home.curators():
            out.append(problem("gen_review_not_curator", id=rid, by=by, package=pkg, where=home.curators_file()))
            continue
        try:
            req = home.pkg.requires() if pkg != rid else {}
        except Exception:    # the build says what is wrong with the package
            req = {}
        wanted = {str(x.get("id")) for x in (req.get("extensions") or []) if isinstance(x, dict)}
        if pkg != rid and rid not in wanted:
            out.append(problem("gen_review_not_required", id=rid, package=pkg))
            continue
        if by in (ours.get(f"/plugins/{rid}/") or []):
            out.append(problem("gen_review_self", id=rid, by=by))
    return out


def sign_dist(root: Path, out: Path, key_text: Optional[str]) -> List[Dict]:
    """X8 · the .minisig of every archive and of the index of ``out``, then
    checked with the committed ``minisign.pub`` when there is one."""
    from s3dgraphy.extensions import signing
    pub = root / PUBLIC_KEY
    if not key_text:
        if pub.is_file():
            return [problem("gen_sign_no_key", env=KEY_ENV, pub=PUBLIC_KEY)]
        return [problem("gen_sign_unsigned", level="warning", pub=PUBLIC_KEY)]
    try:
        got = signing.sign_repository(out, key_text)
    except signing.SignatureError as exc:
        return [problem("gen_sign_failed", why=exc.problem.text("en"))]
    if not got["ok"]:
        return [problem("gen_sign_failed", why="; ".join(p["en"] for p in got["problems"]))]
    if pub.is_file():
        want = signing.parse_public_key(pub.read_text(encoding="utf-8"))
        if want.id != got["key_id"]:
            return [problem("gen_sign_other_key", got=got["key_id"], want=want.id, pub=PUBLIC_KEY)]
        v = signing.verify_repository(out, [want])
        if not v["ok"]:
            return [problem("gen_sign_failed", why="; ".join(p["en"] for p in v["problems"]))]
    return []


def chosen(root: Path, lock: bool) -> Dict[str, List]:
    """The sources to read (with the lock's commit and folder, unless the lock
    is to be written) and what the two files say of each other."""
    admitted = {s.repo: s for s in S.read_sources(root)}
    locked = None if lock else S.read_lock(root)
    if locked is None:
        return {"read": list(admitted.values()), "problems": []}
    out: Dict[str, List] = {"read": [], "problems": []}
    for x in locked:
        if x.repo in admitted:
            out["read"].append(replace(admitted[x.repo], path=x.path, commit=x.commit))
        else:
            out["problems"].append(problem("gen_source_gone", source=S.short(x.repo)))
    there = {x.repo for x in locked}
    out["problems"] += [problem("gen_source_waits", level="warning", source=s.name)
                        for r, s in admitted.items() if r not in there]
    return out


def at_commit(s: S.Source, checkout: Path, lock: bool) -> List[Dict]:
    """What is wrong with the checkout of a source, if anything is."""
    where = {"source": s.name, "folder": s.path}
    base = checkout / s.path
    if not base.is_dir():
        return [problem("gen_no_profiles", path=str(checkout), **where)]
    # the build reads what a link points at, and that may be outside the source: seen before any file is opened
    way = [checkout.joinpath(*Path(s.path).parts[:n + 1]) for n in range(len(Path(s.path).parts))]
    links = [f for f in way + sorted(base.rglob("*"))
             if f.is_symlink() and ".git" not in f.relative_to(checkout).parts]
    if links:
        return [problem("gen_source_link", source=s.name, file=f.relative_to(checkout).as_posix()) for f in links]
    head = git(checkout, "rev-parse", "HEAD")
    if not head and (lock or s.commit):
        return [problem("gen_no_commit", path=str(checkout), source=s.name)]
    if lock and git(checkout, "status", "--porcelain", "--", s.path):
        return [problem("gen_lock_dirty", **where)]
    if s.commit and head != s.commit:
        return [problem("gen_lock_differs", source=s.name, head=head[:12], lock=s.commit[:12])]
    return []


def generate(em_profiles: Path = None, *, sources: Path = None, root: Path = None, base_url: str = BASE_URL,
             out: Path = None, check: bool = False, lock: bool = False, sign: bool = False,
             sign_key: Optional[str] = None) -> Dict:
    from s3dgraphy.extensions import build, server_generate
    from s3dgraphy.profiles.package import open_package

    root = root or REPO
    out = out or root / "dist"
    res: Dict = {"problems": [], "built": [], "index": None, "ok": False}
    try:
        want = chosen(root, lock)
    except S.SourcesError as exc:
        res["problems"].append(problem("gen_sources", why=str(exc)))
        return res
    res["problems"] += want["problems"]
    places = [(s, S.checkout(s.repo, sources, em_profiles, beside=root.parent)) for s in want["read"]]
    wrong = [p for s, place in places for p in at_commit(s, place, lock)]
    if wrong:       # every source is looked at, so that one message names them all
        res["problems"] += wrong
        return res
    if lock:
        (root / LOCK).write_text(S.dumps_lock([replace(s, commit=git(place, "rev-parse", "HEAD"))
                                               for s, place in places]), encoding="utf-8")
    plugins = {p: open_package(p) for p in folders(root / "plugins")}
    packages = [c for s, place in places for c in community(s, place)]
    res["problems"] += plugin_checks(root, plugins)
    res["problems"] += community_checks([s for s, _ in places], packages, plugins)
    res["problems"] += review_checks(root, packages)
    archives = [(c.path, c.where, c.source.repo) for c in packages] + \
               [(p, f"plugins/{p.name}", None) for p in plugins]
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    for path, where, repo in archives:
        b = build(path, output_dir=out)
        if not b["ok"]:
            why = "; ".join(e["en"] for e in b["errors"] if e["code"] != "build_refused")
            why_it = "; ".join(e["it"] for e in b["errors"] if e["code"] != "build_refused")
            p = problem("gen_build", where=where, why=why)
            p["it"] = say("gen_build", "it", where=where, why=why_it)
            res["problems"].append(p)
            continue
        res["built"].append({"id": b["id"], "where": where, "source": repo, "file": b["file"],
                             "archive_hash": b["archive_hash"]})
    gen = server_generate(out, base_url=base_url, blocklist=root / "blocklist.json", reviewed=root / "reviewed.json",
                          html_page=True)
    res["index"] = gen["index"]
    res["listed"], res["refused"] = gen["listed"], gen["refused"]
    res["problems"] += gen["problems"]
    for x in gen["refused"]:
        res["problems"] += [p for p in x["errors"] if p not in gen["problems"]]
    if sign:
        res["problems"] += sign_dist(root, out, sign_key)
    committed = root / "index.json"
    text = (out / "index.json").read_text(encoding="utf-8")
    if check:
        same = committed.is_file() and committed.read_text(encoding="utf-8") == text
        if not same:
            res["problems"].append(problem("gen_index_differs"))
    else:
        committed.write_text(text, encoding="utf-8")
    res["ok"] = not any(p["level"] == "error" for p in res["problems"])
    return res


def report(res: Dict, lang: str = "en") -> None:
    for x in res.get("listed") or []:
        print(f"OK   {x['file']}  {x['type']}")
    for p in res["problems"]:
        print(f"{'FAIL' if p['level'] == 'error' else 'note'} {p[lang]}")
    n = len((res["index"] or {}).get("data") or [])
    print((f"{n} entries" if lang == "en" else f"{n} voci") + (" — ok" if res["ok"] else ""), file=sys.stderr)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Generate the index of the EM extensions, as the CI does")
    ap.add_argument("--em-profiles", type=Path, default=None,
                    help="a checkout of ExtendedMatrix/em-profiles (default: with the other sources)")
    ap.add_argument("--sources", type=Path, default=None,
                    help="the checkouts made by tools/sources.py fetch (default: each beside this repository)")
    ap.add_argument("--base-url", default=BASE_URL, help=f"where the archives are served (default {BASE_URL})")
    ap.add_argument("--out", type=Path, default=REPO / "dist", help="the archives, index.json and index.html")
    ap.add_argument("--check", action="store_true", help="fail when the committed index.json is not this one")
    ap.add_argument("--lock", action="store_true", help="record the commits of the sources in sources.lock.json")
    ap.add_argument("--sign", action="store_true",
                    help=f"sign dist/ (X8): the secret key from ${KEY_ENV} or --sign-key")
    ap.add_argument("--sign-key", type=Path, default=None, help="a minisign secret key file (a curator's machine)")
    ap.add_argument("--lang", default="en", choices=("en", "it"))
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    key = a.sign_key.read_text(encoding="utf-8") if a.sign_key else os.environ.get(KEY_ENV) or None
    res = generate(a.em_profiles, sources=a.sources, base_url=a.base_url, out=a.out, check=a.check, lock=a.lock,
                   sign=a.sign or bool(a.sign_key), sign_key=key)
    if a.json:
        print(json.dumps(res, indent=1, ensure_ascii=False))
        return 0 if res["ok"] else 1
    report(res, a.lang)
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
