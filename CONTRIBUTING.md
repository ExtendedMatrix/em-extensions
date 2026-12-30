# Contributing

## Which of the three is yours?

| You have | It is | It goes to |
|---|---|---|
| tables, spreadsheets or XML records to bring into EM; the vocabularies, properties, recording sheet or colours of a community | **a package of data** (a profile): declarations, no code | [em-profiles](https://github.com/ExtendedMatrix/em-profiles), or [a repository of yours](#a-package-in-your-own-repository) |
| a command, a reader of a file format, a check, a panel, a computation | **a plugin**: Python that runs in EMStudio, in Blender or on a node | here, `plugins/<id>/`; or in em-profiles, inside the package, when it serves only that package |
| a program that must talk with EMStudio while both are open | **a connector**: a plugin that keeps the conversation going | here, as a plugin |

**Begin with data.** A package of data runs no code, so it asks nobody for trust, it
is read by every tool of EM, and its curators can correct it without programming. A
mapping file is enough to bring in a table: s3Dgraphy already has the readers for
SQLite, XLSX, CSV and XML. The guide is
[The data provider's guide](https://github.com/ExtendedMatrix/em-profiles/blob/main/docs/data-provider.md) (in Italian:
[La guida di chi porta i dati](https://github.com/ExtendedMatrix/em-profiles/blob/main/docs/data-provider.it.md)).

**Add code when a declaration cannot say it**: a format nobody reads yet, a
computation (an interpolation, a statistic), a gesture that saves work. The
[STARC](https://github.com/ExtendedMatrix/em-profiles/tree/main/profiles/starc)
package shows the order: nine mappings that work by themselves, and a small plugin
that recognises which one an XML file needs.

**A connector is for a live dialogue**: a selection made in one program that lights up
in the other, a change that arrives at once, as between EMStudio and EM Tools in
Blender. Most programs do not need one. **pyArchInit does not**: it writes an em.json
file, deposits it with its images on a StratiGraph node through the REST door, and
EMStudio opens the result. Whoever works in the two programs at different moments
needs a file or a room, not a connector.

**Glyphs.** The glyphs of the EM node types belong to the language and are declared in
[s3Dgraphy](https://github.com/ExtendedMatrix/s3Dgraphy): a new one is proposed there,
and the editor decides. A package may bring its colour schemes; it does not redraw a
unit of EM.

Not sure yet? [Contributing to Extended Matrix](https://docs.extendedmatrix.org/en/1.6/onboarding.html) shows all the ways.

## A community package

A package, with or without code of its own, has two possible homes:

| | [em-profiles](https://github.com/ExtendedMatrix/em-profiles), `profiles/<id>/` | a repository of yours |
|---|---|---|
| suits | a small package, or your first one | a large package, with a life and contributors of its own |
| who writes there | the editors; you send pull requests, and review those on your folder | you, and whoever you choose |
| who publishes a version | the editor, by merging the pull request of the index | the same |

It lives in one of the two, never in both: one id, one place. To begin in
em-profiles and move later is normal.

**To publish a new version**, raise the version number and merge the change in the
package's home, on the branch the index follows: there is nothing to do here. Within an hour or so the pull request of the index arrives in this repository by
itself; when the editor merges it, the package is published. If it does not arrive,
something was refused (your package, its version if already used, or another source:
while one is broken, all of them wait): the reason is written
in [the last run](https://github.com/ExtendedMatrix/em-extensions/actions/workflows/follow-profiles.yml).

## A package in your own repository

The repository is public, on GitHub, and holds the package in a folder named as its
`id`, made as those of `profiles/` in em-profiles. How to prepare it is in the
[data provider's guide](https://github.com/ExtendedMatrix/em-profiles/blob/main/docs/data-provider.md#your-package-in-your-own-repository).
Then:

1. **Ask.** Open [an issue](https://github.com/ExtendedMatrix/em-extensions/issues),
   or a pull request that adds these lines to `sources.json`:

   ```json
   {
     "repo": "your-name/your-repository",
     "branch": "main",
     "path": ".",
     "packages": ["my-dig"],
     "curators": ["@your-name"]
   }
   ```

   `path` is the folder that holds the package's folder (`.` is the root of the
   repository). `packages` lists the ids this repository may bring, `curators` the
   GitHub names of those who answer for them.
2. **The editors decide.** They look at who you are, at what the package is for, and
   at whether its id is free. They admit a repository, not a single version.
3. **The first pull request of the index.** Within an hour or so of the admission it
   arrives by itself, and says that a new source enters. When the editor merges it,
   the package is published. From then on every version follows the same way.

What the index asks of an admitted repository:

- it brings all the packages it lists, and no other. A second package is a line to
  add to `sources.json`;
- a published version is never used again for another content;
- the published history is not rewritten (no *force push*, and the repository is
  neither deleted nor made private): the index is made again from the exact commit it
  names, and without that commit nothing more can be published, for anybody;
- no symbolic links in its packages.

The programs in your repository, its tests among them, are never run here. The code
section of a package is read, signed and published like the rest, and whoever installs
it is asked for trust until it is [reviewed](#reviewing-a-plugin).

**A package that is already in em-profiles** moves in this order: the new repository
is admitted; a pull request takes the folder out of em-profiles; the index follows both
in one step. Between the first and the second the id is in two places, so the index
waits, and what is published stays as it is.

**For the editors: to withdraw a source**, take it out of `sources.json` and, in the
same pull request, write the index again (`python tools/sources.py fetch`, then
`python tools/generate.py --sources .sources --lock`).

## A plugin (code without data)

A pull request that adds `plugins/<id>/`:

- the folder named as the plugin's `id`;
- `em-extension.toml` with a `[code]` section and no `[data]` (an archive
  with data is a community package, and has [its own homes](#a-community-package)), every
  permission with its short «why», the hosts it runs in, its wheels for
  every platform it declares;
- a line in `.github/CODEOWNERS`: `/plugins/<id>/ @you`;
- `index.json` regenerated (`python tools/sources.py fetch --lock`, then
  `python tools/generate.py --sources .sources`).

The CI validates it with the one validator of the EM tools and checks the
index. A plugin listed here is **not** reviewed by being listed: until its
code digest is in `reviewed.json` (row X4), the tools install it as
«not verified», with the question of trust.

## Reviewing a plugin

The editor, or a curator of a community package that requires the plugin,
reads its code and adds a line to `reviewed.json` in a pull request:

    python -m s3dgraphy.extensions review add dist/<id>-<version>.zip --reviewed . --by @you --as curator:<package>

The review is of the digest of the **code section**: a new version whose
code did not change keeps it; a new code needs a new review. An author does
not review their own plugin alone. See the README, «The list of the
reviewed».

## Withdrawing

An id goes into `blocklist.json` with its `reason` (English) and
`reason_it`; the index stops listing it and the tools will say why.

## Versions

A version is never reused: a change is a new version, of the archive and
of the section that changed. The index refuses the same version of a
section with another content.
