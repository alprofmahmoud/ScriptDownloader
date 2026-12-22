# ScriptDownloader — System Design

Version 2.1 · This document explains how the core is built and why. For usage, see [README.md](README.md); for the Supabase table, see [SUPABASE_SETUP.md](SUPABASE_SETUP.md); for the plug-in feature system and the `channel` and `prepare` features, see [SYSTEM_DESIGN_FEATURES.md](SYSTEM_DESIGN_FEATURES.md).

## Contents

1. [Goals and non-goals](#1-goals-and-non-goals)
2. [Context](#2-context)
3. [Architecture](#3-architecture)
4. [CLI design](#4-cli-design)
5. [Tab completion design](#5-tab-completion-design)
6. [Install, setup and doctor](#6-install-setup-and-doctor)
7. [Key flows](#7-key-flows)
8. [Data model](#8-data-model)
9. [History and cloud sync](#9-history-and-cloud-sync)
10. [Error handling and failure modes](#10-error-handling-and-failure-modes)
11. [Security](#11-security)
12. [Clean-code decisions and what changed from v1](#12-clean-code-decisions-and-what-changed-from-v1)
13. [Testing strategy](#13-testing-strategy)
14. [Known limitations and future work](#14-known-limitations-and-future-work)
15. [Decision log](#15-decision-log)

---

## 1. Goals and non-goals

**Goals**

| # | Goal |
|---|---|
| G1 | Keep every capability of v1 (single, playlist, series, batch, subtitles, format list, history, Supabase sync). |
| G2 | Replace the numbered menu with a **command-first** workflow: type the command, choose options with Tab completion, then be asked for the URL. |
| G3 | One-command **install**, a **doctor** that diagnoses the setup, and documented Tab completion for Bash, Zsh and Fish. |
| G4 | **Never lose the user's history** (local file and Supabase). |
| G5 | Clean code: small modules with one responsibility, no import-time side effects, no global mutable state, explicit dependencies, testable without a network. |
| G6 | **No radical changes**: same concepts, same class names where they still make sense, same on-disk and cloud data format. |

**Non-goals**

- Not a GUI or a web service. Not a yt-dlp replacement: all extraction and downloading is delegated to yt-dlp.
- Not a multi-user system: one person, several devices.
- No Windows support (the installer and completion are POSIX-shell based).

## 2. Context

```mermaid
flowchart LR
    user([User]) -- "types sdv ... + Tab" --> shell[Bash / Zsh / Fish]
    shell -- "static completion script" --> user
    shell -- "runs" --> sdv[sdv CLI]
    sdv -- "extract / download" --> ytdlp[yt-dlp]
    ytdlp --> ffmpeg[ffmpeg]
    ytdlp --> sites[(Video sites)]
    sdv <-- "REST: download_history" --> supa[(Supabase)]
    sdv <--> files[(data/: history, locations, queue)]
    sdv -- "pages long lists" --> less[less]
```

Runtime environments: Debian/Ubuntu laptops, **Termux** on Android, **Docker** containers. These drive three constraints that appear throughout the design: slow process start-up (so completion must not start Python), possibly no TTY (so every prompt needs a flag and a non-interactive default), and a flaky network (so the cloud must be optional and never block a download).

## 3. Architecture

### 3.1 Layers

```mermaid
flowchart TB
    subgraph CLI["cli/ — user interface"]
        spec[spec.py<br/>command definitions]
        parser[parser.py]
        completion[completion.py]
        handlers[handlers.py]
        prompts[prompts.py]
        doctor[doctor.py]
        setup[setup.py]
        main[main.py]
    end
    app[app.py — composition root]
    subgraph DL["downloads/ — use-cases"]
        single[single.py]
        playlist[playlist.py]
        subtitles[subtitles.py]
        batch[batch.py]
        choices[choices.py]
        core[core.py]
        options[options.py]
    end
    subgraph HIST["history/ — persistence"]
        status[status_manager.py]
        query[query_manager.py]
        repo[repository.py]
        supa[supabase.py]
    end
    subgraph UI["ui/ — presentation"]
        display[display.py]
        pager[pager.py]
        menus[menus/]
    end
    utils[utils/ — validators, formats, locations, filenames]

    main --> parser --> spec
    main --> handlers --> app
    completion --> spec
    doctor --> setup --> completion
    app --> DL
    app --> HIST
    app --> UI
    DL --> HIST
    DL --> utils
    status --> repo --> supa
    query --> repo
    choices --> utils
```

The rule is **dependencies point downwards**: `cli` knows `app`, `app` wires `downloads` + `history` + `ui`, `downloads` use `history` and `utils`, and nothing below `cli` imports from it except the dependency-free `cli.model` and `cli.args`. The prompt abstraction lives in `scriptdownloader.prompts`, outside `cli`.

### 3.2 Module map

| Module | Responsibility | Was (v1) |
|---|---|---|
| `config.py` | `Settings` dataclass: data folder, credentials, tunables. **No side effects at import.** | `config.py` (created folders at import) |
| `constants.py` | `Status` values (persisted — never rename), user-agent string | string literals everywhere |
| `errors.py` | `ScriptDownloaderError` → `InputError`, `UserCancelled`: messages safe to show as-is | `print` + `return` |
| `app.py` | Composition root. Builds services lazily (`cached_property`) and runs the session start (cloud sync). | each class built its own collaborators |
| `cli/spec.py` | **Single source of truth** for commands, options, descriptions, value kinds | menu text + scattered `input()` |
| `cli/parser.py` | argparse parser generated from the spec | — |
| `cli/completion.py` | Bash/Zsh/Fish script generators from the spec | — |
| `prompts.py` | `Prompter`: ask / choice / int / confirm, Tab completion, non-interactive mode | `Menu` selection boxes, raw `input()` |
| `cli/handlers.py` | Parsed args → `App` calls → exit code | `MenuActions` |
| `cli/doctor.py`, `cli/setup.py` | Health check; launcher + PATH + completion install/uninstall | `install.sh` + `.install_state.json` |
| `downloads/core.py` | `DownloadCore.run(job)`: runs yt-dlp, classifies the outcome, records progress via `ProgressRecorder` | `download_core.py` |
| `downloads/options.py` | Pure builders for yt-dlp options and output templates | `_build_download_options`, `_resolve_outtmpl` |
| `downloads/single.py` | Format list, download, re-download by ID | `single_downloader.py` |
| `downloads/playlist.py` | Playlist and Jellyfin series | `playlist_download.py` |
| `downloads/subtitles.py` | Subtitle-only download | `subtitle_downloader.py` |
| `downloads/batch.py` | `PendingUrlQueue` + `BatchDownloader` | `load_urls_from_file.py` |
| `downloads/choices.py` | `ChoiceResolver`: fills in missing quality/folder | duplicated in each downloader |
| `history/supabase.py` | REST client; never raises; back-off after failure | inside `status_manager.py` |
| `history/repository.py` | Local JSON + cloud mirror; atomic writes; backup; sync | `HistoryReader` |
| `history/status_manager.py` | Record progress per video/playlist | `StatusManager` |
| `history/query_manager.py` | Read-side queries, delete | `QueryManager` |
| `ui/display.py`, `ui/pager.py`, `ui/colors.py` | Boxes, table, pager, ANSI helpers | `display_query.py`, `utils/pager.py` |
| `ui/menus/` | The classic menus, now built on `App` (`sdv menu`); the "Other Options" menu also lists the features' entries | `menus/` |
| `cli/model.py`, `cli/args.py` | Command-description vocabulary; argument → object helpers (split out to keep features free of import cycles) | — |
| `features/` | Optional, pluggable capabilities: `channel/` (`sdv season`, `sdv channel`, NFO files) and `prepare/` (`sdv prepare`) — see [SYSTEM_DESIGN_FEATURES.md](SYSTEM_DESIGN_FEATURES.md) | `channel_download.py`, `nfo_writer.py`, `utils/series_utils.py` (merged branch) and the standalone `yt_prepare` |
| `downloads/ranges.py` | The playlist range prompt shared by `sdv playlist`, `sdv series` and `sdv season` | duplicated prompts |
| `utils/*` | URL validation, quality presets, saved folders, file-name characters | `utils/*` |

### 3.3 Composition and dependency injection

`App` is the only place that knows how the pieces fit together. Every service receives its collaborators through its constructor (`DownloadCore(status)`, `SingleDownloader(core, resolver, queries, display, prompter)`, …), so tests substitute fakes without monkey-patching globals. Services are `cached_property`s: `sdv history list` never constructs a downloader, and `sdv doctor` / `sdv completion` don't even import yt-dlp.

### 3.4 Value objects

Data that travels between layers is a small frozen dataclass instead of loose argument lists:

| Type | Meaning |
|---|---|
| `DownloadPreferences` | What the user asked for; `None` = "ask me" |
| `DownloadChoices` | Preferences after every missing value was resolved |
| `DownloadJob` | One yt-dlp invocation (options, location, whether to record history) |
| `ProgressUpdate`, `PlaylistContext` | One status change; `None` fields mean *keep the stored value* |

## 4. CLI design

### 4.1 Grammar

```text
sdv <command> [options] [URL]
sdv history <list|redo|rm|sync|export> [options] [ID|FILE]
```

Core commands: `sdv get`, `sdv formats`, `sdv subs`, `sdv playlist`, `sdv series`, `sdv batch`, `sdv history`, `sdv menu`, `sdv doctor`, `sdv setup`, `sdv completion`, plus a hidden `sdv __complete` used by the completion scripts. Features add their own: `sdv season`, `sdv channel` and `sdv prepare` (spec: `COMMANDS = CORE_COMMANDS + feature_commands()`).

The URL is a **trailing, optional positional**. This is what makes the requested workflow natural: you type the command, pick options (with Tab), press Enter, and *then* the tool asks for the URL.

### 4.2 One definition, many consumers

`cli/spec.py` describes the whole interface as data (`Command`, `Option`, `Positional`). Three things are generated from it:

```mermaid
flowchart LR
    spec[spec.py] --> parser[argparse parser<br/>--help text, validation]
    spec --> comp[bash / zsh / fish<br/>completion scripts]
    spec --> hash[spec fingerprint<br/>→ doctor staleness check]
```

Adding an option is a one-place change and it is impossible for `--help`, validation and Tab completion to disagree. A test additionally fails if `README.md` does not mention a command or long option.

### 4.3 Prompt policy: flag → prompt → default

```mermaid
flowchart TD
    a{Flag given?} -- yes --> use[Use it]
    a -- no --> b{Interactive?<br/>TTY and not --yes}
    b -- yes --> ask[Prompt, default in brackets,<br/>Tab completion]
    b -- no --> c{Has default?}
    c -- yes --> dflt[Use the default]
    c -- no --> err[InputError: value required]
```

`Prompter(interactive=False)` is the single switch; no other code checks `isatty()`. Consequences: scripts, cron and Docker never hang on a question, and tests drive prompts with a scripted `input_fn`.

The numbered selection boxes were replaced by prompts such as `Quality [720p]:` with Tab completion and unique-prefix matching (`au` → `audio`). The numbered menus survive only as `sdv menu`, for navigation.

### 4.4 Exit codes and error handling

| Code | Meaning |
|---|---|
| 0 | Success |
| 1 | Failure (download failed, user error, doctor found a problem) |
| 2 | Command-line syntax error (argparse) |
| 130 | Interrupted (Ctrl+C) or input closed |

Expected problems are `ScriptDownloaderError`s: printed as `❌ message`, no traceback. Anything else prints a one-line message and the hint to re-run with `--debug` / `SDV_DEBUG=1`.

## 5. Tab completion design

### 5.1 Requirements

- **Instant** on a phone: pressing Tab must not start Python.
- Show a **description** next to each candidate.
- Complete **values** (quality presets, history statuses, saved folders, IDs), not just option names.
- **Self-diagnosing** when it goes stale after an update.
- Work **without** the `bash-completion` package (absent in Termux and minimal Docker images).

### 5.2 Static scripts, generated from the spec

`sdv completion bash|zsh|fish` prints a script that contains the whole command tree as `case` tables. At Tab time the script only walks `COMP_WORDS` in shell code.

Bash algorithm:

```mermaid
flowchart TD
    start[Tab pressed] --> walk["Walk words before the cursor:<br/>skip option values, follow sub-commands<br/>→ command path, positional index"]
    walk --> v{Previous word is an<br/>option that takes a value?}
    v -- yes --> vals[Complete the value by its kind:<br/>choices / folder / file / history id]
    v -- no --> o{Current word starts with '-'?}
    o -- yes --> opts[Complete option names for this path]
    o -- no --> s{Path has sub-commands?}
    s -- yes --> subs[Complete sub-command names]
    s -- no --> pos[Complete the positional by kind]
    vals --> dec
    opts --> dec
    subs --> dec
    pos --> dec[If 2..40 candidates: append '-- description']
```

Value kinds (`choice`, `dir`, `location`, `file`, `id`, `text`, …) are declared once in the spec and mapped to a completion action per shell.

**Descriptions in Bash.** Bash has no native description support, so when several candidates remain each is padded and suffixed with `-- description` (the technique used by Cobra). With a single candidate the description is dropped, so what gets inserted is always clean. Descriptions are truncated to `$COLUMNS`, and sets larger than 40 items (directory listings) are not decorated, to avoid a subshell per item.

**Dynamic values.** Saved folders are read straight from `locations.txt` in shell code (path embedded at generation time). History IDs call `sdv __complete ids`, which reads the local JSON only — the sole case where Python starts, and only when the user asks for an ID.

### 5.3 Staleness detection

Every script starts with `# sdv-completion-spec: <12-hex hash>`, a hash of the command definitions. `sdv doctor` compares it with the current hash and reports **installed but out of date**; `sdv doctor --fix` or `sdv completion install` regenerates it.

### 5.4 Installation per shell

| Shell | Script | Activation |
|---|---|---|
| Bash | `~/.local/share/bash-completion/completions/sdv` | `~/.bashrc` block that sources it. Self-contained: needs no `bash-completion` package (and is also picked up lazily if that package exists). |
| Zsh | `~/.zfunc/_sdv` | `~/.zshrc` block: `fpath+=~/.zfunc`, then `compdef` if `compinit` already ran, else `compinit` |
| Fish | `~/.config/fish/completions/sdv.fish` | Auto-loaded by Fish; nothing to edit |

Startup-file edits are wrapped in `# >>> sdv (name) >>>` / `# <<< sdv (name) <<<` markers, so they are **idempotent** (re-running replaces the block) and **reversible** (`sdv setup --uninstall` removes exactly those lines). The user can opt out with `--no-modify-rc` and use `source <(sdv completion bash)` instead.

## 6. Install, setup and doctor

### 6.1 Installation pipeline

```mermaid
flowchart LR
    i["./install.sh"] --> venv["python -m venv .venv"]
    venv --> pip["pip install -e ."]
    pip --> setup["sdv setup"]
    setup --> link["symlink ~/.local/bin/sdv<br/>(Termux: $PREFIX/bin)"]
    setup --> path["PATH block in rc file<br/>(only if not already on PATH)"]
    setup --> comp["completion script + rc block"]
    comp --> doc["sdv doctor --offline"]
```

Design points:

- **Editable install.** The user edits the source and wants changes live.
- **The Python code does the setup**, not Bash (`sdv setup`). It is testable with a temporary `$HOME`, shared by `install.sh`, the manual route and `sdv doctor --fix`, and avoids two implementations of "edit an rc file".
- **Never clobber**: if `~/.local/bin/sdv` exists and is a real file, the link step stops with a message instead of replacing it.
- **Uninstall** removes the link, completion, rc blocks and the virtualenv — never `data/` or downloads.

### 6.2 Doctor

`sdv doctor` runs independent checks, each producing `ok | warn | fail` with a detail line and a hint:

| Check | Fails when | Notes |
|---|---|---|
| Python | < 3.9 | |
| Packages | a dependency is not importable | uses `find_spec`, so it works when imports would fail |
| ffmpeg / ffprobe | missing → warning | explains what breaks |
| Data folder | not writable | write probe |
| History file | not valid JSON | reports entry count when valid |
| Download folder | exists but not writable | |
| Credentials file | warns if group/world readable | **fixable** (`chmod 600`) |
| Supabase | key rejected / table missing / unreachable | live request; classifies 401/403, 404, network error; skipped with `--offline` |
| `sdv` on PATH | warning | |
| Completion | warns if missing, stale or not loaded by the rc file | **fixable** (regenerate) |

Doctor is intentionally the *lightest* command: `cli/main.py` imports it on demand, before any heavy module, so a broken dependency can't prevent the diagnosis. Warnings never change the exit status; only failures do.

## 7. Key flows

### 7.1 `sdv get`

```mermaid
sequenceDiagram
    actor U as User
    participant H as handlers.py
    participant A as App
    participant S as SingleDownloader
    participant C as DownloadCore
    participant Y as yt-dlp
    participant R as HistoryRepository

    U->>H: sdv get -q 720p
    H->>A: begin_session()
    A->>R: sync_with_cloud()
    H->>S: download(url=None, prefs)
    S->>U: prompt "Enter URL"
    U-->>S: https://…
    S->>R: query by URL → status box
    S->>C: probe_video_info(url)
    C->>Y: extract_info(download=False)
    S->>R: find_by_video_id(id) → skip if already downloaded
    S->>U: prompt folder (only what the flags did not answer)
    S->>C: run(DownloadJob)
    C->>Y: process_ie_result / download
    loop progress events
        Y-->>C: hook(status, percent)
        C->>R: update status (local write, throttled cloud push)
    end
    C-->>S: final status
```

Notes: the metadata extracted by the probe is **reused** by the download (`process_ie_result`), so the page is parsed once; if that cached info has gone stale, it falls back to a fresh `download()`.

### 7.2 Outcome classification

`DownloadCore.run` returns one `Status` value and records it:

| Event | Outcome |
|---|---|
| Normal completion with a `finished` event | `finished` |
| yt-dlp finishes without raising but never emitted `finished` (it runs with `ignoreerrors`) | `error` |
| `DownloadError` / `ExtractorError` containing "Private video" | `skipped_private` |
| … containing "Video unavailable" | `skipped_unavailable` |
| Any other yt-dlp or unexpected error | `error` |
| Ctrl+C | `cancelled` (batch stops, remaining URLs stay queued) |

Read-only jobs (`sdv formats`) have `track_history=False` and never write to the history.

### 7.3 Status state machine (per video)

```mermaid
stateDiagram-v2
    [*] --> downloading: first progress event
    downloading --> downloading: progress
    downloading --> finished
    downloading --> error
    downloading --> cancelled
    [*] --> error: failed before any progress
    [*] --> skipped_private
    [*] --> skipped_unavailable
    error --> downloading: sdv history redo / retry
    cancelled --> downloading: sdv history redo / retry
    finished --> [*]
```

A playlist's status is derived from its videos: all `finished` → `finished`; any `downloading` → `downloading`; else any `error` → `error`; else `queued`. "Incomplete" in the UI means `error` or `downloading`.

### 7.4 Batch

`PendingUrlQueue` is a text file used as a **consumable queue**: `pop()` removes the first URL (via temp file + rename) and returns it with the count before removal. Quality/folder are resolved once up-front (before consuming anything, so cancelling a prompt loses no URL), unless `--ask-each`. A cancelled download stops the loop.

## 8. Data model

### 8.1 History entry (unchanged from v1)

Single video:

```json
{
  "id": 17,
  "url": "https://…",
  "video_id": "dQw4w9WgXcQ",
  "status": "finished",
  "location": "/home/me/Videos",
  "percent_str": "100%",
  "format_id": "137+140",
  "video_title": "…"
}
```

Playlist:

```json
{
  "id": 18,
  "playlist_url": "https://…",
  "playlist_title": "…",
  "total_videos": 12,
  "playlist_count": 12,
  "percent_playlist": null,
  "status": "downloading",
  "videos": [
    {"url": "https://…", "video_id": "…", "video_title": "…", "status": "finished",
     "percent_str": "100%", "format_id": "…", "location": "…", "playlist_index": 1}
  ]
}
```

The data format was deliberately **not** changed (G6): existing `download_history.json` files and Supabase rows keep working with no migration.

### 8.2 Supabase

```text
download_history ( id integer PK, payload jsonb, updated_at timestamptz )
```

The row's `payload` is exactly the entry above. Operations (all via PostgREST): `GET ?select=id,payload&order=id.asc`, `POST ?on_conflict=id` with `Prefer: resolution=merge-duplicates` (upsert), `DELETE ?id=eq.N`.

### 8.3 Files

| File | Content | Written by |
|---|---|---|
| `download_history.json` | list of entries | `HistoryRepository` (atomic, locked) |
| `download_history.json.bak` | copy before each cloud merge | `HistoryRepository` |
| `download_history.json.corrupt-<ts>` | quarantined unreadable file | `HistoryRepository` |
| `locations.txt` | recent download folders, oldest first (max 12) | `LocationsManager` |
| `pending_urls.txt` | batch queue | user; consumed by `PendingUrlQueue` |
| `~/.env_sdv` | `SUPABASE_URL`, `SUPABASE_KEY` | user |

## 9. History and cloud sync

```mermaid
flowchart LR
    hook[progress hook] --> sm[StatusManager]
    sm -->|every event| local[(local JSON<br/>atomic write)]
    sm -->|"throttled 1.5 s for 'downloading'<br/>immediate for terminal states"| cloud[(Supabase)]
    start[session start] --> sync["sync_with_cloud:<br/>backup → merge (cloud wins on id) → push local-only"]
```

- **Local is always written** so the tool works offline and the history survives cloud problems.
- **Read path.** Per-tick reads (`update_status_by_url`) and the duplicate check read the **local** file; listing/lookups for the user read the cloud **merged with the local file** (the cloud wins on id conflicts, so entries not yet pushed are never dropped), and the local file alone when offline. The cloud is read in pages of 1000 rows. A local file that cannot be read raises `HistoryError` instead of counting as empty. A session-start sync keeps them consistent.
- **Backpressure.** `downloading` pushes are limited to one per 1.5 s per item. After any failed push, non-essential pushes pause for 30 s so a dead connection costs one timeout, not one per progress tick. Terminal states and creations always try.
- **Merge rule.** Cloud wins on id conflict (it is the shared copy); local-only entries are pushed. A `.bak` is taken first.
- **Delete** removes locally *and* remotely; otherwise the row would be resurrected by the next cloud read.
- **Corruption.** An unreadable local file is renamed aside, never replaced by an empty list — the most dangerous failure mode of the original design, since the next write would have destroyed the history.

## 10. Error handling and failure modes

| Failure | Behaviour |
|---|---|
| No Supabase credentials | One notice per run; local history only |
| Supabase unreachable / 5xx | Message; local write succeeds; syncs next run; pushes back off for 30 s |
| Supabase 401/403/404 | Same as above at runtime; `sdv doctor` names the cause (bad key, missing table) |
| Local history corrupt | Moved aside with timestamp, run continues with an empty list, warning printed |
| Disk write error | Message; download continues |
| Probe fails (extractor error) | Warning; download proceeds without duplicate check |
| Cached video info stale | Falls back to a fresh `download()` |
| Invalid URL given as argument | `InputError` → `❌ …`, exit 1 |
| Missing value, non-interactive | `InputError` naming what is required, exit 1 |
| Ctrl+C during a download | Recorded as `cancelled`; batch stops with the rest of the queue intact |
| Ctrl+C at a prompt / EOF | Exit 130, nothing consumed |
| ffmpeg missing | Warning at start, pointing to install commands and `sdv doctor` |
| Terminal without `readline` | Prompts work, without Tab completion |
| Not a TTY / `NO_COLOR` | No colours, no pager |

## 11. Security

- **Credentials** live in `~/.env_sdv`, outside the project (can't be committed by accident); `.gitignore` also excludes `.env*` and `data/`. `sdv doctor` warns when the file is readable by other users and `--fix` applies `chmod 600`.
- The Supabase **anon** key is used. The table has no Row Level Security (as in the setup guide): anyone holding the URL + anon key can read and write it. This is acceptable for a personal tool but is stated in the setup guide; do not share the file. Enabling RLS requires adding policies that match how the tool authenticates.
- **No `shell=True`**; the only subprocess is `less` with a fixed argument list. Output templates built from remote data (titles, uploader, folder names) have `%` escaped so they cannot inject yt-dlp template fields.
- **Shell startup files** are only modified inside marked blocks, with opt-out flags, and the change is reversible.
- Generated completion scripts sanitise descriptions (quotes, `$`, backticks, backslashes) so spec text can't break out of the shell quoting.
- Network timeouts are short and bounded (4 s) so a slow endpoint can't hang a download hook.

## 12. Clean-code decisions and what changed from v1

### 12.1 Principles applied

| Principle | How |
|---|---|
| Single responsibility | `status_manager.py` used to hold the REST client, the repository, status recording *and* module globals; now four modules. `DisplayQuery` no longer queries; handlers no longer format. |
| No import-time side effects | v1 created folders in `config.py`, loaded `.env` and read variables at import, and checked dependencies at the top of `main_sd.py`. Now `Settings.load()` / `ensure_dirs()` are explicit calls. |
| No global mutable state | Cloud-notice flag and push-throttle dictionary were module globals; now instance state. |
| Explicit dependencies | Constructors receive collaborators; the `App` composition root wires them. |
| Composition over inheritance | `StatusManager` and `QueryManager` *had* `HistoryReader` as a base class ("is-a reader" was false); they now *use* a `HistoryRepository`. |
| Don't repeat yourself | URL validation (5 copies), playlist range prompt (2), playlist info fetch (2), three identical `except` bodies, duplicated progress update, duplicated ANSI regexes — each now exists once. |
| Public API for public use | Callers used `_is_valid_url_format`, `_generate_id`, `_build_download_options`; they are now public functions with those names removed from the underscore namespace. |
| Types and docstrings | Type hints throughout; docstrings state *why*, not *what*. |
| Magic strings → constants | `Status` class; template/rule tables in `options.py`. |
| Dead code removed | Unused attributes, unused methods (`MenuActions.exit_program`, `go_to_load_from_file`), unused `formats.txt` path, unused imports, the `extra_info` parameter, `stored_location` parameter. |
| Language | One language (English) for code, comments and messages. |
| Tell, don't ask | The `if/elif` chain in `MenuManager` became dispatch on the result prefix; `Menu` actions are plain callables. |

### 12.2 Behaviour changes (all deliberate)

Fixes to evident bugs in v1:

| # | v1 behaviour | v2 |
|---|---|---|
| 1 | **Playlists were never placed in a `<playlist title>` folder.** The code did `outtmpl.replace('/%(title)s.%(ext)s', …)`, but the default template had since changed to `%(title,uploader)s _ %(id)s.%(ext)s`, so the replace silently matched nothing. | Playlists really go into `<folder>/<playlist title>/`. (Existing playlist files that were saved flat are untouched.) |
| 2 | An `ExtractorError` for a private/unavailable video set `skipped_*` and then **unconditionally overwrote it with `error`**. | Single classification function; `skipped_*` is kept. |
| 3 | `sdv formats` (list formats) went through the download path, so a failure created a **phantom `error` entry** in the history. | Read-only jobs never touch the history. |
| 4 | Error/cancel updates reset `percent_str` to `0%` and `format_id`/`video_title` to `None`, **erasing known data**. | `None` means "keep"; only provided fields change. |
| 5 | Saved folders typed as `~/x` were stored literally, and relative ones were interpreted against the wrong base. | Paths are normalised (`~` expanded, relative → under `~/Downloads`) and stored absolute. |
| 6 | Status boxes had a right border one column short in three of four variants. | One renderer; borders align (tested). |
| 7 | URL/location truncation sliced `text[7:…]`, dropping the first 7 characters regardless of content. | Scheme/`www.` stripped for URLs; tail shown for paths. |
| 8 | `history` file was written non-atomically; an unreadable file was treated as empty and then overwritten on the next write. | Atomic write; unreadable file quarantined. |
| 9 | Ctrl+C in a batch skipped to the **next** URL, after already removing the interrupted one from the queue. | Ctrl+C stops the batch; remaining URLs stay queued. Choices are resolved before the first URL is consumed. |
| 10 | Every progress tick on a bad connection waited for a network timeout and printed an error. | 30 s back-off after a failed push. |
| 11 | "Download by ID" on a playlist entry ran with `url=None`. | Clear message pointing to `sdv playlist <url>`. |
| 12 | `%` in a folder or series name broke yt-dlp's output template. | Escaped. |

Intentional product changes:

| Change | Reason |
|---|---|
| Numbered menu → commands + flags + Tab completion; menu kept as `sdv menu` | The request (G2) |
| Saved-locations list drops the **oldest** entry past 12 | v1 cleared the whole list ("Resetting…") |
| `--force`, `--thumbnail`, `--mobile-ua`, `--user-agent` work on single, playlist and batch | Options were tied to specific menu entries |
| Cloud sync is skipped for commands that don't use history (`formats`, `subs`) and by `--offline` | Avoid up-to-4 s blocking on a slow connection |
| `.install_state.json` first-run dependency marker removed | Dependencies are installed by pip; `sdv doctor` replaces the check |
| `migrate_history.py` (referenced by the old setup guide, absent from the archive) is not needed | `sdv history sync` merges and uploads local-only entries |

### 12.3 What was deliberately *not* changed

- Names of the main concepts (`StatusManager`, `QueryManager`, `DisplayQuery`, `FormatsManager`, `LocationsManager`, `DownloadCore`, …) and the classic menus (`sdv menu`).
- The JSON history format and the Supabase schema.
- yt-dlp options (format selectors, title clean-up rules, Jellyfin naming, thumbnail post-processors).
- The "consume the queue file" semantics of batch mode.
- The `~/.env_sdv` credentials file and its precedence over the process environment.

## 13. Testing strategy

| Layer | Approach |
|---|---|
| Pure logic (options, formats, validators, locations, display) | Direct unit tests |
| History (repository, status, queries) | Real files in a temp dir; the HTTP session is a fake (`FakeSession`) — covers merge, throttling, back-off, atomicity, corruption |
| Download core | `yt_dlp.YoutubeDL` replaced by a scripted fake that fires progress hooks and raises errors — covers outcome classification, stale cache fallback, playlist routing |
| Batch / playlist | Stub resolver/core; asserts on ordering, consumption, cancel behaviour |
| Parser | Every command in the spec must parse `--help`; flag/positional behaviour; abbreviations rejected |
| **Completion** | The generated Bash script is **executed in real Bash** with simulated `COMP_WORDS`, asserting the candidates for ~15 situations (commands, options, values, nested sub-commands, saved folders, values skipped when finding the command) |
| Setup / doctor | Temp `$HOME`: install twice (idempotent), uninstall (file restored byte-for-byte), launcher link, PATH block, stale-completion detection, `--fix` |
| Docs | A test fails when the README omits a command or long option |

The suite needs no network and no yt-dlp (small stand-ins are injected when the packages are absent).

**What the automated tests do not cover:** real downloads against real sites, real Supabase, and the Zsh/Fish completion scripts (they are generated from the same data as the Bash one, but are not executed in CI). Those are covered by `sdv doctor` at runtime and manual use.

## 14. Known limitations and future work

| # | Limitation | Impact | Possible direction |
|---|---|---|---|
| 1 | **IDs are sequential** (`max+1`). Two devices creating entries while offline can produce the same id; on merge the cloud copy wins. | Rare loss of one local entry (the `.bak` keeps it) | Use UUIDs, or key rows by URL/video id; needs a schema migration |
| 2 | The read-modify-write of the history file is not atomic across **processes**: the lock covers each write, not the read before it. Two `sdv` processes updating at the same instant can overwrite one another's change. | Rare; only with parallel downloads in separate terminals | Hold the lock for the whole update, or move to SQLite |
| 3 | The whole JSON file is rewritten on every progress tick. | Fine for thousands of entries; wasteful for very large histories | Debounce local writes of `downloading` ticks like the cloud pushes |
| 4 | The "file already exists" check predicts the name from the *raw* title, but a post-processor cleans the title before the file is written. | The check can miss a collision | Apply the same cleaning in Python before predicting |
| 5 | Batch mode removes a URL from the queue *before* downloading it. | A hard crash mid-download loses that line (history still has the entry if a progress event arrived) | Move to a `failed_urls.txt` / pop-on-success model |
| 6 | "Re-download by ID" reuses the stored raw `format_id`, which is not stable on all sites. | May fail on e.g. TikTok/Facebook | Store the preset alongside the raw id |
| 7 | Duplicate detection is by video id from the **local** file; batch mode does not check it (as in v1). | Duplicates possible in batch | Add the check to batch |
| 8 | Zsh/Fish scripts are not executed by tests. | Possible shell-specific quirks | Add CI jobs with those shells installed |
| 9 | No Windows support. | — | Would need a PowerShell completer and installer |
| 10 | Supabase table has no RLS. | See [Security](#11-security) | Policies + a per-user auth flow |
| 11 | `sdv doctor` can't verify a download end-to-end (needs a real URL). | — | Optional `--probe URL` that runs an extract-only check |

## 15. Decision log

| Decision | Alternatives | Why |
|---|---|---|
| Declarative command spec driving parser + completion | Hand-written argparse plus separate completion scripts; `argcomplete` | One source of truth; no runtime dependency; static scripts are fast. `argcomplete` would start Python on every Tab and add a dependency. |
| Static completion scripts | Dynamic (`sdv __complete …` on every Tab) | Start-up cost on Termux; only IDs need dynamic data |
| Description decoration with `-- text` in Bash | Plain candidates | The request asked for described options; this is the standard workaround for Bash |
| Spec fingerprint stamped in the script | Version number | Changes exactly when completion-relevant data changes; no manual bumping |
| Flag → prompt → default | Always prompt (v1) / never prompt | Keeps v1's guided behaviour, enables scripting |
| Keep menus as `sdv menu` | Remove | G6 (no radical change); cheap now that menus sit on the same services |
| Package + editable install | Flat scripts run from the project folder | Needed for a real `sdv` command; flat top-level modules named `config`/`utils` are collision-prone. `main_sd.py` stays as a shim. |
| `sdv setup` in Python, `install.sh` thin | All in Bash | Testable, reusable by doctor, one implementation of rc-file editing |
| Marked blocks in rc files | Append lines | Idempotent and reversible |
| Keep JSON history + Supabase `payload` | New relational schema | G4/G6: zero-migration for existing data |
| Local write always, cloud best-effort | Cloud-only | Offline and Termux use, resilience |
| `requests` over `supabase-py` | SDK | Four REST calls; avoids a heavy dependency that v1's setup guide had already moved away from |
| Throttle + back-off in the client/manager | Retry queue | Simplest thing that keeps downloads fast; final states are always retried on next sync |
| Features as data objects in a registry (`FEATURES`) | Auto-discovery; hard-coding commands in the core | Adding/removing a capability is one package + one line; details in [SYSTEM_DESIGN_FEATURES.md](SYSTEM_DESIGN_FEATURES.md) |
| Command renamed `sd` → `sdv` | Keep `sd` | `sd` is also a popular find-and-replace tool; `sdv` matches `~/.env_sdv` and the project's own abbreviation |
