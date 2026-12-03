# Releasing

## 1. Prepare

1. Freeze features: open a pull request that adds `.github/feature-freeze` with the version
   (`1.7.0`). From then on only fixes, tests and docs merge into `develop`
   ([feature freeze](../../CONTRIBUTING.md#feature-freeze)); the check *feature freeze* fails
   on `feature/…` pull requests.
2. Merge every pull request for the release into `develop`.
3. Run the test suite on QGIS 3 and QGIS 4 (see the [development guide](README.md#run-the-tests)).
4. Pick the version, following [semantic versioning](https://semver.org): a new feature bumps
   the minor version (`1.1.0` → `1.2.0`), a fix bumps the patch version.

## 2. Update the version and changelog

- `geopublisher/metadata.txt`:
  - `version=` the new version;
  - `changelog=` add a line at the top, for example `1.3.0 - GeoPublisher panel with Layers,
    Publish, Access and Styles tabs; …` (QGIS shows it in the plugin manager);
  - `experimental=` keep `True` until the plugin is considered stable.
- `CHANGELOG.md`: move the *Unreleased* entries under a new heading `## [1.2.0] - YYYY-MM-DD`.
- `.github/feature-freeze`: delete it, so features can merge into `develop` again once the
  release is merged back.

Make these changes on a branch `release/1.2.0` from `develop` and commit them as
`Release 1.2.0`. Open a pull request from `release/1.2.0` into `main` (`main` only takes pull
requests); nothing but the version, the changelog and last fixes goes on that branch. Once it's
merged, tag `main` and bring the release commit back into `develop`:

```bash
git switch main && git pull
git tag -a v1.2.0 -m "GeoPublisher 1.2.0"
git push origin v1.2.0
git switch develop && git pull && git merge main && git push   # or a pull request main → develop
```

A hotfix branches from `main` (`hotfix/1.2.1`), goes into `main` through a pull request and is
tagged the same way; then `main` is merged back into `develop`.

## 3. Build the zip

QGIS installs a plugin from a zip whose single top-level folder is the package:

```bash
git archive --format=zip --prefix=geopublisher/ \
  -o geopublisher-1.2.0.zip v1.2.0:geopublisher
```

`git archive` packs exactly what's committed in the tag, without `__pycache__` or local files.

`tools/qgis_repo_scan.py` checks that every import of the plugin's own modules resolves inside
the zip, so a module that was never committed is caught before the upload.

## 4. Check the zip

On a clean QGIS 3 and QGIS 4 profile: **Plugins → Manage and Install Plugins → Install from
ZIP**, then sign in and publish a small layer to the dev server.

## 5. Publish

Attach the zip to a GitHub release for the tag, with the changelog entry as release notes, and
share it with users. Users update by installing the new zip the same way and restarting QGIS
([user instructions](../getting-started.md#upgrade)).

## 6. Publish to plugins.qgis.org

The official QGIS plugin repository scans every upload and blocks a version with **any**
Bandit or detect-secrets finding, including the ones its rules table lists as warnings (1.6.1 was
blocked for `try`/`except`/`pass`, `import xml.etree` and a constant named `API_KEY_HINT`). **A blocked version can't be unblocked**: only a new upload, with a new version number,
starts a new scan. So scan the zip before uploading it.

### Scan the zip first

```bash
pip install bandit==1.9.4 detect-secrets==1.5.0 flake8==7.5.0
python tools/qgis_repo_scan.py v1.2.0      # or HEAD
```

[`tools/qgis_repo_scan.py`](../../tools/qgis_repo_scan.py) builds the zip as in step 3 and runs
the site's checks: Bandit and detect-secrets (every finding blocks), Flake8 (the site's critical
codes block, the rest warn), and its file checks (suspicious file types, binaries, executable
bits, hidden files, compiled Python, 25 MB). It lists warnings and fails on anything that would
block the upload. GitHub runs it on
every pull request (check *plugins.qgis.org scan*).

Don't silence a critical finding with `# nosec` or `# noqa` (the scan ignores both, so it fails
as the site might): the site may not honour them and config files
"do not lower the bar". Fix the code instead, for example by naming a UI string
`ACCOUNT_HINT` rather than `PASSWORD_HINT` (Bandit B105 reads any `*password*` or `*token*`
name given a string as a hard-coded secret, and detect-secrets any `*api_key*` name). Read XML
with `core/xml_safe.py`, never `xml.etree`, `xml.sax` or `xml.dom` (Bandit flags every import), and
log an error you carry on after with `publish_log.ignored(...)` rather than `except: pass`.

GitHub also scans the whole git history with [gitleaks](https://github.com/gitleaks/gitleaks)
on every pull request (check *gitleaks*). To run it locally: `gitleaks git --redact .`. A finding
that isn't a secret is fixed in the code when it can be (a clearer name); one already in the
history goes in [`.gitleaksignore`](../../.gitleaksignore) as its fingerprint, with a comment
saying why.

### What the site and its reviewers check

From [publish](https://plugins.qgis.org/docs/publish), [approval](https://plugins.qgis.org/docs/approval),
[security scanning](https://plugins.qgis.org/docs/security-scanning) and
[QGIS 4](https://plugins.qgis.org/docs/migrate-qgis4):

- [ ] **Public source code.** `repository` is a public repository (not a zip), `tracker` its issue
      tracker, `homepage` a page that describes the plugin (the README). Any other homepage link is
      rejected. *Our repository is private today: make it public, or publish a public mirror,
      before the first upload.*
- [ ] **Licence** compatible with GPLv2 or later: `LICENSE` (no extension) in the zip. Ours: GPL-2.0-or-later.
- [ ] **metadata.txt**: name, qgisMinimumVersion, description, about, version (MAJOR.MINOR.PATCH),
      author, email, repository; no HTML (not even `<` or `>`) in description, about or changelog;
      a changelog entry for each new version; external dependencies (an account on a GeoPublisher server)
      stated in `about`; icon a PNG or JPEG.
- [ ] **QGIS 4**: `qgisMaximumVersion=4.99` lists the plugin for QGIS 4; `supportsQt6` has no
      effect. Qt imports through `qgis.PyQt` only. The site's Qt6 check is informational.
- [ ] **No binaries**, nothing over 25 MB, no `__pycache__`, `.git` or other hidden folders.
- [ ] **Works on Windows, Linux and macOS**, installs and runs without crashing QGIS (reviewers
      test plugins at random).
- [ ] **Same name and package folder** (`geopublisher`) for every version; don't rename the
      plugin for a version bump. A new display name needs an admin's approval.
- [ ] Network access through QGIS (`QgsNetworkAccessManager`), as the plugin does.

### Upload

1. Sign in at [plugins.qgis.org](https://plugins.qgis.org) with a GitHub, GitLab or Google
   account (or an OSGeo ID).
2. First version: **Upload a plugin** with the zip. Later versions: the plugin's page → **Add version**.
3. Two emails follow: the upload, then the scan result. *Validated* and *Validated (configured)*
   pass; *Blocked* means a new version is needed. A reviewer approves new plugins, mostly on
   weekdays.
4. Experimental versions (`experimental=True`) only show to users who allow experimental plugins.
