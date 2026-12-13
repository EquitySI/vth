# Your first JS plugin

A JS plugin is a folder of static files shown as a tab in the app. It is **not** trusted code, and it
never runs on your machine: the tab is a sandboxed iframe with no access to your token, your
storage or the gateway, a content security policy that allows only the origins in its manifest
(`connect`), and one door to the host, a read-only API. Installing it copies files and runs no pip,
no build and no plugin code. Even so, read `vth-plugin.json` and `sends` before you install: they
say where your data goes. In ten steps you copy the template of the plugins repository, write your
tab, test it and share it.

vth names no repository. This guide uses `https://github.com/EquitySI/vth-plugins` as an example of
a URL you type; use the repository your team uses, or your own fork. The contract is
[Spec 41](../../specs/41_EXTENSION_INTERFACES.md) section 8, the commands are in
[`vth plugins`](../cli/14_plugins.md) section 8. Installing and removing is typed in a terminal
(Linux or macOS); the web page only shows the command to copy.

## 1. Get the repository

```text
git clone https://github.com/EquitySI/vth-plugins
cd vth-plugins
git switch -c plugin/acme-view
```

## 2. Copy the template

The template is copied, never installed from `_template/`. The folder name is the plugin name:
lower-case letters, digits and hyphens, at most 48.

```text
cp -r _template acme-view
```

## 3. Fill the manifest

Edit `acme-view/vth-plugin.json`:

```json
{
  "schema": "vth.plugin.v1",
  "name": "acme-view",
  "title": "Acme view",
  "version": "0.1.0",
  "entry": "index.html",
  "icon": "plugin",
  "host_api": 1,
  "permissions": ["market.read"],
  "connect": [],
  "sends": "Nothing leaves the browser: the plugin only reads the datasets of vth and opens no connection."
}
```

`name` must be the folder name. `permissions` is `["market.read"]` or empty, and `market.*` calls
need it. `connect` lists the exact origins the plugin may open (`wss://host` or `https://host`, no
wildcard, no path, no `http:` or `ws:`); leave it empty if you open none, and keep it as short as it
can be. `sends` is one sentence that says what data leaves the browser and where; the person reads
it before installing. Any other key is refused.

## 4. Write the page

`index.html` loads one local script and one local stylesheet. `main.js` finds `window.vth`, which the
host injects, and uses the host API 1. It is read-only, with these methods and no other:

* `vth.hello()` gives `{host_api, theme, name, version}`.
* `vth.market.datasets()`, `vth.market.history({dataset, symbols, start, end, limit})` (columnar
  bars, at most 5000 rows) and `vth.market.subscribe(...)` / `vth.market.unsubscribe(id)` read the
  datasets of vth.
* `vth.ui.setTitle(text)`, `vth.ui.setStatus({state, detail})`, `vth.ui.setQuery(params)`,
  `vth.ui.onTheme(cb)` and `vth.ui.onRetry(cb)` drive the tab.

There is no call that places an order or reads an account, a token, a file or the clipboard. At most
50 messages a second and 1 MB a message. Only `.html .js .css .json .svg .png .woff2 .txt` files are
installed, so no `README.md` and no `.map` file; no symbolic link, and at most 5 MB.

## 5. Write the tests

`tests/` holds plain `node --test` files. The template's tests check the manifest with the
repository's validator, that the plugin opens no connection beyond `connect`, and the pure half of
`main.js`. Keep the page's logic in functions you can call without a browser, as the template does.

## 6. Run the checks

Node 22 or newer, no packages. From the root of the repository:

```text
make check
```

It runs the validator on every plugin folder (the manifest against the rules of Spec 41 section
8.1, the entry file, the file types and the size) and `node --test` on each `tests/` folder.

## 7. Install it from the folder

`--path` takes the plugin folder itself, and `--dry-run` shows what would be installed and copies
nothing:

```text
vth plugins js-install acme-view --path acme-view --dry-run
vth plugins js-install acme-view --path acme-view
```

Before anything is copied vth prints the title, version, `permissions`, `connect` origins and
`sends`, and a `checks:` line with the counts of files, bytes and file types. A link, a file type
that is not allowed or a manifest that does not validate is refused.

## 8. List it and open it

```text
vth plugins js-list
```

`js-list` reads only the files on disk and shows each plugin as `ok`, or `broken` with the error.
A JS change needs no restart: open **Plugins** in the sidebar, and `/plugins/js/acme-view`. If the tab
says `blocked`, the policy stopped an address that `connect` does not list; if it says `crashed`,
the page threw an error. Fix the plugin, run `js-install` again, and press **Retry now**.

## 9. Open the pull request

```text
git add acme-view && git commit -m "feat: acme-view plugin" && git push -u origin plugin/acme-view
```

Open a pull request on the plugins repository with your folder `acme-view` and nothing else. The
reviewer reads `vth-plugin.json` first: `connect` as short as it can be, `sends` true, and tests
that fail on any other way out.

## 10. How others install it

Once merged, a person types the repository URL, reads the manifest, and pins the commit they
reviewed. `--folder` is the plugin's folder at the root of the repository:

```text
vth plugins js-install acme-view --url https://github.com/EquitySI/vth-plugins --folder acme-view --dry-run
vth plugins js-install acme-view --url https://github.com/EquitySI/vth-plugins --folder acme-view --commit <commit>
vth plugins js-list
vth plugins js-remove acme-view
```

`--dry-run` clones and checks, installs nothing, and keeps the manifest and the commit under
`reviews` in `js-list` for a decision. Nothing updates by itself: install again at a new commit to
change the version. Next: [your first data source](data-source.md), [your first execution
algorithm](execution-algo.md), [your first broker](broker.md).
