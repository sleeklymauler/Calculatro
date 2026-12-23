# Security policy

## Supported versions

Only the [latest release](https://github.com/sleeklymauler/Calculatro/releases/latest) gets fixes. If you're on an
older one, update first and check the problem is still there.

## Reporting a vulnerability

Please don't open a public issue. Report it privately through GitHub instead: on the repo's **Security** tab, choose
**Report a vulnerability** ([direct link](https://github.com/sleeklymauler/Calculatro/security/advisories/new)).

Say what you found, the version, and how to reproduce it. Calculatro is maintained by one person in their spare time,
so expect a first reply within a week or so. If it's confirmed, the fix goes out in a new release, and you'll be
credited in the advisory unless you'd rather not be.

## What counts

Calculatro is a mod that starts a program on your PC when Balatro starts, and that program reads and writes files in
`%AppData%\Balatro`. With "Check for updates" on, the program also asks GitHub's API for the latest release; that's
its only network access. Security problems include:

- a way to make the mod start a program other than Calculatro's own app;
- a crafted file (a state file, the settings, a bug report's `state.json` run through `calculatro odds`) that makes
  the app or the mod run code, or read or write files outside its own folders;
- anything in the release zip that isn't built from this repo (see [below](#checking-a-download));
- a reply to the update check that makes the app or the mod do more than show a version number.

Not security problems:

- anything that already needs someone able to write to your `%AppData%` folder or your Balatro install, since they
  could run their own code from there anyway;
- bugs in Balatro, Lovely or other mods;
- the panel showing something a player couldn't see in the game, such as the order of the deck. That breaks one of
  Calculatro's rules, but it's a fairness bug: please report it as an ordinary [issue](https://github.com/sleeklymauler/Calculatro/issues).

## Checking a download

Releases after 1.0.2 have a signed record that this repo's release workflow built the zip, and from which commit. To
check a zip against it, with the [GitHub CLI](https://cli.github.com) and the version you downloaded:

```pwsh
gh attestation verify Calculatro-1.2.3-windows.zip --repo sleeklymauler/Calculatro --source-ref refs/tags/v1.2.3
```

It shows where the zip came from, not that the code in the repo is safe.
