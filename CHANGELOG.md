# Changelog

## [2.1.0] — Navigation and media dates

### Added
- Follower context menu with profile links and username copying.
- Activity link buttons and context menu for opening/copying exported post links, author profiles, comments and records.
- Gallery dates from available JSON metadata, chronological sorting and Unknown dates.
- Gallery context menu with file location, full and archive paths, filename copying and media actions. ZIP media uses temporary local copies.

### Improved
- Removed dotted focus decoration from top tabs.
- Updated English documentation; retained original illustrative screenshots.

### Limitations
- Exact post links are unavailable for comments without a URL in the export.
- Opening Instagram links requires the browser and internet. The archive reader remains offline.

## [2.0.1] — First public release

Consolidates the private 2.0 development fixes into one public release.

### Added
- Offline archive overview, JSON message viewer and conversation statistics.
- Activity and account-data browser, media gallery, and universal file browser.
- Multiple ZIP parts, local follower history, change lists, and history chart.
- English user guide, startup instructions, and Windows batch launcher.

### Fixed and improved
- Follower lists now display even when saving history is declined.
- Instagram follower lists are separated from Threads lists.
- MP4 and WebM media are classified by track type when possible; unknown media remains accessible.
- Active tabs are highlighted, the follower menu has its original non-scrolling layout, and the default window is taller.
- Larger in-app photo previews that preserve aspect ratio.

### Known limitations
- Python 3.10+ and Tkinter are required; Pillow is optional. No standalone EXE yet.
- Full JSON exports are recommended; HTML is supported for follower lists, not chat bubbles.
- Archive data is historical, not live. Export completeness and format determine available results.

Earlier 2.0.x builds were private development snapshots, not public releases.
