# ScriptDownloader — System Design: the feature system, `channel` and `prepare`

Version 2.1 · Companion to [SYSTEM_DESIGN.md](SYSTEM_DESIGN.md) (core architecture). This document covers what was added on top of it: the **plug-in feature system**, the ported **TV-show mode** (`sdv season`, `sdv channel`) and the new **study-notes tool** (`sdv prepare`). Usage is in [README.md](README.md).

## Contents

1. [Goals and non-goals](#1-goals-and-non-goals)
2. [What changed in this iteration](#2-what-changed-in-this-iteration)
3. [The feature system](#3-the-feature-system)
4. [Feature: channel](#4-feature-channel-sdv-season-and-sdv-channel)
5. [Feature: prepare](#5-feature-prepare-sdv-prepare)
6. [Changes in the shared layers](#6-changes-in-the-shared-layers)
7. [Compatibility](#7-compatibility)
8. [Testing](#8-testing)
9. [Known limitations](#9-known-limitations)
10. [Decision log](#10-decision-log)

---

## 1. Goals and non-goals

| # | Goal |
|---|---|
| F1 | Rebase the v2 refactor on the merged `main`, keeping its new capabilities (playlist-as-season, whole-channel download, NFO files). |
| F2 | Rename the command to **`sdv`** (script downloader video) everywhere. |
| F3 | Add `sdv prepare` (from the standalone `yt_prepare` tool) as one more option, with **user-defined naming rules**, and write its files to the **same folder the user picks for any download** instead of a fixed `course_chunk_10`. |
| F4 | Make features **easy to add and to delete**: one package + one registry line, no edits to core files. |
| F5 | Keep clean-code rules: small modules, injected dependencies, no import-time side effects, tests without network. |

Non-goals: changing the history format, merging `yt_prepare` into the download history (it produces no downloads), or turning `sdv prepare` into a general subtitle tool.

## 2. What changed in this iteration

| Area | Change |
|---|---|
| Base | The refactor now includes everything the merged branch added: `channel_download.py` → `features/channel/`, `nfo_writer.py` → `features/channel/nfo.py`, `utils/series_utils.py` → `features/channel/series_utils.py`, and the history/core additions they rely on. |
| Name | `sd` → `sdv`: console script, completion functions (`_sdv_*`), rc-file markers, completion fingerprint line, `SDV_DATA_DIR`, `SDV_DEBUG`, export file name. `~/.env_sdv` was already named that way and is unchanged. The package is still `scriptdownloader`, and `python main_sd.py` still works. |
| New code | `features/` (registry + contract), `features/channel/`, `features/prepare/`, `cli/model.py`, `cli/args.py`, `downloads/ranges.py`. |
| Version | 2.0.0 → 2.1.0. |

## 3. The feature system

### 3.1 Contract

A feature is **data**: one `Feature` object that tells the core what it adds.

```python
@dataclass(frozen=True)
class Feature:
    name: str
    summary: str
    commands: Tuple[Command, ...]                 # what the command line gains
    handlers: Mapping[(command, subcommand), Handler]   # what runs for each
    menu_entries: Tuple[MenuEntry, ...] = ()      # optional lines in the classic menus
```

`Feature.__post_init__` checks that handlers and commands match one-to-one, so a mistake fails when the program starts, not when a user runs the command.

```mermaid
flowchart LR
    subgraph feature["features/<name>/ (one package)"]
        spec[spec.py<br/>Command definitions]
        handlers[handlers.py<br/>lazy imports]
        impl[implementation modules]
    end
    reg["features/__init__.py<br/>FEATURES = (...)"]
    spec --> reg
    handlers --> reg
    reg -->|feature_commands| cspec[cli/spec.py<br/>COMMANDS]
    reg -->|feature_handlers| chand[cli/handlers.py<br/>HANDLERS]
    reg -->|feature_menu_entries| menu[ui/menus/builder.py]
    cspec --> parser[parser + --help]
    cspec --> comp[Tab completion + fingerprint]
    handlers -.->|imported on first use| impl
```

Everything downstream of `COMMANDS` is generated, so a new command appears in `--help`, in the Bash/Zsh/Fish completion, in the staleness fingerprint used by `sdv doctor`, and in the argparse validation without further work.

### 3.2 Why it stays light

`sdv doctor`, `sdv setup` and `sdv completion` must work when yt-dlp or requests is broken. The CLI layer therefore only imports each feature's **light** part:

- `spec.py` — describes commands with `cli/model.py` (no yt-dlp import);
- `handlers.py` — its functions import the heavy modules *inside* the function body.

A test starts a subprocess with `yt_dlp`, `requests` and `filelock` made unimportable and imports the whole CLI layer, including both features.

### 3.3 Avoiding import cycles

| Cycle | Solution |
|---|---|
| `cli/spec.py` needs the features' commands; the features' specs need the option building blocks from `cli/spec.py` | The vocabulary (`Command`, `Option`, `Positional`, kinds, shared option groups) moved to **`cli/model.py`**. Features import `cli.model`; `cli.spec` re-exports it, so older imports keep working. |
| `cli/handlers.py` needs the features' handlers; their handlers need `preferences_from_args` from it | `preferences_from_args` (and `namespace_for`) moved to **`cli/args.py`**. |
| The `Feature` type needs `App` | `TYPE_CHECKING`-only import. |

### 3.4 How a feature gets its services

`App` stays feature-agnostic. A feature's handler builds its service from the shared building blocks `App` already exposes (`app.core`, `app.resolver`, `app.queries`, `app.status`, `app.locations`, `app.prompter`, `app.settings`). Removing a feature therefore never requires editing `app.py`.

### 3.5 Add a feature in five steps

```python
# features/hello/__init__.py
from ..base import Feature
from ...cli.model import Command, Positional

def hello(app, args) -> bool:                  # handler: (App, Namespace) -> success
    print(f"Hello {args.name or 'world'}")
    return True

FEATURE = Feature(
    name="hello",
    summary="Says hello",
    commands=(Command("hello", "Say hello", positionals=(Positional("name", "Who", optional=True),)),),
    handlers={("hello", None): hello},
)
```

```python
# features/__init__.py
from . import channel, hello, prepare
FEATURES = (channel.FEATURE, prepare.FEATURE, hello.FEATURE)
```

Then document the command in the README (a test fails if a command or option is missing there). **Remove it** by deleting `features/hello/` and its two lines.

What a feature may *not* do: edit core files. If it needs something the core lacks, the core gains a small, general extension point (as `DownloadJob.entry_extras` and `QueryManager.finished_elsewhere` did for the channel feature) rather than a feature-specific branch.

## 4. Feature: channel (`sdv season` and `sdv channel`)

### 4.1 Modules

| Module | Responsibility |
|---|---|
| `spec.py`, `modes.py` | Commands, options, duplicate-handling values (light) |
| `handlers.py` | Parsed arguments → `ShowOptions` → downloader; menu actions |
| `downloader.py` | `ShowDownloader`: season and channel orchestration |
| `catalog.py` | Reading playlists/channels from YouTube (metadata only); injectable for tests |
| `series_utils.py` | Pure helpers: safe names, URL normalisation, `SeasonStore`, `compress_indices` |
| `nfo.py` | Writes `tvshow.nfo`, `season.nfo` and one `.nfo` per episode from yt-dlp's `.info.json` files |

### 4.2 Flow of `sdv channel`

```mermaid
sequenceDiagram
    actor U as User
    participant D as ShowDownloader
    participant C as catalog (yt-dlp, metadata)
    participant R as ChoiceResolver
    participant K as DownloadCore
    participant H as History

    U->>D: sdv channel [URL] --specials
    D->>C: channel/playlists tab
    loop every playlist
        D->>C: read playlist (ids, titles)
    end
    D->>C: channel/videos tab (only if every playlist was readable)
    Note over D: uploads not in any playlist = Season 00 candidates
    D->>R: quality + download folder (flag or prompt)
    D->>D: SeasonStore: stable season per playlist id
    D->>U: plan, confirm
    loop every season (+ Season 00)
        D->>K: run(DownloadJob(playlist, entry_extras))
        K->>H: per-video progress (with show/season extras)
        D->>D: write NFO files
        D->>H: playlist status (finished / error), channel summary row
    end
    D->>H: channel summary: finished | error | cancelled
```

### 4.3 Decisions that matter

- **Stable seasons.** `<show>/seasons.json` maps playlist id → season number. A new playlist gets *highest existing + 1*, looking at both the file and the `Season NN` folders on disk; Season 00 is never handed out (reserved for specials). If the file is lost it is rebuilt from the playlist-level `.info.json` files.
- **Specials are numbered by upload date**, not by playlist index, because the index of "uploads in no playlist" shifts whenever the channel uploads. Their file names also use the date.
- **An unreadable playlist disables the specials check.** Otherwise its own videos would look like "in no playlist" and be downloaded into Season 00 by mistake.
- **Season status is verified, not assumed.** yt-dlp runs with `ignoreerrors`, so a partly failed playlist does not raise. After the run, the finished ids in the history entry are compared with the ids that were expected (unavailable/private placeholders excluded): any missing → the season is `error`. Re-running skips what is finished.
- **Duplicates** are resolved before the job starts, using one local history read for the whole playlist (`QueryManager.finished_elsewhere`) instead of one read per video. The ids to skip are removed from `playlist_items`, which is compressed (`[1,2,3,5]` → `1-3,5`).
- **The channel entry is a summary** (one small row per playlist), never the videos, so it stays small enough to push to Supabase after every season.
- **Cancel stops the channel**: the interrupted season is recorded as `cancelled` in the channel summary and the remaining seasons are not started.

### 4.4 History entries

Playlist entries keep their shape and gain optional keys (`channel_name`, `channel_url`, `show_name`, `season`, `season_dir`). A whole-channel run adds:

```json
{
  "id": 31, "entry_type": "channel", "channel_url": "https://www.youtube.com/@name",
  "channel_name": "Name", "show_name": "Name", "channel_id": "UC…",
  "status": "downloading", "total_playlists": 3, "finished_playlists": 1,
  "playlists": [{"playlist_id": "PL…", "playlist_url": "…", "title": "…", "season": 1,
                 "total_videos": 12, "status": "finished"}]
}
```

Entries written by older versions simply lack the keys, and the table view shows a channel entry under its channel URL.

### 4.5 Differences from the merged branch's implementation

| Before | Now | Reason |
|---|---|---|
| Boxed 1/2 menus for "Skip / Download", "Start the channel download?", Season 00 | `--duplicates`, `--specials/--no-specials`, and prompts through the shared `Prompter`; unattended runs use safe defaults (skip duplicates, no Season 00, confirm yes) | Same flag → prompt → default policy as every command |
| Start/end always asked, without defaults | `-s/--start`, `-e/--end`; defaults 1 and all (shared `resolve_range`) | Same behaviour as `sdv playlist` |
| Channel name unknown → free `input()` | `--show-name`, otherwise a prompt; an error when non-interactive | Scriptable |
| Folder/season paths used as yt-dlp templates unescaped | `%` escaped | A `%` in a channel name could inject template fields |
| `core.last_retcode`, `core.extra_entry_info`, `core.download_status` mutated between calls | A value-object `DownloadJob.entry_extras`; `run()` returns the outcome; `last_retcode` dropped (it was written but never read) | No state shared between downloads |
| `--thumbnail` implied | Not offered: the season image is saved as `poster.jpg` | Embedding would duplicate the conversion |
| `finished_elsewhere_map` / `get_playlist_entry` on the writer (`StatusManager`) | Read side: `QueryManager` | Reads and writes stay separate |

## 5. Feature: prepare (`sdv prepare`)

`sdv prepare` is the standalone `yt_prepare` tool, kept as one cohesive feature with its own pure core and a thin YouTube client.

### 5.1 Modules

| Module | Responsibility |
|---|---|
| `spec.py`, `handlers.py` | Command definition; arguments → `PrepareConfig`; rule management; menu entry |
| `settings.py` | `PrepareConfig`, `SplitRules`, `NetworkOptions`, `parse_number_set` |
| `naming.py` | Text cleaning and **`NamingRules`** |
| `rules_store.py` | Saves/loads/resets the user's rules (`<data>/prepare_rules.json`) |
| `client.py` | The only module that talks to yt-dlp: listing, video info, VTT download, subtitle choice |
| `subtitles.py` | WebVTT parsing, de-duplicating rolling captions, grouping into timestamped blocks |
| `chunking.py` | Chapters / whole video → labelled time segments |
| `output.py` | Chunk files and `meta.json` |
| `pipeline.py` | Playlist → one folder per video (idempotent, per-video failure isolation) |

### 5.2 Pipeline

```mermaid
flowchart TD
    A[list playlist entries<br/>1 light request] --> B{for each video N}
    B --> C{only/--only?}
    C -- no --> B
    C -- yes --> D{folder already has meta.json<br/>and no --force?}
    D -- yes --> S[skip]
    D -- no --> E[full video info<br/>if the flat entry lacks it]
    E --> F{subtitles?}
    F -- none --> S
    F -- auto only --> G{--auto or user says yes?}
    G -- no --> S
    G -- yes --> H
    F -- manual --> H[download VTT, parse]
    H --> I[segments: chapters or 10-minute cuts]
    I --> J[write chunk files + meta.json]
```

- Re-runs are cheap: the "already prepared" check happens first, using the title from the flat listing, so no extra YouTube request is made.
- A failure of one video is recorded and the loop continues; the command's exit status reports whether any failed.
- Video numbers follow the **position in the playlist**, so `--only 3,5-7` always means the same videos.

### 5.3 Naming rules

All names come from `NamingRules`, a frozen, validated dataclass.

| Rule | Field / flag | Default |
|---|---|---|
| Video folder name | `video` / `--name-template` | `{course}-Lec{no:02d}-{title}` |
| Folders above it | `layout` / `--layout` | `{course}/{playlist}/_chunks` |
| Chunk file | `chunk` / `--chunk-name` | `chunk{n:02d}` |
| Word separator | `separator` / `--separator` | `-` |
| Case | `case` / `--case` | `lower` |
| "Lecture N:" prefix | `lecture_prefix` / `--lecture-prefix` | `strip` |
| Title length | `max_title_length` / `--max-title-length` | `120` |

Design points:

- **Validate at construction.** Templates are parsed with `string.Formatter`; unknown placeholders, a missing `{no}` (video) / `{n}` (chunk), a layout without `{course}`/`{playlist}`, an absolute layout or one containing `..`, a multi-character or alphanumeric separator, and format specs that cannot be applied are rejected with a message that names the rule and lists what is allowed.
- **Names cannot escape.** Every rendered path component goes through `safe_segment` (strips separators, control characters, trailing dots/spaces; `.`/`..`/empty become `untitled`). `{title}` is slugified first, and `--course-id` is validated separately. A hostile title such as `../../etc/passwd` stays inside its folder.
- **Precedence:** built-in defaults < saved rules < command-line flags. `updated()` ignores `None`, which is exactly "flag not given"; that is why the choices are `--case lower|keep` instead of a pair of boolean flags (a boolean could not override a saved value back).
- **Persistence is explicit.** Rules are saved only by `--save-rules`. Without a URL the command just saves/shows and exits, so it never prompts for something it does not need. `--show-rules` prints the effective rules plus a rendered example path; `--reset-rules` deletes the file. A corrupt or invalid saved file is ignored with a warning, never a crash.
- **Re-runs with different rules.** Stale chunk files are found through the old `meta.json` (only plain `*.txt` names inside the folder — never a path) plus the default `chunk*.txt` pattern, so changing `--chunk-name` and using `--force` leaves no orphans.

### 5.4 Output location

The old tool wrote to a fixed `~/course_chunk_10`. Now the handler calls `app.locations.choose(args.output)` — the same function every download uses — so `-o`, the interactive prompt with saved folders and Tab completion, remembering the folder, and the `~/Downloads` default all behave identically. The layout rule is applied *under* that folder.

### 5.5 `meta.json` contract

Unchanged: `course_id, playlist, video_no, title, url, subtitle_type, split, chunks[{file, start, end, label}], spot_check`. The chunk file names come from the rule and are listed in `chunks[].file`, so a consumer never needs to guess them.

### 5.6 Not recorded in the download history

`sdv prepare` downloads subtitles into memory and writes study files; no video is stored. Its idempotence comes from `meta.json`, so it needs neither the history nor Supabase.

## 6. Changes in the shared layers

| Layer | Change | Why |
|---|---|---|
| `history.StatusManager` | `PlaylistContext.extras` + `ENTRY_EXTRA_KEYS`; `update_playlist_fields`, `upsert_channel_entry` | Season/channel records; entries without extras keep their exact old shape (tested) |
| `history.QueryManager` | `get_playlist_entry`, `finished_elsewhere`; channel rows in the status table | Read side of the same feature |
| `downloads.DownloadJob` | `entry_extras` | Job-scoped data instead of mutable state on the core |
| `downloads.ranges` | `resolve_range` extracted from `PlaylistDownloader` | Now used by three commands (DRY) |
| `constants` | `CHANNEL_ENTRY_TYPE` | A persisted value belongs next to the other persisted values |
| `cli.model` / `cli.args` | New modules | Break import cycles (§3.3) |
| `ui.menus.builder` | "Other Options" is built from core entries + `feature_menu_entries("other")`, numbered consecutively (5, 6, 7…) | Features appear in `sdv menu` without editing it |
| `single.redownload` | A playlist/season/channel entry has no single `url`, so `sdv history redo ID` now names the right command (`sdv playlist`, `sdv season` or `sdv channel`) | Was `sdv playlist None` for a channel entry |

## 7. Compatibility

- **History / Supabase:** no schema change; new keys are optional and additive. Old rows and old history files load unchanged. The new `entry_type: "channel"` rows are ordinary `payload` JSON.
- **Data written by the merged branch:** `seasons.json`, `tvshow.nfo`, `Season NN` folders and history entries it produced are read as before (same file names, same key names, same status values).
- **Commands:** nothing was removed. `sdv series` keeps the old Jellyfin layout.
- **Settings:** `prepare_rules.json` is created only on request.

## 8. Testing

| Area | How |
|---|---|
| Plug-in contract | Unique command names; every command has a handler; mismatched `Feature` is rejected; menu numbering; the CLI layer imports with yt-dlp/requests/filelock blocked |
| History additions | Extras stored and preserved; unchanged shape without extras; field update + push; channel upsert; duplicate lookup semantics |
| Channel | Pure helpers; `SeasonStore`; NFO output and XML escaping; the downloader against an in-memory catalog and a fake core that records progress like the real hook — layout, `playlist_items`, template escaping, partial failure, cancel, duplicate modes (non-interactive and scripted answers), specials, unreadable playlist, non-channel URL |
| Prepare | The original unit tests (splitting, VTT, pipeline, manual-split protection) plus: every rule and every validation error, path-escape attempts, stale-chunk cleanup incl. a hostile `meta.json`, rules store (save/load/reset/corrupt), and the command (output folder, saved vs overridden rules, `--only`, errors) |
| Completion | Real Bash: feature commands, option values (`--case`, `--duplicates`), saved folders for `-o` |

**Not covered:** real YouTube extraction (no network in development): the exact yt-dlp options of the season download (`writeinfojson`, `playlist_items`, thumbnail conversion, `windowsfilenames`) were ported unchanged from the merged branch but only exercised against fakes; likewise `YouTubeClient` and cookie handling. Run one small playlist before relying on it for a big channel.

## 9. Known limitations

| # | Limitation | Note |
|---|---|---|
| 1 | Specials (`playlist_items` on the uploads tab) assume the flat listing order equals yt-dlp's extraction order | Same as the merged branch; the ids are verified afterwards, so a mismatch shows up as `error`, not silent loss |
| 2 | Season/channel features are YouTube-specific (URL shapes, channel tabs) | `sdv playlist`/`sdv series` remain generic |
| 3 | A channel with hundreds of playlists reads them one by one before starting | Progress is printed; unavoidable with flat extraction |
| 4 | `sdv prepare` ids chunks by playlist position, so a playlist that is reordered gets different folder numbers | Existing folders are protected by `meta.json`; use `--force` deliberately |
| 5 | `sdv history redo` does not re-run season/channel entries | It prints the right command (`sdv playlist`/`sdv season` for playlists); a channel entry has no single URL |
| 6 | Rules are global (one saved set) | Per-course rule sets would need profile names; flags cover one-off cases |
| 7 | Core limitations of [SYSTEM_DESIGN.md §14](SYSTEM_DESIGN.md#14-known-limitations-and-future-work) still apply (sequential ids, rewrite per progress tick, …) | |

## 10. Decision log

| Decision | Alternatives | Why |
|---|---|---|
| Feature = data object (`Feature`) in a registry | Auto-discovery by scanning packages; entry points; subclassing a base class | Explicit and greppable, one visible line to add/remove, no import magic, trivially testable. Discovery would hide what is enabled and import heavy code at start-up. |
| Features reuse `App`'s public services instead of registering their own on `App` | `App.service(name)` factory registry | `App` stays untouched when a feature is removed; typing stays precise |
| Split `cli/model.py` out of `cli/spec.py` | Late/bottom-of-file imports | Removes the cycle instead of hiding it |
| Handlers import heavy modules lazily | Import at module top | Keeps `sdv doctor` alive when a dependency is broken; enforced by a test |
| Menu entries come from the feature | Hard-code 5/6/7 in the menu builder | Removing a feature must not leave a dead menu line |
| `sdv season` / `sdv channel` as two commands | One `sdv show` with a mode flag | Different inputs (playlist vs channel URL) and options (`--specials`, range); matches the two menu entries |
| `--duplicates ask|skip|download` | Only prompt | Unattended/Termux-cron runs; "ask" degrades to the safe "skip" |
| Tri-state `--case`/`--lecture-prefix` choices | Boolean flags | A flag cannot override a saved value in the opposite direction |
| Validate naming rules eagerly in `__post_init__` | Validate while rendering | One clear failure up front instead of a half-created tree |
| Sanitise every rendered path component | Trust validated templates | Titles are remote data; templates are only half of the input |
| Save rules only on `--save-rules` | Always remember the last rules | Surprise-free: a one-off experiment must not silently change future runs |
| Prepare keeps its own small yt-dlp client | Reuse `DownloadCore` | It extracts metadata/subtitles into memory and records nothing in the download history; `DownloadCore` is built around files and progress hooks |
| Output root = the normal download-folder choice | Keep `--root` | Requested; one concept of "where my files go" |
