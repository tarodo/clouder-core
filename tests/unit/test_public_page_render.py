"""The public page: pure data in, files out."""

from __future__ import annotations

import base64
import json
import re
from dataclasses import replace
from datetime import date

from collector.public_page.model import Episode, Line, Notes, PageData, Text, Theme, Track
from collector.public_page.render import Cover, Site, build_site

URL = "https://example.com"
VID = "Q4L8aXnnhno"


def _track(title: str = "Vostok", **over) -> Track:
    return replace(Track(title, "Lowbreaker", "sp1", "chCs36OYENQ", 200_000), **over)


def _episode(number: int, *tracks: Track, **over) -> Episode:
    return replace(
        Episode(
            playlist_id=f"p{number}",
            playlist_name=f"P{number}",
            number=number,
            date=date(2026, 12, 26),
            title=Text(
                f"В поисках дропа, выпуск {number:02}", f"In Search of the Drop {number:02}"
            ),
            picked_from=500,
            youtube_video_id=f"{VID[:-1]}{number}",
            spotify_playlist_id=f"spl{number}",
            ytmusic_playlist_id=f"ypl{number}",
            needs_republish=False,
            tracks=tracks or (_track(),),
        ),
        **over,
    )


_RED = Theme("m1", "Red Shift", "#ff4527", Text("Нейрофанк", "Neurofunk"), "spr", "ytr")


def _data(*episodes: Episode, themes: tuple[Theme, ...] = (_RED,), socials=None) -> PageData:
    return PageData(
        tagline=Text("Лучший DnB недели", "The best DnB of the week"),
        socials={"youtube": "https://www.youtube.com/@x"} if socials is None else socials,
        themes=themes,
        episodes=episodes or (_episode(3),),
    )


def _site(data: PageData, **over) -> Site:
    covers = {
        e.youtube_video_id: Cover(b"full" + bytes([e.number]), b"thumb" + bytes([e.number]))
        for e in data.episodes
        if e.youtube_video_id
    }
    return build_site(data, covers, URL, **over)


def _index(data: PageData) -> str:
    return _site(data).index.body.decode()


def _page(site: Site, path: str) -> str:
    return next(p for p in site.pages if p.path == path).body.decode()


def _asset(site: Site, pattern: str) -> tuple[str, bytes]:
    return next((a.path, a.body) for a in site.assets if re.fullmatch(pattern, a.path))


def _meta(episode: Episode, *others: Episode) -> str:
    """The line under the episode title, without markup."""
    page = _index(_data(episode, *others))
    return re.sub(r"<[^>]+>", "|", re.search(r'<p class="m">(.*?)</p>', page).group(1))


def test_the_root_shows_the_newest_and_lists_the_rest() -> None:
    page = _index(_data(_episode(3), _episode(2), _episode(1)))
    assert "In Search of the Drop 03" in page and "В поисках дропа, выпуск 03" in page
    assert "Прошлые выпуски" in page and "Past episodes" in page
    assert re.findall(r'<a class="card" href="([^"]+)"', page) == ["/2", "/1"]


def test_every_episode_has_its_own_address() -> None:
    site = _site(_data(_episode(3), _episode(2), _episode(1)))
    assert [p.path for p in site.pages] == [
        "3/index.html",
        "2/index.html",
        "1/index.html",
        "404.html",
    ]
    page = _page(site, "2/index.html")
    assert "Другие выпуски" in page and "Прошлые выпуски" not in page
    assert re.findall(r'<a class="card" href="([^"]+)"', page) == ["/3", "/1"]
    assert 'property="og:title" content="In Search of the Drop 02"' in page


def test_a_single_episode_has_no_past_section() -> None:
    site = _site(_data(_episode(3)))
    for page in (site.index.body.decode(), _page(site, "3/index.html")):
        assert 'class="card"' not in page and "Past episodes" not in page
        assert "Other episodes" not in page


def test_counts_and_dates_read_naturally() -> None:
    def line(count: int, **over) -> str:
        return _meta(_episode(3, *[_track()] * count, **over))

    assert "20 треков из 500, 26 декабря" in line(20)
    assert "20 tracks out of 500, December 26" in line(20)
    assert "|1 track, December 26|" in line(1, picked_from=None)
    assert "|1 трек, 26 декабря|" in line(1, picked_from=None)
    for count, words in ((2, "2 трека"), (5, "5 треков"), (11, "11 треков"), (21, "21 трек")):
        assert f"|{words}, " in line(count, picked_from=None)


def test_the_year_appears_only_when_it_differs_from_the_newest() -> None:
    page = _index(_data(_episode(4, date=date(2027, 1, 2)), _episode(3, date=date(2026, 12, 26))))
    assert "2 января<" in page and "January 2<" in page
    assert "26 декабря 2026" in page and "December 26, 2026" in page


def test_missing_ids_drop_their_buttons() -> None:
    page = _index(
        _data(
            _episode(3, spotify_playlist_id=None),
            themes=(replace(_RED, ytmusic_playlist_id=None),),
        )
    )
    assert "open.spotify.com/playlist/spr" in page and "list=ypl3" in page
    assert "playlist/None" not in page and "list=None" not in page


def test_a_track_without_a_video_keeps_its_links_but_does_not_play() -> None:
    page = _index(_data(_episode(3, _track(video_id=None))))
    row = re.search(r'<li class="tr.*?</li>', page, re.S).group()
    assert "<button" not in row and "open.spotify.com/track/sp1" in row
    assert "music.youtube.com" not in row

    page = _index(_data(_episode(3, _track(spotify_id=None))))
    row = re.search(r'<li class="tr.*?</li>', page, re.S).group()
    assert "<button" in row and "music.youtube.com/watch?v=chCs36OYENQ" in row
    assert "spotify" not in row


def test_tracks_are_numbered_as_in_the_playlist() -> None:
    site = _site(_data(_episode(3, _track("A"), _track("B", video_id=None)), _episode(2)))
    numbers = re.findall(r'<span class="no">(\d+)</span>.*?<b>(.*?)</b>', site.index.body.decode())
    assert numbers == [("1", "A"), ("2", "B")]
    _, tracks = _asset(site, r"assets/tracks\.\w+\.json")
    assert [row[5:] for row in json.loads(tracks)["tracks"]] == [[3, 1], [3, 2], [2, 1]]


def test_short_tracks_start_at_the_beginning() -> None:
    page = _index(
        _data(
            _episode(3, _track(length_ms=89_000), _track(length_ms=90_000), _track(length_ms=None))
        )
    )
    assert re.findall(r'data-start="(\d+)"', page) == ["0", "40", "40"]


def test_catalogue_text_cannot_break_out() -> None:
    evil = "</script><img src=x onerror=alert(1)> \"zz\" & 'a'"
    site = _site(_data(_episode(3, _track(evil, artists=evil), title=Text(evil, evil))))
    for page in (site.index, *site.pages):
        assert b"<img src=x" not in page.body and b'"zz"' not in page.body
    assert b"&lt;/script&gt;&lt;img src=x" in site.index.body
    _, tracks = _asset(site, r"assets/tracks\.\w+\.json")
    assert b"<" not in tracks
    assert json.loads(tracks)["tracks"][0][:2] == [evil, evil]


def test_nothing_loads_from_another_site() -> None:
    site = _site(_data(_episode(3), _episode(2)))
    for page in (site.index, *site.pages):
        assert not re.search(rb'\bsrc="(?!/assets/)', page.body)
        assert not re.search(rb'<link (?!rel="canonical")[^>]*href="(?!/assets/)', page.body)
        assert b" style=" not in page.body and b"<style" not in page.body
        assert not re.search(rb"<script(?! src=)", page.body) and b" onclick=" not in page.body
    _, css = _asset(site, r"assets/page\.\w+\.css")
    urls = re.findall(rb"url\(([^)]+)\)", css)
    assert urls and all(re.fullmatch(rb"[\w.-]+", u) for u in urls)
    names = {a.path for a in site.assets}
    assert {f"assets/{u.decode()}" for u in urls} <= names


def test_every_referenced_asset_exists() -> None:
    site = _site(_data(_episode(3), _episode(2)))
    names = {f"/{a.path}" for a in site.assets}
    for page in (site.index, *site.pages):
        assert set(re.findall(r'"(/assets/[^"]+)"', page.body.decode())) <= names


def test_asset_names_follow_their_content() -> None:
    red = _site(_data())
    blue = _site(_data(themes=(replace(_RED, color="#7fd0ff"),)))
    assert _asset(red, r"assets/page\.\w+\.css")[0] != _asset(blue, r"assets/page\.\w+\.css")[0]
    assert _asset(red, r"assets/page\.\w+\.js")[0] == _asset(blue, r"assets/page\.\w+\.js")[0]
    assert b".t1{--c:#ff4527}" in _asset(red, r"assets/page\.\w+\.css")[1]
    assert all(a.immutable for a in red.assets) and not red.index.immutable


def test_link_preview() -> None:
    page = _index(_data())
    assert re.search(rf'property="og:image" content="{URL}/assets/cover-\S+\.\w+\.jpg"', page)
    assert 'property="og:title" content="CLOUDER: the best DnB of the week"' in page
    assert f'<link rel="canonical" href="{URL}/">' in page
    assert "noindex" not in page


def test_empty_theme_and_social_are_absent() -> None:
    page = _index(_data(themes=(), socials={}))
    assert 'class="rec' not in page and 'class="soc"' not in page
    page = _index(_data())
    assert page.count('class="rec') == 1 and 'href="#i-instagram"' not in page


def test_theme_words_are_lines_and_long_ones_shrink() -> None:
    assert "Red<br>Shift" in _index(_data())
    assert "poster long" in _index(_data(themes=(replace(_RED, name="Neurotransmission"),)))


def test_preview_moves_pages_but_not_assets() -> None:
    site = _site(_data(_episode(3), _episode(2)), prefix="_preview/tok")
    assert site.index.path == "_preview/tok/index.html"
    assert [p.path for p in site.pages] == [
        "_preview/tok/3/index.html",
        "_preview/tok/2/index.html",
    ]
    page = site.index.body.decode()
    assert '<meta name="robots" content="noindex">' in page
    assert 'href="/_preview/tok/2"' in page and 'href="/2"' not in page
    assert all(a.path.startswith("assets/") for a in site.assets)


def test_preview_survives_a_half_filled_page() -> None:
    page = _index(_data(_episode(3, youtube_video_id=None)))
    assert "og:image" not in page and "None" not in page
    empty = build_site(replace(_data(), episodes=()), {}, URL)
    assert b"Red<br>Shift" in empty.index.body and b'id="list"' not in empty.index.body


def test_search_data_covers_every_episode() -> None:
    site = _site(_data(_episode(3, _track("A")), _episode(2, _track("B", length_ms=60_000))))
    _, tracks = _asset(site, r"assets/tracks\.\w+\.json")
    assert json.loads(tracks) == {
        "tracks": [
            ["A", "Lowbreaker", "sp1", "chCs36OYENQ", 40, 3, 1],
            ["B", "Lowbreaker", "sp1", "chCs36OYENQ", 0, 2, 1],
        ],
        "notes": {},
    }


_NOTES = Notes(
    lines=(Line("Acid Lab", Text("Тёмные роллеры.", "Dark rollers.")),),
    similar=(_track("A.T.M", length_ms=60_000), _track("Silent", video_id=None), _track("Nadir")),
    compared=37_891,
)


def test_notes_are_a_file_per_episode_aligned_with_its_tracks() -> None:
    site = _site(
        _data(_episode(3, _track("A"), _track("B", notes=_NOTES)), _episode(2, _track("C")))
    )
    path, body = _asset(site, r"assets/notes-3\.\w+\.json")
    assert json.loads(body) == [
        None,
        {
            "lines": [["Acid Lab", "Тёмные роллеры.", "Dark rollers."]],
            "similar": [
                ["A.T.M", "Lowbreaker", "sp1", "chCs36OYENQ", 0],
                ["Nadir", "Lowbreaker", "sp1", "chCs36OYENQ", 40],
            ],
            "compared": 37_000,
        },
    ]
    _, tracks = _asset(site, r"assets/tracks\.\w+\.json")
    assert json.loads(tracks)["notes"] == {"3": f"/{path}"}
    assert f'data-notes="/{path}"' in site.index.body.decode()
    assert f'data-notes="/{path}"' in _page(site, "3/index.html")
    # Nothing to say about episode 2: no file, no address.
    assert "data-notes" not in _page(site, "2/index.html")
    assert not [a.path for a in site.assets if a.path.startswith("assets/notes-2")]


def test_notes_with_nothing_playable_or_a_small_catalogue() -> None:
    silent = replace(_NOTES, lines=(), similar=(_track(video_id=None),))
    page = _site(_data(_episode(3, _track(notes=silent))))
    assert not [a.path for a in page.assets if "notes" in a.path]
    few = replace(_NOTES, compared=999)
    _, body = _asset(_site(_data(_episode(3, _track(notes=few)))), r"assets/notes-3\..*")
    assert json.loads(body)[0]["compared"] == 0  # not worth a sentence


def test_notes_cannot_break_out() -> None:
    evil = "</script><img src=x>"
    notes = Notes((Line(evil, Text(evil, evil)),), (_track(evil, artists=evil),), 5_000)
    site = _site(_data(_episode(3, _track(notes=notes))))
    _, body = _asset(site, r"assets/notes-3\..*")
    assert b"<" not in body and json.loads(body)[0]["lines"] == [[evil, evil, evil]]


def test_not_found_page_leads_home() -> None:
    page = _page(_site(_data()), "404.html")
    assert 'href="/"' in page and "Такой страницы нет" in page


def test_the_owners_avatar_replaces_the_shipped_one() -> None:
    _, shipped = _asset(_site(_data()), r"assets/avatar\.\w+\.jpg")
    assert shipped.startswith(b"\xff\xd8\xff")
    own = b"\xff\xd8\xffmine"
    site = _site(replace(_data(), avatar=base64.b64encode(own).decode()))
    assert _asset(site, r"assets/avatar\.\w+\.jpg")[1] == own
