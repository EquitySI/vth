# Release Notes: Chat Harnesses Are Plugins

Applies to `vector-trading` 0.1.0.

## After the update: install the plugins of your chats

`vector-trading` ships no chat harness any more. Claude Code, Codex, Antigravity, Devin, Grok Build, oh-my-pi,
OpenCode, Pi and Qwen Code are plugins, and the update installs none of them by itself. On the PC's own
terminal, run

```bash
vth plugins install --missing
```

It reads this home, shows the plugins that your bots, schedules, chats and your chat default use and that are
not installed, and asks once before it installs them. `--dry-run` only shows the list. Then stop and start every
`vth` process: the server (`vth serve`), the bots, the schedules and every open terminal that runs `vth`.
You can also install them before the update, when your `vth plugins catalog` shows chat harnesses already.

| Your harness is | Its plugin |
|---|---|
| `claude` (Claude Code) | `equitysi/claude-code` |
| `codex` (Codex) | `equitysi/codex` |
| `agy` (Antigravity) | `equitysi/antigravity` |
| `devin` (Devin) | `kimnt93/devin` |
| `grok` (Grok Build) | `kimnt93/grok` |
| `omp` (oh-my-pi) | `kimnt93/oh-my-pi` |
| `opencode` (OpenCode) | `kimnt93/opencode` |
| `pi` (Pi) | `kimnt93/pi` |
| `qwen` (Qwen Code) | `kimnt93/qwen-code` |

The Docker image and the desktop app include all nine: there is nothing to install. The programs themselves are
not included, as before.

`vth doctor` names the plugins this home misses. From the next update on, `vth update install` ends with a line
that says so; this update is still done by the version you have, which does not know the line.

## Until a plugin is installed

A message to that harness is answered with what to install, and nothing is sent:

```text
The harness 'claude' is in the plugin 'equitysi/claude-code'. Run: vth plugins install equitysi/claude-code
```

A bot and a schedule fail with the same sentence. A scheduled run that fails raises one alert; while you have not
read it, the next failed run of the same schedule replaces it and counts. **No other harness takes over**, also
not your chat default.

## What stays

Nothing in your home is changed by the update or by the install. Chats, bots, schedules, settings and keys stay
as they are, and after the install an old chat goes on in the same conversation of its program.

## What is different

- **The chat default, when you never saved one.** It is now the first installed harness that is turned on and
  whose program is found, in this order: `claude`, `codex`, `agy`, `devin`, `grok`, `omp`, `opencode`, `pi`,
  `qwen`. Before, `agy` came first. `vth chat harnesses` shows the one that is used. To
  choose another, write `"default_harness": "<name>"` into `<home>/chat/harnesses.json`. A bot without a harness of
  its own uses the same one.
- **A default you saved is always used.** When it is turned off, or its plugin or its program is missing, a new
  chat says so. It does not go to another harness any more.
- `vth chat harnesses` lists the installed harnesses, and with `no_plugin` the ones this home uses without a plugin.
- With none installed a chat says `No chat harness is installed. Run: vth plugins install --starter chat`.

## A new home

```bash
vth plugins install --starter chat
vth examples setup
vth serve
```
