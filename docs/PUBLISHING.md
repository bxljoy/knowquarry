# Publishing KnowQuarry 0.1.0

This procedure is for the approved local-first preview. The release workflow
builds a source archive and wheel together, installs the wheel in a fresh
environment, and runs the synthetic weekly demo. The GitHub and PyPI jobs
download and verify the same checksummed artifact. A pull request exercises
the build without either publishing job. Release builds use the reviewed
Hatchling 1.33.0 backend through the [release build constraint](../.github/release-build-constraints.txt).

## Before the tag

1. Merge the release preparation and verify the release build and normal CI
   on the reviewed commit.
2. In your PyPI account, add a pending publisher for project `knowquarry`.
   Use GitHub owner `bxljoy`, repository `knowquarry`, workflow filename
   `release.yml`, and environment `pypi`. This authorizes the workflow via
   OIDC. A pending publisher does not reserve the project name. [PyPI pending publisher setup](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/)
3. Verify that the [GitHub pypi environment](https://github.com/bxljoy/knowquarry/settings/environments) requires the maintainer's explicit
   approval and allows only the `v0.1.0` tag. Administrator bypass is disabled.
   The sole maintainer can approve a deployment they initiated.

## When publication is authorized

Push `v0.1.0` on the intended commit from `main`. The tag workflow verifies
the tagged commit is on `main`, runs the build and smoke test, then creates a
GitHub prerelease with the wheel, source archive, and SHA-256 manifest. The same
run will then request approval for the `pypi` job. Review the GitHub release
assets and confirm their checksums before approving that deployment. Leaving
the approval pending gives you a GitHub-only preview.

After the PyPI job finishes, verify the release and install `knowquarry==0.1.0`
in a clean environment. A failed PyPI job can be retried from the same
workflow run while its artifacts are retained. Rerun failed jobs to preserve
the successful build and GitHub release. Check PyPI for a partial upload before
retrying. The workflow retains its artifacts for 30 days.

[Release workflow](../.github/workflows/release.yml) · [Preview release notes](RELEASE_NOTES_0.1.0.md) · [Review evidence](RELEASE_REVIEW.md)
