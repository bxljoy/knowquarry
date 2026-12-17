"""Exercise the release gates without GitHub or PyPI credentials."""

import importlib.util
import io
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

import knowquarry

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / ".github" / "scripts"
spec = importlib.util.spec_from_file_location("release_checks", SCRIPTS / "release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)
VERSION = "1.2.3"


@pytest.fixture
def repository(tmp_path):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=tmp_path, text=True).strip()

    git("init", "-q")
    git(
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.invalid",
        "commit",
        "-qm",
        "Main",
        "--allow-empty",
    )
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    git(
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.invalid",
        "tag",
        "-am",
        "Test release",
        "v1.2.3",
    )
    return git


def event(**changes):
    return {
        "action": "published",
        "release": {"tag_name": "v1.2.3", "draft": False, "prerelease": False}
        | changes,
    }


def test_release_tag_matches_version_at_tagged_commit_on_main(tmp_path, repository):
    release.validate_release(event(), VERSION, tmp_path)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"tag_name": "v1.2.4"}, "Release tag must match"),
        ({"tag_name": "v01.2.3"}, "Release tag must match"),
        ({"prerelease": True}, "Prereleases are not supported"),
        ({"draft": True}, "explicitly published"),
    ],
)
def test_release_refuses_mismatch_or_nonstable_event(
    tmp_path, repository, changes, message
):
    with pytest.raises(ValueError, match=message):
        release.validate_release(event(**changes), VERSION, tmp_path)


def test_release_refuses_moved_tag_and_commit_off_main(tmp_path, repository):
    git = repository
    git(
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.invalid",
        "commit",
        "-qm",
        "Not on main",
        "--allow-empty",
    )
    with pytest.raises(ValueError, match="does not point"):
        release.validate_release(event(), VERSION, tmp_path)
    git("tag", "-f", "v1.2.3", "HEAD")
    with pytest.raises(ValueError, match="must be on origin/main"):
        release.validate_release(event(), VERSION, tmp_path)


def package_fixture(root, metadata_version=VERSION):
    stem = f"knowquarry-{VERSION}"
    dist = root / "dist"
    dist.mkdir()
    metadata = f"Name: knowquarry\nVersion: {metadata_version}\n".encode()
    wheel = dist / f"{stem}-py3-none-any.whl"
    sdist = dist / f"{stem}.tar.gz"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr(f"{stem}.dist-info/METADATA", metadata)
    with tarfile.open(sdist, "w:gz") as archive:
        member = tarfile.TarInfo(f"{stem}/PKG-INFO")
        member.size = len(metadata)
        archive.addfile(member, io.BytesIO(metadata))
    (root / "SHA256SUMS").write_bytes(release.checksum_manifest((wheel, sdist)))
    return wheel, sdist


def test_verification_detects_changed_distribution_or_checksum(tmp_path):
    wheel, sdist = package_fixture(tmp_path)
    assert release.verify(tmp_path, VERSION) == (wheel, sdist)
    original = wheel.read_bytes()
    with zipfile.ZipFile(wheel, "a") as archive:
        archive.writestr("unexpected.py", "different bytes")
    with pytest.raises(ValueError, match="checksum manifest does not match"):
        release.verify(tmp_path, VERSION)
    wheel.write_bytes(original)
    (tmp_path / "SHA256SUMS").write_text("invalid checksum\n")
    with pytest.raises(ValueError, match="checksum manifest does not match"):
        release.verify(tmp_path, VERSION)


def test_verification_rejects_bad_metadata_even_with_valid_checksums(tmp_path):
    package_fixture(tmp_path, metadata_version="9.8.7")
    with pytest.raises(ValueError, match="does not match pyproject.toml"):
        release.verify(tmp_path, VERSION)


def test_verification_rejects_extra_files(tmp_path):
    package_fixture(tmp_path)
    (tmp_path / "dist" / "unreviewed.whl").touch()
    with pytest.raises(ValueError, match="exactly one"):
        release.verify(tmp_path, VERSION)


def test_github_recovery_only_uploads_missing_assets_and_refuses_conflicts(tmp_path):
    wheel, sdist = package_fixture(tmp_path)
    assets = [
        {
            "name": wheel.name,
            "state": "uploaded",
            "digest": "sha256:" + release.sha256(wheel),
        }
    ]
    assert release.github_missing(tmp_path, (wheel, sdist), assets) == [
        sdist,
        tmp_path / "SHA256SUMS",
    ]
    for conflict in (
        {"digest": "sha256:" + "0" * 64},
        {"state": "starter"},
        {"digest": None},
    ):
        with pytest.raises(ValueError, match="Published artifact conflicts"):
            release.github_missing(tmp_path, (wheel, sdist), [assets[0] | conflict])


def test_pypi_recovery_only_uploads_missing_files_and_refuses_conflicts(tmp_path):
    wheel, sdist = package_fixture(tmp_path)

    def published(path):
        return {
            "filename": path.name,
            "yanked": False,
            "digests": {"sha256": release.sha256(path)},
        }

    entry = published(wheel)
    assert release.pypi_missing((wheel, sdist), []) == [wheel, sdist]
    assert release.pypi_missing((wheel, sdist), [entry]) == [sdist]
    assert release.pypi_missing((wheel, sdist), [entry, published(sdist)]) == []
    with pytest.raises(ValueError, match="Published artifact conflicts"):
        release.pypi_missing(
            (wheel, sdist), [entry | {"digests": {"sha256": "0" * 64}}]
        )
    for conflict in ({"filename": "unexpected.whl"}, {"yanked": True}):
        with pytest.raises(ValueError, match="Unexpected, duplicate, or yanked"):
            release.pypi_missing((wheel, sdist), [entry | conflict])


# The probe checks an installed wheel and refuses a package running from src/.
INSTALLED_WHEEL = (
    Path(knowquarry.__file__).resolve().is_relative_to(Path(sys.prefix).resolve())
)


@pytest.mark.skipif(
    not INSTALLED_WHEEL,
    reason="Editable install: the release probe needs an installed wheel, as in CI",
)
def test_clean_install_probe_passes_and_rejects_resource_mismatch(tmp_path):
    version = release.project_version()

    def check(root):
        return subprocess.run(
            [sys.executable, "-I", SCRIPTS / "check-installed.py", root, version],
            cwd=tmp_path,
            capture_output=True,
            text=True,
            check=False,
        )

    assert check(ROOT).returncode == 0
    shutil.copytree(ROOT / "skills", tmp_path / "skills")
    shutil.copytree(ROOT / "profiles", tmp_path / "profiles")
    (tmp_path / "skills" / "deep-learning" / "contract.md").write_text(
        "Wrong contract\n"
    )
    failed = check(tmp_path)
    assert (
        failed.returncode != 0 and "AssertionError: skill/contract.md" in failed.stderr
    )


def test_resources_prefer_packaged_files_then_the_checkout(tmp_path, monkeypatch):
    from knowquarry import resources

    package = tmp_path / "site" / "knowquarry"
    (package / "skill").mkdir(parents=True)
    monkeypatch.setattr(resources, "PACKAGE", package)
    monkeypatch.setattr(resources, "CHECKOUT", ROOT)
    assert resources.skill_dir() == package / "skill"  # A wheel's own copy wins.
    assert resources.profiles_dir() == ROOT / "profiles"  # Editable source checkout.
    monkeypatch.setattr(resources, "CHECKOUT", tmp_path)  # Not a checkout.
    assert resources.profiles_dir() == package / "profiles"
