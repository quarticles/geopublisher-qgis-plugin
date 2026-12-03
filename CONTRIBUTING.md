# Contributing

Thanks for working on GeoPublisher.

Read the [development guide](docs/development/README.md) for setup, tests and the QGIS 3/4
compatibility rules, and [architecture](docs/development/architecture.md) for where things live.

## Branches

| Branch | Holds | Changes through |
|---|---|---|
| `main` | Released versions only; every release is a tag (`v1.6.0`) | Pull requests from `release/…` or `hotfix/…` |
| `develop` | The next release; the default branch | Pull requests from work branches |
| `feature/…`, `fix/…`, `perf/…`, `docs/…`, `chore/…` | One change | Branched from `develop` |
| `release/…` | A release's version bump and changelog | Branched from `develop` |
| `hotfix/…` | An urgent fix to the released version | Branched from `main` |

After a release or a hotfix, merge `main` back into `develop` so both have it.

## Pull requests

- **One change per pull request.** A feature, a fix or a clean-up, not several: each can be
  reviewed, tested, reverted and described in the changelog on its own. Unrelated fixes found
  along the way get their own branch.
- Keep it small enough to review in one sitting. A large feature can land in steps, as long as
  `develop` keeps working after each one.
- **Every feature, fix and enhancement is documented in `docs/`**, in the same pull request:
  the how-to or reference page a user reads to find out what it does (a step, a *Good to know*
  line, a table row, a [limitation](docs/explanation/limitations.md)). Add a line under
  *Unreleased* in [CHANGELOG.md](CHANGELOG.md) too. Only changes no user can notice (tests, CI,
  refactoring) skip the docs, and the pull request says so.
- Include the tests for the change.
- Run the suite on **both** QGIS 3 and QGIS 4 before asking for review. GitHub runs it too,
  on every pull request (check *tests*), and a pull request merges only when it passes.
- Describe what changed, why, and how you tested it (the template asks for this).
- Two pull requests that touch the same lines: merge one, then update the other from `develop`.
- Merge into `develop` with a merge commit, or squash when the branch's commits are only
  work in progress. A release or hotfix into `main` is always a merge commit, never a squash, so
  `main` and `develop` keep the same history.
- Delete the branch once it's merged.

## Feature freeze

Before a release, `develop` is frozen for features so the release can be tested and made
bullet proof:

- **Allowed:** bug fixes (`fix/…`), tests, docs and CI or tooling changes (`docs/…`, `chore/…`).
  Each still follows the rules above: a failing test first for a fix, docs and a CHANGELOG line.
- **Not allowed:** new features or enhancements (`feature/…`). Their pull requests stay open and
  merge after the release.

The freeze starts when a pull request adds the file `.github/feature-freeze`, holding the
version being frozen (`1.7.0`), and ends when the `release/…` branch deletes it. While the file
exists, the check *feature freeze* fails on every pull request from a `feature/…` branch, so
name branches for what they are.

## Commits

- Each commit leaves the plugin working and the tests passing.
- The subject says what the change does, in the imperative, under about 70 characters:
  *Export raster class opacity from QGIS*. The body says why, when that isn't obvious.
- Never commit secrets: tokens, passwords, keys, signed URLs. Local notes and server logs stay
  in `local/` and `logs/`, which git ignores.

## Releases

A release isn't made after every pull request. Changes collect on `develop`, and a release is
cut when they form a coherent, tested set for users; see [releasing](docs/development/releasing.md).
Versions follow [semantic versioning](https://semver.org): new features bump the minor version,
fixes only bump the patch version. A broken release is fixed with a hotfix and a patch release.

## The server

The plugin only uses the server's existing API. If a feature needs a change on the server, describe it to
the server's maintainers instead of working around it in the server's code.
