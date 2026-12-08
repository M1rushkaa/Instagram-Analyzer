# Instagram Analyzer 2.1.0

A private, offline desktop application for exploring your Instagram data export. Track follower changes, browse archived conversations and media, and inspect account activity without signing in to Instagram or uploading your archive to a third-party service.

![Follower tracker with fictional sample data](screenshots/followers.png)

## Download and requirements

Download the release ZIP from **[Releases](https://github.com/M1rushkaa/Instagram-Analyzer/releases/latest)** and extract it completely. This is the Python edition, not a standalone EXE.

- Windows 10 or 11 (64-bit recommended).
- Python 3.10 or newer with Tkinter. Download from [python.org](https://www.python.org/downloads/windows/).
- Optional: Pillow for JPEG, WebP and other in-app photo previews.

## Quick start

1. Install Python and the Python launcher (if not already installed). Keep Tcl/Tk support enabled. Verify with `py -3 --version`.
2. Open the extracted folder containing `analyzer.py` and `tracker.py`.
3. Double-click `Start_Instagram_Analyzer.bat`.
4. If Windows Smart App Control blocks the downloaded batch file, keep your security settings enabled. After reviewing the source, open Command Prompt in the folder (type `cmd` into the File Explorer address bar) and run:

   ```cmd
   py -3 analyzer.py
   ```

5. For richer image previews, optionally install Pillow in the same Python environment:

   ```cmd
   py -3 -m pip install Pillow
   ```

If `py` is not available but Python is installed and on PATH, use `python analyzer.py` and `python -m pip install Pillow` instead. Check `python --version` first. The app itself works offline; installing Python or Pillow requires a download.

## Export your Instagram data

In [Meta Accounts Center](https://accountscenter.instagram.com/), open **Your information and permissions → Export your information**. Choose your Instagram account, export to device, **All available information**, **All time**, **JSON**, and **Higher quality**. Labels may differ by region or app version. Download every ZIP part from the same export. In the app, select all parts together with **Import ZIP (multiple parts)**, or use **Open folder** for an extracted archive. Do not mix accounts or dates. HTML follower lists are supported, but the message viewer requires JSON.

## Features

| Area | Capabilities |
| --- | --- |
| Followers | Followers, following, mutuals, non-reciprocal follows, new/lost followers, newly followed/unfollowed accounts, local snapshots, search, CSV and history chart |
| Messages | JSON conversations, chronological chat bubbles, search, reactions, attachment links, CSV, participant counts, frequent words and emoji, active dates |
| Activity and data | Comments, likes, saves, searches, viewed content, posts, stories, contacts, account/security information and ads, when exported; searchable records and CSV |
| Gallery | Photos, videos, audio and unknown media, type and path filters, photo previews, local playback and saving copies |
| All files | Browse paths and inspect JSON, HTML as plain text and other text records, including unrecognized export categories |

![Archived conversation with fictional sample data](screenshots/messages.png)

![Gallery with fictional sample media](screenshots/gallery.png)

## New in 2.1.0

- **Followers:** right-click a username to open its Instagram profile, copy the profile URL or copy the username. Double-click opens the profile.
- **Activity and data:** right-click records to open or copy available post links, open an author's profile, or copy a comment, username or entire record. The detail panel also offers link buttons. Double-click opens a single available post link. Comments without a post URL cannot be linked to the exact post; the author's profile is available when exported.
- **Gallery:** a Date column uses message timestamps or available post/story metadata. Sort by File path, Newest first or Oldest first; missing dates are Unknown and appear last in date sorts. Click the Date heading to toggle chronological order.
- **Gallery context menu:** Open file location, Copy full file path, Copy archive path, Copy filename, Open full size / Play and Save a copy. An extracted export uses the original file location; ZIP media is temporarily extracted with a safe filename. On Windows, Explorer selects the file. Temporary paths may stop working when the archive closes.
- **Interface:** removed the dotted focus decoration from the top tabs while retaining their selected styling.

The screenshots above are from the previous release and illustrate the unchanged main layout; they do not show every new control.

## Privacy and limitations

- No Instagram login, API token, telemetry or subscription. Your export is read locally. Opening an Instagram link explicitly launches your default browser and requires internet access; external media players may have their own network behavior.
- Follower snapshots are stored **unencrypted** in `%LOCALAPPDATA%\InstagramFollowerTracker\history.json`. Keep backups if needed; Clear history removes saved snapshots, not the original export. Older tracker history is reused.
- Compare only complete exports of the same account, from oldest to newest. A missing username can indicate a rename, deactivation or incomplete export, not necessarily an unfollow. At least two saved snapshots are required for changes. Choose No at the save prompt to preview without saving.
- Media opened in external players creates temporary local copies. Cleanup is attempted when closing the archive or app; files may remain if another process holds them open or the app is forcibly terminated.
- The app does not restore deleted or disappearing messages, identify profile visitors, or monitor live Instagram. It only displays information present in your archive. Some Meta structures may be unrecognized; inspect those through All files. Links in messages are shown as text; media playback uses local file associations.
- Individual JSON/text files have a 64 MiB limit, in-app photo reading has a 64 MiB limit (32 MiB for basic Tk previews), and copying/opening media has a 1 GiB limit. All files displays at most 5,000 matching entries. Gallery and activity lists are paginated. Large archives can take time to index. Unknown media stays available for inspection.
- Keep exports private. Do not upload exports, chat screenshots or history files to public GitHub issues.

## Documentation and tests

- [English PDF user guide](Instagram_Analyzer_User_Guide.pdf)
- [Plain-text startup guide](HOW_TO_START.txt)
- [Changelog](CHANGELOG.md)

Run the included automated tests from the project directory:

```cmd
py -3 -m unittest -v
```

Version 2.0.1 was successfully used on Windows 11 with real Instagram exports, as reported by the developer. Version 2.1.0 was checked with automated tests on synthetic data; the exact release package has not been independently verified on Windows or against every Meta export format.

## License

MIT. See [LICENSE](LICENSE). This is an independent project, not affiliated with or endorsed by Meta or Instagram.
