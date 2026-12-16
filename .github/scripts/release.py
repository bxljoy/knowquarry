"""Validate the version and reconcile the two distributions in one release bundle."""

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tarfile
import tomllib
import urllib.error
import urllib.request
import zipfile
from email.parser import BytesParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = "knowquarry"
STABLE = re.compile(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)")


def project_version():
    with (ROOT / "pyproject.toml").open("rb") as stream:
        project = tomllib.load(stream)["project"]
    version = project["version"]
    if project["name"] != PACKAGE or not STABLE.fullmatch(version):
        raise ValueError(
            "Expected the KnowQuarry package with a stable MAJOR.MINOR.PATCH version"
        )
    return version


def validate_release(event, version, root=ROOT):
    release = event["release"]
    if event["action"] != "published" or release["draft"] is not False:
        raise ValueError("An explicitly published GitHub Release is required")
    if release["prerelease"] is not False:
        raise ValueError("Prereleases are not supported")
    tag = release["tag_name"]
    if not STABLE.fullmatch(version) or tag != f"v{version}":
        raise ValueError(f"Release tag must match v{version} in pyproject.toml")

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=root, text=True).strip()

    if git("rev-parse", f"refs/tags/{tag}^{{commit}}") != git("rev-parse", "HEAD"):
        raise ValueError("The release tag does not point to the checked-out commit")
    if subprocess.run(
        ["git", "merge-base", "--is-ancestor", "HEAD", "origin/main"],
        cwd=root,
        check=False,
    ).returncode:
        raise ValueError("The release commit must be on origin/main")


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def distributions(bundle, version):
    stem = f"{PACKAGE}-{version}"
    wheel = bundle / "dist" / f"{stem}-py3-none-any.whl"
    sdist = bundle / "dist" / f"{stem}.tar.gz"
    if (bundle / "dist").is_symlink() or set(wheel.parent.iterdir()) != {wheel, sdist}:
        raise ValueError("Expected exactly one universal wheel and one sdist")
    for path in (wheel, sdist):
        if path.is_symlink() or not path.is_file():
            raise ValueError("Distributions must be regular files")
    with zipfile.ZipFile(wheel) as archive:
        wheel_metadata = archive.read(f"{stem}.dist-info/METADATA")
    with tarfile.open(sdist, "r:gz") as archive:
        member = archive.getmember(f"{stem}/PKG-INFO")
        if not member.isfile():
            raise ValueError("Expected a regular PKG-INFO file in the sdist")
        with archive.extractfile(member) as stream:
            sdist_metadata = stream.read()
    for metadata in (wheel_metadata, sdist_metadata):
        parsed = BytesParser().parsebytes(metadata)
        if parsed.get_all("Name") != [PACKAGE] or parsed.get_all("Version") != [
            version
        ]:
            raise ValueError(
                "Distribution name or version does not match pyproject.toml"
            )
    return wheel, sdist


def checksum_manifest(files):
    return "".join(f"{sha256(path)}  dist/{path.name}\n" for path in files).encode()


def verify(bundle, version):
    files = distributions(bundle, version)
    manifest = bundle / "SHA256SUMS"
    if manifest.is_symlink() or manifest.read_bytes() != checksum_manifest(files):
        raise ValueError("Distribution checksum manifest does not match")
    return files


def missing_files(paths, published):
    """Check every existing file before returning any filenames to upload."""
    missing = []
    for path in paths:
        if path.name not in published:
            missing.append(path)
        elif published[path.name] != sha256(path):
            raise ValueError(
                f"Published artifact conflicts with validated file: {path.name}"
            )
        else:
            print(
                f"Already present with matching SHA-256: {path.name}", file=sys.stderr
            )
    return missing


def github_missing(bundle, files, assets):
    published = {}
    for asset in assets:
        digest = asset.get("digest") or ""
        published[asset["name"]] = (
            digest.removeprefix("sha256:")
            if asset["state"] == "uploaded" and digest.startswith("sha256:")
            else None
        )
    return missing_files((*files, bundle / "SHA256SUMS"), published)


def pypi_missing(files, urls):
    expected = {path.name for path in files}
    published = {}
    for entry in urls:
        name = entry["filename"]
        if name not in expected or name in published or entry["yanked"]:
            raise ValueError(
                f"Unexpected, duplicate, or yanked file already on PyPI: {name}"
            )
        published[name] = entry["digests"]["sha256"]
    return missing_files(files, published)


def pypi_urls(version):
    try:
        with urllib.request.urlopen(
            f"https://pypi.org/pypi/{PACKAGE}/{version}/json", timeout=20
        ) as response:
            return json.load(response)["urls"]
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return []
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("version")
    commands.add_parser("release-event").add_argument("event", type=Path)
    for name in ("seal", "verify", "github-missing", "pypi-stage", "pypi-check"):
        command = commands.add_parser(name)
        command.add_argument("bundle", type=Path)
        if name == "github-missing":
            command.add_argument("assets", type=Path)
        if name == "pypi-stage":
            command.add_argument("output", type=Path)
    args = parser.parse_args()
    version = project_version()
    if args.command == "version":
        print(version)
    elif args.command == "release-event":
        validate_release(json.loads(args.event.read_bytes()), version)
    elif args.command == "seal":
        files = distributions(args.bundle, version)
        with (args.bundle / "SHA256SUMS").open("xb") as stream:
            stream.write(checksum_manifest(files))
    else:
        files = verify(args.bundle, version)
        if args.command == "verify":
            print(files[0])
        elif args.command == "github-missing":
            for path in github_missing(
                args.bundle, files, json.loads(args.assets.read_bytes())
            ):
                print(path)
        else:
            missing = pypi_missing(files, pypi_urls(version))
            if args.command == "pypi-check":
                if missing:
                    raise ValueError(
                        "PyPI does not yet list both validated distributions"
                    )
            else:
                args.output.mkdir()
                for path in missing:
                    with (args.output / path.name).open("xb") as stream:
                        stream.write(path.read_bytes())
                print("true" if missing else "false")


if __name__ == "__main__":
    try:
        main()
    except (
        ValueError,
        KeyError,
        OSError,
        tarfile.TarError,
        zipfile.BadZipFile,
        subprocess.CalledProcessError,
    ) as error:
        sys.exit(f"Release validation failed: {error}")
