# Bridge architecture and safety contract

```text
Local browser / software-device client
  -> loopback FastAPI bridge -> normalize (bounded ffmpeg)
  -> STT (installed faster-whisper OR fixed ElevenLabs HTTP endpoint)
  -> authenticated Hermes POST /v1/runs + GET /v1/runs/{id}
  -> TTS (configured Hermes speech HTTP relay OR custom Edge/ElevenLabs)
  -> authenticated per-device output audio
```

The device never receives provider/master keys. Hermes alone owns agent identity,
memory, provider configuration and tool authorization. No direct LLM compatibility
connector or Hermes MCP is present. The bridge uses HTTP or direct optional
speech adapters; it does not launch or import Hermes, read its home/config/env,
or return provider credentials. No application dotenv is read.

One bridge process owns SQLite and serializes pipelines. Local model inference is
reused on a worker thread, not the event loop; timed-out native work cannot spawn
another model while still busy. Input ffmpeg has a 15-second timeout and receives only
an allowlisted environment. Optional speech modules load lazily. Model setup is
explicit, separate from voice turns. All adapters use the saved per-turn mode
and custom settings. Follow Hermes resolves the profile's TTS settings at
synthesis time rather than freezing them in the turn. Its WAV/MP3/OGG/FLAC output
is decoded and encoded as MP3 with a 30-second ffmpeg timeout and 8-MiB bound.

New devices default to Follow Hermes; existing explicit settings are not
migrated. Separate loopback speech origin/profile and server-held authentication
are required; the Runs key is not assumed valid for dashboard/audio routes.
Catalog reads use the schema and TTS setup matrix, returning only provider IDs,
active/setup flags and a profile label. The client-direct voice-config route and
full configuration endpoint are not used. A provider listed in Hermes is not
necessarily installed, configured, entitled or live-tested. Managed/BYOK rows
sharing an ID are grouped, with ambiguous readiness reported as unknown.

The inherited endpoint accepts text/profile only. The bridge never temporarily
changes a global Hermes provider to implement an override. Current custom bridge
overrides remain Edge/ElevenLabs. STT is independently selected, not inherited.

Authentication can use a static bearer or an explicitly configured private
renewable session file. Session renewal uses Hermes's native refresh contract,
bound to origin/profile, with a durable pending marker before dispatch and atomic
credential replacement. Unresolved renewal is not repeated across restart;
the operator reconnects. Only one bridge process may own that session file.
Discovery may renew authentication, but does not generate speech or edit voice
settings. Known unavailable speech access/setup fails before transcription or
conversation dispatch. No credentials appear in the AIPI metadata response.

## Guided connection authority

Admin-only setup separates a non-persisting credential check from explicit owner
approval. Fresh installs can bootstrap the primary connection by canonical ID;
profile discovery requires an existing authorized speech connection and reports
its absence distinctly. Setup checks use authenticated capability/catalog GETs,
never model or audio generation. An optional existing session is inspected and
its currently valid access token used only for metadata; setup does not rotate
or copy that session. Normal inherited speech retains its existing refresh path.

At most five expiring drafts hold write-only credentials in server memory. Save
checks actual boolean approval, immutable startup-configured targets, registry
revision and all active/unresolved turns before and after a capability await.
Managed replacement needs separate consent; startup speech-only authorization
is also immutable. Credential-generation directories and their parent links are
fsynced before one atomic, fsynced `connections.json` reference publication.
The draft is consumed before publication; an uncertain write is not replayed or
compensated by deleting files. Each target records its approved publication ID;
status returns that ID, its actual service origins, registry revision and pending
save IDs, not just startup defaults. Status confirmation fsyncs the reference
directory, failing closed if durability cannot be established. A non-secret tab
receipt lets UI reloads compare the exact approved generation; failed/mismatched
readback cannot announce success. Cancellation/expiry is rechecked after the
capability await. Read status to reconcile. Existing generations
remain private for operator retention/rollback decisions.

Managed connections are loaded on restart and cached by exact registry target;
replacement invalidates only that target. Overlap with explicit startup targets
or malformed registry state fails closed. No secret retrieval endpoint exists;
credential-bearing requests are authenticated before bounded body parsing and
validation responses omit input values. This adds private connection onboarding,
not a multi-user vault, automatic Hermes API setup or native password sign-in.

## Durable authority and ambiguity

Profile discovery is not authorization. The default connection is retained;
additional operator-configured targets have private key/session file references
and literal loopback origins. Authenticated capability probes verify Runs
submission support without generation. Named submissions/polls use the same
`/p/<profile>` prefix and key. Target credentials and speech objects are cached
per process so one renewable-session lock is shared across concurrent requests.
Only STT/custom speech is shared; inherited speech uses the selected profile.

Additive SQLite tables pin original sessions and turn ownership, keep one session
per device/profile and one selected profile per device. Original device rows,
tokens, settings and turn content are not rewritten on startup. Each admitted
turn durably records its profile and captures session/settings before dispatch.
The selector is admin-only, revision-checked, and blocked by any active or
unresolved device turn, including after its network awaits. No agent fallback,
service activation, profile mutation or credential discovery from disk occurs.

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
