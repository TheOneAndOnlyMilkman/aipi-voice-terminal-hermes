# AIPI Voice Terminal for Hermes

A community voice accessory built on the Muse/AIPI lineage. This milestone is a
portable, loopback-only **server software preview**, not working custom firmware
or a hardware-supported release. Your own Hermes instance supplies its agent
identity, memory, model and tools. The bridge uses only the authenticated Hermes
Runs API; it has no direct OpenAI/Claude connector and no Hermes MCP connector.

## Start here

- [Bridge quickstart](bridge/README.md): Python 3.11+, ordinary venv/pip install,
  explicit model setup, independent STT/TTS selection and read-only doctor.
- [Architecture and safety contract](docs/BRIDGE_ARCHITECTURE.md)
- [Status and roadmap](docs/STATUS.md)
- [Security and private data](SECURITY.md)
- [Third-party/new-file notices](docs/THIRD_PARTY.md)

The preview includes an operational browser workspace with software test devices,
record/upload, saved voice settings, transcripts, replies and authenticated audio.
Default speech is local faster-whisper `base` plus online Edge TTS. ElevenLabs
STT and TTS can be selected independently with server-injected credentials.
No provider is silently substituted and paid/ambiguous requests are not retried.

No device is connected or physically verified by this milestone. EVO is the
intended future hardware target, not a tested board profile. Existing firmware is
preserved for ancestry; this README is not permission or instructions to flash it.
Hardware acceptance, full inherited firmware/assets audit, backup/identity
preservation and recovery/rollback verification remain pending.

## Ancestry and license

This fork starts from AIPI's Muse-derived source at
`7eb644e184495d7be57553f860b6576629117d35`. The prior AIPI README describes its
Muse base as `812c46f`. The previous root README is retained **verbatim** at
[docs/upstream/README.md](docs/upstream/README.md); its relative links describe the
original root layout. Upstream firmware, LICENSE, CONTRIBUTING and
CODE_OF_CONDUCT remain unchanged.

New bridge code, tests, documentation and bridge CI are Apache-2.0, consistent
with the inherited root [LICENSE](LICENSE). Existing third-party exceptions and
notices still apply. The Meta-owned Jollybot artwork is excluded from this
license: inherited history may retain it, but it must not be redistributed in
new assets or releases. The bridge package contains no inherited avatar art or
firmware. Do not infer a completed repository-wide licensing audit from this
software-only package boundary.
