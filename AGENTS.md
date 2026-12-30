# MESHNOTE — rules for every coding agent (Claude Code, Codex, ...)

## Folder layout (E:\MESHNOTE)
- `MESHNOTE_app\` — the source. Root files tracked in git are README.md, LICENSE, .gitignore, AGENTS.md and CLAUDE.md.
- `release\MESHNOTE\MESHNOTE.exe` — the latest build (overwritten by every build; `release\` is not tracked)
- `samples\` — local test works (not tracked)
- Do not create other folders at the root. Temporary/verification output goes to a temp directory and is deleted afterwards.

## Required after every change (no exceptions)
1. Tests: `MESHNOTE_app\.venv\Scripts\python.exe -m pytest -q` (from `MESHNOTE_app`) must pass.
2. Build: `powershell -ExecutionPolicy Bypass -File .\build.ps1 -SkipTests` (from `MESHNOTE_app`; tests already run in step 1).
   The build replaces `release\MESHNOTE` entirely, including any `MESHNOTE_Output` inside it.
3. Commit and push: commit the change and `git push origin main`. Pushing to `main` is authorised by the owner for this repository.
   Never force-push or rewrite history.

Report the build path and the pushed commit to the user when done.
