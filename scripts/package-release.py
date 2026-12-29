"""Create a clean portable source archive and website documentation copies.

Explicit allowlists keep credentials, runtime logs and hosting identity outside
the distributable. Run after verification and regenerate if source changes.
"""
from pathlib import Path
import hashlib
import json
import shutil
import zipfile

ROOT = Path(__file__).resolve().parents[1]
TOP_FILES = {"README.md", "LICENSE", "pyproject.toml", ".gitattributes", ".gitignore", "SPEC.md"}
TOP_DIRS = {"aerotrace", "tests", "scripts", "docs", ".github"}
SITE_FILES = {"index.html", "styles.css", "core.js", "draw.js", "app.js", "results.js", "method.js", "grade-browser.js"}
# The licence of the font is a .txt file and has to travel with the font.
ASSET_SUFFIXES = {".svg", ".png", ".webp", ".avif", ".jpg", ".jpeg", ".gif", ".ico", ".woff", ".woff2", ".txt"}
ARTIFACTS = {"benchmark.json", "mechanics-verification.json", "mutation-audit.json", "test-results.json", "browser-grader-parity.json"}


def included(path):
    rel = path.relative_to(ROOT)
    parts = rel.parts
    # Do not follow a symlink out of the source tree or package linked local data.
    if any(ROOT.joinpath(*parts[:i]).is_symlink() for i in range(1, len(parts) + 1)): return False
    if any(p in {"__pycache__", ".git", "node_modules", ".sites-runtime", ".venv", "private", "private-runs", "live-runs"} for p in parts): return False
    if path.suffix in {".pyc", ".clixml", ".pem"} or path.name.startswith(".env"): return False
    if len(parts) == 1: return path.name in TOP_FILES
    if parts[0] in TOP_DIRS: return path.suffix in {".py", ".mjs", ".md", ".yml", ".yaml"}
    if parts[0] == "artifacts": return len(parts) == 2 and path.name in ARTIFACTS
    if parts[:2] == ("site", "dist"):
        if len(parts) == 3: return path.name in SITE_FILES
        if len(parts) >= 4 and parts[2] == "assets": return path.suffix.lower() in ASSET_SUFFIXES
        if len(parts) == 4 and parts[2] == "data": return path.name in {"benchmark.json", "model-study.json", "model-pilot.json"}
        if len(parts) == 4 and parts[2] == "docs":
            return path.name == "README.md" or (ROOT / "docs" / path.name).is_file() and path.suffix == ".md"
    return False


def main():
    dist = ROOT / "site" / "dist"
    docs = dist / "docs"
    docs.mkdir(parents=True, exist_ok=True)
    # This copy lives one directory below the site root. Keep relative links
    # valid there while preserving repository-relative links in the source README.
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    readme = readme.replace("](docs/", "](").replace("](site/dist/", "](../")
    (docs / "README.md").write_text(readme, encoding="utf-8", newline="\n")
    for path in (ROOT / "docs").glob("*.md"):
        shutil.copy2(path, docs / path.name)
    out = ROOT.parent / "aerotrace-source.zip"
    paths = sorted((p for p in ROOT.rglob("*") if p.is_file() and included(p)), key=lambda p: p.relative_to(ROOT).as_posix())
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in paths:
            # Stable archive metadata supports bitwise reproducibility for a
            # fixed set of source and report contents.
            name = "aerotrace/" + path.relative_to(ROOT).as_posix()
            info = zipfile.ZipInfo(name, date_time=(2026, 11, 6, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, path.read_bytes())
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    downloads = dist / "downloads"
    downloads.mkdir(exist_ok=True)
    shutil.copy2(out, downloads / out.name)
    manifest = {"file": out.name, "sha256": digest, "files": len(paths), "bytes": out.stat().st_size,
                "excludes": ["credentials", "private model runs", "hosting identity", "local runtime state"]}
    (downloads / "release.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__": main()
