# Git Workflow

## Branches

- `main` is the approved release line.
- `dev` is the integration line.
- Every change starts from the current `dev` branch in an independent feature
  branch.
- `main` and `dev` must not be modified directly.

## Change flow

```text
feature/<DJ-ID>-description -> dev -> main
```

The owner performs push, pull request creation, review, and merge. Agents may
create local commits only when explicitly authorized.

## Commit rules

- Use Conventional Commits.
- Keep each commit focused on one reviewable work unit.
- Do not add `Co-Authored-By` or AI attribution trailers.
- Include relevant tests and documentation in the same work unit.
- Report the commit SHA after committing.

## Safety rules

- Never push, create a PR, or merge unless separately authorized.
- Preserve untracked user content, especially `.atl/`.
- Review `git status --short` before and after changes.
- Do not commit secrets, local environment files, caches, or generated output.
