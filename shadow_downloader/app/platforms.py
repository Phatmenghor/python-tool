"""Names shared by the platform picker, mixed-feed filter, and output folders."""
from urllib.parse import urlsplit

ALL_PLATFORMS = "All Platforms"
MIXED_PLATFORMS = {ALL_PLATFORMS, "Universal Batch"}
PLATFORM_SOURCES = {
    "TikTok": ("tiktok", ("tiktok.com",)),
    "Instagram": ("instagram", ("instagram.com",)),
    "YouTube": ("youtube", ("youtube.com", "youtu.be", "youtube-nocookie.com")),
    "X / Twitter": ("twitter", ("twitter.com", "x.com")),
    "Facebook": ("facebook", ("facebook.com", "fb.watch", "fb.com")),
    "Reddit": ("reddit", ("reddit.com", "redd.it")),
    "Twitch": ("twitch", ("twitch.tv",)),
    "Vimeo": ("vimeo", ("vimeo.com",)),
    "Douyin": ("douyin", ("douyin.com",)),
    "Bilibili": ("bilibili", ("bilibili.com", "bilibili.tv", "b23.tv")),
    "Dailymotion": ("dailymotion", ("dailymotion.com", "dai.ly")),
    "SoundCloud": ("soundcloud", ("soundcloud.com",)),
}
PLATFORMS = tuple(PLATFORM_SOURCES)


def platform_name(extractor, url):
    key = (extractor or "").lower().replace(" ", "")
    try:
        host = (urlsplit(url).hostname or "").lower().rstrip(".")
    except ValueError:
        host = ""
    for platform, (prefix, domains) in PLATFORM_SOURCES.items():
        if key.startswith(prefix) or any(host == domain or host.endswith("." + domain) for domain in domains):
            return platform
    return extractor if extractor and key != "generic" else host or "Other"


def workspace_for_links(links):
    platforms = {platform_name("", link) for link in links}
    if len(platforms) == 1:
        name = platforms.pop()
        if name in PLATFORMS:
            return name
    return ALL_PLATFORMS
