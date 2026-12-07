from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import urllib.request
from collections.abc import Sequence
from pathlib import Path

REPO_ROOT = Path(__file__).parents[1]
SETUP_CFG_PATH = REPO_ROOT / "setup.cfg"
README_PATH = REPO_ROOT / "README.md"

_VERSION_RE = re.compile(r"^version = (\d+\.\d+\.\d+)\.(\d+)$", re.MULTILINE)
_DOWNLOAD_RE = re.compile(
    r"url = https://github\.com/tjko/jpegoptim/releases/download/"
    r"v\d+\.\d+\.\d+/jpegoptim-\d+\.\d+\.\d+-(?P<asset>[\w-]+\.zip)\n"
    r"(?P<indent>\s+)sha256 = [0-9a-f]{64}",
)
_README_REV_RE = re.compile(r"rev: v\d+\.\d+\.\d+\.\d+")


def _jpegoptim_version(value: str) -> str:
    if not re.fullmatch(r"\d+\.\d+\.\d+", value):
        raise argparse.ArgumentTypeError(f"expected X.Y.Z, got {value!r}")
    return value


def _sha256(url: str) -> str:
    print(f"Fetching {url}")
    # urlopen raises on HTTP errors, so an error page is never hashed.
    with urllib.request.urlopen(url) as response:
        return hashlib.sha256(response.read()).hexdigest()


def _update_downloads(content: str, release: str) -> str:
    def _replace(match: re.Match[str]) -> str:
        url = (
            f"https://github.com/tjko/jpegoptim/releases/download/"
            f"v{release}/jpegoptim-{release}-{match['asset']}"
        )
        return f"url = {url}\n{match['indent']}sha256 = {_sha256(url)}"

    content, count = _DOWNLOAD_RE.subn(_replace, content)
    if count == 0:
        raise SystemExit(f"No jpegoptim download found in {SETUP_CFG_PATH}")
    return content


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Bump the package version, commit and tag it. "
            "Pushing the tag publishes the release to PyPI."
        ),
    )
    mutex = parser.add_mutually_exclusive_group(required=True)
    mutex.add_argument(
        "--target-version",
        type=_jpegoptim_version,
        help="Upgrade to this jpegoptim release, e.g. 1.5.7.",
    )
    mutex.add_argument(
        "--bump-minor",
        action="store_true",
        help="Release a packaging-only change on the same jpegoptim release.",
    )
    args = parser.parse_args(argv)

    setup_cfg = SETUP_CFG_PATH.read_text()
    match = _VERSION_RE.search(setup_cfg)
    if match is None:
        raise SystemExit(f"No version found in {SETUP_CFG_PATH}")
    current_release, build = match[1], int(match[2])

    if args.bump_minor:
        version = f"{current_release}.{build + 1}"
    elif args.target_version == current_release:
        raise SystemExit(
            f"Already on jpegoptim {current_release}, use --bump-minor",
        )
    else:
        version = f"{args.target_version}.1"
        setup_cfg = _update_downloads(setup_cfg, args.target_version)

    setup_cfg = _VERSION_RE.sub(f"version = {version}", setup_cfg)
    SETUP_CFG_PATH.write_text(setup_cfg)
    README_PATH.write_text(
        _README_REV_RE.sub(f"rev: v{version}", README_PATH.read_text()),
    )

    def git(*cmd: str) -> None:
        subprocess.run(("git", *cmd), cwd=REPO_ROOT, check=True)

    # Passing paths commits only these files, whatever else is staged.
    git("commit", "-m", f"Bump to {version}", "--", "setup.cfg", "README.md")
    git("tag", f"v{version}")
    print(f"Release with: git push origin HEAD v{version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
