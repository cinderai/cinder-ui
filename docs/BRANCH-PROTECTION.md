# Branch protection for main

The goal: nobody pushes to `main` directly. Every change lands through a pull request that has
one approving review, resolved conversations and green `build-and-test`, `format-and-scan` and
`large-files` checks on a branch that is up to date with `main`. Force pushes and deleting `main` are blocked.
Repository admins are a bypass actor, so the owner can still merge their own PRs.

The rules live in `.github/rulesets/main-pr-only.json` and `scripts/protect-main.sh` applies them
(it creates the ruleset, or updates it if one with the same name exists).

## Why it is not on yet

The org is on the GitHub Free plan and the repos are private. Rulesets and classic branch
protection are not available for private repos on Free. Running the script on 2026-12-09 got:

```
$ scripts/protect-main.sh cinderai/cinder-browser
creating ruleset main-pr-only on cinderai/cinder-browser
gh: Upgrade to GitHub Pro or make this repository public to enable this feature. (HTTP 403)
```

The classic branch protection endpoint answers the same, and the org-level rulesets endpoint
answers `Upgrade to GitHub Team to enable this feature.`

The repos stay private. Making them public is not an option.

## Turning it on later

1. Upgrade the `cinderai` org to GitHub Team (Org settings -> Billing and plans).
2. From a machine where `gh` is logged in as an org admin, run it once per repo:

   ```
   scripts/protect-main.sh cinderai/cinder
   scripts/protect-main.sh cinderai/cinder-ui
   scripts/protect-main.sh cinderai/cinder-browser
   ```

3. Check it in the repo's Settings -> Rules -> Rulesets:
   - the bypass list shows the `Repository admin` role (`actor_id` 5 in the JSON),
   - the required checks `build-and-test`, `format-and-scan` and `large-files` are found (they must have run at
     least once, which they have).
4. Try a direct push to `main` from a non-admin account: it should be refused.

Running the script again is safe, it updates the existing ruleset in place.

## Until then

GitHub cannot enforce anything, so the rules in `CONTRIBUTING.md` are followed by hand: branch,
PR into `dev`, green checks, then squash merge. No direct pushes to `dev`, `beta` or `main`.
The ruleset only covers the default branch (`main`), so `dev` and `beta` stay hand-kept even on
Team unless the ruleset's `ref_name` list is widened.
