# Third-party notices

## Runtime dependencies

KnowQuarry installs these packages from PyPI. They are not vendored, and each keeps its own license. Versions are those locked in `uv.lock` on 2026-12-16; the interactive UI is built with Textual.

| Package | Version | License |
|---|---|---|
| textual | 8.2.8 | MIT |
| rich | 15.0.0 | MIT |
| markdown-it-py | 4.4.0 | MIT |
| mdit-py-plugins | 0.8.0 | MIT |
| mdurl | 0.1.2 | MIT |
| linkify-it-py | 2.2.1 | MIT |
| platformdirs | 4.15.1 | MIT |
| Pygments | 2.21.0 | BSD-2-Clause |
| typing_extensions | 4.16.0 | PSF-2.0 |

# Phase 0 source and dependency policy

No third-party source, binaries, prompts, captions or model outputs are bundled. The probe uses the Python standard library and original synthetic examples. [Research links and license findings](research/upstreams.md) describe candidates only. KnowQuarry is available under the [MIT License](LICENSE). Third-party materials retain their own licenses.

Before adoption, pin and inspect each exact artifact and transitive dependency. Preserve applicable copyright, license and attribution notices, including bundled components. Exclude unclear grants pending review. Keep software permission separate from rights to access, process, disclose and redistribute content.

Use only authorized inputs under applicable [platform terms](https://www.youtube.com/t/terms). Keep private transcripts, metadata, logs and credentials outside Git. Record permission scope separately. Require explicit provider consent and agreed call/time limits before sending any text. Publish only separately approved, redistributable examples with attribution.

The approved experiments installed packages only in temporary environments. See [revision and license hashes](research/revisions.md) and [wheel metadata](research/wheels.txt). Both test environments included Mutagen (GPL-2.0-or-later) via the default yt-dlp dependency set. EJS declares Unlicense AND MIT AND ISC. Review distribution choices and notices before packaging. The project does not redistribute these environments.
