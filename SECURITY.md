# Security policy — bridge preview

This is a loopback-only, single trusted operator, single-process preview. Do not
expose it on a public interface or treat it as a hardened multi-user service.
The bridge does not constrain Hermes tool authority: use an appropriately scoped
Hermes agent and inspect pending approval/clarification in your normal interface.
It never auto-approves actions, resolves controls or confirms cancellation.

Keep AIPI_ADMIN_TOKEN, HERMES_API_KEY, HERMES_SPEECH_TOKEN and ELEVENLABS_API_KEY server-side, injected
by environment/private *_FILE files or the explicitly approved guided Hermes
connection flow. Do not reuse the admin token as a device
credential. Do not send master keys to devices, URLs, screenshots, issues, source,
logs or test fixtures. TOML settings are non-secret. The private admin page accepts
write-only Runs/speech credentials for the selected connection, clears its fields
after checking/locking, and never retrieves saved secrets. Pending server-memory
drafts expire after five minutes and are bounded to five; only explicit approval
publishes private mode-600 credential files and an atomic reference registry.
Validation errors never echo request input. Managed replacement requires consent;
startup-configured connections cannot be overwritten by the guide. Restrict
runtime, cache, credential and backup directories to the
operator. The browser retains its entered admin token only in memory until lock/
reload; locking is not cancellation of an already submitted turn. The guide uses
tab sessionStorage only for a non-secret publication ID/profile/service-origin
receipt, never credentials or session filenames. Exact confirmed readback is
required for success; interrupted or mismatched saves retain the receipt without
replaying the write. An unmatched receipt can be cleared only after cancellation
and fresh status readback.

Follow Hermes uses a separately authorized dashboard/audio bearer, not assumed
equivalent to the Runs key. That bearer may have broad dashboard permissions;
keep it on the server. Optional HERMES_SPEECH_SESSION_FILE contains access and
refresh credentials, must be a private writable regular file, and is owned by
one bridge process. It is bound to the configured loopback origin/profile.
Renewal updates it atomically; interrupted or unverified renewal is blocked
until a fresh authorized sign-in, not retried. No dashboard password is stored.
Metadata is explicitly allowlisted; the bridge does not call the credential-
bearing client-direct voice-config endpoint or return full Hermes config.

Transcripts, replies and output audio persist locally until operator cleanup.
Agent discovery exposes only validated profile IDs, labels and connection
status. Additional targets require explicit operator approval/configuration and private
credential files; installed directories are not authority to invoke them.
Profile selection is admin-only and preserves separate device/profile sessions.
The bridge does not rewrite credential profile bindings, reuse a legacy session
for another agent, or start profiles to make an unavailable choice work.

Selected online providers receive audio (ElevenLabs STT) or reply text (Edge or
ElevenLabs TTS), or the speech provider selected in Hermes; they have their own
terms, privacy rules and possible charges. Following Hermes is not offline by default.
A local faster-whisper/Edge pipeline is NOT fully offline. No generation is
silently retried or switched to another provider after failure. Unknown execution
can continue upstream; preserve the request ID and inspect it before new work.

For suspected exposure: stop new submissions, revoke affected device credentials,
rotate affected server keys at their issuers and inspect outstanding Hermes runs.
Revocation does not cancel upstream work. Never delete unknown turn state to
force a retry. Do not upload a runtime database or private audio as bug evidence.

Report suspected vulnerabilities privately through the repository host's private
security reporting facility if enabled. If none is enabled, ask maintainers for a
private channel without disclosing exploit details or credentials in a public
issue. No private contact address or response-time commitment is invented here.

Before publishing source/history/releases, perform a separate secret/privacy and
inherited asset/license review. No hardware or firmware safety assurance is made.
