# ScriptDownloader

A command-line video downloader built on [yt-dlp](https://github.com/yt-dlp/yt-dlp). You type a command, pick your options with **Tab completion**, and the tool asks for the URL afterwards. Every download is recorded in a history that can be **synced across devices with Supabase**.

```text
$ sd get -q 720p -o ~/Videos
Cloud sync: local history is up to date with Supabase.
Enter URL (or 'q' to quit): https://youtu.be/dQw4w9WgXcQ
+----+------------------------------------------+
| 42 | Not found                                |
+----+------------------------------------------+
 ✅ Download completed!
```

## Highlights

- **Command-first workflow** — `sd get`, `sd playlist`, `sd series`, `sd batch`, `sd subs`, `sd formats`, `sd history`. Anything you leave out (URL, quality, folder) is asked for, with Tab completion inside the prompt.
- **Tab completion with descriptions** for Bash, Zsh and Fish: commands, options, quality presets, saved folders and history IDs.
- **One-command install** (`./install.sh`) and **`sd doctor`** to verify the whole setup and fix the common problems.
- **History you can trust** — local JSON file (atomic writes, automatic `.bak`, corrupt files are quarantined, never overwritten) mirrored to Supabase.
- **Duplicate protection** — a video already in your history is skipped (`--force` overrides).
- **Playlists and TV series** — ranges, a folder per playlist, and Jellyfin-style naming (`Show (2021)/Season 01/Show (2021) S01E03 - Title.mp4`).
- **Scriptable** — every prompt has a flag, `--yes` never blocks, exit codes are meaningful, and it works over SSH, in Termux and in Docker.

## Quick start

```bash
git clone https://github.com/alprofmahmoud/ScriptDownloader.git
cd ScriptDownloader
./install.sh
exec $SHELL            # reload the shell so Tab completion is active

sd doctor              # check everything
sd get -q <Tab>        # best  720p  480p  audio   (each with a description)
```

## Requirements

| Requirement | Notes |
|---|---|
| Python 3.9+ | `python3 --version` |
| `ffmpeg` (+ `ffprobe`) | Needed to merge video and audio. Termux: `pkg install ffmpeg` · Debian/Ubuntu: `sudo apt install ffmpeg` |
| `less` | Optional — used to page long history lists |
| Internet access | For downloads and (optionally) Supabase sync |

Python packages (`yt-dlp`, `filelock`, `requests`, `python-dotenv`) are installed for you.

Platforms: Linux (Debian/Ubuntu tested as the primary target), Termux on Android and Docker. macOS should work but is not a supported target. Windows is not supported by the installer (it relies on a POSIX shell, `readline` and `less`).

## Installation

### The installer

```bash
./install.sh
```

It is safe to re-run. It will:

1. create a virtualenv in `./.venv` and install the package in editable mode (your edits take effect immediately);
2. link the `sd` command into `~/.local/bin` (inside Termux: `$PREFIX/bin`, which is already on `PATH`);
3. add that folder to `PATH` in your shell startup file if needed;
4. install Tab completion for your shell;
5. run `sd doctor`.

Everything it adds to `~/.bashrc` / `~/.zshrc` sits inside clearly marked `# >>> sd (...) >>>` blocks, so it can be removed cleanly.

| Option | Effect |
|---|---|
| `--bin-dir DIR` | Where to link `sd` (default `~/.local/bin`) |
| `--shell bash\|zsh\|fish\|all` | Shell(s) to configure (default: detected from `$SHELL`) |
| `--no-completion` | Skip Tab completion |
| `--no-modify-rc` | Do not edit `~/.bashrc` / `~/.zshrc` (nothing is changed except the files the installer owns) |
| `--no-venv` | Install into the current Python instead of `./.venv` |
| `--uninstall` | Remove the command, completion and the virtualenv |

Your history and downloads are **never** touched by install or uninstall.

### Manual install

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e .
sd setup               # link the command, fix PATH, install completion
```

`python main_sd.py` still works from the project folder and behaves exactly like `sd`.

### Docker

Inside a container there is usually no TTY, so pass flags (and `-y`) instead of relying on prompts:

```bash
docker run --rm -v "$PWD/downloads:/downloads" -v sd-data:/data \
  -e SD_DATA_DIR=/data my-image \
  sd get https://youtu.be/dQw4w9WgXcQ -q 720p -o /downloads -y
```

### Uninstall

```bash
./install.sh --uninstall
```

## Usage

The shape of every command is the same: **`sd <command> [options] [URL]`**. The URL is optional — leave it out and you will be asked for it after the options are applied.

```bash
sd get -q 720p -o ~/Videos            # pick options first, paste the URL when asked
sd get https://youtu.be/dQw4w9WgXcQ   # or give everything up front
sd playlist -s 1 -e 10 -q 480p        # videos 1..10 of a playlist
sd history list -s finished           # what did I download?
```

### How missing values are handled

For each value the order is: **flag → prompt → default**.

| Situation | Behaviour |
|---|---|
| You pass the flag | It is used, no question asked. |
| You omit it, and you are at a terminal | You are prompted. Enter accepts the default shown in `[brackets]`; Tab completes. |
| You pass `-y/--yes`, or there is no terminal (pipes, cron, Docker) | Prompts are skipped: defaults are used (`720p`, `~/Downloads`). A missing URL is an error. |

### Commands

| Command | What it does |
|---|---|
| `sd get [URL]` | Download a single video |
| `sd formats [URL]` | List the formats a video offers (nothing is downloaded or recorded) |
| `sd subs [URL]` | Download subtitles only |
| `sd playlist [URL]` | Download a playlist, or a range of it, into `<folder>/<playlist title>/` |
| `sd series [URL]` | Download a playlist as a TV series in Jellyfin layout |
| `sd batch` | Download every URL in a queue file, one after another |
| `sd history …` | Browse and manage the history (`list`, `redo`, `rm`, `sync`, `export`) |
| `sd menu` | The classic numbered menus |
| `sd doctor` | Health check |
| `sd setup` | Link the `sd` command, fix `PATH`, install Tab completion |
| `sd completion` | Print or install shell completion |

Run `sd <command> --help` for the full text and examples of any command.

### Options

**Common to every command**

| Option | Description |
|---|---|
| `--offline` | Skip Supabase; use the local history only |
| `-y`, `--yes` | Never prompt: use defaults and answer yes |
| `--debug` | Show full tracebacks on errors (or set `SD_DEBUG=1`) |
| `-h`, `--help` | Show help |
| `-V`, `--version` | Show the version (`sd --version`) |

**Download options** — `get`, `playlist`, `series`, `batch`

| Option | Description |
|---|---|
| `-q`, `--quality` | Preset: `best`, `720p` (default), `480p`, `audio` |
| `-f`, `--format` | Raw yt-dlp format ID/selector; overrides `--quality` |
| `-o`, `--output` | Destination folder (relative paths are placed under `~/Downloads`; `~` is expanded) |
| `-t`, `--thumbnail` | Embed the video thumbnail in the file |
| `-A`, `--mobile-ua` | Send a mobile browser User-Agent (helps with some restricted sites) |
| `-U`, `--user-agent` | Send a custom User-Agent |

**Per command**

| Command | Option | Description |
|---|---|---|
| `get` | `--force` | Download again even if the video is already in the history |
| `subs` | `-l`, `--lang` | Subtitle language code, e.g. `en` (asked if omitted) |
| `subs` | `--auto` | Prefer auto-generated captions |
| `subs` | `-o`, `--output` | Destination folder |
| `playlist`, `series` | `-s`, `--start` / `-e`, `--end` | First / last video number (defaults: 1 / all) |
| `series` | `--year` | Series year, e.g. `2021` |
| `series` | `--season` | Season number (default 1) |
| `batch` | `--file` | URL list to consume (default `data/pending_urls.txt`) |
| `batch` | `--ask-each` | Ask quality and folder again for every URL |
| `batch` | `--list-formats` | Print the available formats before each download |
| `history list` | `-s`, `--status` | `incomplete` (default), `finished`, `error`, `downloading`, `all` |
| `history list` | `-n`, `--limit` | Show only the latest N entries |
| `history list` | `--no-pager` | Print the table instead of paging it |
| `history redo ID` | — | Download an entry again with its stored quality and folder |
| `history rm ID` | `-y` | Delete an entry (asks first unless `-y`); also removes it from Supabase |
| `history sync` | — | Merge the local history with Supabase now |
| `history export [FILE]` | — | Save the whole history to a JSON file |
| `doctor` | `--fix` | Apply the safe fixes (credentials file permissions, Tab completion) |
| `setup` | `--bin-dir`, `--shell`, `--no-completion`, `--no-modify-rc`, `--uninstall` | As for `install.sh` |
| `completion` | `--shell` | Shell for `install` / `uninstall` |

Bare `sd history` is the same as `sd history list`, and accepts the same options. Put flags **after** the sub-command (`sd history rm 12 -y`).

### Recipes

```bash
sd get -q audio -t                           # audio only, then paste the URL
sd get https://… --force                     # re-download something already in history
sd formats https://…                         # see what is available first
sd subs https://… -l en -o ~/Subs            # English subtitles only
sd playlist https://… -s 5 -e 12 -q 480p     # part of a playlist
sd series https://… --year 2021 --season 2   # Jellyfin layout, season 2
sd history list -s error                     # what failed?
sd history redo 17                           # retry entry 17
sd history export ~/backup.json              # manual backup
```

### Batch downloads

`sd batch` reads URLs (one per line) from `data/pending_urls.txt`, or from `--file`. **URLs are consumed**: each one is removed from the file as it starts, so the file always shows what is left, and pressing Ctrl+C stops the batch while keeping the remaining URLs. Quality and folder are chosen once and reused unless you pass `--ask-each`.

## Tab completion

Press **Tab** after `sd` to see what you can type, with a short description of each choice:

```text
$ sd <Tab>
get         -- Download a single video
formats     -- List the formats a video offers
playlist    -- Download a playlist (or a range of it)
history     -- Browse and manage the download history
...

$ sd get -q <Tab>
best   -- Best available quality
720p   -- Medium quality (720p), recommended
480p   -- Low quality (480p), saves space
audio  -- Audio only

$ sd get -o <Tab>          # your saved folders first, then directories
$ sd history redo <Tab>    # history IDs
```

The scripts are static, so pressing Tab is instant even on a phone — no Python is started. They are generated from the same command definition that builds `--help`, so they can never drift from the real options.

### Install

`./install.sh` already does this. To (re)install completion by itself:

```bash
sd completion install                 # for the shell you are using
sd completion install --shell all     # bash + zsh + fish
exec $SHELL                           # or open a new terminal
```

Where things go:

| Shell | Script | Activated by |
|---|---|---|
| Bash | `~/.local/share/bash-completion/completions/sd` | a marked block in `~/.bashrc` (works with or without the `bash-completion` package) |
| Zsh | `~/.zfunc/_sd` | a marked block in `~/.zshrc` that adds `~/.zfunc` to `fpath` |
| Fish | `~/.config/fish/completions/sd.fish` | loaded automatically by Fish |

### Install it by hand

If you prefer not to let the tool edit your startup files:

```bash
# Bash — add to ~/.bashrc
source <(sd completion bash)

# Zsh — add to ~/.zshrc (after compinit)
source <(sd completion zsh)

# Fish
sd completion fish > ~/.config/fish/completions/sd.fish
```

### Check, update, remove

```bash
sd doctor                    # reports "installed and up to date", "out of date" or "not installed"
sd completion install        # run again after updating ScriptDownloader
sd completion uninstall      # remove it
```

### Troubleshooting completion

| Symptom | Fix |
|---|---|
| Nothing happens on Tab | Open a **new** terminal (or `exec $SHELL`). Then `sd doctor`. |
| Completion works but is missing new options | It is out of date: `sd completion install`. |
| Descriptions are not shown | Bash shows descriptions when there are several candidates; with a single match it just completes it. Zsh and Fish show them in their own menus. |
| `sd: command not found` | Run `sd setup`, or add `~/.local/bin` to `PATH`. |
| Zsh: `command not found: compdef` | Add `autoload -Uz compinit && compinit` to `~/.zshrc` before the `sd` block. |

> Bash completion is covered by automated tests (the real script is run in Bash). The Zsh and Fish scripts are generated from the same definition, but are not exercised by the test suite — if one misbehaves on your machine, please open an issue with your shell version.

## `sd doctor`

```text
$ sd doctor
sd doctor — ScriptDownloader 2.0.0

  ✔ Python — 3.12.3
  ✔ yt-dlp — 2026.x
  ✔ ffmpeg — /usr/bin/ffmpeg
  ✔ History file — 128 entries · …/data/download_history.json
  ! Credentials file — /home/me/.env_sdv is readable by other users (mode 644)
      → Run: chmod 600 /home/me/.env_sdv
  ✔ Supabase — connected, table download_history is readable
  ✔ `sd` command — /home/me/.local/bin/sd
  ✔ Tab completion (bash) — installed and up to date

12 ok · 1 warning(s) · 0 problem(s)
```

It checks: Python version, the required packages, `ffmpeg`/`ffprobe`, that the data and download folders are writable, that the history file is valid JSON, the permissions of your credentials file, a **live connection test** to Supabase (skipped with `--offline`), that `sd` is on `PATH`, and that Tab completion is installed and current.

Statuses: `✔` ok · `!` warning (works, but worth fixing) · `✘` problem. The exit code is `1` only when there is a problem, so it can be used in scripts. `sd doctor --fix` applies the safe repairs for you (tightens `~/.env_sdv` permissions, reinstalls Tab completion).

`sd doctor` is deliberately written so that it still runs when a dependency is missing — that is exactly when you need it.

## History and Supabase sync

Every download is recorded with its URL, title, status (`downloading`, `finished`, `error`, `cancelled`, `skipped_private`, `skipped_unavailable`), progress, quality and folder. Playlists are one entry with a per-video list.

- The history lives in `data/download_history.json` and is **always** written locally.
- If Supabase is configured, it is also mirrored there, and merged in both directions at the start of every download or `history` command. Cloud entries win on conflicts; local-only entries are pushed up.
- Progress updates are throttled (at most one push every 1.5 s) and a failed push pauses cloud updates for 30 s, so a flaky connection never slows a download. Final states are always pushed.
- Offline? Nothing breaks — it falls back to the local file and syncs next time. `--offline` forces this.

Set it up once (details in [SUPABASE_SETUP.md](SUPABASE_SETUP.md)):

```bash
cp .env.example ~/.env_sdv && chmod 600 ~/.env_sdv    # then fill in the two values
sd doctor                                             # confirms the connection
```

Use the **anon public key**, never the `service_role` key, and keep `~/.env_sdv` private.

Safety net for your history:

| Protection | How |
|---|---|
| Atomic writes | Written to a temp file, then swapped in; protected by a file lock |
| Corrupt file | Moved to `download_history.json.corrupt-<time>`, never overwritten |
| Pre-merge backup | `download_history.json.bak` before each cloud merge |
| Manual backup | `sd history export [FILE]` |

## Configuration and files

| Item | Location |
|---|---|
| Credentials | `~/.env_sdv` (`SUPABASE_URL`, `SUPABASE_KEY`) — wins over exported environment variables |
| Data folder | `<project>/data` when run from a checkout (so existing history keeps working), otherwise `~/.local/share/scriptdownloader`. Override with `SD_DATA_DIR`. |
| History | `<data>/download_history.json` |
| Saved folders | `<data>/locations.txt` (the 12 most recent; used for Tab completion) |
| Batch queue | `<data>/pending_urls.txt` |
| Default download folder | `~/Downloads` (Termux: pass `-o /sdcard/Download` to use shared storage) |

| Environment variable | Effect |
|---|---|
| `SD_DATA_DIR` | Move the data folder |
| `SD_DEBUG=1` | Same as `--debug` |
| `NO_COLOR` | Disable colours |

## Coming from the numbered menu

The menu is still available as `sd menu`, but every entry now has a command:

| Old menu entry | Command |
|---|---|
| Show Format List | `sd formats` |
| Quick Download | `sd get` |
| Download Thumbnails | `sd get -t` |
| Show Incomplete Downloads | `sd history` |
| Show Completed Downloads | `sd history list -s finished` |
| Download Subtitles | `sd subs` |
| Download by ID | `sd history redo ID` |
| Delete by ID | `sd history rm ID` |
| Playlist Download | `sd playlist` |
| Download TV Series (Jellyfin) | `sd series` |
| Download by User Agent | `sd get -A` |
| Load URLs from File → Show formats and download | `sd batch --ask-each --list-formats` |
| Load URLs from File → Best format | `sd batch -q best` |
| Load URLs from File → Select format | `sd batch` |

## Development

```bash
pip install -e ".[dev]"
pytest                    # ~100 tests, no network needed
```

The suite never touches the network: `yt-dlp` and Supabase are replaced by fakes, and the Bash completion script is exercised for real by running it in Bash. If `yt-dlp` / `filelock` are not installed, tiny stand-ins are used, so the tests run anywhere.

```text
scriptdownloader/
├── cli/          command spec, parser, completion generators, prompts, doctor, setup, handlers
├── downloads/    single, playlist/series, subtitles, batch, yt-dlp options and the download core
├── history/      Supabase client, local+cloud repository, status recording, queries
├── ui/           colours, tables and boxes, pager, classic menus
├── utils/        validators, quality presets, saved folders
├── app.py        composition root (wires everything together, lazily)
└── config.py     settings and file layout
```

To add or change an option, edit **only** `scriptdownloader/cli/spec.py`: the parser, `--help`, Tab completion and the `sd doctor` staleness check all follow. A test fails if the README does not mention a command or option, so the docs stay honest.

For the architecture, data model, design decisions and known limitations, read [SYSTEM_DESIGN.md](SYSTEM_DESIGN.md).

## Troubleshooting

| Problem | What to do |
|---|---|
| `ffmpeg was not found` | Install it (see Requirements). Without it, formats that need merging fail. |
| `Invalid URL. Must start with http:// or https://` | Quote URLs that contain `&` in your shell: `sd get 'https://…&t=10'` |
| "Already downloaded … Skipping" | The video id is in your history. `sd get URL --force` downloads it again. |
| Cloud sync is skipped | `sd doctor` shows whether the credentials are missing, rejected (401/403) or the table is missing (404). |
| A download keeps failing | Update yt-dlp (`pip install -U yt-dlp` inside the virtualenv); sites change often. Try `-A` for sites that block desktop clients. |
| Weird error | Re-run with `--debug` for the full traceback. |

## Acknowledgements

Built on [yt-dlp](https://github.com/yt-dlp/yt-dlp) and [ffmpeg](https://ffmpeg.org). Please download only content you have the right to download.
