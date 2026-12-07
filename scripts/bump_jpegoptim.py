from __future__ import annotations

import argparse
import functools
import hashlib
import io
import re
import struct
import subprocess
import urllib.request
import zipfile
from collections.abc import Sequence
from pathlib import Path

REPO_ROOT = Path(__file__).parents[1]
SETUP_CFG_PATH = REPO_ROOT / "setup.cfg"
PYPROJECT_PATH = REPO_ROOT / "pyproject.toml"
README_PATH = REPO_ROOT / "README.md"

_RELEASES_URL = "https://github.com/tjko/jpegoptim/releases/download"
_VERSION_RE = re.compile(r"^version = (\d+\.\d+\.\d+)\.(\d+)$", re.MULTILINE)
_DOWNLOAD_RE = re.compile(
    rf"url = {re.escape(_RELEASES_URL)}/"
    r"v\d+\.\d+\.\d+/jpegoptim-\d+\.\d+\.\d+-(?P<asset>[\w-]+\.zip)\n"
    r"(?P<indent>\s+)sha256 = [0-9a-f]{64}",
)
_DEPLOYMENT_TARGET_RE = re.compile(r'MACOSX_DEPLOYMENT_TARGET = "[\d.]+"')
_README_REV_RE = re.compile(r"rev: v\d+\.\d+\.\d+\.\d+")
_LC_BUILD_VERSION = 0x32


def _jpegoptim_version(value: str) -> str:
    if not re.fullmatch(r"\d+\.\d+\.\d+", value):
        raise argparse.ArgumentTypeError(f"expected X.Y.Z, got {value!r}")
    return value


def _asset_url(release: str, asset: str) -> str:
    return f"{_RELEASES_URL}/v{release}/jpegoptim-{release}-{asset}"


@functools.cache
def _download(url: str) -> bytes:
    print(f"Fetching {url}")
    # urlopen raises on HTTP errors, so an error page is never used.
    with urllib.request.urlopen(url) as response:
        return response.read()


def _update_downloads(content: str, release: str) -> str:
    def _replace(match: re.Match[str]) -> str:
        url = _asset_url(release, match["asset"])
        sha256 = hashlib.sha256(_download(url)).hexdigest()
        return f"url = {url}\n{match['indent']}sha256 = {sha256}"

    content, count = _DOWNLOAD_RE.subn(_replace, content)
    if count == 0:
        raise SystemExit(f"No jpegoptim download found in {SETUP_CFG_PATH}")
    return content


def _macos_min_version(release: str) -> str:
    archive = _download(_asset_url(release, "x64-osx.zip"))
    binary = zipfile.ZipFile(io.BytesIO(archive)).read("jpegoptim")
    # A thin 64-bit Mach-O is a 32-byte header followed by load commands.
    magic, ncmds = struct.unpack_from("<I12xI", binary)
    if magic != 0xFEEDFACF:
        raise SystemExit("The macOS binary is not a thin 64-bit Mach-O")
    offset = 32
    for _ in range(ncmds):
        cmd, size, _, minos = struct.unpack_from("<4I", binary, offset)
        if cmd == _LC_BUILD_VERSION:
            return f"{minos >> 16}.{minos >> 8 & 0xFF}"
        offset += size
    raise SystemExit("No minimum macOS version found in the macOS binary")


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
    pyproject = PYPROJECT_PATH.read_text()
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
        target = _macos_min_version(args.target_version)
        pyproject = _DEPLOYMENT_TARGET_RE.sub(
            f'MACOSX_DEPLOYMENT_TARGET = "{target}"',
            pyproject,
        )

    setup_cfg = _VERSION_RE.sub(f"version = {version}", setup_cfg)
    SETUP_CFG_PATH.write_text(setup_cfg)
    PYPROJECT_PATH.write_text(pyproject)
    README_PATH.write_text(
        _README_REV_RE.sub(f"rev: v{version}", README_PATH.read_text()),
    )

    def git(*cmd: str) -> None:
        subprocess.run(("git", *cmd), cwd=REPO_ROOT, check=True)

    # Passing paths commits only these files, whatever else is staged.
    files = ("setup.cfg", "pyproject.toml", "README.md")
    git("commit", "-m", f"Bump to {version}", "--", *files)
    git("tag", f"v{version}")
    print(f"Release with: git push origin HEAD v{version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
