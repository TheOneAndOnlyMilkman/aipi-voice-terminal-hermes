# Portable bridge preview

AIPI Voice Terminal for Hermes. Single trusted operator, one process, loopback
only. Python >=3.11 and `ffmpeg` on PATH are required. Node >=20 is needed only
for browser-module tests. No ESP tools, Hermes internal Python imports, shared
speech environment or automatic runtime discovery are needed.

## Install and diagnose

From the repository root, on a machine where Python and ffmpeg are installed:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install './bridge[local,edge]'
aipi-voice-terminal --data-dir ./private-data --cache-dir ./private-cache doctor
# Explicit download, BEFORE any voice turn (may download large model weights):
aipi-voice-terminal --cache-dir ./private-cache setup-model base
```

`python -m aipi_voice_terminal` is equivalent to `aipi-voice-terminal`. Global
options go before `serve`, `doctor` or `setup-model`. Install only the needed
extras: `[local]` for faster-whisper, `[edge]` for Edge. The local extra constrains
PyAV below 19: released faster-whisper uses a decoder argument removed in PyAV 19.
CI installs the speech extras and exercises real PCM decoding without downloading
model weights, in addition to the provider-boundary fixtures. ElevenLabs uses the core
httpx dependency, not an SDK. Core install works for ElevenLabs-only operation.
Doctor reports optional dependencies and the default base-model files; a missing
optional component returns 1 even if you intend to use another provider. Doctor
without `--probe-hermes` requires no keys, performs no network requests, imports
no optional speech runtime, creates no state and does not download anything.

The default directories are `~/.local/share/aipi-voice-terminal` for private
SQLite/turn audio and `~/.cache/aipi-voice-terminal` for explicit model setup.
Override both with flags. Models live at `<cache-dir>/models/<model>/`, or
`<model-dir>/<model>/` if `--model-dir` is set. Each model directory must contain
its complete faster-whisper/CTranslate2 snapshot, including `model.bin` and
`config.json`. No model is downloaded during a turn. Models are loaded lazily on
CPU/int8, off the event loop, one local inference at a time; only one model is
cached. An inference timeout does not kill the native thread: later local STT
is refused while it remains busy. Wait for completion or stop the process; a
stuck native call may delay graceful shutdown. This is not a resource sandbox.

New devices now start with **Follow Hermes voice settings**, not the bridge's
Edge voice. Complete the speech connection below before sending a recording, or
explicitly choose a custom Edge/ElevenLabs voice in the workspace. Upgrades do
not rewrite existing device settings, credentials, conversations or history.

For a fresh installation, provide the bridge's workspace admin token, start
`serve`, and use **Connect a Hermes agent** after signing in. You can leave the
Runs/speech credential environment variables unset and connect them through the
guide. The admin token is still configured separately; setup does not create it.
See [guided connection setup](#guided-connection-setup).

## Hermes capability contract

Run your own Hermes instance separately with a working configured model/provider
and the authenticated Runs API enabled. A plain installation alone is not enough.
Configure it using its own current documentation; the bridge never edits or
restarts Hermes and does not read its configuration or `.env`.

Required contract (capabilities, not a guessed minimum version):

- `POST /v1/runs` accepts Bearer auth, `Idempotency-Key`, JSON `input` and
  `session_id`; responds 200/202 with a bounded `run_id` beginning `run_`.
- `GET /v1/runs/{run_id}` returns a JSON object with matching `run_id`, recognized
  `status`, and `session_id` on completion. Completed `output` must be nonempty
  text, maximum 12,000 characters. Pending controls/approval/clarification block.
- Hermes must preserve the supplied dedicated session and enforce request
  idempotency. Confirm these capabilities with your installation before use.

Hermes origin defaults to `http://127.0.0.1:8642`. Only literal loopback HTTP
origins (`127.0.0.1` or `::1`) are accepted in this preview. URL credentials,
paths, queries, fragments and redirects are rejected. An optional explicit
`doctor --probe-hermes` performs ONLY an authenticated `GET /v1/runs`; a 200 JSON
response checks read/auth availability, not generation, idempotency or model
readiness. Installations without that listing endpoint report unavailable;
there is no POST probe or automatic workaround.

## Credentials and serving

Inject strong private credentials through the environment or private mounted
UTF-8 single-line files. Public examples deliberately contain no credentials:

```sh
export AIPI_ADMIN_TOKEN=''
export HERMES_API_KEY=''
export ELEVENLABS_API_KEY=''
# Populate these securely before serving, OR use *_FILE instead of each value.
# Example file injection after privately creating your own restricted files:
export AIPI_ADMIN_TOKEN_FILE=./private-secrets/admin-token
export HERMES_API_KEY_FILE=./private-secrets/hermes-key
# Only needed for ElevenLabs:
export ELEVENLABS_API_KEY_FILE=./private-secrets/elevenlabs-key
# For Follow Hermes using a static authorized bearer (see renewable sessions below):
export HERMES_SPEECH_TOKEN_FILE=./private-secrets/hermes-speech-token

aipi-voice-terminal --data-dir ./private-data --cache-dir ./private-cache serve
```

Do not set a nonempty variable and its `_FILE` counterpart together. Restrict
secret-file permissions to the bridge operator (for example mode 600). Never
commit private-secrets, private-data, private-cache, audio or tokens. If not using
ElevenLabs, leave both its variable and file variable unset. Guided setup can
store write-only Hermes connection credentials; speech-provider key management
remains outside the workspace. ffmpeg receives only an allowlisted
non-secret environment. Speech uses direct library/HTTP adapters or the
authenticated Hermes speech relay, not Hermes subprocesses. Hermes and provider keys are not put in device settings,
turns, audio URLs or API responses.

If you need help finding the workspace admin token, ask your Hermes agent:
"Where do I find my admin token for the AIPI Voice Terminal? Please help me copy
it securely without displaying it in chat." The agent needs access to the
installation's server or notes; otherwise, ask the installer. There is no
default admin token or universal token-file path.

Open `http://127.0.0.1:8787` locally, enter the admin token, create a software test
device, save settings, and send a short WAV/WebM recording. Keep the server bound
to loopback; remote/public exposure, TLS/reverse proxy hardening and multi-user
operation are not supported claims. Never run multiple bridge workers against
the same data directory.

Optional project TOML (non-secrets only; flags override TOML):

```toml
[bridge]
data_dir = "./private-data"
cache_dir = "./private-cache"
hermes_origin = "http://127.0.0.1:8642"
hermes_speech_origin = "http://127.0.0.1:9119"
hermes_profile = "default" # Default agent/speech profile; match the unprefixed Runs API.
host = "127.0.0.1"
port = 8787
elevenlabs_voices = [] # Add only your available provider voice IDs; not API keys.
```

```sh
aipi-voice-terminal --config bridge.local.toml doctor
aipi-voice-terminal --config bridge.local.toml serve
```

Relative TOML paths resolve from the command's working directory, not the TOML
file. No config is auto-discovered. No secret fields are permitted in TOML.

## Follow Hermes voice settings

The option reads **Use Hermes Voice Settings ([provider])**, with the current
provider discovered for the selected device's agent. If discovery fails, it says
`provider unavailable`, not a stale provider name or a fallback to Edge.

## Guided connection setup

After signing in with the workspace admin token, use **Connect a Hermes agent**:

1. Choose a discovered profile, or enter its canonical ID. On a fresh install,
   discovery may be unavailable because it needs speech authorization first.
   Start with your primary profile (usually `default`), then refresh discovery.
   Missing discovery is not evidence that no other profiles exist.
2. Enter the loopback Runs and speech addresses **as seen from the bridge server**,
   not the browser. The primary ID must match the unprefixed Runs service;
   additional IDs require that listener's `/p/<profile>` routes. This guide does
   not enable an API, start profiles or reroute Hermes by changing a name.
3. Enter that profile's Runs API key and, for inherited voice, an authorized
   speech bearer. The workspace admin token is neither of these. Obtain them
   privately through your Hermes installation's supported setup/authentication
   flow, or ask your agent/installer to help without printing secrets in chat.
   The guide does not request a dashboard password, generate a Runs key or scrape
   Hermes configuration. A speech bearer can have broad dashboard permissions.
4. **Check this connection** performs bounded authenticated capability and speech
   metadata GETs, not a conversation or synthesis test. Credential fields clear
   after the check. Runs access and inherited voice are reported separately; if
   speech is unavailable, finish its authorization or choose a custom device voice.
5. Review the profile and addresses, explicitly approve it, then **Save approved
   connection**. Replacing a guided connection requires a second replacement
   checkbox. Connections supplied through startup environment/TOML remain
   read-only here, including speech-only partial configurations. Saving never changes a device's selected agent automatically.
6. Choose the saved connection for a device with **Use this agent**. A real voice
   turn is a separate test and may use paid providers.

The advanced speech-session field references an existing private renewable file
on the server, bound to this exact origin/profile. It does not copy or relabel
that file, create a login, or rotate credentials during a setup check. Its access
credential must currently be valid; renew it securely before checking if needed.
After saving, ordinary inherited speech can renew through the existing fail-closed
session mechanism. Do not share a rotating session between clients or processes.
Static bearers may expire; repeat the check and explicitly replace a guided
connection when needed, rather than expecting a password-login wizard.

Checked credentials stay only in bridge memory for up to five minutes, with at
most five pending checks. Discarding or locking requests cancellation of the known draft; an
interrupted check expires without enabling anything. Save is authenticated,
revision-checked and refused while any device turn is active or unresolved.
Saved Runs/static speech keys are mode-600 files beneath the private data
folder's mode-700 `connection-secrets` directory. `connections.json` contains
only private references/origins and non-secret publication IDs, not key values. Protect the whole data folder
and backups. Old credential generations are retained, not automatically erased.

Every approved save has a non-secret publication ID. The page keeps only that
ID, profile and service origins in tab `sessionStorage` before sending approval;
no API keys, speech tokens, session filenames or admin tokens are stored there.
Tab storage must be available to save through the guide. Keep this tab open until
verification finishes: it survives reloads, not deliberately closing the tab.

Success requires exact profile, origins and publication-ID readback, not merely
an HTTP success or a still-working old key. Status also identifies validations
still in flight. If save is interrupted, **refresh connections before trying
again**. The receipt survives a reload in this tab and is cleared only after a
match, or explicit draft cancellation plus fresh unmatched-status readback.
A draft cancelled or expired during validation cannot publish afterward. Once
filesystem publication begins the draft is consumed and is never replayed.
The reference directory is fsynced during status confirmation; a storage flush
failure remains unverified rather than being reported successful. Do not delete
registry/history files to bypass uncertainty. A corrupt or overlapping managed
registry fails closed; reconcile it with startup configuration rather than
silently overriding one connection source with another.

This is an admin-only, same-origin, private-loopback setup flow, not a public
credential portal or automatic Hermes installation. It does not grant a device
administrative access. The manual configuration below remains supported.

## Choosing an agent

The workspace lists profiles from authenticated `GET /api/profiles`, using their
canonical IDs for routing and their display names for labels. Merely being
installed, or reporting a running gateway, is not enough. Additional profiles
are disabled unless the operator explicitly approves a guided connection above
or configures one manually:

```toml
[bridge.agents.voice-assistant] # Replace with your installed canonical profile ID.
api_key_file = "./private-secrets/voice-assistant-api"
speech_session_file = "./private-secrets/voice-assistant-session.json"
# Alternative to speech_session_file: speech_token_file = "./private-secrets/voice-assistant-speech"
# For a separate profile listener, set literal loopback origins explicitly:
# hermes_origin = "http://127.0.0.1:8643"
# hermes_speech_origin = "http://127.0.0.1:9121"
```

Provision those files privately through your installation's supported auth
flows. Do not copy a default-profile refresh session and change its profile:
native grants and the bridge session file can both be profile-bound. Use an
independent authorized session for each target. The bridge never reads another
profile's `.env`, creates API keys, edits Hermes settings, or starts its services.
Credential values are not accepted in this TOML; private filenames are.

The configured default uses the existing unprefixed `/v1/runs` connection.
Additional profiles use `/p/<profile>/v1/runs` for submission and the same prefix
for polling. The listener must actually serve that profile and accept its key.
Before enabling a choice, the bridge checks authenticated
`GET /p/<profile>/v1/capabilities` and requires `features.run_submission: true`.
The default choice checks `/v1/capabilities`. These checks do not invoke a model
or prove generation/speech works. Older or incompatible listeners can leave the
current default conversation usable while selection reports unverified access;
there is no automatic compatibility fallback for a named target.

Choose a profile, then **Use this agent**. Each device/profile pair has its own
persistent session and last-turn view; switching back resumes that profile's
history. Legacy sessions/turns are pinned to their original default profile on
upgrade. Switching increments the device revision and discards an unsent clip.
Active/unknown/approval-required turns block switching across all profiles.
The server rechecks revision, revocation and activity after network probes.

Admin-only `GET /api/agents` returns sanitized labels/readiness. Admin-only
`PUT /api/devices/{id}/agent` accepts `profile` and `expected_revision`.
`GET /api/speech?device_id=<id>` returns that device's selected speech profile.
Device credentials cannot change agent selection or enumerate the profile list.
Specialists are not enabled automatically; only an operator can add a target.

## Inherited speech connection

This mode asks Hermes to generate reply audio using its current TTS settings.
It follows later changes to the provider, model, voice and speed. The bridge
does not copy provider keys, import Hermes's Python internals, or edit its
configuration. Playback volume remains a per-device setting. Transcription is
still selected separately below; this update inherits TTS, not STT.

The installer must configure two separate connections:

- `hermes_origin` / `HERMES_API_KEY`: the conversation Runs API.
- `hermes_speech_origin` / `HERMES_SPEECH_TOKEN` (or `_FILE`): the Hermes
  dashboard/audio HTTP service and an authorized bearer credential for it.
  The defaults are only loopback port conventions, not automatic discovery.
  The Runs API key is **not assumed to authenticate speech**. A plain loopback
  dashboard may use its session token; an auth-gated deployment needs a valid
  session bearer from its supported sign-in flow. Some auth setups cannot
  supply a suitable bearer; those need an operator-approved integration rather
  than disabling authentication. Keep this credential on the server. It may
  have broad dashboard permissions and must never go into the AIPI page.

Set `hermes_profile` to the intended speech profile, and point the Runs API at
the same intended agent. This setting does not reroute conversation runs. Global
CLI equivalents are `--hermes-speech-origin` and `--hermes-profile`.

Required HTTP capabilities, checked without generating speech:

- `GET /api/config/schema?profile=...` supplies
  `fields["tts.provider"].options` for the provider list.
- `GET /api/tools/toolsets/tts/config?profile=...` supplies provider IDs,
  the current selection and setup status. Missing readiness is shown as unknown.
- Actual replies use `POST /api/audio/speak?profile=...` with `{"text":"..."}`.
  The JSON response must contain `ok: true`, `provider`, `mime_type` and a bounded
  base64 `data_url`. WAV, MP3, OGG and FLAC replies are decoded and encoded as MP3
  with ffmpeg before playback. Invalid audio fails rather than being relabeled.

Use **Refresh Hermes speech connection** in the unlocked workspace to retrieve
the current catalog. It does not generate speech or change voice settings;
a configured renewable sign-in may renew its credentials. Setup-ready means Hermes reports
the prerequisites, not that a provider has been tested, has credit or will work.
Only sending a voice turn exercises synthesis and may incur provider charges.
Known missing speech access/setup stops a Follow Hermes turn before STT or a new
conversation run. Speech errors never trigger automatic retries or fallback.

The catalog is informational: Hermes's current speak endpoint accepts text and
profile, not a per-call provider/voice override. To inherit Gemini, choose Gemini
in that profile's Hermes voice settings and select Follow Hermes here. Other
providers work through the same relay contract when configured and functional
in Hermes; they have not all been live-tested by this project. We do not
temporarily change global Hermes settings to impersonate a per-device override.
Custom bridge overrides remain limited to Edge and ElevenLabs below.

For a static bearer, expiry or revocation makes the connection unavailable.
Renew it through the installer's supported Hermes sign-in process, replace the
private token source, and restart only the bridge so it reloads the credential.

An installer can instead supply `HERMES_SPEECH_SESSION_FILE`, a private writable
regular JSON file (mode 600) holding an authorized renewable Hermes sign-in.
Do not set this together with `HERMES_SPEECH_TOKEN` or its `_FILE` counterpart.
Use the supported native sign-in flow for the target Hermes service; a Webapp
browser cookie alone may not authorize native bearer/refresh requests.
The file must contain exactly these fields, with real values supplied securely
by the installer rather than pasted into chat or committed to Git:

```json
{"origin":"http://127.0.0.1:9119","profile":"default","provider":"your_auth_provider","access_token":"","refresh_token":"","expires_at":0,"refresh_pending":false}
```

`expires_at` is the access token's Unix-seconds expiry. Origin and profile must
match the bridge configuration. The bridge renews a nearly expired session using
`POST /auth/native/refresh` and atomically saves rotated credentials, keeping
them off the browser/device. It stores no dashboard password. The session file
is mutable private state: run one bridge process and do not share it with a
second client that rotates the same refresh token. This optional file-refresh
mode is intended for Unix hosts; mounted read-only secrets should use the static
bearer mode instead.

Before renewal the bridge saves `refresh_pending: true`. If the result is
ambiguous, interrupted or refused, it will not automatically repeat that refresh,
even after restart. Reconnect through a fresh authorized sign-in and replace the
file; do not clear the marker to replay an uncertain refresh. Expired/revoked
refresh grants also require sign-in. None of this retries speech generation.

Do not use `/api/audio/voice-config` to populate this page: some Hermes surfaces
return provider credentials there for trusted Desktop clients. This bridge uses
neither that endpoint nor a full Hermes configuration dump.

## Custom speech settings

`stt_provider` / `stt_model` are independent of TTS `provider` / `tts_model` /
`voice`. The shorter `provider` field is retained from the seed protocol for TTS.

| Provider | Valid models / voice |
|---|---|
| STT faster-whisper (default) | `tiny`, `base` (default), `small`, `medium`, `large-v3`; explicitly installed locally |
| STT ElevenLabs | `scribe_v1`, `scribe_v2`; online audio upload, chargeable |
| TTS Follow Hermes (default for new devices) | `provider=hermes`; profile's current voice/model/speed; custom fields ignored |
| TTS custom Edge | `tts_model=edge`; `en-US-GuyNeural` or `en-US-JennyNeural`; online text submission |
| TTS ElevenLabs | `eleven_multilingual_v2`, `eleven_flash_v2_5`, `eleven_turbo_v2_5`; operator allowlisted voice ID |

For ElevenLabs TTS, configure `elevenlabs_voices` in TOML or repeat the global
`--elevenlabs-voice` flag, then enter one of those IDs in the UI. The bridge does
not list accounts, buy credits, check entitlements or select a substitute voice.
The operator must choose a voice/model available to their account. Inject a key
with the needed speech-to-text and/or text-to-speech permissions. Each selected
online generation may incur charges. Failures never trigger a paid retry.
Speed is 0.75–1.5 for Edge, 0.75–1.2 for ElevenLabs. Volume 0–100 is browser
playback volume, not an encoded amplitude/device acknowledgement.

Saved mode/custom settings are persisted per turn and used by BOTH speech stages.
Follow Hermes resolves its voice at synthesis time rather than freezing a copy
of the profile's settings in the turn. A saved
revision is not a physically applied setting: hardware applied revision stays
null/pending. Missing extras/models/keys fail explicitly with no fallback.

## API and failure rules

Admin Bearer token: GET `/api/health`, GET/POST `/api/devices`, PUT
`/api/devices/{device}/settings`, DELETE `/api/devices/{device}`. Create with
`{"name":"Software test"}`. The response includes a device token ONCE; only its
SHA-256 hash is persisted. Store it privately if using a non-admin client.

Admin-only GET `/api/speech` returns a narrow provider/setup summary and the
supported custom bridge providers. It never returns server tokens or provider
keys. Catalog discovery does not synthesize speech or change voice settings;
it may renew the server-held sign-in if configured.

Device Bearer token (or operator admin): GET `/api/devices/{device}`, PUT
`/api/devices/{device}/turns/{request}`, GET the same turn, GET its `/audio`.
Device and request IDs must be canonical lowercase UUIDs. PUT requires raw
`audio/wav` or `audio/webm` and `X-Settings-Revision` from the latest device GET.
Maximum 4 MiB / 30 seconds, normalized to mono 16 kHz WAV. Audio output is bounded
to 8 MiB. Device count is capped at 20; retained turns at 200. Stop and privately
archive data before manual retention cleanup; do not erase unresolved state to
bypass a guard. Settings are rechecked after upload streaming.

An identical request ID/audio/settings/media returns the existing turn; a changed
payload conflicts. Keep the ID after any uncertainty. Unknown execution and
approval/clarification remain blocked across restarts, with no automatic replay,
resolution or cancellation. Inspect the dedicated Hermes run in your ordinary
Hermes interface. Revocation blocks further authenticated reads and future
stages; it cannot undo work already dispatched. Abandoning a software device is
not evidence that the old run stopped. Cancellation and resolution UI are future
work. Audio/transcripts/replies are private operator data retained locally;
upload/normalized inputs are removed after a turn, output and SQLite remain.

## Offline development and packaging

```sh
cd bridge
PYTHONPATH=src python -m unittest discover -s tests -p 'test_*.py' -v
node --test tests/*.test.mjs
# Optional installed-package assets for those same Node fixtures:
AIPI_STATIC_DIR="$(python -c 'import pathlib,aipi_voice_terminal; print(pathlib.Path(aipi_voice_terminal.__file__).parent / "static")')" node --test tests/*.test.mjs
# Build/install verification in your disposable environment:
python -m pip install build
python -m build --outdir dist
python -m pip install --force-reinstall dist/*.whl
```

The Node suites execute actual browser modules with DOM/HTTP fixtures; they are
NOT a real-browser or microphone/hardware acceptance claim. There is no pinned
personal browser binary or server fixture path. Python HTTP providers are explicit
MockTransport fixtures; local speech packages/models are stubbed at their external
boundary. Real HTTP ASGI routing, SQLite state and ffmpeg normalization are tested.
Tests do not download models or contact speech/Hermes services. Bridge CI builds
only this package and runs offline tests; inherited firmware CI is unchanged.
