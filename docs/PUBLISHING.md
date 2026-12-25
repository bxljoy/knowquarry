# Publishing KnowQuarry

The stable release workflow is `.github/workflows/release.yml`. **Publishing a non-prerelease GitHub Release starts it; pushing a tag or merging a PR does not publish.** The separate `pypi` deployment approval controls whether the checked artifacts are sent to PyPI. The existing `v0.1.0` preview is historical; this workflow does not republish it.

## One-time maintainer setup

1. In [PyPI → KnowQuarry → Publishing](https://pypi.org/manage/project/knowquarry/settings/publishing/), verify the existing [Trusted Publisher](https://docs.pypi.org/trusted-publishers/adding-a-publisher/): owner `bxljoy`, repository `knowquarry`, workflow **`release.yml`**, environment **`pypi`**. Keep it; don't add a pending publisher or a PyPI API token. The publish job exchanges a GitHub OIDC identity for a short-lived credential.
2. In [GitHub → Settings → Environments → `pypi`](https://github.com/bxljoy/knowquarry/settings/environments), set **Deployment branches and tags → Selected branches and tags**. Remove the `v0.1.0`-only rule and add a rule of type **Tag**, pattern `v*`. Do not add a branch rule. Keep the maintainer as a required reviewer and keep administrator bypass disabled. Leave **Prevent self-review** off while there is only one reviewer, or enable it after adding another release reviewer. The workflow checks the exact version format separately.
3. In **GitHub → Settings → Rules → Rulesets**, add an active tag ruleset targeting `v*` with **Restrict updates** and **Restrict deletions**. Limit bypasses; new tags still need to be creatable by the maintainer. Keep **Immutable releases** disabled: the workflow attaches the tested distributions to the already-published release. Switching to immutable releases would require attaching assets to a draft before publishing.

## Prepare and publish a version

1. Decide the SemVer change: patch for compatible fixes, minor for compatible features, major for incompatible changes once the API is stable. `0.x` is still initial development; call out any compatibility breaks. In a release-prep PR, edit only `[project].version` in `pyproject.toml` as the version source. Run `uv lock` and commit the generated `uv.lock`. Move the relevant entries from `Unreleased` in `CHANGELOG.md` into a version section; add a date only if the release date is known. Merge only after CI passes and the maintainer approves. Then run the macOS checks on `main` with `gh workflow run macos.yml --ref main` and wait for them to pass. The release workflow tests on Linux only and does not check this for you. If GitHub cancels the job because no macOS runner was free, run it again later.
2. Once publication is explicitly approved, create and push an annotated `vMAJOR.MINOR.PATCH` tag for the reviewed commit on `main`. Create a GitHub Release for that **existing tag**, use the reviewed release notes (for v0.4.0, [`RELEASE_NOTES_0.4.0.md`](RELEASE_NOTES_0.4.0.md)), and publish it as a stable release. Do not mark it as a prerelease. A draft alone does not start publishing. The workflow rejects drafts, prereleases, tag/version mismatches, and commits not on `main`.
3. Review the workflow run. CI builds the sdist and a wheel from it once, checks both versions against `pyproject.toml`, and seals the pair with `SHA256SUMS`. The reusable Linux jobs run the offline suite against that exact installed wheel and verify it in a clean environment. GitHub build provenance is generated for both files, and the same files and checksums are attached to the GitHub Release.
4. Review the GitHub assets and their checksums before approving the **`pypi`** deployment. CI rechecks the release and its assets after approval, then uploads only the validated distributions via Trusted Publishing, with per-file PyPI publishing attestations. Nothing in the publish job rebuilds a distribution. If you don't approve deployment, the release remains GitHub-only.
5. The read-only post-publish job compares PyPI's file hashes with the validated pair and installs `knowquarry==MAJOR.MINOR.PATCH` from PyPI into a fresh environment. It checks the bundled resources and runs `doctor`. Review the job result and the provenance shown on PyPI's individual file details. To verify GitHub build provenance yourself, run `gh attestation verify PATH_TO_WHEEL --repo bxljoy/knowquarry` (and repeat for the sdist). For the checksum manifest, put the downloaded wheel and sdist under `dist/` next to `SHA256SUMS` and run `shasum -a 256 -c SHA256SUMS` or `sha256sum -c SHA256SUMS`.

## Rehearse without publishing

A PR that changes packaging or release infrastructure builds and tests the wheel, but has no publishing or attestation permissions. You can also reproduce its package check locally, without GitHub or PyPI credentials (dependency downloads may be needed):

```sh
out=$(mktemp -d)
uv build --no-create-gitignore --python 3.12 \
  --build-constraints .github/release-build-constraints.txt --out-dir "$out/bundle/dist"
uv run --no-project --python 3.12 python .github/scripts/release.py seal "$out/bundle"
wheel=$(uv run --no-project --python 3.12 python .github/scripts/release.py verify "$out/bundle")
.github/scripts/clean-install.sh "$out/smoke" 3.12 "$wheel"
```

The clean install checks the installed `SKILL.md`, note contract and both profiles byte-for-byte, exercises the Python-defined provider schemas and generated configuration, and runs the offline demo. Normal CI also runs the positive and negative release validation cases in `tests/test_release.py`.

## Recover from failure

- **Before any public files exist:** inspect the failing job. If the tagged code or version is wrong, don't move the tag. Prepare and approve a corrected release under a new version. For transient CI errors, rerun failed jobs.
- **After assets or uploads exist:** rerun **failed jobs only** in the same workflow run so they reuse the original sealed bundle (retained for 30 days). Approve the `pypi` deployment again if asked. Existing files with matching SHA-256 are reported and skipped; only missing files are uploaded. An unexpected or yanked PyPI file, a different digest, or a GitHub asset with no verifiable digest stops the release. There is no `--clobber` or PyPI `skip-existing` escape hatch.
- **Conflict or expired artifacts:** stop. Inspect the GitHub Release, the original run, and the PyPI file details. Don't delete or replace published distributions, disable checksum checks, or try to reuse that version for different bytes. If the original validated bundle cannot be used safely, prepare a new version and obtain release approval. A failed PyPI upload can leave one of the files public; the release isn't a transaction.
- **Only the public smoke test failed:** the job waits about five minutes for PyPI to list the files. Check PyPI propagation and retry that read-only job. A smoke failure doesn't undo publication; if the published package is broken, treat it as a release incident and prepare a reviewed fix.

Release assets, the per-tag concurrency guard, and the approval protect the workflow's own publication path. They do not prevent someone with independent write access from changing a mutable GitHub Release or uploading directly to PyPI.
