# EM extensions — the index

The **index** of the community packages and plugins of Extended Matrix that
can be downloaded and installed (decision D-12): one `index.json`, in the form
of Blender's
[Extension Listing API v1](https://developer.blender.org/docs/features/extensions/api_listing/v1/),
which the EM tools read as a **repository** — EMStudio's *Tools ▸ Extensions…*,
EM Tools for Blender, a script with `from s3dgraphy import em`.

> **Status.** The index exists and is generated. EMStudio reads a repository
> (row X2 of the extensions plan): *Tools ▸ Extensions… ▸ Repositories ▸
> + Add repository…*, the address of an `index.json` — this one, any other, a
> `file://` URL or a shared folder — with an optional access token and «Check
> for updates at start-up»; the archive is checked against `archive_hash`
> before it is opened, the `blocklist` is respected, `[requires]` are
> installed first. The same from a script (`em.extensions.add_repository`,
> `install_from`) and the command line (`python -m s3dgraphy.extensions repo
> add|sync|install`). An https repository is read only with «Allow online
> access» on (off by default). Side-by-side versions, «Update all» and the
> archives per platform (X3) are there too (`python -m s3dgraphy.extensions
> updates|update-all|versions|use|clean`, `build --split-platforms`; this
> index may list one archive per platform of the same id and version). EM
> Tools reads the same repositories (X6): Preferences ▸ Community packages ▸
> Repositories, for the community packages and the plugins whose code names
> `blender`. The list of the reviewed (X4) is read: see below. The address below is not yet served.

**Address:** `https://extensions.extendedmatrix.org/index.json` (a CNAME of extendedmatrix.org, like `blender.extendedmatrix.org`; the earlier `https://extendedmatrix.github.io/em-extensions/` redirects here)

## What is in the index

Every archive the index names is **built** from its sources by the CI and
served beside the index (`index.html` lists them to download or drag into
the Extensions window). They come from three places:

| from | what |
|---|---|
| [ExtendedMatrix/em-profiles](https://github.com/ExtendedMatrix/em-profiles) `profiles/<id>/` | **community packages** — data only, or data with the code that serves them (mixed) |
| the repository of a curator, admitted by the editors in `sources.json` | the **community packages** named there, of the same two kinds |
| this repository, `plugins/<id>/` | **plugins** — code without data |

A package has **two possible homes**, and one at a time. em-profiles is the home of
the small packages and of those of the CNR, and the editors keep it. A large package
may live in a repository of its curator, who decides there about everything. Either
way the door is this index: a new version arrives here as a pull request, and it is
published when the editor merges it. `sources.json` says which repositories are
admitted, which packages each may bring and who their curators are;
`sources.lock.json` says at which commit of each this index was made. To ask for a
source to be admitted: [CONTRIBUTING.md](CONTRIBUTING.md#a-package-in-your-own-repository).

An entry carries Blender's fields (`id`, `version`, `name`, `tagline`,
`maintainer`, `type`, `license`, `archive_url`, `archive_hash`,
`archive_size`; `em_api_min` in place of `blender_version_min`) and ours:

- `sections` — for `data` and `code`, the version and the digest of each
  (a data-only update does not touch the code's), the vocabularies the data
  carry with their licence and tier, the code's hosts, platforms,
  permissions (each with its «why») and capabilities;
- `requires` — the archive's `[requires]`, as written;
- `content_hash` — the hash over the archive's files that an installation
  keeps in `installed.json`; `archive_hash` is the hash of the zip's bytes,
  checked after the download and before opening it;
- `reviewed` — who read the code, when and in which role (`by`, `on`,
  `as`, `digest`): from `reviewed.json`, when the digest reviewed is the
  entry's **code section** (its data, for an archive with no code). A
  data-only update keeps the code's digest, so it keeps its review; a code
  changed by one byte is a code nobody has read yet.

## The list of the reviewed (row X4)

The trust in the beta is a list, not a signature (decision D-6): a plugin
is reviewed **by the editor** or **by the curators of a community package
that requires it**. `reviewed.json`:

```json
{"reviewed": [{"id": "facemesh_fit", "digest": "sha256:…", "by": "@handle",
               "as": "editor | curator:<package>", "on": "2026-11-19", "note": "…"}]}
```

A line is added with

```
python -m s3dgraphy.extensions review add dist/<id>-<version>.zip --reviewed . --by @you --as curator:<package>
```

and the CI checks it: `by` is the GitHub handle CODEOWNERS knows; `editor`
is an owner of `/reviewed.json` here; `curator:<package>` an owner of
`/profiles/<package>/` in em-profiles or, when the package lives in its curator's
repository, one of its `curators` in `sources.json`; the package requiring the plugin (or
being it, for a mixed package's own code); an author of `plugins/<id>/` does
not review it alone.

What the tools do with it: a code whose digest this index lists as reviewed
installs **without the trust question** and is marked verified (with who
read it) in the Extensions window, in the menus and in the log of the acts
it writes. The reviews of this index count by default; those of any other
repository only once the person turns them on for it («Fidati delle
revisioni di questo repository»). A review taken out of this list makes the
installed code «not verified» again at the next refresh: it stays
installed.

`blocklist.json` lists the ids withdrawn, with the reason the window shows;
a withdrawn id is never listed.

## How it is made

```
python tools/sources.py fetch --lock          # every source at its commit, in .sources/
python tools/generate.py --sources .sources [--check] [--lock] [--lang it]
```

(With one source, a copy of em-profiles beside this repository is enough, and
`--sources` can be left out.)

1. every source folder is built with `python -m s3dgraphy.extensions build`
   — deterministic: the same folder gives the same bytes;
2. `python -m s3dgraphy.extensions server-generate` lists the archives —
   the one validator of the EM tools refuses what it refuses, and the
   repository what only a repository sees: a version of a section reused
   with another content, a vocabulary version with two contents, a
   vocabulary copied from the package that owns it, `requires` in a cycle;
   an id found in two sources is refused, and so is a package that
   `sources.json` does not name for the repository it is in;
3. `index.json` at the root is **committed**: a pull request shows the change
   of the index, hash by hash, to whoever reviews it. The CI runs
   `--check` and fails when the committed index is not the one the sources
   give; on `main` it publishes `dist/` to GitHub Pages.

A new version of a package reaches the index by itself. Once an hour this
repository looks at all the sources; when one has moved and the index changes, a pull
request arrives here that says, source by source, which packages change version and
which enter, and then which leave. There is one pull request at a time, for all the
sources. The editor reads it and merges it, and the packages are signed and
published. If a source cannot be read, or one of its packages is not valid, no pull
request arrives, for the other sources either: the page of the run
(*Actions ▸ follow-profiles*) says which source and why, and there *Run workflow*
looks at once, without waiting for the hour. The steps are in `tools/follow_profiles.py`; by hand,
`tools/sources.py fetch` and then `tools/generate.py --sources .sources --lock` write
the index and the lock.

## Good practice — the stamp on derived artifacts

*Encouraged, not required* (decision G-5, 19 November 2026). A plugin whose
code makes files from other files — a PNG cut from a slice, a cache, a baked
drape, a resampled raster, a glb, an export — writes the **stamp** of each
beside it: `<file>.stamp.json`, the record of that one step in the format of
[dtcstamp](https://github.com/zalmoxes-laran/dtcstamp) (the plugin as the
agent with its id and version, the parameters, the inputs by identity, the
artifact by digest). From the `em` API 1.2 it is one line:

```python
ctx.stamp(png, inputs=[source_file], parameters={"colormap": "viridis"},
          dtc_kind="format_conversion", technique="slice rasterization")
```

A plugin without stamps is built, listed, installed and run as any other;
`tools/generate.py` and the validator say it at most as a piece of advice
(the warning `code_stamp_advice`), never as an error. When, how, where the
stamp lives and how it joins the graph's DTC (acquisition → resource →
derived artifact): em-profiles
[SPEC.md §6.7](https://github.com/ExtendedMatrix/em-profiles/blob/main/SPEC.md).

## The signature (row X8)

On `main` the CI signs what it publishes with a **minisign** key (Ed25519):
`<archive>.zip.minisig` beside every archive — its *trusted comment* names
the entry's `id`, `version` and `archive_hash` — and `index.json.minisig`
beside the index, where the `blocklist` and the `reviewed` live. The files
are minisign's own:

```
minisign -Vm facemesh_fit-0.3.0.zip -p minisign.pub
```

The committed `index.json` is never signed itself (the signatures live in
`dist/`), so `--check` keeps comparing the same bytes.

A client that knows the public key reads this index only with a valid
signature (otherwise it keeps the copy it had) and opens an archive only with
its own; a mirror, a proxy or a copy on a NAS that changes the index and the
archives together is refused. A signature says who published the bytes, not
that anyone read the code: the question of trust stays, the reviewed are the
list above.

**Switched on** on 19 Nov 2026: `minisign.pub` is at the root, the secret key is the repository secret `EM_EXTENSIONS_SIGNING_KEY`. How it was switched on (and how a laboratory does the same for its own repository):

1. `python -m s3dgraphy.extensions sign keygen ~/em-extensions.key` (add
   `--encrypt` with `S3DGRAPHY_SIGN_PASSWORD` set for a key kept on a
   laptop; the CI's copy must be without password);
2. the text of the secret key into the repository secret
   `EM_EXTENSIONS_SIGNING_KEY` (*Settings ▸ Secrets and variables ▸ Actions*);
3. commit `minisign.pub` at the root: from then on `tools/generate.py --sign`
   fails when the secret is missing or is another key;
4. the public key's line (`RW…`) into `OFFICIAL_KEYS` in
   `s3dgraphy/extensions/remote.py`, so that the tools verify the official
   index without the person pasting it.

Without `minisign.pub`, `--sign` says «published unsigned» and nothing changes for the
clients.

## Other repositories

Anybody can serve a repository of their own — a project, a laboratory, a
NAS: put the archives in a folder and run

```
python -m s3dgraphy.extensions server-generate --repo-dir FOLDER [--html]
```

`archive_url` is then relative to the index, so the folder works the same
over HTTPS and as `file:///…/index.json` (decision D-13).

To sign it (row X8): `python -m s3dgraphy.extensions sign keygen lab.key`
once, then `server-generate --repo-dir FOLDER --sign-key lab.key` each time;
give `minisign.pub` (or its `RW…` line) to whoever adds the repository
(*Extensions ▸ Repositories ▸ + ▸ Public key*, or `repo add URL --key RW…`).

## Building a package or a plugin

The EMStudio manual has a guide for whoever builds one, from an empty folder to
a published archive — data only or with Python, the slots, the `em` API, the
validator's messages, a repository of your own signed with its key, and this
index: [Extending EMStudio](https://docs.extendedmatrix.org/projects/emstudio-doc/en/1.6/extending/index.html)
(in Italian: [Estendere EMStudio](https://docs.extendedmatrix.org/projects/emstudio-doc/it/1.6/extending/index.html)).

## Licences

See [LICENSING.md](LICENSING.md). Contributing a plugin:
[CONTRIBUTING.md](CONTRIBUTING.md).
