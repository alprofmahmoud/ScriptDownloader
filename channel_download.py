"""channel_download.py

Two options that download into a Jellyfin "Show/Season NN" layout and write
the NFO metadata files next to the videos:

    <download folder>/<Channel name>/tvshow.nfo
    <download folder>/<Channel name>/seasons.json
    <download folder>/<Channel name>/Season 01/001 - Title [id].mkv|mp4
    <download folder>/<Channel name>/Season 01/season.nfo, poster.jpg, ...

* download_playlist_as_season()  one playlist  -> one season of its channel
* download_channel()             every playlist of a channel -> one season each

Everything goes through DownloadCore.execute_core(), so each playlist is
tracked in the normal download history (and Supabase) like any other
playlist, and the channel itself gets one summary entry.
"""

import os
from pathlib import Path

import yt_dlp

import nfo_writer
from download_core import DownloadCore
from menus.menu import Menu
from utils import series_utils as su
from utils.status_manager import StatusManager
from utils.validators import _is_valid_url_format, get_valid_url

SPECIALS_SEASON = 0
UNAVAILABLE_TITLES = ('[Private video]', '[Deleted video]')


# ------------------------------------------------------------ yt-dlp I/O ----
def _flat_extract(url):
    """Metadata-only extraction. Returns the info dict, or None on failure."""
    opts = {
        'extract_flat': True,
        'quiet': True,
        'no_warnings': True,
        'ignoreerrors': True,
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            return ydl.extract_info(url, download=False)
    except Exception as e:  # noqa: BLE001
        reason = str(e).splitlines()[0] if str(e) else type(e).__name__
        print(f"Could not read {url}: {reason}")
        return None


def _entries(info):
    """The usable entries (dicts with an id) of a flat info dict."""
    if not info:
        return []
    return [e for e in (info.get('entries') or []) if e and e.get('id')]


def _is_unavailable(entry):
    """Private / deleted placeholders that can never be downloaded."""
    if (entry.get('title') or '') in UNAVAILABLE_TITLES:
        return True
    return entry.get('availability') in ('private', 'needs_auth')


# ---------------------------------------------------------------- prompts ----
def _ask_choice(title, choices):
    """Show a boxed menu (same look as every other menu) and return the
    value attached to the chosen key. Asks again on an invalid choice.

    choices: dict key -> (label, value)
    """
    menu = Menu(
        title=title,
        options={key: label for key, (label, _v) in choices.items()},
        actions={key: (lambda v=value: v) for key, (_l, value) in choices.items()},
    )
    while True:
        result = menu.run()
        if result is not None:
            return result


def ask_skip_or_download(video_title, where):
    """'skip' or 'download' for a video that was already downloaded."""
    short_title = (video_title or 'Unknown title')
    if len(short_title) > 50:
        short_title = short_title[:47] + '...'
    if where:
        print(f"Already downloaded — stored in: {where}")
    return _ask_choice(
        f"Already downloaded: {short_title}",
        {"1": ("Skip", 'skip'), "2": ("Download", 'download')},
    )


def _ask_start_end():
    """Same prompts as the regular playlist option. None on bad input."""
    try:
        start_item = int(input("Start playlist video number: "))
        end_item = int(input("End playlist video number: "))
    except ValueError:
        print("❌ Please enter valid numbers")
        return None
    if start_item < 1:
        print("❌ Start number must be 1 or greater")
        return None
    if end_item < start_item:
        print("❌ End number must be greater than or equal to start number")
        return None
    return start_item, end_item


# ------------------------------------------------------------- the class ----
class ChannelDownloader:
    def __init__(self):
        self.core = DownloadCore()
        self.status_obj = StatusManager()

    # ---- shared helpers ----
    def _resolve_show(self, info):
        """(show name, folder name) from the channel name in `info`; asks
        the user only when yt-dlp doesn't know the name. None = cancelled."""
        name = su.pick_channel_name(info)
        if not name:
            name = input("Channel name could not be detected. "
                         "Enter the show name (empty to cancel): ").strip()
            if not name:
                print("❌ No show name — cancelled.")
                return None
        folder = su.sanitize_name(name)
        if not folder:
            print("❌ The show name has no usable characters for a folder name.")
            return None
        return name, folder

    def _prepare_base_options(self):
        """Ask quality + location once; returns (options, base_dir) or None."""
        options = self.core._build_download_options()
        if not options:
            return None
        return options, os.path.dirname(options['outtmpl'])

    @staticmethod
    def _season_options(base_options, season_dir, items, specials=False):
        """The regular options plus the Jellyfin-specific ones."""
        if specials:
            # No playlist_index: it shifts whenever the channel uploads.
            name = '%(upload_date)s - %(title)s [%(id)s].%(ext)s'
        else:
            name = '%(playlist_index)03d - %(title)s [%(id)s].%(ext)s'
        opts = dict(base_options)
        opts['outtmpl'] = {
            'default': str(season_dir / name),
            # Playlist thumbnail = season image
            'pl_thumbnail': str(season_dir / 'poster.%(ext)s'),
        }
        opts['writeinfojson'] = True
        opts['writethumbnail'] = True
        opts['postprocessors'] = list(base_options.get('postprocessors', [])) + [
            {'key': 'FFmpegThumbnailsConvertor', 'format': 'jpg', 'when': 'before_dl'}
        ]
        opts['playlist_items'] = items
        opts['windowsfilenames'] = True
        opts['sleep_interval'] = 1
        opts['max_sleep_interval'] = 3
        return opts

    def _confirm_duplicates(self, selected, playlist_url):
        """Ask Skip / Download for every selected video that is already
        finished somewhere else in the history. Returns the ids to skip."""
        already = self.status_obj.finished_elsewhere_map(playlist_url)
        skip = set()
        for _index, entry in selected:
            hit = already.get(entry['id'])
            if not hit or _is_unavailable(entry):
                continue
            where = hit.get('playlist_title') or hit.get('location') or ''
            if ask_skip_or_download(entry.get('title'), where) == 'skip':
                skip.add(entry['id'])
        return skip

    # ---- one playlist = one season ----
    def _download_season(self, base_options, show_dir, show_name, channel_url,
                        season, playlist_url, playlist_title, entries,
                        start, end, specials=False, allowed_ids=None,
                        total_videos=None):
        """Download the chosen videos of one playlist into 'Season NN'.

        Returns {'status': finished|error|cancelled, 'finished': n,
        'expected': n}.
        """
        season_dir = Path(show_dir) / f"Season {season:02d}"
        season_dir.mkdir(parents=True, exist_ok=True)

        selected = [
            (i, e) for i, e in enumerate(entries, 1)
            if start <= i <= end and (allowed_ids is None or e['id'] in allowed_ids)
        ]
        skip_ids = self._confirm_duplicates(selected, playlist_url)
        chosen = [(i, e) for i, e in selected if e['id'] not in skip_ids]
        expected_ids = [e['id'] for _i, e in chosen if not _is_unavailable(e)]

        if not chosen:
            print(f"Season {season:02d}: nothing to download.")
            return {'status': 'finished', 'finished': 0, 'expected': 0}

        core = self.core
        core.total_playlist_videos = total_videos if total_videos is not None else len(entries)
        core.extra_entry_info = {
            'channel_name': show_name,
            'show_name': show_name,
            'channel_url': channel_url,
            'season': season,
            'season_dir': str(season_dir),
        }
        core.download_status = None
        core.last_retcode = None

        opts = self._season_options(
            base_options, season_dir,
            su.compress_indices([i for i, _e in chosen]),
            specials=specials,
        )
        core.execute_core(playlist_url, opts)

        if core.download_status == 'cancelled':
            return {'status': 'cancelled', 'finished': 0, 'expected': len(expected_ids)}

        try:
            nfo_writer.main(season_dir, season, show_name,
                            season_title=playlist_title,
                            episodes_by_date=specials)
        except Exception as e:  # noqa: BLE001
            print(f"⚠️ Could not write the NFO files: {e}")

        entry = self.status_obj.get_playlist_entry(playlist_url) or {}
        finished_ids = {
            v.get('video_id') for v in entry.get('videos', [])
            if v.get('status') == 'finished'
        }
        missing = [vid for vid in expected_ids if vid not in finished_ids]
        status = 'error' if missing else 'finished'
        self.status_obj.update_playlist_fields(playlist_url, {
            'status': status,
            'season': season,
            'playlist_title': playlist_title,
        })
        done = len(expected_ids) - len(missing)
        print(f"Season {season:02d}: {done}/{len(expected_ids)} video(s) downloaded"
              + (f" — {len(missing)} failed or unavailable" if missing else ""))
        return {'status': status, 'finished': done, 'expected': len(expected_ids)}

    # ---- option 1: a single playlist ----
    def download_playlist_as_season(self, url=None):
        url = url or get_valid_url(allow_quit=True)
        if url is None:
            return
        if not _is_valid_url_format(url):
            print("❌ Invalid URL. Must start with http:// or https://")
            return False

        playlist_url = su.canonical_playlist_url(url)
        info = _flat_extract(playlist_url)
        entries = _entries(info)
        if not entries:
            print("❌ Could not read any videos from this URL. "
                  "Is it a playlist link?")
            return False

        playlist_title = info.get('title') or info.get('id') or 'Playlist'
        playlist_id = info.get('id') or su.extract_playlist_id(playlist_url) or playlist_title
        show = self._resolve_show(info)
        if show is None:
            return False
        show_name, show_folder = show
        print(f"Channel: {show_name}\nPlaylist: {playlist_title} — {len(entries)} videos")

        bounds = _ask_start_end()
        if bounds is None:
            return False
        start, end = bounds

        prepared = self._prepare_base_options()
        if prepared is None:
            return False
        base_options, base_dir = prepared

        show_dir = Path(base_dir) / show_folder
        season = su.SeasonStore(show_dir).season_for(playlist_id)
        print(f"-> {show_folder}/Season {season:02d}")

        channel_url = info.get('channel_url') or info.get('uploader_url')
        result = self._download_season(
            base_options, show_dir, show_name, channel_url, season,
            playlist_url, playlist_title, entries, start, end)
        return result['status'] == 'finished'

    # ---- option 2: a whole channel ----
    def download_channel(self, url=None):
        url = url or get_valid_url(allow_quit=True)
        if url is None:
            return
        if not _is_valid_url_format(url):
            print("❌ Invalid URL. Must start with http:// or https://")
            return False
        channel_url = su.channel_base_url(url)
        if not channel_url:
            print("❌ This is not a channel link. Use a link like "
                  "youtube.com/@name, /channel/ID, /c/name or /user/name.")
            return False

        info = _flat_extract(su.channel_tab_url(url, 'playlists'))
        if not info:
            print("❌ Could not read the channel's playlists tab.")
            return False
        show = self._resolve_show(info)
        if show is None:
            return False
        show_name, show_folder = show
        channel_id = info.get('channel_id') or info.get('uploader_id')
        playlists = [(e['id'], e.get('title') or e['id']) for e in _entries(info)]
        print(f"Channel: {show_name} — {len(playlists)} playlist(s)")

        # Read every playlist once: needed for counts, duplicates and to
        # know which uploads belong to no playlist.
        data = []
        for n, (pid, title) in enumerate(playlists, 1):
            print(f"Reading playlist {n}/{len(playlists)}: {title}")
            pl_url = f"https://www.youtube.com/playlist?list={pid}"
            pinfo = _flat_extract(pl_url)
            data.append({
                'id': pid, 'title': title, 'url': pl_url,
                'entries': _entries(pinfo), 'readable': pinfo is not None,
            })

        if all(item['readable'] for item in data):
            specials = self._find_specials(url, data)
        else:
            # A playlist we could not read would make its own videos look
            # like "in no playlist" and send them to Season 00 by mistake.
            print("⚠️ Some playlists could not be read — skipping the check "
                  "for videos that are in no playlist (Season 00).")
            specials = None

        prepared = self._prepare_base_options()
        if prepared is None:
            return False
        base_options, base_dir = prepared

        show_dir = Path(base_dir) / show_folder
        store = su.SeasonStore(show_dir)
        for item in data:
            item['season'] = store.season_for(item['id'])

        print(f"\n{show_folder}/")
        for item in data:
            print(f"  Season {item['season']:02d}: {item['title']} "
                  f"({len(item['entries'])} videos)")
        if specials:
            print(f"  Season 00: Specials ({len(specials['ids'])} videos)")
        proceed = _ask_choice("Start the channel download?",
                              {"1": ("Yes", True), "2": ("No", False)})
        if not proceed:
            print("Cancelled.")
            return False

        return self._run_channel(base_options, show_dir, show_name, channel_url,
                                 channel_id, data, specials)

    def _find_specials(self, url, data):
        """Uploads that are in no playlist. Asks whether to download them.
        Returns {'url','entries','ids'} or None."""
        uploads_url = su.channel_tab_url(url, 'videos')
        uploads = _flat_extract(uploads_url)
        if uploads is None:
            print("⚠️ Could not read the Videos tab — "
                  "skipping the check for videos that are in no playlist.")
            return None
        upload_entries = _entries(uploads)
        in_playlists = {e['id'] for item in data for e in item['entries']}
        ids = {e['id'] for e in upload_entries if e['id'] not in in_playlists}
        if not ids:
            return None
        take = _ask_choice(
            f"{len(ids)} video(s) are in no playlist",
            {"1": ("Download them into Season 00", True),
             "2": ("Leave them", False)},
        )
        if not take:
            return None
        return {'url': uploads_url, 'entries': upload_entries, 'ids': ids}

    def _run_channel(self, base_options, show_dir, show_name, channel_url,
                     channel_id, data, specials):
        rows = [{
            'playlist_id': item['id'],
            'playlist_url': item['url'],
            'title': item['title'],
            'season': item['season'],
            'total_videos': len(item['entries']),
            'status': 'queued' if item['readable'] else 'error',
        } for item in data]
        if specials:
            rows.append({
                'playlist_id': None,
                'playlist_url': specials['url'],
                'title': 'Specials',
                'season': SPECIALS_SEASON,
                'total_videos': len(specials['ids']),
                'status': 'queued',
            })

        def save(status):
            self.status_obj.upsert_channel_entry(channel_url, {
                'channel_name': show_name,
                'show_name': show_name,
                'channel_id': channel_id,
                'status': status,
                'total_playlists': len(rows),
                'finished_playlists': sum(1 for r in rows if r['status'] == 'finished'),
                'playlists': rows,
            })

        jobs = []
        for item, row in zip(data, rows):
            if item['readable']:
                jobs.append((row, dict(
                    season=item['season'], playlist_url=item['url'],
                    playlist_title=item['title'], entries=item['entries'],
                    start=1, end=max(len(item['entries']), 1))))
        if specials:
            jobs.append((rows[-1], dict(
                season=SPECIALS_SEASON, playlist_url=specials['url'],
                playlist_title='Specials', entries=specials['entries'],
                start=1, end=max(len(specials['entries']), 1),
                specials=True, allowed_ids=specials['ids'],
                total_videos=len(specials['ids']))))

        save('downloading')
        try:
            for row, job in jobs:
                print(f"\n=== Season {job['season']:02d}: {job['playlist_title']} ===")
                row['status'] = 'downloading'
                save('downloading')
                try:
                    result = self._download_season(
                        base_options, show_dir, show_name, channel_url, **job)
                    row['status'] = result['status']
                except Exception as e:  # noqa: BLE001
                    print(f"❌ Season {job['season']:02d} failed: {e}")
                    row['status'] = 'error'
                save('downloading')
                if row['status'] == 'cancelled':
                    break
        except KeyboardInterrupt:
            print("\n⏹️ Channel download cancelled by user!")
            for row in rows:
                if row['status'] == 'downloading':
                    row['status'] = 'cancelled'

        statuses = [r['status'] for r in rows]
        if 'cancelled' in statuses:
            final = 'cancelled'
        elif 'error' in statuses:
            final = 'error'
        elif all(s == 'finished' for s in statuses):
            final = 'finished'
        else:
            final = 'error'
        save(final)
        print(f"\nChannel '{show_name}': {final} "
              f"({sum(1 for s in statuses if s == 'finished')}/{len(rows)} seasons finished)")
        return final == 'finished'
