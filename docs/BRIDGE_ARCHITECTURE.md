# Bridge architecture and safety contract

```text
Local browser / software-device client
  -> loopback FastAPI bridge -> normalize (bounded ffmpeg)
  -> STT (installed faster-whisper OR fixed ElevenLabs HTTP endpoint)
  -> authenticated Hermes POST /v1/runs + GET /v1/runs/{id}
  -> TTS (online Edge OR fixed ElevenLabs HTTP endpoint)
  -> authenticated per-device output audio
```

The device never receives provider/master keys. Hermes alone owns agent identity,
memory, provider configuration and tool authorization. No direct LLM compatibility
connector or Hermes MCP is present. Direct optional package adapters replace any
need to launch, inspect or import a Hermes runtime. No application dotenv is read.

One bridge process owns SQLite and serializes pipelines. Local model inference is
reused on a worker thread, not the event loop; timed-out native work cannot spawn
another model while still busy. ffmpeg has a 15-second timeout and receives only
an allowlisted environment. Optional speech modules load lazily. Model setup is
explicit, separate from voice turns. All adapters use the saved per-turn settings.

## Durable authority and ambiguity

Each software device has a random credential stored as a hash, a dedicated session,
revisioned non-secret settings and revocation state. A UUID request ID is unique
within that device. Digest binding covers audio bytes, content type and desired
revision; repeated identical requests retrieve the prior result rather than
redispatching. Upstream idempotency binds the persistent session and request ID.
Settings/revocation are checked again after streaming, before admission.

`dispatch_started` is persisted before the POST. Runs are polled without redirects,
retries or approval resolution. Malformed poll JSON (including null/non-objects),
unrecognized status, session mismatch, transport ambiguity and wait expiry are
unknown, not a successful reply. Unknown and approval-required turns retain their
per-device guard across restarts. Restart marks in-flight dispatch/running unknown;
earlier speech/queued work fails without replay. Completed Hermes output may still
be followed by failed TTS; that failure is not permission to replay the agent turn.

No cancellation or approval-resolution UI is shipped. Use your ordinary Hermes
interface for inspection; revocation or abandoning a software device does not
confirm cancellation. No automatic retry of generation or ambiguous paid requests,
no fallback provider and no credit purchase occurs.

## Boundary and private data

Literal loopback HTTP bind/origin only; same-origin browser requests, host checks,
no-store responses, a restrictive CSP and header-only Bearer auth. These are a
single trusted operator preview boundary, not public service hardening. No
multi-process locking, hostile-local-user isolation or remote deployment claim.

Uploads are bounded to 4 MiB and 30 seconds. Speech output is bounded to 8 MiB,
transcript to 8,000 characters and agent reply to 12,000. Twenty devices and 200
turns bound storage admission, not complete disk/memory isolation. Keep sufficient
free space. Source/normalized clips are deleted after processing; SQLite contains
private transcripts/replies/settings and output audio remains for operator review.
Private files/backups are the operator's responsibility. Do not clear an unresolved
turn's durable guard as a retry mechanism.

Hardware remains absent: saved settings acknowledge server persistence only;
`applied_revision` is null/pending. The UI is an actual software pipeline, not a
simulated EVO, firmware readiness, provisioning or safe-to-flash claim.
