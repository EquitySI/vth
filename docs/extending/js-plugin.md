# Your first JS plugin

A JS plugin is a folder of static files shown as a tab in the app. It is **not** trusted code, and it
never runs on your machine: the tab is a sandboxed iframe with no access to your token, your
storage or the gateway, a content security policy that allows only the origins in its manifest
(`connect`), and one door to the host, a read-only API. Installing it copies files and runs no pip,
no build and no plugin code. Even so, read `vth-plugin.json` and `sends` before you install: they
say where your data goes. In ten steps you start it from the template of the community repository
under your own login, write your tab, check it and share it.

This guide uses `https://github.com/EquitySI/vth-community` as an example of the community
repository and `https://github.com/<you>/vth-community` as your fork of it. The contract is
[Spec 41](../../specs/41_EXTENSION_INTERFACES.md) section 8, the commands are in
[`vth plugins`](../cli/14_plugins.md) section 8, and ids, releases and updates are in
[Publish, release and update](releases.md). Installing and removing is typed in a terminal (Linux
or macOS); the web page only shows the command to copy.

## 1. Get the repository

Fork the repository on GitHub, then:

```bash
git clone https://github.com/<you>/vth-community
cd vth-community
git switch -c <you>/acme-view
python3 -m venv .venv && . .venv/bin/activate
make install
```

`<you>` is your GitHub login in lower case. `make install` installs, in that environment, the core
the checks import, at the commit in `CORE_REVISION`, and jsdom, the offline mock host the checks
load your page in (Node 22 or newer). Type the `vth` commands of steps 7 and 8 where `vth` runs.

## 2. Start from the template

The template is copied, never installed from `_template/`. The plugin name is lower-case letters,
digits and hyphens, at most 48.

```text
make new TYPE=page OWNER=<you> SLUG=acme-view
```

It makes the folder `page/<you>/acme-view` for the plugin `<you>/acme-view`: the page in `src/`, its
tests in `tests/` and its listing in `README.md`.

## 3. Fill the manifest

Edit `page/<you>/acme-view/src/vth-plugin.json`:

```json
{
  "schema": "vth.plugin.v1",
  "name": "acme-view",
  "title": "Acme view",
  "version": "1.0.0",
  "entry": "index.html",
  "icon": "plugin",
  "host_api": 1,
  "permissions": ["market.read"],
  "connect": [],
  "sends": "Nothing leaves the browser: the plugin only reads the datasets of vth and opens no connection."
}
```

`name` is the plugin name, and `version` the one version of the entry: it is written here and
nowhere else. `permissions` is `["market.read"]` or empty, and `market.*` calls need it. `connect`
lists the exact origins the plugin may open (`wss://host` or `https://host`, no wildcard, no path,
no `http:` or `ws:`); leave it empty if you open none, and keep it as short as it can be. `sends` is
one sentence that says what data leaves the browser and where; the person reads it before
installing. Any other key is refused.

## 4. Write the page

`index.html` loads one local script and one local stylesheet. `main.js` finds `window.vth`, which the
host injects, and uses the host API 1. It is read-only, with these methods and no other:

* `vth.hello()` gives `{host_api, theme, owner, name, version}`.
* `vth.market.datasets()`, `vth.market.history({dataset, symbols, start, end, limit})` (columnar
  bars, at most 5000 rows) and `vth.market.subscribe(...)` / `vth.market.unsubscribe(id)` read the
  datasets of vth.
* `vth.ui.setTitle(text)`, `vth.ui.setStatus({state, detail})`, `vth.ui.setQuery(params)`,
  `vth.ui.onTheme(cb)` and `vth.ui.onRetry(cb)` drive the tab.

Host API 2 (`system.read`, `usage.read`) and host API 3 (`broker.read`, an account read only) need
an empty `connect` and are served to plugins of `equitysi` only for now: the frame has no WebRTC,
cannot navigate and has DNS prefetch off, but Chromium and Firefox still resolve and connect to a
host named in a preconnect hint, and Chromium to the host of a navigation it refuses, which no page
policy stops (Spec 41 section 8.6). There is no call that
places an order or reads a token, a file or the clipboard. At most 50 messages a second and 1 MB a
message. Only `.html .js .css .json .svg .png .woff2 .txt` files are installed from `src/`, no
symbolic link, and at most 5 MB.

Your scripts run from your files only. The host writes them into the tab's document and allows each
one by its hash, after a first line that removes WebRTC (`RTCPeerConnection` and the other `RTC`
names). So an inline `on...` attribute, a `javascript:` link, `eval`, `new Function`, a worker and
WebRTC do not work in the tab, and the tab cannot navigate: use `addEventListener` and plain
functions.

## 5. Write the tests and the README

`tests/` holds plain `node --test` files that check the pure half of `main.js`. Keep the page's
logic in functions you can call without a browser, as the template does.

`README.md` is the entry's listing and its page in the app. Its front matter, between two `---`
lines, has `kind`, `title`, `summary` (140 characters at most), `tags`, `license`, `support_url` and
`changelog`, one note for each version; it may also have a `cover` and up to six `screenshots`
(1280x720, each with an alt text), the plugin's own `repository` and its `former_names`. Below it
you write the description in markdown, with no HTML and only `https` links. A picture stands where
you write its markdown image, whose target is `assets/<file>`: a file directly in `assets/`, a still
PNG, JPEG (`.jpg`) or WebP, at most 12 of them, each at most 400 KB, 4,096 pixels a side and
9,000,000 pixels, and at most 3 MB for all pictures of the entry. Replace every
`vth-template-placeholder` of the template with your own text.

## 6. Run the checks

```text
make check TYPE=page ENTRY=page/<you>/acme-view
make build TYPE=page ENTRY=page/<you>/acme-view
```

`make check` runs the core's checker (entry, manifest, syntax, hard-coded hosts and orders,
secrets), `node --test` on `tests/`, and loads the page in the mock host: it fails when the
page throws, does not call `vth.ui.setStatus` within 2 seconds, calls a method its permissions do
not open, or reaches an origin `connect` does not list. It fails on the placeholder rule
(`ENT-PLACEHOLDER`) until the summary and the description of `README.md` are your own. `make build`
reads the manifest as `vth plugins install` does.

## 7. Install it from the folder

`--path` takes the folder that holds `vth-plugin.json`, here `src/`, and `--dry-run` shows what would
be installed and copies nothing:

```text
vth plugins js-install <you>/acme-view --path page/<you>/acme-view/src --dry-run
vth plugins js-install <you>/acme-view --path page/<you>/acme-view/src
```

Before anything is copied vth prints the title, version, `permissions`, `connect` origins and
`sends`, and a `checks:` line with the counts of files, bytes and file types. A link, a file type
that is not allowed or a manifest that does not validate is refused.

## 8. List it and open it

```text
vth plugins js-list
```

`js-list` reads only the files on disk and shows each plugin as `ok`, or `broken` with the error.
A JS change needs no restart: open **Plugins** in the sidebar, then `<you>/acme-view`, at
`/plugins/<you>/acme-view`. If the tab says `blocked`, the policy stopped an address that `connect`
does not list; if it says `crashed`, the page threw an error. Fix the plugin, run `js-install`
again, and press **Retry now**.

## 9. Open the pull request

```text
git add page/<you>/acme-view && git commit -m "feat: acme-view plugin" && git push -u origin <you>/acme-view
```

Open a pull request on the community repository with your folder `page/<you>/acme-view` and nothing
else: a pull request touches only folders of its author's login, and never `index.json`. The
reviewer reads `vth-plugin.json` first: `connect` as short as it can be, `sends` true, and tests
that fail on any other way out.

## 10. How others install it

On merge the catalog workflow adds `1.0.0` to the root `index.json`, and a person installs the
plugin by its id, reads the manifest vth prints, and can name the version:

```text
vth plugins install <you>/acme-view --dry-run
vth plugins install <you>/acme-view --version 1.0.0
vth plugins js-list
vth plugins remove <you>/acme-view
```

Nothing updates by itself. To release `1.1.0`, write the higher version in `src/vth-plugin.json`,
add its note under `changelog` in `README.md` and open a pull request. No folder is copied: the code
stays in `src/`, and a version is a commit. A released version never changes, so `make check`
refuses code that differs from the release of the version it states (`ENT-RELEASED`) and a folder
named like a version (`ENT-VERSION-FOLDER`). [Publish, release and update](releases.md) shows how a
person then updates, pins and rolls back. Next: [your first data source](data-source.md), [your
first execution algorithm](execution-algo.md), [your first broker](broker.md).
