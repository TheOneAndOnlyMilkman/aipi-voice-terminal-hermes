# Status and roadmap

## Current: portable server software preview

Implemented scope: standalone Python package and static workspace, loopback-only
Hermes Runs bridge, durable software-device session/idempotency/unknown guards,
independent installed faster-whisper or ElevenLabs STT, Follow Hermes TTS with
dynamic provider/setup discovery, custom Edge/ElevenLabs overrides, server-side
environment/file credentials and optional renewable speech sessions, explicit model setup,
read-only doctor, offline fixture tests and bridge-only CI. The workspace also
discovers installed agent profiles, enables operator-configured authenticated
connections, and keeps separate persistent conversations per device/profile.
Inherited speech and its discovery-populated option label follow the selected
agent. Installed profiles without usable connections remain disabled. Guided
admin setup now supports manual bootstrap, discovery when authorized, bounded
access checks, explicit approval and private credential persistence without
connection TOML edits. It does not provision Hermes APIs/keys or dashboard login.

Offline fixtures are not live-provider certification. Fresh-environment package
installation, independent code review and operator-authorized live capability/
speech checks are separate publication gates. No service has been configured or
restarted by the package. No named minimum Hermes version is claimed; the required
capability contract is in the bridge quickstart.

New devices follow Hermes; existing saved speech choices remain unchanged.
The inherited provider is chosen in Hermes, not by temporarily changing its
global configuration from this workspace. The current Hermes speech endpoint
does not expose per-request provider/voice overrides. Listed providers are not
all live-tested or guaranteed configured. An installer must authorize the
separate speech connection; a working Runs API key alone is not enough.

## Next milestones (not completed)

1. Community preview validation: fresh installs on supported hosts, current Hermes
   contract checks, authorized live speech checks, real-browser microphone QA,
   privacy/history review and broader inherited firmware/assets/license audit.
2. Intended AIPI Lite EVO (primary) / original AIPI Lite integration: board identification, factory backup and identity
   preservation, hardware transport/auth provisioning and firmware adaptation.
   Inherited Lite profiles are ancestry, not evidence of EVO support.
3. Hardware acceptance: measured audio/button/display behavior, applied-settings
   acknowledgement, compatible A/B rollback and separate USB factory recovery.
   No build/flash recommendation until these are independently verified.
4. Operator UX: cancellation and approval-resolution UI (with explicit authority),
   speech-provider credential management, native sign-in onboarding, retention
   tooling and graceful native-worker recovery.

No hardware is physically verified by this preview. Firmware source and inherited
firmware workflows are unchanged; adding bridge CI neither enables nor certifies
those workflows. New releases must exclude Jollybot artwork and unreviewed assets.
