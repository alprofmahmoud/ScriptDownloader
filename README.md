# ScriptDownloader 🎬

A menu-driven Python CLI on top of [`yt-dlp`](https://github.com/yt-dlp/yt-dlp) for downloading videos
(YouTube, TikTok, Facebook Reels, and any other site yt-dlp supports) with a **persistent download history**
that syncs across devices through **Supabase**, and a **"TV show" mode** that turns playlists and whole
channels into a Jellyfin-ready library (`Show/Season NN`, with NFO metadata and artwork).

Built and used mainly on Termux (Android), also runs on Linux, macOS and Windows.

---

## Table of contents

1. [Features](#features)
2. [Requirements](#requirements)
3. [Installation](#installation)
4. [Cloud sync (Supabase)](#cloud-sync-supabase)
5. [Using the tool](#using-the-tool)
6. [TV show mode: playlist as a season / whole channel](#tv-show-mode-playlist-as-a-season--whole-channel)
7. [Duplicate protection](#duplicate-protection)
8. [Download history](#download-history)
9. [Project structure](#project-structure)
10. [Notes and limitations](#notes-and-limitations)
11. [Troubleshooting](#troubleshooting)
12. [Development workflow](#development-workflow)

---

## Features

- Download single videos, with a quality tier chosen from a menu: **Best**, **720p**, **480p** or **Audio only**
  (or an advanced raw yt-dlp format selector).
- Download playlists with a start/end range.
- **Playlist as a season** and **whole channel** downloads in a Jellyfin layout, with `tvshow.nfo`,
  `season.nfo`, one `.nfo` per episode and season posters (see [TV show mode](#tv-show-mode-playlist-as-a-season--whole-channel)).
- Older Jellyfin option: a playlist as a series folder `Series (Year)/Season NN/... SxxEyy - Title`.
- Download thumbnails and embed them, download subtitles, or download with a custom User-Agent.
- Load many URLs from a text file and download them one by one.
- **Download history** for everything: status, location, quality, title, progress. Query it, resume failed
  downloads by ID, delete entries.
- **Cloud sync** of the history through Supabase (REST, no heavy SDK), with an automatic local fallback when
  offline.
- **Duplicate protection**: the same video is recognised by its video ID even if it is reached through a
  different URL.
- Paged view of completed downloads.

---

## Requirements

- Python 3.8+
- `ffmpeg` (merging video and audio, converting thumbnails)
- Python packages (from `requirements.txt`): `yt-dlp`, `filelock`, `requests`, `python-dotenv`
- Optional: [Deno](https://deno.com) — recent yt-dlp versions use a JavaScript runtime for some YouTube
  formats (see [Troubleshooting](#troubleshooting)).

The dependencies are deliberately **pure Python**: packages that need Rust or native compilation (such as the
official `supabase` SDK or `psycopg2`) do not install on Termux/aarch64.

---

## Installation

```bash
git clone https://github.com/alprofmahmoud/ScriptDownloader.git
cd ScriptDownloader
bash install.sh        # creates ./.venv, installs requirements, writes the install marker
python main_sd.py
```

On Termux install the system packages first:

```bash
pkg install python ffmpeg
```

`install.sh` only installs what is missing and never touches the global Python environment. Without it you can
simply run `pip install -r requirements.txt`.

---

## Cloud sync (Supabase)

Syncing is optional. Without it the tool works exactly the same, using only the local file
`data/download_history.json`.

1. Create the Supabase project and the `download_history` table — step by step in
   [`SUPABASE_SETUP.md`](SUPABASE_SETUP.md).
2. Put the credentials in a fixed file in your **home folder**, `~/.env_sdv`:

   ```
   SUPABASE_URL=https://xxxxx.supabase.co
   SUPABASE_KEY=<anon public key>
   ```

   The path is fixed on purpose so that it never collides with another `.env` on the machine.
3. Run the tool. At startup it prints `Cloud sync: local history is up to date with Supabase.`, or
   `Cloud sync: skipped (offline or not configured)`.

How it behaves:

- The local JSON file is always written (fast backup, works offline). Supabase is the shared source of truth
  across devices; a two-way sync runs once at startup.
- Progress updates (`downloading`) are pushed at most once every 1.5 seconds. Final states
  (`finished`, `error`, `cancelled`, `skipped_*`) are pushed immediately.
- The table has only three columns (`id`, `payload` as JSON, `updated_at`). Every history record lives inside
  `payload`, so adding new fields to a record **never needs a database change**.

---

## Using the tool

```bash
python main_sd.py
```

**Main menu (Individual Options)**

| Key | Action |
|-----|--------|
| 1 | Show the format list of a URL |
| 2 | Quick download (asks quality and location) |
| 3 | Download with the thumbnail embedded |
| 4 | Show incomplete downloads (then opens the *Actions on Query* menu) |
| 5 | Download subtitles |
| 0 | Other options |
| e | Exit |

**Other Options**

| Key | Action |
|-----|--------|
| 1 | Playlist download (start/end range) |
| 2 | Download TV Series (Jellyfin format) — `Series (Year)/Season NN/Series (Year) SxxEyy - Title` |
| 3 | Download by User-Agent |
| 4 | Load URLs from a file |
| 5 | **Download Playlist as Season (Show/Season + NFO)** |
| 6 | **Download Channel (all playlists, Show/Season + NFO)** |
| r / e | Back / Exit |

**Actions on Query**

| Key | Action |
|-----|--------|
| 1 | Completed downloads (paged) |
| 2 | All incomplete downloads (`error` and `downloading`) |
| 3 | Download again by ID |
| 4 | Delete an entry by ID (also removed from Supabase) |

**Load URLs from File** — a text file with one URL per line; each URL is removed from the file after it is
downloaded. Options: show formats and download, best format, or select a format.

Locations: the tool keeps a short list of download folders under `~/Downloads/` and asks which one to use.

---

## TV show mode: playlist as a season / whole channel

Two options in **Other Options** download into a layout that Jellyfin understands, and write the metadata for
it. They are separate from the older option 2 (which stays unchanged).

### Resulting layout

```
<download location>/
└── <Channel name>/
    ├── tvshow.nfo                        show name = channel name (created once)
    ├── seasons.json                      playlist id -> season number
    ├── Season 01/
    │   ├── 001 - First video [id].mp4
    │   ├── 001 - First video [id].nfo
    │   ├── 001 - First video [id].info.json
    │   ├── ...
    │   ├── season.nfo                    season name = playlist title
    │   └── poster.jpg  landscape.jpg     playlist thumbnail
    ├── Season 02/
    └── Season 00/                        "Specials": uploads that are in no playlist (optional)
```

In Jellyfin, add the download location as a **Shows** library.

### Channel name

The channel name is read from yt-dlp automatically, **also when you give a playlist link**, and is used for the
folder and for `tvshow.nfo`. Characters that are not allowed in folder names are removed from the folder name
only; the NFO keeps the real name. If yt-dlp does not know the name, you are asked to type it (empty = cancel).

### Option 5 — Playlist as a season

1. Paste a playlist link (a video link that contains `list=` also works).
2. The channel name and the number of videos are shown. Enter the start and end video number, like the regular
   playlist option.
3. Choose quality and location.
4. The season number is chosen **automatically**:
   - the playlist already has a number in `seasons.json` → it keeps it (even if the playlist is renamed);
   - otherwise it gets *the highest season already in the channel folder + 1*. A channel that has `Season 01`
     gets `Season 02` for its next playlist.

### Option 6 — Whole channel

1. Paste a channel link (`@name`, `/channel/ID`, `/c/name`, `/user/name`; a link to a tab such as `/videos` is fine).
2. The tool reads the channel's playlists tab and every playlist.
3. If some uploads are **in no playlist**, you are asked: *download them into Season 00* or *leave them*.
   Season 00 is Jellyfin's "Specials" season; its episodes are named by upload date and numbered by upload
   date, because their position in the channel changes with every new upload.
4. Quality and location are asked **once** and apply to the whole channel.
5. The plan (`Season NN: playlist title (N videos)`) is printed and you confirm before anything is downloaded.
6. Each playlist is downloaded into its own season, one after another. `Ctrl+C` stops the whole run
   (the remaining playlists are not started); running it again continues where it stopped.

If a playlist cannot be read, it is marked `error` and the others continue. In that case the Season 00 check is
skipped, so that videos of the unreadable playlist are not mistaken for uploads without a playlist.

### Metadata files

`nfo_writer.py` writes, from the `.info.json` files yt-dlp saves next to the videos: one `.nfo` per episode
(title, description, season, episode, air date), `season.nfo`, `tvshow.nfo`, and `landscape.jpg` (a copy of
`poster.jpg` for Jellyfin's 16:9 "Thumb" image).

---

## Duplicate protection

- **Single downloads**: before downloading, the video ID is checked against the history. If it exists the
  download is skipped and the old location is shown.
- **TV show mode** (options 5 and 6): if a video is already *finished* somewhere else in the history (another
  playlist, another season, or a single download), a menu appears for that video:

  ```
  Already downloaded — stored in: <where>
  +---+--------------------------------+
  | \ | Already downloaded: <title>    |
  +---+--------------------------------+
  | 1 | Skip                           |
  | 2 | Download                       |
  +---+--------------------------------+
  ```

  A video that is already finished **inside the same playlist** is never asked about again, so re-running a
  season does not repeat the questions. Videos you skip do not count as missing.

---

## Download history

Every download is a record in `data/download_history.json` (and in Supabase). Statuses:
`queued`, `downloading`, `finished`, `error`, `cancelled`, `skipped_private`, `skipped_unavailable`.

**Single video**

```json
{"id": 12, "url": "https://...", "video_id": "abc", "status": "finished",
 "location": "Videos", "percent_str": "100%", "format_id": "22", "video_title": "..."}
```

**Playlist** (the regular playlist options). One record per playlist with its videos inside:

```json
{"id": 13, "playlist_url": "https://www.youtube.com/playlist?list=PL1", "playlist_title": "...",
 "total_videos": 20, "playlist_count": 20, "status": "finished",
 "videos": [{"url": "...", "video_id": "abc", "video_title": "...", "status": "finished",
             "format_id": "22", "location": "Videos", "playlist_index": 1}]}
```

**Playlist downloaded in TV show mode** — the same record plus optional fields:

```json
{"...": "...", "channel_name": "Limbo0x01", "show_name": "Limbo0x01", "season": 2,
 "season_dir": "/.../Limbo0x01/Season 02", "channel_url": "https://www.youtube.com/@limbo0x01"}
```

**Channel** (option 6) — one summary record. It never contains the videos (those stay in the playlist
records), so it stays small enough to be synced often:

```json
{"id": 14, "entry_type": "channel", "channel_url": "https://www.youtube.com/@limbo0x01",
 "channel_name": "Limbo0x01", "channel_id": "UC...", "status": "finished",
 "total_playlists": 3, "finished_playlists": 3,
 "playlists": [{"playlist_id": "PL1", "playlist_url": "...", "title": "...", "season": 1,
                "total_videos": 12, "status": "finished"}]}
```

The new fields are optional: records created before them keep working unchanged, and nothing in the database
schema changes. A season is `finished` only when every downloadable video of it is finished; private/deleted
placeholders that YouTube lists are not counted. Otherwise it is `error`, and running the same option again
retries only what is missing.

---

## Project structure

```
ScriptDownloader/
├── main_sd.py                # Entry point and menu definitions
├── config.py                 # Paths (data folder, history, locations)
├── download_core.py          # Core download logic and progress hook
├── single_downloader.py      # Single video downloads
├── playlist_download.py      # Playlist and Jellyfin series downloads
├── channel_download.py       # Playlist-as-season and whole-channel downloads
├── nfo_writer.py             # Jellyfin NFO files and season images
├── load_urls_from_file.py    # Batch download from a file
├── subtitle_downloader.py    # Subtitles
├── query_manager.py          # History queries and deletion
├── display_query.py          # Terminal tables
├── install.sh                # venv + dependency installer
├── requirements.txt
├── SUPABASE_SETUP.md         # Supabase setup guide
├── menus/
│   ├── menu.py               # Boxed menu class
│   ├── menu_manager.py       # Menu navigation
│   └── menu_actions.py       # Actions behind the menu keys
├── utils/
│   ├── status_manager.py     # History read/write, Supabase sync
│   ├── series_utils.py       # Names, YouTube URLs, season numbering
│   ├── formats_manager.py    # Quality tiers
│   ├── locations_manager.py  # Download locations
│   ├── pager.py              # Paged output
│   ├── validators.py         # URL validation
│   └── exit_handler.py
└── data/                     # Created on first run (git-ignored)
    ├── download_history.json
    ├── locations.txt, pending_urls.txt
    └── .install_state.json
```

---

## Notes and limitations

- Output format is `mp4` (the existing setting of the tool) in every mode.
- Channel mode reads the **Playlists** and **Videos** tabs. Shorts and live streams that are in no playlist are
  not downloaded unless they also appear in the Videos tab.
- Because yt-dlp is run with `ignoreerrors`, a failing video does not stop a playlist. The tool compares what
  finished with what was expected, so the season is marked `error` instead of silently `finished`.
- Season episode numbers come from the position in the playlist. If the owner removes a video from the start of
  a playlist, positions shift.
- The tool sleeps 1–3 seconds between videos in TV show mode to be gentle with the site on big channels.
- Titles are cleaned before saving: quotes, hashtags, `|` and dashes, and view/reaction counts are removed, and they are cut at 150 characters. This is why file names never contain `-` inside a title.
- File locking protects the history file when two instances run at the same time.

---

## Troubleshooting

| Problem | What to do |
|---------|-----------|
| `ffmpeg was not found` | Install it: `pkg install ffmpeg` (Termux) or your package manager. |
| HTTP 403 / missing formats on YouTube | Update yt-dlp (`pip install -U yt-dlp`, the nightly build if the stable one has regressions) and install Deno. |
| TikTok: *Unable to extract universal data for rehydration* | A known yt-dlp extractor issue: upgrade to the nightly build and/or use cookies from the browser. |
| `SUPABASE_URL / SUPABASE_KEY not found` | Create `~/.env_sdv` (see [Cloud sync](#cloud-sync-supabase)). The tool keeps working locally. |
| Sync prints *Could not push update* | Network or permission problem; the entry is saved locally and is retried automatically on the next run. |
| A TV show season is marked `error` | Some videos failed or were unavailable. Run the same option again; only the missing ones are retried. |
| Ctrl+C feels delayed | The Supabase request in flight must finish (4 seconds at most). |

---

## Development workflow

One git branch per feature or fix, merged into `main` when it is verified. Code comments are in English.

```bash
git checkout -b feature/channel-and-playlist-series-nfo
```
