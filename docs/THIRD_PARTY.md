# Licensing and third-party boundary

New `bridge/` implementation, tests, documentation, root entry/security docs and
`.github/workflows/bridge.yml` are Apache-2.0. See root LICENSE and the identical
bridge/LICENSE included with distributions. bridge/NOTICE states the new-file
boundary. Existing upstream headers, LICENSE, CONTRIBUTING, CODE_OF_CONDUCT and
firmware are preserved. docs/upstream/README.md is an exact copy of the inherited
root README, including its attribution and exception list.

Ancestry: this public branch starts at AIPI commit
7eb644e184495d7be57553f860b6576629117d35; its inherited README identifies the Muse
base as 812c46f. This is a community accessory, not a claim of endorsement by Meta,
Muse, AIPI, Hermes or speech providers.

The inherited README lists CC0-1.0 minimp3, MIT panel-sequence and BSD-2-Clause
pixel-font exceptions. Retain their original notices and inspect the actual files
before producing firmware. The root Apache license excludes Jollybot artwork;
Meta-owned Jollybot material retained in inherited history is not licensed for
new redistribution. Do not include it in new assets, packages or releases. This
preview creates no firmware release or artwork archive.

The Python wheel includes only aipi_voice_terminal source/static files and its
metadata/license/notice, not inherited firmware or avatar art. Runtime dependencies
(FastAPI, Pydantic, httpx, Uvicorn; optionally faster-whisper and edge-tts), ffmpeg
and downloaded model weights retain their own licenses and terms. They are not
relicensed by this project; model setup is explicit and weights are not bundled.
The UI uses system font fallbacks and bundles no external fonts or images.

This notice is not a completed full firmware/assets/history audit. That audit and
hardware acceptance are separate pending gates before broader distribution.
