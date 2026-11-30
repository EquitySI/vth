# Security Policy

## Supported versions

Only the latest release gets security fixes. A fix lands on the main branch first and ships in
the next release; older releases are not patched. Before you report, check that the problem is
still present in the latest release or on the main branch.

## Reporting a vulnerability

Report privately; do not open a public issue, pull request or discussion about it.

1. Open the repository's **Security** tab.
2. Choose **Report a vulnerability**.
3. Fill in the form and submit it.

Only the maintainers and you can see the report. If the **Report a vulnerability** button is
not shown, private reporting is not turned on for this copy of the repository, and this policy
names no other channel. Do not post anything about the problem in public.

## What to include

- The affected component (for example the Rust core, the Python package, the `vth` CLI, the
  server, or the web, desktop or mobile app) and the version or commit.
- What an attacker can do, and what they need first (local access, a network position, a
  crafted alpha or data file, valid credentials).
- Steps to reproduce: the smallest input, command or request that shows the problem.
- What you expected to happen and what happened instead.
- Any fix or mitigation you suggest.

Do not include real credentials, API keys or account data in the report. Use made-up values.

## What happens next

1. A maintainer acknowledges the report in its private advisory.
2. We confirm the problem, judge its impact and agree with you on a disclosure date.
3. We prepare the fix in a temporary private fork linked to the advisory, then merge it and
   publish a release.
4. We publish the advisory with the fixed version and credit you, unless you ask us not to.

Please keep the details private until the advisory is published.

## Verify a release

Each release of vth carries three files that prove what it holds and who published it:

- `SHA256SUMS.txt`: the SHA256 of every file of the release.
- `SHA256SUMS.txt.minisig`: the owner's minisign signature over `SHA256SUMS.txt`, made offline,
  with the trusted comment `vth <version> SHA256SUMS.txt`.
- `vth-requirements.txt`: every runtime dependency, pinned to one version with the SHA256 of each
  of its files.

### The release key

No release signing key is published yet; until one is, there is no release and
`vth update install` refuses to install.

### Checking a download by hand

Use this for a first install, or when `vth update install` cannot be used. Download the wheel for
your system, `SHA256SUMS.txt`, `SHA256SUMS.txt.minisig` and `vth-requirements.txt` from the release
page into one folder, then:

1. Check the signature with [minisign](https://jedisct1.github.io/minisign/) 0.11 or later and the
   release key above:

   ```
   minisign -Vm SHA256SUMS.txt -P <key>
   ```

   It must print `Signature and comment signature verified`, and the trusted comment must read
   exactly `vth <version> SHA256SUMS.txt`, with the version you are installing.
2. Check the files against the signed list:
   - Linux: `sha256sum --ignore-missing -c SHA256SUMS.txt`
   - macOS: `shasum -a 256 --ignore-missing -c SHA256SUMS.txt`
   - Windows (PowerShell): `Get-FileHash <file> -Algorithm SHA256` for the wheel and the lock, and
     compare each hash with its line in `SHA256SUMS.txt`.

   These commands check only the files the list names, and they succeed when just one of those is
   in the folder: they say nothing about any other file. So the output must show both
   `<wheel>: OK` and `vth-requirements.txt: OK`. A file without its own `OK` line is not verified:
   do not install it. On Windows too, do not install a file that has no line in `SHA256SUMS.txt`.
3. Install the pinned dependencies, then the wheel, in a dedicated virtual environment:

   ```
   python -m pip install --require-hashes --only-binary=:all: -r vth-requirements.txt
   python -m pip install --no-deps <wheel>
   ```

### What `vth update install` checks

Before it downloads anything, the update refuses when this build of vth has no release key, when
the newest release is older than the running version, and when the release lacks one of the three
files above. It then downloads `SHA256SUMS.txt` and its signature and installs nothing unless a key
built into vth signed that file for exactly this version. The lock and then the wheel must match
their lines in the signed file, and the lock may hold only pinned versions with their hashes. pip
gets one file written by vth, with every pinned dependency and the wheel by hash, and runs with
`--require-hashes --only-binary=:all:`. Unless your own pip settings change this (see the limits
below), it installs no file the signed list does not name by hash and builds nothing from source.
It fetches the pinned files from the package index it is configured with. A new process then checks
that the new version is the one installed.

Its limits:

- A leaked release key can sign a release that every install trusts until it updates to a release
  that pins a new key.
- pip keeps your own settings (its `PIP_*` variables and configuration files), and some undo the
  promises above. A constraint file with a `--no-binary` line makes pip build a pinned package from
  its source package, which the lock also names by hash, and download build tools that no hash
  names. A requirement file set with `PIP_REQUIREMENT` adds its own packages. With `--force` on the
  running version, a dry run or another install target lets pip report success while nothing
  changes, and the version check passes. Whoever controls these settings controls what pip
  installs; `python -m pip config list` shows them.
- Someone who controls the repository can withhold the newest release; an install then stays on the
  version it has.
- The first install is checked only by hand, as above.
- A dependency already installed at its pinned version is not checked again.
- The update replaces other versions of the pinned packages in the same environment; install vth in
  a dedicated virtual environment or with pipx.
- The desktop app updates through its own signed updater, not through this check.
