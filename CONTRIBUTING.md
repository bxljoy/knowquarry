# Contributing to KnowQuarry

Start from an up-to-date main, make a branch for the change, and open a PR against main. Related commits can share a branch. Include a short reproduction and test results. The repository's offline check must pass before merge.

Use the [development commands](README.md#development). Start with `uv sync --locked --no-editable --python 3.12` and use `uv run --no-sync`. After changing source files, add `--reinstall-package knowquarry`, because uv does not rebuild a non-editable install while the version is unchanged. The built package includes the skill and profiles needed by the tests. A plain editable install leaves those resources out. For bugs in transcript parsing, note the input format and reduce the problem to a short synthetic fixture. For evaluation changes, record the reference criteria, denominators, and limitations alongside the results. Separate structural validation from judgments about claim support and learning value.

GitHub issues and PRs are public. Keep personal notes, real transcript bytes, provider credentials and your workspace database out of reports and test fixtures. Link to a public source only when it is safe to disclose. See the [source policy](THIRD_PARTY_NOTICES.md).
