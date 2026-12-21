from utils.formats_manager import FormatsManager
from utils.exit_handler import exit_program

class MenuActions:
    def __init__(
            self,
            downloader,
            query_by,
            display_query,
            url_loader,
            playlist_download,
            subtitle_downloader,
            channel_download=None
            ):
        self.downloader = downloader
        self.query_by = query_by
        self.display_query = display_query
        self.url_loader = url_loader
        self.playlist_download = playlist_download
        self.subtitle_downloader = subtitle_downloader
        self.channel_download = channel_download
        self.format_obj = FormatsManager()

    def action_show_format(self):
        print("Show Format First Option")
        self.downloader.show_format_list()
        return None

    def action_download_subtitles(self):
        print("Download Subtitles")
        self.subtitle_downloader.download_subtitles()
        return None

    def action_quick_download(self):
        print("Quick Download and Best Format Option")
        self.downloader.download_single_video()
        return None

    def action_download_thumbnails(self):
        print("Thumbnails Download Option")
        self.downloader.download_and_embed_thumbnails()
        return None

    def action_query_by_id(self):
        print("Query by ID")
        result = self.query_by.query_by_id()
        if result:
            url, format_id, location = result
            self.downloader.download_single_by_id(url, format_id, location)
        return None

    def action_query_all_incompleted(self):
        print("All incompleted")
        result = self.query_by.query_by_status(
                statuses=["error", "downloading"]
                )
        self.display_query.show_downloads_table(result)
        return None

    def action_exit(self):
        exit_program()
        return None

    def action_delete_by_id(self):
        print("Delete by ID")
        self.query_by.delete_by_id()
        return None

    def action_query_by_status(self):
        # Use the same "incomplete" definition as the submenu's own
        # "Show All Incompleted Downloads" action (error + downloading),
        # so both entry points show the same data instead of two
        # different subsets under the same label.
        result = self.query_by.query_by_status(
                statuses=["error", "downloading"]
                )
        self.display_query.show_downloads_table(result)
        return "switch:query"

    def action_query_completed_paged(self):
        print("Completed Downloads (paged view)")
        result = self.query_by.query_by_status(statuses=["finished"])
        self.display_query.page_downloads_table(
                result, title="✅ Completed Downloads"
                )
        return None

    def action_playlist_download(self):
        print("Playlist download option")
        self.playlist_download.playlist_download()
        return None

    def action_download_series_jellyfin(self):
        print("Download TV Series (Jellyfin Format)")
        self.playlist_download.download_series_jellyfin()
        return None

    def action_download_playlist_as_season(self):
        print("Download Playlist as Season (Show/Season + NFO)")
        self.channel_download.download_playlist_as_season()
        return None

    def action_download_channel(self):
        print("Download Channel (all playlists, Show/Season + NFO)")
        self.channel_download.download_channel()
        return None

    def action_download_by_user_agent(self):
        print("Download by User Agent")
        self.downloader.download_by_user_agent()
        return None

    def action_show_formats_from_file(self):
        print("Show Formats List and Download Option")
        self.url_loader.show_formats_list_urls_from_file_and_download()

        return None

    def action_download_best_from_file(self):
        print("Download Best Format")
        self.url_loader.downloader_from_file_best_format()
        return None

    def action_download_with_format(self):
        print("Format Input Option")
        self.url_loader.downloader_from_file_with_select_format()
        return None

    # Navigation Actions
    def go_to_other_options(self):
        """Navigate to other options menu"""
        return "switch:other"

    def go_to_load_from_file(self):
        """Navigate to load from file menu"""
        return "switch:load_from_file"

    def go_to_back(self):
        """Go back to previous menu"""
        return "back"

    def exit_program(self):
        """Exit the application"""
        return "exit"
