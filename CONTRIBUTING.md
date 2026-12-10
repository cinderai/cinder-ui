# Contributing to cinder-ui

Everything goes through pull requests. Nobody pushes to `dev`, `beta` or `main`, the owner included.

## Branches

- `dev`: newest, may break. Every feature PR goes here.
- `beta`: testing. Gets `dev` by PR when it is worth trying.
- `main`: stable, the default branch. Gets `beta` by PR once it held up.

cinder-ui has no release builds. The installer downloads the branch that matches the channel you pick (`main`, `beta` or `dev`) as a tarball.

## Workflow

1. Branch off the latest `dev`:
   - `feat/<short-name>` for new things
   - `fix/<short-name>` for bug fixes
   - `chore/<short-name>` for CI, deps, docs, cleanup
2. Commit in small steps with short messages (`Fix image queue retry`, `Add voice test`).
3. Run the tests locally:
   ```
   .venv/bin/python -I -m pytest -q
   node --test tests/*.test.js
   ```
4. Push the branch and open a PR against `dev`. Fill in the template.
5. CI has to be green: `build-and-test` (build and tests), `format-and-scan` (secrets, LAN addresses,
   conflict markers in the diff) and `large-files` (nothing over 10 MB).
6. Squash merge, delete the branch.
7. Promoting is its own PR: `dev` -> `beta`, later `beta` -> `main`. Merge those with a merge commit, not a squash, so the branches keep sharing history.

## Reviews

- Every PR needs one approving review from a code owner (`.github/CODEOWNERS`).
- Review for correctness first, then for private info, then style.
- New pushes after an approval need a fresh look. Open conversations must be resolved before merging.
- Keep PRs small enough to read in one go. Split big work into several PRs.

## Private info rule

This repo is a sanitized copy. It must never contain:

- secrets: tokens, API keys, passwords, private keys, `.env` / `cinder.env` files,
- real Discord IDs, usernames or handles,
- real IPs, hostnames or domains of the home network or servers,
- personal info about anyone.

Use the placeholders that are already here: the owner is `ned`, domains are `example.com`, IDs are
obviously fake, LAN addresses are `192.168.1.x` or `192.168.10.x`. Fake tokens in tests must look
fake (`abcdefgh...`, `fake...`) so the scan skips them. Real values come from env files that are
never committed.

If a secret ever gets pushed, rotate it first, then clean it up. Removing it from git is not enough.

## Interim rules

GitHub Free cannot enforce branch protection on private repos (see `docs/BRANCH-PROTECTION.md`),
so for now these are kept by hand:

- no direct pushes or force pushes to `dev`, `beta` or `main`,
- merge only when CI is green,
- the owner may approve and merge their own PRs until there is a second reviewer.

Once the org is on GitHub Team, `scripts/protect-main.sh` turns these into enforced rules.
