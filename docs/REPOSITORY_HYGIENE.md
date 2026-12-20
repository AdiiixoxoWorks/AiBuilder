# Repository hygiene

## Rules

- Do not commit Python bytecode, test caches, virtual environments, or installed Node dependencies.
- Keep `frontend/package-lock.json`; use `npm ci` for reproducible installs.
- Keep `frontend/dist/` tracked only while the project intentionally ships the built UI in Git. If switching to a build-at-install workflow, remove it from Git and update packaging/startup instructions in the same change.
- Never commit real `.env` files, API keys, local databases, pairing codes, screenshots, logs, or user data.
- Use `.env.example` for safe, empty configuration placeholders only.
- Run `./scripts/test.sh` before merging. CI separately runs backend tests and the frontend production build.

## Remove files that were already tracked

Adding `.gitignore` does not remove files already tracked by Git. From a clean clone, inspect the tracked artifacts first:

```bash
git ls-files | grep -E '(^|/)(node_modules|__pycache__|\.pytest_cache|\.venv)(/|$)|\.py[cod]$'
```

Then remove only generated dependency/cache paths from the Git index while retaining local files:

```bash
git ls-files -z | grep -zE '(^|/)(node_modules|__pycache__|\.pytest_cache|\.venv)(/|$)|\.py[cod]$' | xargs -0 -r git rm --cached --ignore-unmatch
```

Review `git status`, commit the cleanup, and push. This index cleanup preserves files on disk. Do not run broad delete commands against source files. For a repository with thousands of tracked dependency files, use a normal local Git clone so Git can compute the complete index diff safely.
