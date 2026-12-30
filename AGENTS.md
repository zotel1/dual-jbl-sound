# Agent Development Rules

## Scope

These rules apply to every change in this repository. The human owner leads
the work; agents execute only the explicitly authorized scope.

## Architecture and code quality

- Keep every code file at or below 400 lines.
- Add docstrings to every new or modified class, function, and method.
- Use comments for complex decisions, not for obvious statements.
- Keep domain, application, infrastructure, transport, and UI concerns separate.
- Isolate operating-system dependencies behind adapters.
- Add automated tests for each behavior and its error paths.
- Do not add manufacturer-specific assumptions to the core architecture.

## Security and system boundaries

- Never commit secrets, credentials, private keys, or personal tokens.
- Do not install global Python packages.
- Do not use `--break-system-packages`.
- Do not modify system configuration without explicit authorization.
- Do not claim Bluetooth, AirPlay, or synchronization compatibility without
  physical validation.
- Treat future web endpoints as local privileged control surfaces until an
  explicit authentication design exists.

## Git and execution policy

- Work on independent feature branches derived from `dev`.
- Never modify `main` or `dev` directly.
- Commits are local only unless the owner explicitly requests otherwise.
- Do not push, create pull requests, or merge.
- Do not run destructive commands without explicit authorization.
- Preserve untracked user content, including `.atl/`.

## Verification and reporting

- Run focused tests and Ruff for every relevant change.
- Report modified files, tests, risks, active branch, and commit SHA.
- Keep documentation aligned with verified behavior and clearly mark pending
  physical or integration validation.
