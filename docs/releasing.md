# Releasing vth

A release is trusted when the owner's offline minisign key signs its `SHA256SUMS.txt`
([`../SECURITY.md`](../SECURITY.md), "Verify a release"; decision D-98 in
[`../specs/24_DECISIONS_AND_OPEN_QUESTIONS.md`](../specs/24_DECISIONS_AND_OPEN_QUESTIONS.md)).
The release workflow builds and checks everything and creates a **draft**. Only the owner signs, on
their own computer, and then publishes the draft. No private key is ever in a repository, a CI
secret, an issue, a chat or an agent's workspace.

## The owner's key (once)

1. Install minisign 0.11 or later and check it with `minisign -v`.
2. On your own computer, make the key:

   ```
   mkdir -p ~/.minisign && chmod 700 ~/.minisign
   minisign -G -p ~/vth-release.pub -s ~/.minisign/vth-release.key
   ```

   - Choose a strong password at the prompt: it encrypts the key file. Keep it in a password
     manager.
   - Copy `~/.minisign/vth-release.key` to two offline media and keep them in different places.
     The private key lives only there.
3. Hand back only the public file: post the two lines of `~/vth-release.pub` on the issue that pins
   the key. They read `untrusted comment: minisign public key <KEY ID>`, then the key.
4. A developer pins the second line in `RELEASE_KEYS` in
   [`../vector_trading/services/release_keys.py`](../vector_trading/services/release_keys.py),
   with its key id in a comment. **A pull request that changes `release_keys.py` merges only after
   the owner confirmed on it that the pinned key id equals the one in their `vth-release.pub`.**
   `python3 scripts/release_check.py keys` prints the pinned key ids.

Until a key is pinned, `vth update install` refuses before any request, and the release workflow
refuses to build a tag (a dry run still builds).

## Each release

1. Push the tag, for example `v0.2.0`. The workflow:
   - refuses the tag when no release key is pinned (`release_check.py keys`);
   - builds the wheels, the source package, the desktop installers and the terminal UI, and adds
     `vth-requirements.txt`;
   - installs each wheel with the lock in a new virtual environment on Linux, macOS and Windows with
     Python 3.11 to 3.14 (`release_check.py install`), exactly as the update does;
   - writes `SHA256SUMS.txt` over every file and creates a draft release.
2. Sign and publish the draft, with `TAG=v0.2.0`, `VERSION=0.2.0` and `REPO` set to the
   repository:

   ```
   gh release download "$TAG" --repo "$REPO" --pattern SHA256SUMS.txt
   minisign -S -s ~/.minisign/vth-release.key -m SHA256SUMS.txt -t "vth $VERSION SHA256SUMS.txt"
   gh release upload "$TAG" --repo "$REPO" SHA256SUMS.txt.minisig
   gh release download "$TAG" --repo "$REPO" --pattern '*.whl' --pattern vth-requirements.txt --clobber
   python3 <checkout of the tag>/scripts/release_check.py verify . "$VERSION"
   gh release edit "$TAG" --repo "$REPO" --draft=false
   ```

   `verify` checks the signature with the pinned key (or `--public-key <file.pub>`), every
   downloaded file against `SHA256SUMS.txt`, and the lock. It needs a Python with `cryptography`,
   for example the repository's `.venv`.

Re-running the `publish` job can create a second draft for the same tag; delete the extra draft.

## Keeping the lock

`vth-requirements.txt` pins every runtime dependency of `pyproject.toml` for every system and
Python from 3.11 on, with the SHA256 of every file of each pinned version, source packages
included: `uv` resolves with `--only-binary :all:`, which does not leave their hashes out. It is the
update that asks pip for wheels only (the user's own pip settings can change that:
[`../SECURITY.md`](../SECURITY.md), "Verify a release"). `make lock` makes the file with
[uv](https://docs.astral.sh/uv/), which must be on `PATH`.

- Run `make lock` whenever the `dependencies` or `requires-python` of `pyproject.toml` change, and
  commit the result. A test fails until the lock's digest line matches `pyproject.toml`.
- Run `make lock UPGRADE=1` to take newer versions of the dependencies; without it, uv keeps the
  existing pins that still fit.
- When a new Python release has no wheels yet for a pinned dependency, an install on it is refused
  ("No matching distribution"). Run `make lock` once the wheels exist, and release.

The update installs only the runtime dependencies: it leaves the extras (`dev`, `reference`) as
they are installed. Because exact pins replace other versions of the same packages, install vth in
a dedicated virtual environment or with pipx.

## Key rotation, loss and compromise

- **Rotation:** make a second key as above. A release signed with the old key pins both keys;
  later releases are signed with the new one. A user who skipped that bridging release installs once
  by hand.
- **Loss** (the password or the key file is gone, and both backups too): pin a new key. Older
  installs cannot check that release, so they install it once by hand. Announce it in the release
  notes.
- **Compromise:** at once, publish a release signed with the old key that pins only a new key, and
  announce it. There is no revocation: an install that has not updated still trusts the old key. An
  attacker also needs to publish in the repository, so keep the GitHub account behind two-factor
  login.
