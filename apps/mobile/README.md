# Vector Trading Harness Mobile

A companion app for iOS and Android that **watches and asks**: the PC runs the engine, the data,
the runs, the paper session and the coding-agent chat harnesses, and the phone is a remote for
them. One Expo (React Native) + TypeScript code base, `expo-router` navigation, one revocable
device token in the platform secure store.

The app id `com.vectortrading.remote` and the name `VectorTrading` are **placeholders** until the <!-- kept name (Spec 36) -->
owner confirms them.

## Current status

| Area | State |
|---|---|
| Pair by typing host, port and code; confirm step with encryption badge | available |
| Pairing by link and typed code, `vtpair://` links | available; a link with `fp=` uses HTTPS |
| Eight places: a bottom bar with More on a phone, a side rail on a tablet, in the person's own order | available |
| Feed: what waits, alerts, live accounts with Halt, agents, chats at work, the computer; Search or start new | available |
| Chats of every agent by what they do; New chat with its agent, harness, model and reasoning level | available |
| One chat: the thoughts, tool calls and answer of each turn, follow-ups that wait, the other chats with a search, harness and model, rename, delete, Renew Home | available |
| Agents: the list, New agent, Build your team; an agent's chats, settings, schedules, skills, memory and soul; Delete to the trash of the PC | available; the chief of staff's and a department head's soul and schedules are set at the PC |
| Schedules of every agent: on and off, Run now, Resume all, one schedule with its runs, New schedule | available; one is changed or deleted at the PC |
| Live: every account with Halt, and one account with its orders, positions, fills and health | available, read only but for Halt |
| Activity: the alerts and the events of the agents in one list, Mark all read | available |
| Usage | says it is not available yet |
| Settings: server, encryption, theme, diagnostics, unpair | available |
| Runs, alphas, datasets, paper | on the PC; a link says "Open this on the PC", and an old address leads to a place of the app |
| TLS with a pinned certificate | server available; the app stores and confirms the fingerprint (see below) |

The transport, argv builders, pairing functions, error mapping, connection store, connection state
machine and diagnostics are the app's API layer. The end-to-end check runs that same layer under
Node against a real server.

## Where things are

| Path | Holds |
|---|---|
| `app/` | the routes: thin files that render a screen; `app/(tabs)/_layout.tsx` registers each one |
| `src/screens/app-shell/places.ts` | the eight places and their addresses: the one table the bar, the rail, More and the links read |
| `src/screens/<screen>/` | a screen: its container, its view and its model |
| `src/screens/shared/` | what several screens use |
| `src/prefs/store.ts` | the person's choices, kept on the device only |
| `src/design/` | the tokens, the primitives, the data contracts and the texts in both languages |
| `src/logic/logic.json`, `src/logic/agents.json` | the rules a wrong result would make unsafe, each with its test |

A new text goes into the catalog in English and Vietnamese (`src/design/i18n/vi/`). A new screen has one render test for
each of its states, titled `<screen> <state>`.

## Requirements

- Node.js 22 or newer and npm.
- Expo Go (for the JS-only parts) or a development build on a phone.
- On the PC: a `vth` build with the remote server, and a private address (loopback, LAN or VPN).

No Java, Android SDK or Xcode is needed for the type check, lint, Jest or `expo export` checks.

## Install and run

```bash
cd apps/mobile
npm ci
npm start            # Expo development server; press a or i, or scan the QR code
```

Useful scripts:

```bash
npm run typecheck    # tsc --noEmit
npm run lint         # eslint . --max-warnings 0
npm run test         # jest (jest-expo + @testing-library/react-native)
npm run check        # typecheck, lint and tests
npm run export:android
npm run export:ios
```

## Check the native versions

The Expo SDK lists the version of every native package it was built with. A package behind that list can
pass the type check, lint, Jest and `expo export` and still break the iOS or Android build. After `npm ci`:

```bash
npx jest src/__tests__/nativeVersions.test.ts   # package.json against the installed SDK's own list; no network
EXPO_OFFLINE=1 npx expo install --check         # the same comparison by Expo's tool
```

Without `EXPO_OFFLINE=1`, Expo's tool asks Expo's server, which lists newer versions than the installed SDK does.

To move a package to the listed version, run `EXPO_OFFLINE=1 npx expo install <package>` (it downloads from
the npm registry only), keep the exact version in `package.json`, read the difference of `package-lock.json`,
and build the app for iOS and Android. Packages left behind on purpose are the exceptions in the Jest test,
each with its reason; the test fails when an exception is no longer needed.

## Pair with the PC

1. On the PC, start remote mode on a private address:

   ```bash
   vth serve --remote
   vth serve --remote --host 100.64.0.10 --port 8765 --name workstation
   ```

   `--host auto` (the default) prefers a VPN address, then the default-route LAN address, then
   another LAN address, then `127.0.0.1`. The banner shows every candidate, the chosen address and
   its network class. `--name` is what the phone shows; it defaults to the PC host name.

2. Create a pairing code (the server also prints one at startup when `--pair` is given or no device
   is paired yet):

   ```bash
   vth remote pair                 # a short link and a code
   vth remote pair --json          # envelope for scripts
   vth remote pair --ttl 120       # 60 to 900 seconds
   ```

   The output shows a link such as `http://100.64.0.10:8765/pair` and a code such as `ABCD-EFGH`.
   A new code ends the one before.

3. On the phone, open the link and tap **Open the app**, or open the app and type the address
   (`100.64.0.10:8765` is enough). Then type the code, check the address and the encryption badge,
   and tap **Pair**. Nothing is sent before that. A link never carries the code.
   The app stores `{host, port, token, device id, server name}` in `expo-secure-store`; the token
   is never written to AsyncStorage and never logged.

The pairing endpoint accepts each code once and answers one error for a wrong, used or expired
code. A phone that is not used for 90 days is revoked. Five failures per client address in a minute, or thirty server-wide, lock pairing for a
minute; the app shows the countdown.

## Network and encryption

| Address | Badge | Meaning |
|---|---|---|
| `127.0.0.1`, `::1` | Loopback | only the PC itself |
| `100.64.0.0/10`, the mesh-VPN IPv6 prefix | VPN | encrypted by the VPN |
| RFC 1918, ULA, link-local | LAN, not encrypted | anyone on the network can read the traffic |
| host name | Host name, not encrypted | same risk as LAN |
| public address | Public address, not encrypted | extra confirmation required |

Use a VPN when the phone is not on a trusted network. Remote mode does not add TLS unless
`--tls` is passed; do not expose the port to the internet. The server refuses public and wildcard
bind addresses unless `--allow-public` is passed, and the app refuses a public pairing until the
"traffic is not encrypted" checkbox is ticked.

### Encrypted pairing (optional TLS)

Start the PC server with TLS when the phone reaches it over a plain LAN:

```bash
vth serve --remote --tls
vth remote pair
```

The server creates a self-signed ECDSA P-256 certificate under `<home>/remote/tls/` (the private
key is mode `0600`), serves HTTPS and puts the SHA-256 fingerprint of the DER certificate in the
app link (`fp=`), in `server.json` and in `vth remote status`. The app link, behind **Open the app**
on the pair page, looks like:

```text
vtpair://192.168.1.20:8765?name=workstation&fp=<64 lower-case hex characters>
```

A typed `https://` address is refused, because only the app link carries the fingerprint.

The app keeps the fingerprint from the link in the secure pairing store and shows it on the
confirm step; the user compares it with the value printed by the PC before pairing. A link with
`fp=` always uses HTTPS, and a target without a valid fingerprint is refused.

**What is verified and what is not.** The transport layer of this Expo app (`expo/fetch`, and React
Native networking in general) does not expose the peer certificate to JavaScript, so the app cannot
recompute the DER SHA-256 while connecting. Managed Expo has no API for certificate pinning. The
implemented fallback is trust-on-first-use: the fingerprint is displayed for manual confirmation
and stored, and the platform trust store verifies the certificate on every later request. For
cryptographic enforcement, the generated certificate must be installed as a trusted certificate on
the phone (then only that certificate is accepted for the server), or the app must be built as a
development client with a maintained native pinning module. The native pinning path is not
implemented or verified in this repository because it needs a native iOS/Android build; the local
checks are TypeScript, lint, Jest, both `expo export` bundles and the Python suite.

## What the phone can do

The server enforces a `mobile` scope; the app never decides what is allowed.

| Area | Commands |
|---|---|
| Runs | `runs list`, `runs show`, `runs series`, `runs steps`, `runs compare` |
| Alphas | `alphas list`, `alphas library`, `alphas show`, `alphas source` |
| Profiles | `profiles list`, `profiles show` |
| Data | `data list`, `data show`, `data preview`, `data stats` |
| Paper | `paper status`, `paper table`, `paper pause`, `paper resume`, `paper stop [--flatten]` |
| Bots | `bots list`, `bots show`, `bots memory list`, `bots memory show`, `departments list`; `bots templates list`, `bots create`, `edit`, `enable`, `disable`, `delete`, `avatar`; `bots skills list`, `show`, `enable`, `disable`; `bots soul show`, `set`; `bots schedules preview`, `add`, `list`, `show`, `runs`, `pause`, `resume`, `run`, `status`; `chat sessions home`, `renew`; chat with a bot (`chat send --bot`, `chat sessions new --bot`, `chat sessions list --bot`) |
| Chat | `chat harnesses list`, `chat models`, `chat reasoning`, sessions list/show/new/rename/delete, `chat search`, `chat send` |
| Connectors | `connectors list`, `show`, `accounts`, `doctor`, `account`, `instruments [--search]`, `orders [--open]`, `fills [--since]`; `halt --reason` (Live and the Feed) |
| PC update | `update check --force`, `update install --force --ndjson` (Settings -> Update PC) |
| Activity | `alerts list`, `alerts read`, `activity list`, `activity read` |
| Usage | `usage summary` |
| Meta | `version` |

The connector commands only read from the venue, but the PC calls the venue with the account's
stored key: `account`, `orders`, `fills` and `doctor` authenticate with it and may rewrite the
account file (for example to clear a session the venue refused), and `instruments` uses the
account's stored fields (DNSE signs that request with the key). A halt stops new orders of one account until a person
resumes it at the PC; orders, cancels, a resume and every account or auth change are refused.

The PC update installs the newest published release on the PC. The phone's commands cannot ask for
a pre-release: `--prerelease` is refused from the phone; choose a pre-release at the PC. The PC
installs a release only when its `SHA256SUMS.txt` carries the owner's signature, checked against a
key built into vth, and the wheel and every dependency match their SHA256: the signed file gives the
hashes of the wheel and of the dependency list (`vth-requirements.txt`), and that list gives each
dependency's. Anything else is refused and nothing is installed; the PC's own pip settings can
weaken this ([`SECURITY.md`](../../SECURITY.md), "Verify a release"). An older release is never
installed. The PC asks `api.github.com` for the release and downloads it from GitHub; the
dependencies come, pinned by hash, from the package index pip uses. The app asks `api.github.com`
for its own APK release.

Refused by the server: everything else, including `backtest`, `optimize`, `signal`, `paper start`,
`runs delete`, dataset changes and dataset downloads, connector writes, `chat harnesses set`
(harness `extra_args` would run code on the PC), path options such as `--db`/`--home`/`--out`,
short options and `--opt=value`.
A request carries `stdin` for `bots soul set` (at most 16,384 bytes) and `bots schedules add` (at most 32,768 bytes) only,
and both need it. A device can run at most four streaming calls at once.
The phone sets up bots (D-150 in `specs/24_DECISIONS_AND_OPEN_QUESTIONS.md`): it creates one, also from a template, changes
its name, description, harness and model, turns it on and off, deletes it, chooses its mark and colour, reads its skills
and turns them on and off, reads and writes its soul, and opens and renews its Home chat. A deleted bot goes to the trash of the PC with its
schedules; deleting for good stays at the PC. The phone never moves a bot, changes a department, its platform access or its harness arguments, or reads or
writes a bot's `AGENTS.md` and files. While you chat with the Father from the phone, the Father does not get these rights:
it can run only the command paths written out for it (Spec 31 section 5.3 step 7); it may run `update check --prerelease` (a check), but `update install` always needs you to run it. The phone can add a schedule that runs a bot's task, and pause, resume and run one, or pause and resume all of them. It cannot change or delete one, or add one that runs a command or reads a file. The phone sets up the other agents; the chief's soul and schedules are set at the PC, and so are a department head's.

A chat runs an agent CLI on the PC as your user, with a shell. The server's rules limit the
commands the phone sends, not what that agent does on the PC (Spec 31 section 4.2).

What you write while an answer runs waits above the message box and goes when that answer has ended, one message at a time and
each once. Stop pauses the list. The list is kept in memory only: it is empty after the app was closed, and nothing is sent while the
app is in the background. A message whose connection broke is never sent again by the app; it asks you.
The chat says in words what a tool did, and replaces command lines and file paths that it finds in a text. It finds them by
patterns, so it can miss one.

There are no push notifications and no cloud relay: the app refreshes while it is open.

## Revoke and unpair

```bash
vth remote devices
vth remote revoke d_8f9a2b1c3d
vth remote revoke --all
```

A revoked token fails on the next request (there is no server cache) and a running stream of that
device is cancelled within two seconds. **Settings -> Unpair this phone** calls the unpair route and
clears the local pairing even if the server cannot be reached. Pairing another PC replaces the
stored pairing after calling `unpair` on the old one, until PH-06 lets the app keep a pairing for each of several
computers (D-151).

## End-to-end check

From the repository root:

```bash
make mobile-e2e
```

The script starts a real `vth serve --remote` on loopback with a temporary home, writes a fake
`claude` harness (stream-json, with a slow mode), creates a code with `vth remote pair --json`, and
runs `apps/mobile/e2e/runner.ts` under Node with the app's own `src/api` modules. The runner pairs
with the address from the link and the typed code, calls `me`, reads the pair page and parses its app
link, lists runs, reads the Feed, streams a chat reply, makes a new chat with a chosen harness, model and level, finds a chat by the
words of a message, reads the thought and the tool call of a turn that is held open, renews a Home chat, cancels a
slow reply, checks the 403 for `backtest`, then waits while the script revokes the device and checks the 401. Finally
the script stops the server, checks `server.json` is gone and checks the audit log holds neither the
token nor the chat text.

The script then starts a second server with `--tls`. `apps/mobile/e2e/tls.ts` reads the fingerprint
from the app link, verifies that the served certificate has that SHA-256, refuses a wrong pin
and drives the app's pairing, `me` and `runs list` code over HTTPS. This is the Node runner pinning
the peer certificate, not a phone check: managed Expo cannot pin a certificate, as the TLS section
above says.

The agent steps use the calls of the app's own pages (`src/screens/agents/client.ts`, `src/screens/schedules/client.ts`): an
agent is made, renamed, turned off and on, given a schedule and put in the trash, and a soul saved over an older
version is refused.

The link and TLS steps run by default. `scripts/mobile_e2e.py --no-link-check` and
`--no-tls-check` skip them for a quicker run.

`runner.ts` holds the order of the steps. The steps are in one file for each area: `pair.ts`, `research.ts`, `feed.ts`,
`chat.ts`, `live.ts`, `alerts.ts`, `agents.ts` and `revoke.ts`; `client.ts` has what they share.

`apps/mobile/e2e/register.mjs` is the small Node loader: it maps `expo/fetch` to the global fetch
and runs `src/api` through Babel's TypeScript preset, so no app code is duplicated.

## Release builds

`.github/workflows/mobile-release.yml` builds the app with **EAS Build** only when a GitHub release
is published or a `mobile-v*` tag is pushed. It never runs on a branch push or a pull request. It
builds an Android APK (`android-apk` profile), an Android AAB (`android-aab`) and an iOS app
(`ios`), keeps each as a workflow artifact and attaches the files to the GitHub release.

Configure these outside the repository:

- Repository secret `EXPO_TOKEN`: an Expo access token that can build the project.
- The iOS signing credentials (distribution certificate and provisioning profile) in the EAS
  project. They are not in this repository, and no app-store password belongs in a workflow file.

Before the first release, create the EAS project once (`cd apps/mobile && npx eas-cli init`) and
commit the `extra.eas.projectId` it writes into `app.json`; that id is not a secret. Configure the
iOS credentials in the EAS project (`npx eas-cli credentials`). `eas.json` holds the three
profiles; the app version comes from `app.json` (`appVersionSource: "local"`). The native builds
have **not** been run on the development machine: there is no Android SDK or Xcode here, the EAS
project is not initialized in this repository, and the release workflow itself has only been
checked as YAML.

## What cannot be checked without a device

- Native builds (APK, AAB, IPA) and the EAS release workflow.
- The operating system opening a `vtpair://` link, and the secure store on real hardware.
- iOS local-network permission and App Transport Security with `NSAllowsLocalNetworking`,
  especially for CGNAT addresses and host names.
- Android cleartext HTTP traffic and real VPN behaviour.

TypeScript, ESLint, Jest, both `expo export` bundles, the Python tests and the end-to-end API run
under Node are checked locally.

## Security notes

- The token lives only in `expo-secure-store` (`AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY`); the pairing
  code and token are never logged, shown in diagnostics or sent to another host.
- Every request uses `redirect: "error"` and only the paired host and port.
- Diagnostics contain the app version, platform, connection state, server name and address class,
  device id, server version and the last ten error kinds/codes/commands; never a token, a code,
  argv values or chat text.
- A 401 clears the pairing and returns to the Pair screen with "This phone was unpaired on the PC."

## Layout

```text
app/                  routes (expo-router): pair, tabs (Home, Runs, Paper, Chat, Settings)
src/api/              transport, HTTP, NDJSON, errors, pairing, TLS pin, argv, types
src/connection/       secure store, address badge, state machine, provider, health
src/components/       buttons, cards, badges, states, dialogs, charts
src/features/         alerts, pair, paper, settings
src/theme/            tokens and theme provider
e2e/                  Node runner, API client and the Node loader for the E2E check
```
