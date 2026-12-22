# ScriptDownloader

A command-line video downloader built on [yt-dlp](https://github.com/yt-dlp/yt-dlp). You type a command, pick your options with **Tab completion**, and the tool asks for the URL afterwards. Every download is recorded in a history that can be **synced across devices with Supabase**.

```text
$ sdv get -q 720p -o ~/Videos
Cloud sync: local history is up to date with Supabase.
Enter URL (or 'q' to quit): https://youtu.be/dQw4w9WgXcQ
+----+------------------------------------------+
| 42 | Not found                                |
+----+------------------------------------------+
 ✅ Download completed!
```

## Highlights

- **Command-first workflow** — `sdv get`, `sdv playlist`, `sdv series`, `sdv batch`, `sdv subs`, `sdv formats`, `sdv history`. Anything you leave out (URL, quality, folder) is asked for, with Tab completion inside the prompt.
- **Tab completion with descriptions** for Bash, Zsh and Fish: commands, options, quality presets, saved folders and history IDs.
- **One-command install** (`./install.sh`) and **`sdv doctor`** to verify the whole setup and fix the common problems.
- **History you can trust** — local JSON file (atomic writes, automatic `.bak`, corrupt files are quarantined, never overwritten) mirrored to Supabase.
- **Duplicate protection** — a video already in your history is skipped (`--force` overrides).
- **Playlists and TV series** — ranges, a folder per playlist, and Jellyfin-style naming (`Show (2021)/Season 01/Show (2021) S01E03 - Title.mp4`).
- **TV-show mode** — `sdv season` turns a playlist into one season of its channel and `sdv channel` downloads a whole channel (one season per playlist), both as `Show/Season NN` with `tvshow.nfo`, `season.nfo`, one `.nfo` per episode and season posters for Jellyfin.
- **Study notes** — `sdv prepare` turns a video's subtitles into timestamped chunk files plus a `meta.json`, with **naming rules you define** (templates, separator, case) and output in the same folder you pick for downloads.
- **Pluggable features** — each extra capability is a small package that adds its commands, handlers and menu entries in one place; adding or removing one touches a single line (see [Development](#development)).
- **Scriptable** — every prompt has a flag, `--yes` never blocks, exit codes are meaningful, and it works over SSH, in Termux and in Docker.

## Quick start

```bash
git clone https://github.com/alprofmahmoud/ScriptDownloader.git
cd ScriptDownloader
./install.sh
exec $SHELL            # reload the shell so Tab completion is active

sdv doctor              # check everything
sdv get -q <Tab>        # best  720p  480p  audio   (each with a description)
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
2. link the `sdv` command into `~/.local/bin` (inside Termux: `$PREFIX/bin`, which is already on `PATH`);
3. add that folder to `PATH` in your shell startup file if needed;
4. install Tab completion for your shell;
5. run `sdv doctor`.

Everything it adds to `~/.bashrc` / `~/.zshrc` sits inside clearly marked `# >>> sdv (...) >>>` blocks, so it can be removed cleanly.

| Option | Effect |
|---|---|
| `--bin-dir DIR` | Where to link `sdv` (default `~/.local/bin`) |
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
sdv setup               # link the command, fix PATH, install completion
```

`python main_sd.py` still works from the project folder and behaves exactly like `sdv`.

### Docker

Inside a container there is usually no TTY, so pass flags (and `-y`) instead of relying on prompts:

```bash
docker run --rm -v "$PWD/downloads:/downloads" -v sdv-data:/data \
  -e SDV_DATA_DIR=/data my-image \
  sdv get https://youtu.be/dQw4w9WgXcQ -q 720p -o /downloads -y
```

### Uninstall

```bash
./install.sh --uninstall
```

## Usage

The shape of every command is the same: **`sdv <command> [options] [URL]`**. The URL is optional — leave it out and you will be asked for it after the options are applied.

```bash
sdv get -q 720p -o ~/Videos            # pick options first, paste the URL when asked
sdv get https://youtu.be/dQw4w9WgXcQ   # or give everything up front
sdv playlist -s 1 -e 10 -q 480p        # videos 1..10 of a playlist
sdv history list -s finished           # what did I download?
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
| `sdv get [URL]` | Download a single video |
| `sdv formats [URL]` | List the formats a video offers (nothing is downloaded or recorded) |
| `sdv subs [URL]` | Download subtitles only |
| `sdv playlist [URL]` | Download a playlist, or a range of it, into `<folder>/<playlist title>/` |
| `sdv series [URL]` | Download a playlist as a TV series in Jellyfin layout |
| `sdv batch` | Download every URL in a queue file, one after another |
| `sdv season [URL]` | Download a playlist as one season of its channel (`Show/Season NN` + NFO files) |
| `sdv channel [URL]` | Download a whole channel: one season per playlist, optional Season 00 for uploads in no playlist |
| `sdv prepare [URL]` | Turn subtitles into chunk files + `meta.json` for study notes, with your own naming rules |
| `sdv history …` | Browse and manage the history (`list`, `redo`, `rm`, `sync`, `export`) |
| `sdv menu` | The classic numbered menus |
| `sdv doctor` | Health check |
| `sdv setup` | Link the `sdv` command, fix `PATH`, install Tab completion |
| `sdv completion` | Print or install shell completion |

Run `sdv <command> --help` for the full text and examples of any command.

### Options

**Common to every command**

| Option | Description |
|---|---|
| `--offline` | Skip Supabase; use the local history only |
| `-y`, `--yes` | Never prompt: use defaults and answer yes |
| `--debug` | Show full tracebacks on errors (or set `SDV_DEBUG=1`) |
| `-h`, `--help` | Show help |
| `-V`, `--version` | Show the version (`sdv --version`) |

**Download options** — `get`, `playlist`, `series`, `batch`

| Option | Description |
|---|---|
| `-q`, `--quality` | Preset: `best`, `720p` (default), `480p`, `audio` |
| `-f`, `--format` | Raw yt-dlp format ID/selector; overrides `--quality` |
| `-o`, `--output` | Destination folder (relative paths are placed under `~/Downloads`; `~` is expanded) |
| `-t`, `--thumbnail` | Embed the video thumbnail in the file |
| `-A`, `--mobile-ua` | Send a mobile browser User-Agent (helps with some restricted sites) |
| `-U`, `--user-agent` | Send a custom User-Agent |

`season` and `channel` accept the same options except `--thumbnail` (the season image is saved as `poster.jpg` instead).

**`sdv prepare` options** — details in [Study notes](#study-notes-sdv-prepare)

| Group | Option | Description |
|---|---|---|
| Source | `--course-id` | Course ID, e.g. `L3-Missing` (asked if omitted); keeps its capitalisation in names |
| Source | `-o`, `--output` | Output folder — chosen exactly like a download folder |
| Source | `-l`, `--lang` | Subtitle language (default `en`) |
| Source | `--only` | Only these video numbers, e.g. `3,5-7` |
| Source | `--force` | Redo videos that already have a `meta.json` (also a manual split) |
| Source | `--auto` | Accept auto-generated subtitles without asking |
| Source | `--block-seconds` | One timestamp per about N seconds of text (default 20) |
| Splitting | `--chunk-min`, `--max-chunk-min`, `--min-tail-min` | Piece length (10), ranges kept whole up to (20), shortest allowed leftover (5), all in minutes |
| Network | `--cookies`, `--cookies-from-browser` | Fix YouTube's "confirm you're not a bot" error |
| Network | `--sleep-requests`, `--sleep-interval`, `--max-sleep-interval` | Pauses between requests / videos |
| Naming | `--name-template`, `--layout`, `--chunk-name` | Templates for the video folder, the folders above it and the chunk files |
| Naming | `--separator`, `--case`, `--lecture-prefix`, `--max-title-length` | How a title becomes a name |
| Naming | `--save-rules`, `--show-rules`, `--reset-rules` | Keep, inspect or forget your naming rules |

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
| `season`, `channel` | `--show-name` | Show (folder) name; default: the channel name |
| `season`, `channel` | `--duplicates` | `ask` (default), `skip` or `download` for videos that are already finished elsewhere |
| `season` | `-s`, `--start` / `-e`, `--end` | First / last video number (defaults: 1 / all) |
| `channel` | `--specials` / `--no-specials` | Also download (or leave) the videos that are in no playlist (Season 00); asked if omitted |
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

Bare `sdv history` is the same as `sdv history list`, and accepts the same options. Put flags **after** the sub-command (`sdv history rm 12 -y`).

### Recipes

```bash
sdv get -q audio -t                           # audio only, then paste the URL
sdv get https://… --force                     # re-download something already in history
sdv formats https://…                         # see what is available first
sdv subs https://… -l en -o ~/Subs            # English subtitles only
sdv playlist https://… -s 5 -e 12 -q 480p     # part of a playlist
sdv series https://… --year 2021 --season 2   # Jellyfin layout, season 2
sdv season https://… --duplicates skip       # one playlist as a season of its channel
sdv channel https://youtube.com/@name --specials   # whole channel, uploads in no playlist as Season 00
sdv prepare https://… --course-id L3-Missing -o ~/Study --auto   # subtitles -> study chunks
sdv history list -s error                     # what failed?
sdv history redo 17                           # retry entry 17
sdv history export ~/backup.json              # manual backup
```

### Batch downloads

`sdv batch` reads URLs (one per line) from `data/pending_urls.txt`, or from `--file`. **URLs are consumed**: each one is removed from the file as it starts, so the file always shows what is left, and pressing Ctrl+C stops the batch while keeping the remaining URLs. Quality and folder are chosen once and reused unless you pass `--ask-each`.

## TV-show mode: `sdv season` and `sdv channel`

Both commands download into a layout Jellyfin understands and write the metadata next to the videos. (`sdv series`, the older layout, is unchanged.)

```text
<download folder>/
└── <Channel name>/
    ├── tvshow.nfo                      show name = channel name (created once)
    ├── seasons.json                    playlist id -> season number
    ├── Season 01/
    │   ├── 001 - First video [id].mp4  + .nfo + .info.json
    │   ├── season.nfo                  season name = playlist title
    │   └── poster.jpg  landscape.jpg   playlist thumbnail
    ├── Season 02/
    └── Season 00/                      "Specials": uploads that are in no playlist (optional)
```

Add the download folder to Jellyfin as a **Shows** library.

- **`sdv season URL`** — one playlist becomes one season. A video link that contains `list=` works too. The season number is stable: a playlist keeps its number in `seasons.json` (even if renamed); a new one gets *highest existing season + 1*.
- **`sdv channel URL`** — every playlist of the channel (`youtube.com/@name`, `/channel/ID`, `/c/name`, `/user/name`) becomes a season. The tool lists the plan and asks to confirm. With `--specials`, videos that belong to no playlist go to `Season 00`, numbered by upload date.
- **The channel name** comes from yt-dlp (also for a playlist link). Override it with `--show-name`; if it is unknown you are asked.
- **Duplicates** — a video already *finished* elsewhere in the history (another playlist, season or a single download) is handled by `--duplicates`: `ask` (default; non-interactive runs skip), `skip` or `download`. A video finished inside the *same* playlist is never asked about again, so re-running a season does not repeat questions.
- **History** — each playlist keeps its normal entry (now with `show_name`, `season`, `season_dir`) and a channel run adds one small summary entry (`sdv history` shows it by its channel URL). Both sync to Supabase like everything else.
- A season is `finished` only when every available video arrived; otherwise it is `error` and you can simply run the command again (finished videos are skipped).

## Study notes: `sdv prepare`

`sdv prepare` downloads a video's (or playlist's) **subtitles** and splits them into timestamped text chunks, one folder per video:

```text
<output folder>/<course>/<playlist>/_chunks/<course>-Lec01-<title>/
├── chunk01.txt        "Video: … / Part 1/3 | 00:00 - 10:00 | label" then [mm:ss] text blocks
├── chunk02.txt
└── meta.json          course, playlist, video number, title, url, subtitle type, split mode, chunks
```

- **Where the files go.** The output folder is chosen exactly like a download folder: `-o/--output`, otherwise you are asked (Tab completes your saved folders), otherwise `~/Downloads`. There is no fixed `course_chunk_10` folder any more.
- **Splitting.** Chapters are used when the video has them, otherwise the whole video is one range. A range up to `--max-chunk-min` (20) stays whole; a longer one is cut every `--chunk-min` (10) minutes, and a leftover shorter than `--min-tail-min` (5) joins the previous piece (24 min → 10 + 14).
- **Existing work is protected.** A folder that already has a `meta.json` is skipped (it may hold a manual split) unless you pass `--force`.
- **Auto-generated captions** are used only with `--auto` or after you answer *yes*; manual subtitles always win.

### Naming rules

Every name `sdv prepare` creates comes from a rule you can change. Defaults reproduce the study-assistant convention.

| Rule | Option | Default | Placeholders / values |
|---|---|---|---|
| Video folder (and note) name | `--name-template` | `{course}-Lec{no:02d}-{title}` | `{course}` `{no}` `{title}` `{playlist}` — `{no}` is required |
| Folders above it | `--layout` | `{course}/{playlist}/_chunks` | `{course}` `{playlist}` (relative path, use `/`) |
| Chunk files | `--chunk-name` | `chunk{n:02d}` | `{n}` — `.txt` is added |
| Word separator | `--separator` | `-` | one character, e.g. `_` |
| Letter case | `--case` | `lower` | `lower`, `keep` |
| Leading "Lecture 3:" | `--lecture-prefix` | `strip` | `strip`, `keep` |
| Longest title part | `--max-title-length` | `120` | at least 10 |

```bash
sdv prepare --show-rules                                   # what would be used, with an example path
sdv prepare --name-template '{no:03d}_{course}_{title}' --separator _ --case keep --save-rules
sdv prepare --layout '{playlist}' --chunk-name 'part-{n}'  # one-off, not saved
sdv prepare --reset-rules                                  # back to the defaults
```

- Flags override the saved rules for that run only; `--save-rules` stores the rules of the command line (without a URL it only saves) in `<data>/prepare_rules.json`.
- Rules are validated immediately: an unknown placeholder, a missing `{no}`/`{n}` or a layout like `/abs` or `../x` stops with a clear message. Rendered names can never contain path separators or `..`, so a title cannot write outside its folder.
- `--course-id` only allows letters, digits, spaces, periods, underscores and hyphens, and keeps its capitalisation. An ID without an `L<number>` prefix works but prints a warning, because the note's `layer` field is read from it.

If YouTube answers *"Sign in to confirm you're not a bot"*, run again with `--cookies cookies.txt` or `--cookies-from-browser firefox` (add `--only` to retry just the failed videos).

## Tab completion

Press **Tab** after `sdv` to see what you can type, with a short description of each choice:

```text
$ sdv <Tab>
get         -- Download a single video
formats     -- List the formats a video offers
playlist    -- Download a playlist (or a range of it)
history     -- Browse and manage the download history
...

$ sdv get -q <Tab>
best   -- Best available quality
720p   -- Medium quality (720p), recommended
480p   -- Low quality (480p), saves space
audio  -- Audio only

$ sdv get -o <Tab>          # your saved folders first, then directories
$ sdv history redo <Tab>    # history IDs
```

The scripts are static, so pressing Tab is instant even on a phone — no Python is started. They are generated from the same command definition that builds `--help`, so they can never drift from the real options.

### Install

`./install.sh` already does this. To (re)install completion by itself:

```bash
sdv completion install                 # for the shell you are using
sdv completion install --shell all     # bash + zsh + fish
exec $SHELL                           # or open a new terminal
```

Where things go:

| Shell | Script | Activated by |
|---|---|---|
| Bash | `~/.local/share/bash-completion/completions/sdv` | a marked block in `~/.bashrc` (works with or without the `bash-completion` package) |
| Zsh | `~/.zfunc/_sdv` | a marked block in `~/.zshrc` that adds `~/.zfunc` to `fpath` |
| Fish | `~/.config/fish/completions/sdv.fish` | loaded automatically by Fish |

### Install it by hand

If you prefer not to let the tool edit your startup files:

```bash
# Bash — add to ~/.bashrc
source <(sdv completion bash)

# Zsh — add to ~/.zshrc (after compinit)
source <(sdv completion zsh)

# Fish
sdv completion fish > ~/.config/fish/completions/sdv.fish
```

### Check, update, remove

```bash
sdv doctor                    # reports "installed and up to date", "out of date" or "not installed"
sdv completion install        # run again after updating ScriptDownloader
sdv completion uninstall      # remove it
```

### Troubleshooting completion

| Symptom | Fix |
|---|---|
| Nothing happens on Tab | Open a **new** terminal (or `exec $SHELL`). Then `sdv doctor`. |
| Completion works but is missing new options | It is out of date: `sdv completion install`. |
| Descriptions are not shown | Bash shows descriptions when there are several candidates; with a single match it just completes it. Zsh and Fish show them in their own menus. |
| `sdv: command not found` | Run `sdv setup`, or add `~/.local/bin` to `PATH`. |
| Zsh: `command not found: compdef` | Add `autoload -Uz compinit && compinit` to `~/.zshrc` before the `sdv` block. |

> Bash completion is covered by automated tests (the real script is run in Bash). The Zsh and Fish scripts are generated from the same definition, but are not exercised by the test suite — if one misbehaves on your machine, please open an issue with your shell version.

## `sdv doctor`

```text
$ sdv doctor
sdv doctor — ScriptDownloader 2.0.0

  ✔ Python — 3.12.3
  ✔ yt-dlp — 2026.x
  ✔ ffmpeg — /usr/bin/ffmpeg
  ✔ History file — 128 entries · …/data/download_history.json
  ! Credentials file — /home/me/.env_sdv is readable by other users (mode 644)
      → Run: chmod 600 /home/me/.env_sdv
  ✔ Supabase — connected, table download_history is readable
  ✔ `sdv` command — /home/me/.local/bin/sdv
  ✔ Tab completion (bash) — installed and up to date

12 ok · 1 warning(s) · 0 problem(s)
```

It checks: Python version, the required packages, `ffmpeg`/`ffprobe`, that the data and download folders are writable, that the history file is valid JSON, the permissions of your credentials file, a **live connection test** to Supabase (skipped with `--offline`), that `sdv` is on `PATH`, and that Tab completion is installed and current.

Statuses: `✔` ok · `!` warning (works, but worth fixing) · `✘` problem. The exit code is `1` only when there is a problem, so it can be used in scripts. `sdv doctor --fix` applies the safe repairs for you (tightens `~/.env_sdv` permissions, reinstalls Tab completion).

`sdv doctor` is deliberately written so that it still runs when a dependency is missing — that is exactly when you need it.

## History and Supabase sync

Every download is recorded with its URL, title, status (`downloading`, `finished`, `error`, `cancelled`, `skipped_private`, `skipped_unavailable`), progress, quality and folder. Playlists are one entry with a per-video list.

- The history lives in `data/download_history.json` and is **always** written locally.
- If Supabase is configured, it is also mirrored there, and merged in both directions at the start of every download or `history` command. Cloud entries win on conflicts; local-only entries are pushed up.
- Progress updates are throttled (at most one push every 1.5 s) and a failed push pauses cloud updates for 30 s, so a flaky connection never slows a download. Final states are always pushed.
- Offline? Nothing breaks — it falls back to the local file and syncs next time. `--offline` forces this.

Set it up once (details in [SUPABASE_SETUP.md](SUPABASE_SETUP.md)):

```bash
cp .env.example ~/.env_sdv && chmod 600 ~/.env_sdv    # then fill in the two values
sdv doctor                                             # confirms the connection
```

Use the **anon public key**, never the `service_role` key, and keep `~/.env_sdv` private.

Safety net for your history:

| Protection | How |
|---|---|
| Atomic writes | Written to a temp file, then swapped in; protected by a file lock |
| Corrupt file | Moved to `download_history.json.corrupt-<time>`, never overwritten |
| Pre-merge backup | `download_history.json.bak` before each cloud merge |
| Manual backup | `sdv history export [FILE]` |

## Configuration and files

| Item | Location |
|---|---|
| Credentials | `~/.env_sdv` (`SUPABASE_URL`, `SUPABASE_KEY`) — wins over exported environment variables |
| Data folder | `<project>/data` when run from a checkout (so existing history keeps working), otherwise `~/.local/share/scriptdownloader`. Override with `SDV_DATA_DIR`. |
| History | `<data>/download_history.json` |
| Saved folders | `<data>/locations.txt` (the 12 most recent; used for Tab completion) |
| Batch queue | `<data>/pending_urls.txt` |
| Naming rules for `sdv prepare` | `<data>/prepare_rules.json` (only after `--save-rules`) |
| Default download folder | `~/Downloads` (Termux: pass `-o /sdcard/Download` to use shared storage) |

| Environment variable | Effect |
|---|---|
| `SDV_DATA_DIR` | Move the data folder |
| `SDV_DEBUG=1` | Same as `--debug` |
| `NO_COLOR` | Disable colours |

## Coming from the numbered menu

The menu is still available as `sdv menu`, but every entry now has a command:

| Old menu entry | Command |
|---|---|
| Show Format List | `sdv formats` |
| Quick Download | `sdv get` |
| Download Thumbnails | `sdv get -t` |
| Show Incomplete Downloads | `sdv history` |
| Show Completed Downloads | `sdv history list -s finished` |
| Download Subtitles | `sdv subs` |
| Download by ID | `sdv history redo ID` |
| Delete by ID | `sdv history rm ID` |
| Playlist Download | `sdv playlist` |
| Download TV Series (Jellyfin) | `sdv series` |
| Download by User Agent | `sdv get -A` |
| Download Playlist as Season (Show/Season + NFO) | `sdv season` |
| Download Channel (all playlists, Show/Season + NFO) | `sdv channel` |
| Prepare Subtitle Chunks (new) | `sdv prepare` |
| Load URLs from File → Show formats and download | `sdv batch --ask-each --list-formats` |
| Load URLs from File → Best format | `sdv batch -q best` |
| Load URLs from File → Select format | `sdv batch` |

## Development

```bash
pip install -e ".[dev]"
pytest                    # ~180 tests, no network needed
```

The suite never touches the network: `yt-dlp` and Supabase are replaced by fakes, and the Bash completion script is exercised for real by running it in Bash. If `yt-dlp` / `filelock` are not installed, tiny stand-ins are used, so the tests run anywhere.

```text
scriptdownloader/
├── cli/          command model + spec, parser, completion generators, prompts, doctor, setup, handlers
├── features/     optional, pluggable features: channel/ (season, channel, NFO) and prepare/ (study chunks)
├── downloads/    single, playlist/series, subtitles, batch, yt-dlp options and the download core
├── history/      Supabase client, local+cloud repository, status recording, queries
├── ui/           colours, tables and boxes, pager, classic menus
├── utils/        validators, quality presets, saved folders, file-name rules
├── app.py        composition root (wires everything together, lazily)
└── config.py     settings and file layout
```

**Adding a feature** = a package under `scriptdownloader/features/` that exposes a `FEATURE` (its commands, one handler each, optional classic-menu entries) plus one line in `features/__init__.py`. **Removing** it = delete the package and that line; commands, `--help`, Tab completion and menus follow automatically. See [SYSTEM_DESIGN_FEATURES.md](SYSTEM_DESIGN_FEATURES.md).

To add or change an option of a core command, edit **only** `scriptdownloader/cli/spec.py` (a feature's options live in its own `spec.py`): the parser, `--help`, Tab completion and the `sdv doctor` staleness check all follow. A test fails if the README does not mention a command or option, so the docs stay honest.

For the architecture, data model, design decisions and known limitations, read [SYSTEM_DESIGN.md](SYSTEM_DESIGN.md); for the feature system and the channel / prepare features, [SYSTEM_DESIGN_FEATURES.md](SYSTEM_DESIGN_FEATURES.md).

## Troubleshooting

| Problem | What to do |
|---|---|
| `ffmpeg was not found` | Install it (see Requirements). Without it, formats that need merging fail. |
| `Invalid URL. Must start with http:// or https://` | Quote URLs that contain `&` in your shell: `sdv get 'https://…&t=10'` |
| "Already downloaded … Skipping" | The video id is in your history. `sdv get URL --force` downloads it again. |
| Cloud sync is skipped | `sdv doctor` shows whether the credentials are missing, rejected (401/403) or the table is missing (404). |
| A download keeps failing | Update yt-dlp (`pip install -U yt-dlp` inside the virtualenv); sites change often. Try `-A` for sites that block desktop clients. |
| Weird error | Re-run with `--debug` for the full traceback. |

## License

Released under the [MIT License](LICENSE).

## Acknowledgements

Built on [yt-dlp](https://github.com/yt-dlp/yt-dlp) and [ffmpeg](https://ffmpeg.org). Please download only content you have the right to download.
