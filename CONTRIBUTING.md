# Contributing to cinder-ui

Everything goes through pull requests. Nobody pushes to `dev`, `beta` or `main`, the owner included.

## Branches

- `dev`: newest, may break. Every feature PR goes here.
- `beta`: testing. Gets `dev` by PR when it's worth trying.
- `main`: stable, the default branch. Gets `beta` by PR once it held up.

cinder-ui has no release builds. The installer downloads the branch that matches the channel you pick (`main`, `beta` or `dev`) as a tarball.

## Workflow

1. Branch off the latest `dev`:
   - `feat/<short-name>` for new things
   - `fix/<short-name>` for bug fixes
   - `chore/<short-name>` for CI, deps, docs, cleanup
2. Small commits, short messages (`Fix image queue retry`, `Add voice test`).
3. Run the tests locally:
   ```
   .venv/bin/python -I -m pytest -q
   node --test tests/*.test.js
   ```
4. Push it and open a PR against `dev`, with the template filled in.
5. CI has to be green: `build-and-test` (build and tests), `format-and-scan` (secrets, LAN addresses,
   conflict markers in the diff) and `large-files` (nothing over 10 MB).
6. Squash merge, delete the branch.
7. Promoting is its own PR: `dev` -> `beta`, later `beta` -> `main`. Use a merge commit for those, a squash breaks the shared history.

## Reviews

- Every PR needs one approving review from a code owner (`.github/CODEOWNERS`).
- Check that it works first, then look for private info. Style comes last.
- Pushed something after the approval? It needs another look. Resolve open conversations before merging.
- Keep PRs small enough to read in one go.

## Private info rule

This repo is a cleaned copy of the real one. Never put these in it:

- secrets: tokens, API keys, passwords, private keys, `.env` / `cinder.env` files,
- real Discord IDs, usernames or handles,
- real IPs, hostnames or domains of the home network or servers,
- personal info about anyone.

Use the placeholders that are already here: the owner is `ned`, domains are `example.com`, IDs are
obviously fake, LAN addresses are `192.168.1.x` or `192.168.10.x`. Fake tokens in tests must look
fake (`abcdefgh...`, `fake...`) so the scan skips them. Real values come from env files that are
never committed.

If a secret gets pushed, rotate it first and clean up after. Deleting it from git doesn't help, someone may already have it.
