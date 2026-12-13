from unittest.mock import MagicMock, patch

from app.website_preview import WebsiteLink, WebsitePreview, parse_page, scan_website


def test_catalog_lists_local_episode_pages_and_exposed_media():
    page = parse_page("https://demo.example/catalog", """
      <title>Demo series</title>
      <a href="/episode-1"><img alt="Episode one" src="/poster.jpg"></a>
      <a href="/episode-1#player">Duplicate</a>
      <a href="https://other.example/catalog">Off-site catalog</a>
      <a href="javascript:alert(1)">Invalid</a>
      <video><source src="/sample.mp4" type="video/mp4"></video>
      <picture><source src="/poster.webp" type="image/webp"></picture>
      <iframe title="Episode player" data-src="//player.example/embed/1"></iframe>
      <meta property="og:video" content="/stream.m3u8">
    """)
    assert page.title == "Demo series"
    assert [(link.url, link.kind) for link in page.links] == [
        ("https://demo.example/sample.mp4", "Media"),
        ("https://demo.example/stream.m3u8", "Media"),
        ("https://player.example/embed/1", "Embed"),
        ("https://demo.example/episode-1", "Page"),
    ]
    assert page.links[-1].title == "Episode one"


def test_direct_media_preview_does_not_read_video_body():
    response = MagicMock()
    response.__enter__.return_value = response
    response.url = "https://demo.example/assets/123"
    response.headers = {"Content-Type": "video/mp4"}
    with patch("app.website_preview.requests.get", return_value=response):
        preview = scan_website(response.url, lambda: None)
    assert preview.links[0].kind == "Media"
    response.iter_content.assert_not_called()


def test_website_preview_can_submit_only_checked_links(window, qtbot):
    home = "https://demo.example/"
    media = "https://demo.example/sample.mp4"
    episode = "https://demo.example/episode"
    result = WebsitePreview(home, "Demo", (WebsiteLink("Sample", media, "Media"),
                                           WebsiteLink("Episode", episode, "Page")))
    window.show()
    window.open_website_preview()
    dialog = window.website_preview
    with patch("app.website_preview.scan_website", return_value=result):
        dialog.address.setText(home)
        dialog.scan_button.click()
        qtbot.waitUntil(lambda: dialog.worker is None)
    assert dialog.table.rowCount() == 2
    dialog.filter.setCurrentText("Media")
    dialog.select_listed.click()
    with patch("app.workers.yt_dlp.YoutubeDL") as factory:
        target = factory.return_value.__enter__.return_value
        target.extract_info.return_value = None
        dialog.fetch.click()
        qtbot.waitUntil(lambda: not window.fetchers)
    assert window.tabs.currentWidget().url.toPlainText() == media
    assert target.extract_info.call_args.args[0] == media
    dialog.close()


def test_html_without_declared_encoding_preserves_khmer_titles():
    response = MagicMock()
    response.__enter__.return_value = response
    response.url = "https://demo.example/"
    response.headers = {"Content-Type": "text/html"}
    response.encoding = "ISO-8859-1"
    response.iter_content.return_value = ["<title>សាកល្បង</title><a href='/episode'>ភាគទី១</a>".encode()]
    with patch("app.website_preview.requests.get", return_value=response):
        preview = scan_website(response.url, lambda: None)
    assert preview.title == "សាកល្បង"
    assert preview.links[0].title == "ភាគទី១"
