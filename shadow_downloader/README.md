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
2. Use **Preview Links…** to open a larger, editable preview of the input text. **Date Filters** limits the fetch by date. **Save Links…** saves multiple input profiles or fetched videos to a text file for later import. Plain and Markdown links are accepted, and each distinct URL is written once. Choose **One text file per profile (folder)** to create a dated export folder with files named after the submitted profiles. A profile export suggests its name for a single text file as well.
3. Find a source in **Profiles & Links** and click **View**. Use **Download This Profile** in the View window to queue only its videos. **Download All Profiles** in the main list queues every eligible video in the workspace. The controls immediately to its left can override quality and the output root for that batch. By default, each profile uses its saved settings and folder layout. A shared video is queued once using the first associated profile. Inside a profile, the numbered video list has checkboxes. **Download Checked** queues the checked videos. **Download Settings…** directly opens that profile’s settings. **Profile Actions** contains retries, link export, and output-folder controls.
4. Set the default quality, output folder, naming template, download archive, and optional browser cookie source in **Settings**. Open **Profile Actions → Download Settings…** to use those defaults or override the output, quality, or source preference for one profile. Overrides are saved and apply to newly queued downloads.

The default location is `~/Downloads/Shadow`, organized as `Platform/Source_Profile/Upload_Date_Sanitized_Title_ID.ext`. The default folder uses the submitted profile handle or playlist name. Settings also offers creator folders, platform-only folders, and custom templates. The archive uses yt-dlp’s extractor and media ID. It is shared across tabs for the same output root and applies across quality settings. Disabling the archive allows another attempt, while existing files are protected from overwrite. Settings, tabs, window geometry, and per-tab link lists, date ranges, and quality preferences are saved at `~/.shadow_downloader/config.json`.

Extractor coverage, profile enumeration, metadata, and format availability depend on the platform, region, and session. Some websites return only baked-in watermarks. The clean preference uses MP4-oriented format selection and native TikTok-family format preferences. It cannot remove watermarks already in the frames. Browser cookies are optional and read by yt-dlp from the local browser profile. Safari requires macOS and the OS may require permission to read its cookie files.

Pause and cancel take effect at worker checkpoints. A network request or FFmpeg operation already in progress can delay the transition. Partial files are kept for yt-dlp to resume on a later attempt when the source supports it. Closing the application cancels queued jobs and waits for active workers to exit.

## Monitor profile fetching

The main screen lists submitted profiles, playlists, and direct links with fetch status, unique video counts, files saved versus queued, and download progress from 0 to 100. Workspace totals count shared videos once. Failed and cancelled jobs stay visible and do not count as saved files. **View** opens a separate monitor showing that source’s videos, fetch progress, download progress, speed, and ETA. You can keep several monitors open at once. **Activity Log** opens a separate live window with **Follow latest** and **Copy Log** controls. A shared video can appear in multiple monitors while using a single download job. **Stop Fetch** stops the active fetch at the next checkpoint and keeps videos already found.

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

## Preview a website

Open **Website Preview…**, paste an HTTP(S) homepage, episode page, or direct media address, and choose **Preview Website**. Shadow shows same-site page links, embedded players, and media URLs published in the page HTML. Double-click an episode page to preview its own links, or open the highlighted link in your browser. Search and filter the list, then check links and use **Fetch Selected in Shadow** to check download availability, or **Save Selected Links…** to make a text file.

For a demo, try a catalog or episode page with an openly accessible video you can download. Shadow inspects one page at a time and does not run the page's JavaScript. Some web players reveal video links only when their scripts run. An episode or supported player URL may still work when sent to Shadow.
