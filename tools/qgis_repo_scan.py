"""Check the plugin zip the way plugins.qgis.org does before an upload: a version the site blocks
can't be unblocked, only replaced by a new upload. Run it on what will be released:

    pip install bandit==1.9.4 detect-secrets==1.5.0 flake8==7.5.0
    python tools/qgis_repo_scan.py            # the committed HEAD
    python tools/qgis_repo_scan.py v1.6.0     # a tag

The zip is built exactly as docs/development/releasing.md builds it (git archive of
geopublisher/), so only committed files are checked. Critical findings (the ones the site
blocks on, from https://plugins.qgis.org/docs/security-scanning/rules) fail the run; warnings
are listed. Exit code 0: nothing blocks the upload.
"""

import ast
import json
import os
import shutil
import stat
import subprocess  # nosec B404: runs git and the scanners, as a developer tool
import sys
import tempfile
import zipfile

PACKAGE = "geopublisher"
MAX_BYTES = 25 * 1024 * 1024
REQUIRED = ("metadata.txt", "__init__.py", "LICENSE")

# Bandit tests the site treats as critical (blocking, not skippable).
BANDIT_CRITICAL = set("""
    B102 B103 B105 B106 B107 B111 B201 B202 B301 B302 B304 B305 B306 B307 B312 B321 B323 B401
    B402 B412 B413 B501 B502 B503 B505 B506 B507 B601 B602 B604 B605 B609 B610 B611 B612 B613
    B615 B701""".split())
# detect-secrets findings that only warn (KeywordDetector, the two entropy detectors) or inform
# (IPPublicDetector); every other detector the site runs is critical.
SECRETS_NOT_CRITICAL = {"Secret Keyword", "Base64 High Entropy String", "Hex High Entropy String",
                        "Public IP (ipv4)"}
FLAKE8_CRITICAL = "E901,E902,E999,F821,F823,F831"
FLAKE8_WARNING = ("C901,E101,E711,E712,E713,E714,E721,E722,E731,E741,E742,E743,F402,F403,F404,F405,"
                  "F811,F822,F901,W605")
SUSPICIOUS = (".exe", ".dll", ".so", ".dylib", ".pyd", ".sh", ".bat", ".cmd")
# Binary files the site can't review; images and fonts are what plugins ship.
BINARY_OK = (".png", ".jpg", ".jpeg", ".gif", ".ico", ".webp", ".qm", ".ttf", ".otf")


def run(cmd, cwd=None):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)  # nosec B603: fixed commands


def build_zip(ref, out_dir):
    path = os.path.join(out_dir, f"{PACKAGE}.zip")
    done = run(["git", "archive", "--format=zip", f"--prefix={PACKAGE}/", "-o", path, f"{ref}:{PACKAGE}"])
    if done.returncode:
        sys.exit(f"git archive failed: {done.stderr.strip()}")
    return path


def check_zip(path, errors, warnings):
    size = os.path.getsize(path)
    if size > MAX_BYTES:
        errors.append(f"zip is {size / 1024 / 1024:.1f} MB; the site takes at most 25 MB")
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        tops = {name.split("/")[0] for name in names}
        if tops != {PACKAGE}:
            errors.append(f"the zip must hold one folder, {PACKAGE}/, not {sorted(tops)}")
        for required in REQUIRED:
            if f"{PACKAGE}/{required}" not in names:
                errors.append(f"{PACKAGE}/{required} is missing")
        for info in archive.infolist():
            name = info.filename
            parts = name.rstrip("/").split("/")
            if "__pycache__" in parts or name.endswith((".pyc", ".pyo")):
                errors.append(f"compiled Python in the zip: {name}")
            elif any(part.startswith(".") for part in parts):
                warnings.append(f"hidden file (FILE_HIDDEN): {name}")
            if name.lower().endswith(SUSPICIOUS):
                errors.append(f"suspicious file type (FILE_SUSPICIOUS): {name}")
            mode = info.external_attr >> 16
            if not name.endswith("/") and mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH):
                warnings.append(f"executable bit set (FILE_EXECUTABLE): {name}")
            if not name.endswith("/") and not name.lower().endswith(BINARY_OK):
                if b"\x00" in archive.read(name)[:8192]:
                    warnings.append(f"binary file (FILE_BINARY): {name}")


def _module_file(folder, dotted):
    """The file for a module of the package, given as a path under it (core.icons), or None."""
    base = os.path.join(folder, *dotted.split(".")) if dotted else folder
    for candidate in (base + ".py", os.path.join(base, "__init__.py")):
        if os.path.isfile(candidate):
            return candidate
    return None


def _bound_names(target):
    """The names an assignment target binds: x, (x, y), [x, *rest]."""
    if isinstance(target, ast.Name):
        return {target.id}
    if isinstance(target, ast.Starred):
        return _bound_names(target.value)
    if isinstance(target, (ast.Tuple, ast.List)):
        return set().union(*(_bound_names(t) for t in target.elts)) if target.elts else set()
    return set()


def _defined_in(body):
    """Names a block of statements defines or imports, including inside if/try/with/for/while
    blocks (Qt5/Qt6 imports in a try, definitions under an if): those run when the module loads."""
    names = set()
    for node in body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names.update((a.asname or a.name).split(".")[0] for a in node.names)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                names |= _bound_names(target)
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            names |= _bound_names(node.target)
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            names |= _bound_names(node.target)
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                if item.optional_vars is not None:
                    names |= _bound_names(item.optional_vars)
        if isinstance(node, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith)):
            names |= _defined_in(node.body) | _defined_in(getattr(node, "orelse", []))
        elif isinstance(node, ast.Try) or type(node).__name__ == "TryStar":
            names |= _defined_in(node.body) | _defined_in(node.orelse) | _defined_in(node.finalbody)
            for handler in node.handlers:
                names |= _defined_in(handler.body)
    return names


def _top_level_names(path):
    """Names a module defines or imports at its top level."""
    return _defined_in(ast.parse(open(path, encoding="utf-8").read()).body)


def check_imports(folder, errors):
    """Every import of the package's own modules resolves inside the zip. The zip holds only
    committed files: a module that was never committed would fail as QGIS loads the plugin."""
    for root, _, files in os.walk(folder):
        for name in files:
            if not name.endswith(".py"):
                continue
            path = os.path.join(root, name)
            here = os.path.relpath(path, folder)[:-3].replace(os.sep, ".")
            package = here.rsplit(".", 1)[0] if "." in here else ""
            if name == "__init__.py":
                package = here.rsplit(".", 1)[0] if here != "__init__" else ""
            for node in ast.walk(ast.parse(open(path, encoding="utf-8").read(), path)):
                if isinstance(node, ast.ImportFrom) and node.level:
                    parts = package.split(".") if package else []
                    if node.level > 1:
                        parts = parts[:len(parts) - (node.level - 1)]
                    target = ".".join(parts + ([node.module] if node.module else []))
                elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith(PACKAGE + "."):
                    target = node.module[len(PACKAGE) + 1:]
                else:
                    continue
                where = f"{os.path.relpath(path, folder)}:{node.lineno}"
                module = _module_file(folder, target)
                if module is None:
                    errors.append(f"import of a module that isn't in the zip ({target or PACKAGE}): {where}")
                    continue
                for alias in node.names:
                    if alias.name == "*" or _module_file(folder, ".".join(filter(None, [target, alias.name]))):
                        continue
                    if alias.name not in _top_level_names(module):
                        errors.append(f"import of {alias.name} from {target or PACKAGE}, which isn't in the zip: {where}")


def bandit(folder, errors, warnings):
    # --ignore-nosec: the site documents no inline suppression, so a "# nosec" here wouldn't stop
    # it blocking the upload.
    done = run([sys.executable, "-m", "bandit", "-r", folder, "-f", "json", "-q", "--ignore-nosec"])
    try:
        results = json.loads(done.stdout)["results"]
    except (ValueError, KeyError):
        sys.exit(f"bandit didn't run: {done.stderr.strip() or done.stdout.strip()}")
    for r in results:
        where = f"{os.path.relpath(r['filename'], folder)}:{r['line_number']}"
        text = f"bandit {r['test_id']} {where}: {r['issue_text']}"
        (errors if r["test_id"] in BANDIT_CRITICAL else warnings).append(text)


def detect_secrets(folder, errors, warnings):
    # --all-files: the extracted zip isn't a git repository, so files aren't listed by git.
    done = run([sys.executable, "-m", "detect_secrets", "scan", "--all-files", "."], cwd=folder)
    try:
        results = json.loads(done.stdout)["results"]
    except (ValueError, KeyError):
        sys.exit(f"detect-secrets didn't run: {done.stderr.strip() or done.stdout.strip()}")
    for filename, found in results.items():
        for secret in found:
            text = f"detect-secrets {secret['type']} {filename}:{secret['line_number']}"
            (warnings if secret["type"] in SECRETS_NOT_CRITICAL else errors).append(text)


def flake8(folder, errors, warnings):
    for codes, into in ((FLAKE8_CRITICAL, errors), (FLAKE8_WARNING, warnings)):
        # --disable-noqa: a "# noqa" must not hide a code here that the site would report.
        done = run([sys.executable, "-m", "flake8", "--isolated", "--disable-noqa", f"--select={codes}",
                    "--max-complexity=10", folder])
        # 0: nothing found, 1: findings on stdout. Anything else, or 1 without findings, is flake8
        # not running (not installed, a bad option): "0 blocking" would then be a false pass.
        if done.returncode not in (0, 1) or (done.returncode == 1 and not done.stdout.strip()):
            sys.exit(f"flake8 didn't run: {done.stderr.strip() or done.stdout.strip()}")
        into.extend(f"flake8 {os.path.relpath(line, folder)}" for line in done.stdout.splitlines() if line)


def main(argv):
    ref = argv[1] if len(argv) > 1 else "HEAD"
    errors, warnings = [], []
    work = tempfile.mkdtemp(prefix="qgis-repo-scan-")
    try:
        path = build_zip(ref, work)
        check_zip(path, errors, warnings)
        with zipfile.ZipFile(path) as archive:
            archive.extractall(work)  # nosec B202: our own git archive
        folder = os.path.join(work, PACKAGE)
        check_imports(folder, errors)
        bandit(folder, errors, warnings)
        detect_secrets(folder, errors, warnings)
        flake8(folder, errors, warnings)
        size = os.path.getsize(path)
    finally:
        shutil.rmtree(work, ignore_errors=True)

    print(f"{PACKAGE}.zip from {ref}: {size / 1024:.0f} KB")
    for line in warnings:
        print(f"  warning  {line}")
    for line in errors:
        print(f"  BLOCKS   {line}")
    print(f"{len(errors)} blocking, {len(warnings)} warnings")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
