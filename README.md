# AIPI Voice Terminal for Hermes

The goal of this project is to let you use an **AIPI Lite EVO** or **original
AIPI Lite** with your own Hermes installation, without relying on AIPI.com or
Muse's hosted conversation services. Your Hermes agent provides the conversation,
memory and tools. You choose which model and speech services it uses.

**This is a working server and browser preview, not ready-to-flash device
firmware.** AIPI Lite EVO is the primary hardware target; the original AIPI Lite
is an intended related target. Neither has been physically verified with custom
Hermes firmware. The inherited firmware still contains its original vendor
connections. Do not flash it on the strength of this preview.

## Start here

- [Bridge quickstart](bridge/README.md): installation, connecting your Hermes
  instance, voice settings and a browser voice test.
- [Architecture and safety contract](docs/BRIDGE_ARCHITECTURE.md)
- [Status and roadmap](docs/STATUS.md)
- [Security and private data](SECURITY.md)
- [Third-party/new-file notices](docs/THIRD_PARTY.md)

The browser workspace lets you create a software test device, record a question,
and hear your Hermes agent's reply. It also shows saved settings and transcripts.
It does not set up the physical device's Wi-Fi or install firmware.

New software devices default to **Use Hermes Voice Settings ([provider])**; the
provider name comes from discovery. Once the
installer connects the bridge to Hermes's authenticated speech service, replies
use that Hermes profile's current provider, model, voice and speed. For example,
if you use Gemini for TTS in Hermes, the bridge asks Hermes to generate the
reply audio rather than requiring a second Gemini API key.

The page retrieves Hermes's provider list and reports its setup status. Change
the inherited provider in Hermes's own voice settings. The existing Hermes speech
API does not accept a different provider for each request, so the list is not a
second provider switch that secretly changes your Desktop settings. For a
separate device voice, the bridge still offers its own Edge and ElevenLabs
adapters. Existing saved device choices are preserved when you upgrade.

The **Connect a Hermes agent** guide checks a profile's Runs API access and
optional inherited speech connection, then asks for your approval before saving
credentials privately on the server. You can connect your primary profile
without editing TOML, then discover and approve additional profiles. You still
need credentials authorized by your own Hermes installation; the guide does not
create keys, ask for a dashboard password or change Hermes configuration.

The **Hermes agent** selector discovers configured profiles and uses their friendly
names. Each connection needs that profile's own Runs credentials and, for
inherited voice, authorized speech access. Installed
but unconnected profiles appear unavailable; the bridge does not start agents or
borrow another profile's keys. Each device keeps a separate conversation with
each agent. Switching back resumes that agent's history, and inherited voice
follows the selected agent. Active or unresolved work blocks switching.

Speech input remains a separate choice: local faster-whisper or ElevenLabs.
Online speech providers receive your audio or reply text and may charge for use;
this project does not make every part of your Hermes installation offline.
Conversation runs still use the Hermes Runs API, not a direct model connector
or Hermes MCP. The bridge never silently switches providers or retries paid or
ambiguous speech requests.

Hardware testing, a full inherited firmware/assets audit, factory backups and
recovery/rollback checks remain future release work. This is an unofficial
community fork built on the open-source Muse/AIPI code.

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
