# Shadow

Shadow is a dark desktop workspace for downloading public videos through yt-dlp. The platform selector switches between independent workspaces for TikTok, Instagram, YouTube, X / Twitter, Facebook, and other supported sites. Choose **All Platforms** to combine links from multiple sites, or **Add custom platform…** to create a named workspace.

## Set up on macOS

Install Python 3.11 or newer and FFmpeg. With Homebrew, one option is:

```bash
brew install python@3.12 ffmpeg
cd shadow_downloader
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python main.py
```

## Set up on Windows

Install Python 3.11 or newer from [python.org](https://www.python.org/downloads/windows/). Install FFmpeg from [ffmpeg.org](https://ffmpeg.org/download.html) and put the folder containing both `ffmpeg.exe` and `ffprobe.exe` on your user PATH. Open a new PowerShell window after changing PATH.

```powershell
cd shadow_downloader
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

Verify the media tools with `ffmpeg -version` and `ffprobe -version`. Without them, Shadow can download combined streams. Merging separate video and audio streams, transcoding, and audio extraction require FFmpeg. For YouTube extractors that need a JavaScript runtime, see the [yt-dlp JavaScript setup guide](https://github.com/yt-dlp/yt-dlp/wiki/EJS). If a platform changes, update the extractor with `python -m pip install --upgrade yt-dlp` inside the environment.

## Use the workspace

1. Copy a video, profile, or playlist link and choose **Paste & Fetch** to detect its platform and fetch it. Mixed or unrecognized sources open in **All Platforms**. To stay in the current workspace, paste links one per line in its link field and choose **Fetch Links**. Use **All Platforms** for a mixed batch. **Import .txt** merges a text file into the pasted list and fetches the combined links. Blank lines, duplicate lines, and full-line comments beginning with `#` are ignored.
2. Open **Date & Quality** for date filters and quality settings. Use search and the status filter to narrow the table. The mixed tab also filters by platform. Long titles wrap by default. Double-click a title or choose **Actions → Video Details** to read and copy the full title, link, creator, status, and any error. A date filter hides rows with unknown dates. Shadow resolves missing flat metadata where the extractor permits it and can stop early on a chronological YouTube uploads playlist when it reaches a dated item older than the lower bound. Mixed-order feeds are scanned so older entries cannot hide newer ones later in the feed.
3. Use **Select Listed** or **Deselect Listed** to change the visible rows. You can also click the checkbox header or Shift-click checkboxes to select a visible range. Find removal commands under **List Actions**. **Remove Selected** uses highlighted rows when present and otherwise uses checked visible rows. Use **Remove Unchecked** to keep the checked items or **Clear List** to clear the tab. Active items can be removed after cancellation or completion.
4. **Download Selected** queues checked visible rows. **Download All (Listed)** queues all visible eligible rows. **Export .txt** exports checked visible links, or all visible links when none are checked. Each workspace has its own links, filters, quality, queue, pause, and cancel controls. The concurrency limit and dashboard cover all tabs.
5. Configure the output root, naming template, download archive, and optional browser cookie source and profile in **Settings**. The Display section controls text size, title wrapping, and thumbnails. The activity log shows extractor errors and download events. Open a finished file from its row.

The default location is `~/Downloads/Shadow`, organized as `Platform/Creator_Handle/Upload_Date_Sanitized_Title_ID.ext`. The mixed workspace uses the detected platform for the platform folder. The archive uses yt-dlp’s extractor and media ID. It is shared across tabs for the same output root and applies across quality settings. Disabling the archive allows another attempt, while existing files are protected from overwrite. Settings, tabs, window geometry, and per-tab link lists, date ranges, and quality preferences are saved at `~/.shadow_downloader/config.json`.

Extractor coverage, profile enumeration, metadata, and format availability depend on the platform, region, and session. Some websites return only baked-in watermarks. The clean preference uses MP4-oriented format selection and native TikTok-family format preferences. It cannot remove watermarks already in the frames. Browser cookies are optional and read by yt-dlp from the local browser profile. Safari requires macOS and the OS may require permission to read its cookie files.

Pause and cancel take effect at worker checkpoints. A network request or FFmpeg operation already in progress can delay the transition. Partial files are kept for yt-dlp to resume on a later attempt when the source supports it. Closing the application cancels queued jobs and waits for active workers to exit.

## Run the offline tests

macOS, in the activated environment:

```bash
QT_QPA_PLATFORM=offscreen pytest -v
```

Windows PowerShell:

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -v
```

The tests exercise portable paths, configuration, yt-dlp archive records, text import and export, filtering, table interactions, queue isolation, progress, retry, pause, and cancellation. Worker tests mock platform calls, so the suite needs no social media accounts, live platform access, or FFmpeg installation.
