# Releasing the brain

Every app has a copy of the brain. A release gives all the apps on a computer a newer one, without building or
installing any app. The apps look at the latest release of this repo a few times a day. They take only what is signed
with the owner's key, and use it the next time an app starts. A push changes nothing for anyone.

The key is a GitHub secret. GitHub Actions signs with it (`.github/workflows/release-brain.yml`), after the owner's
approval.

## What this protects, and what it does not

The signature stops a changed download, and a release made by somebody who cannot use the key. It does **not** protect
against the GitHub account itself: whoever controls the account can approve the workflow and sign a brain, and every app
will run it. So keep two-factor sign-in on, and look at who can write to this repo.

## Once: the environment and the key

1. In the repo's Settings > Environments, make `brain-release`. Add yourself as a required reviewer, and allow only the
   branch `adzim`.
2. Run `python release/make_key.py`. It makes the key pair and gives the private key straight to GitHub, as the secret
   `BRAIN_SIGNING_KEY` of that environment. The private key is not shown and not saved anywhere else.
3. Copy the public key it prints into `KEYS` in `brain/agent_boot.py`, in place of the text there. Commit it.
4. Build and publish the apps. Only apps built after this can take releases.

`python release/make_key.py --dry-run` shows what it does with a key that is thrown away.

## Each release

1. Change the brain, and run its tests: `python -m unittest discover -s brain/tests`.
2. Give `brain/brain.json` a higher `version`. Raise `needs_protocol` only when the new brain does not work with older
   apps: those apps then keep the brain they have.
3. Commit. `python release/make_release.py build --version 1.0.1` makes the zip without signing it, to see that it works.
4. Push to `adzim`. On GitHub open Actions > Release the brain > Run workflow, choose the branch `adzim` and type the
   version.
5. The tests run. Then GitHub asks you to approve the signing.
6. The result is a **draft** release with three files: `brain-<version>.zip`, `brain-release.json` and
   `brain-release.json.sig`. The apps cannot see a draft.
7. Look at it under Releases, then press Publish. That is your approval, and the moment it goes to everyone.

A published release must be the one marked "Latest": the apps read only that one. So do not make other kinds of
releases in this repo, and leave "Set as the latest release" on.

## When a release is bad

An app that cannot start the new brain goes back to its own copy by itself, and does not try that version again. For any
other fault, release a higher version with the fault fixed. Deleting the release stops new downloads, but computers that
have it keep it, and none accepts a lower version than one it had.

## Replacing the key

GitHub never shows a secret again. If the key is lost, or you want another one, you need a new key. `agent_boot.py` is
part of each app, and a brain release does not change the keys an app knows. So the apps must know the new public key
**before** anything is signed with the new key.

`make_key.py --replace` puts the new key in place of the old one at once, and the old one is then lost. Do this:

1. Run `python release/make_key.py --replace`. From now on you can only sign with the new key.
2. Add the new public key to `KEYS` in `brain/agent_boot.py`, beside the old one. Commit it.
3. Build and publish all the apps. Until people have them, make no brain release: older apps would refuse it, and go on
   with the brain they have.
4. Then release brains as before. Later, take the old public key out of `KEYS`.

A shared brain signed with a key that is no longer in `KEYS` is not used any more: the app uses its own copy.

If somebody else may have had the key, or the account: secure the account first, delete the brain releases, make a new
key, put **only** the new public key in `KEYS`, and publish all the apps at once. Apps that are not updated still trust
the old key, so ask people to update.
