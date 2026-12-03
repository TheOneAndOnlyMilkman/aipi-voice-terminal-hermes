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

aipi-voice-terminal --data-dir ./private-data --cache-dir ./private-cache serve
```

Do not set a nonempty variable and its `_FILE` counterpart together. Restrict
secret-file permissions to the bridge operator (for example mode 600). Never
commit private-secrets, private-data, private-cache, audio or tokens. If not using
ElevenLabs, leave both its variable and file variable unset. No web credential
management is provided; that is later work. ffmpeg receives only an allowlisted
non-secret environment. Speech uses project-owned direct library/HTTP adapters,
not Hermes subprocesses. Hermes and provider keys are not put in device settings,
turns, audio URLs or API responses.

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

## Independent speech settings

`stt_provider` / `stt_model` are independent of TTS `provider` / `tts_model` /
`voice`. The shorter `provider` field is retained from the seed protocol for TTS.

| Provider | Valid models / voice |
|---|---|
| STT faster-whisper (default) | `tiny`, `base` (default), `small`, `medium`, `large-v3`; explicitly installed locally |
| STT ElevenLabs | `scribe_v1`, `scribe_v2`; online audio upload, chargeable |
| TTS Edge (default) | `tts_model=edge`; `en-US-GuyNeural` or `en-US-JennyNeural`; online text submission |
| TTS ElevenLabs | `eleven_multilingual_v2`, `eleven_flash_v2_5`, `eleven_turbo_v2_5`; operator allowlisted voice ID |

For ElevenLabs TTS, configure `elevenlabs_voices` in TOML or repeat the global
`--elevenlabs-voice` flag, then enter one of those IDs in the UI. The bridge does
not list accounts, buy credits, check entitlements or select a substitute voice.
The operator must choose a voice/model available to their account. Inject a key
with the needed speech-to-text and/or text-to-speech permissions. Each selected
online generation may incur charges. Failures never trigger a paid retry.
Speed is 0.75–1.5 for Edge, 0.75–1.2 for ElevenLabs. Volume 0–100 is browser
playback volume, not an encoded amplitude/device acknowledgement.

Saved settings are persisted per turn and used by BOTH speech stages. A saved
revision is not a physically applied setting: hardware applied revision stays
null/pending. Missing extras/models/keys fail explicitly with no fallback.

## API and failure rules

Admin Bearer token: GET `/api/health`, GET/POST `/api/devices`, PUT
`/api/devices/{device}/settings`, DELETE `/api/devices/{device}`. Create with
`{"name":"Software test"}`. The response includes a device token ONCE; only its
SHA-256 hash is persisted. Store it privately if using a non-admin client.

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
