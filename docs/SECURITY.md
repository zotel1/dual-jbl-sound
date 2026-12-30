# Security Principles

## Local-first boundary

The application should operate as a normal user process connected to the
user's PipeWire and BlueZ session. It must not require sudo or modify system
configuration during normal operation.

## Secrets and local files

- Never commit credentials, private keys, tokens, or cookies.
- Ignore `.env` and local secret variants; keep only safe templates such as
  `.env.example`.
- Store configuration with restrictive user-only permissions where applicable.
- Store active route state only under `$XDG_RUNTIME_DIR` with 0700/0600
  permissions, atomic replacement, symlink rejection, and a bounded local lock;
  never fall back to public `/tmp`.
- Avoid logging Bluetooth addresses, session tokens, or full environment dumps
  unless explicitly required for diagnostics.

## Process execution

- Use argument arrays, never shell-concatenated commands.
- Apply timeouts to external processes.
- Validate all user-supplied device queries, numeric values, and API payloads.
- Map command failures to safe, actionable application errors.

## Future web API

- Bind to localhost by default.
- Do not expose arbitrary subprocess, filesystem, or systemd operations.
- Add authentication and authorization before supporting non-local binding.
- Use CSRF protection if browser cookies are introduced.
- Limit request sizes and rate-limit lifecycle operations.
- Do not return raw command output or secrets to the browser.

## Compatibility claims

Bluetooth, AirPlay, and synchronization support must be described as pending
until verified with physical devices and documented test conditions.
