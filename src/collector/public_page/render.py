"""Turns `PageData` into the files of the public site. Pure: no network, no database.

Both languages are in the HTML; CSS shows the one in `<html lang>`. Every asset
carries a hash of its content in its name, so assets can be cached forever and the
old page keeps working while a new one is uploaded.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from html import escape
from pathlib import Path

from .model import SOCIALS, Episode, PageData, Text, Theme, Track

_ASSETS = Path(__file__).parent / "assets"
_ROWS_SHOWN = 6  # the rest is behind "Show all"
_START_SECONDS = 40  # skips the intro
_SHORT_TRACK_MS = 90_000
_LONG_WORD = 9  # letters that fit on a sleeve in the big size
_SOCIAL_NAMES = {
    "youtube": "YouTube",
    "instagram": "Instagram",
    "tiktok": "TikTok",
    "telegram": "Telegram",
}
_MONTHS_RU = [
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
]
_MONTHS_EN = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]
_FONT_TYPE = "font/woff2"
_SPOTIFY_PLAYLIST = "https://open.spotify.com/playlist/"
_SPOTIFY_TRACK = "https://open.spotify.com/track/"
_YTMUSIC_PLAYLIST = "https://music.youtube.com/playlist?list="
_YTMUSIC_TRACK = "https://music.youtube.com/watch?v="


@dataclass(frozen=True)
class SiteFile:
    path: str
    body: bytes
    content_type: str
    immutable: bool


@dataclass(frozen=True)
class Cover:
    full: bytes  # JPEG
    thumb: bytes


@dataclass(frozen=True)
class Site:
    assets: list[SiteFile]
    pages: list[SiteFile]
    index: SiteFile  # goes online last


def _design_digest() -> str:
    digest = hashlib.sha256(Path(__file__).read_bytes())
    for path in sorted(p for p in _ASSETS.rglob("*") if p.is_file()):
        digest.update(path.name.encode() + path.read_bytes())
    return digest.hexdigest()


ASSETS_DIGEST = _design_digest()


def build_site(
    data: PageData, covers: Mapping[str, Cover], site_url: str, prefix: str = ""
) -> Site:
    """`covers` is keyed by YouTube video id. `prefix` moves the pages, not the assets."""
    builder = _Builder(data, covers, site_url.rstrip("/"), prefix)
    newest = data.episodes[0] if data.episodes else None
    pages = [builder.page(f"{e.number}/index.html", e, is_root=False) for e in data.episodes]
    if not prefix:
        pages.append(builder.not_found())
    index = builder.page("index.html", newest, is_root=True)
    return Site(assets=list(builder.assets.values()), pages=pages, index=index)


def _both(ru: str, en: str) -> str:
    """Escaped text in both languages; CSS hides one."""
    return f'<span lang="ru">{escape(ru)}</span><span lang="en">{escape(en)}</span>'


def _plural_ru(n: int, one: str, few: str, many: str) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return f"{n} {one}"
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return f"{n} {few}"
    return f"{n} {many}"


def _icon(name: str) -> str:
    return f'<svg aria-hidden="true"><use href="#i-{name}"/></svg>'


def _link(url: str, label: str, about: str = "", css: str = "") -> str:
    attrs = f' class="{css}"' if css else ""
    if about:
        attrs += f' aria-label="{escape(about)}: {label}"'
    return f'<a{attrs} href="{escape(url)}" target="_blank" rel="noopener">{label}</a>'


def _start(track: Track) -> int:
    short = track.length_ms is not None and track.length_ms < _SHORT_TRACK_MS
    return 0 if short else _START_SECONDS


def _playlist_buttons(item: Theme | Episode, about: str) -> str:
    buttons = ""
    if item.spotify_playlist_id:
        buttons += _link(_SPOTIFY_PLAYLIST + item.spotify_playlist_id, "Spotify", about, "btn hi")
    if item.ytmusic_playlist_id:
        buttons += _link(_YTMUSIC_PLAYLIST + item.ytmusic_playlist_id, "YT Music", about, "btn")
    return f'<div class="two">{buttons}</div>' if buttons else ""


def _theme(slot: int, theme: Theme) -> str:
    words = theme.name.split()
    size = " long" if any(len(w) > _LONG_WORD for w in words) else ""
    name = "<br>".join(escape(w) for w in words)
    return (
        f'<li class="rec t{slot}"><div class="sl"><i></i><h3 class="poster{size}">{name}</h3>'
        f'<div class="cut" aria-hidden="true"><div class="poster{size}">{name}</div></div></div>'
        f"<p>{_both(theme.description.ru, theme.description.en)}</p>"
        f"{_playlist_buttons(theme, theme.name)}</li>"
    )


def _json(value: object) -> bytes:
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return text.replace("<", "\\u003c").encode()


def _notes(track: Track) -> dict[str, object] | None:
    """What page.js shows in "About the track"; None when there is nothing."""
    notes = track.notes
    if notes is None:
        return None
    similar = [t for t in notes.similar if t.video_id]
    if not notes.lines and not similar:
        return None
    return {
        "lines": [[line.name, line.text.ru, line.text.en] for line in notes.lines],
        "similar": [[t.title, t.artists, t.spotify_id, t.video_id, _start(t)] for t in similar],
        "compared": notes.compared // 1000 * 1000,
    }


def _track_row(number: int, track: Track) -> str:
    """The same markup as `row` in page.js. The links are for tracks that can't play
    here and for browsers without JavaScript; otherwise the player shows them."""
    data = {
        "title": track.title,
        "artists": track.artists,
        "spotify": track.spotify_id,
        "video": track.video_id,
        "start": str(_start(track)),
    }
    attrs = "".join(f' data-{k}="{escape(v)}"' for k, v in data.items() if v)
    no = f'<span class="no">{number}</span>'
    text = (
        f'<span class="tx"><b>{escape(track.title)}</b>'
        f"<small>{escape(track.artists)}</small></span>"
    )
    links = ""
    if track.spotify_id:
        links += _link(_SPOTIFY_TRACK + track.spotify_id, "Spotify", track.title)
    if track.video_id:
        links += _link(_YTMUSIC_TRACK + track.video_id, "YT Music", track.title)
        go = (
            f'<button class="go" type="button">{no}<span class="pl">{_icon("play")}</span>'
            f"{text}</button>"
        )
    else:
        go = f'<div class="go">{no}{text}</div>'
    return f'<li class="tr"{attrs}>{go}<span class="ln">{links}</span></li>'


class _Builder:
    def __init__(
        self, data: PageData, covers: Mapping[str, Cover], site_url: str, prefix: str
    ) -> None:
        self._data = data
        self._site_url = site_url
        self._prefix = f"{prefix.strip('/')}/" if prefix else ""
        self._year = data.episodes[0].date.year if data.episodes else 0
        self.assets: dict[str, SiteFile] = {}
        avatar = (
            base64.b64decode(data.avatar) if data.avatar else (_ASSETS / "avatar.jpg").read_bytes()
        )
        self._avatar = self._asset("avatar", "jpg", avatar, "image/jpeg")
        self._css = self._asset("page", "css", self._stylesheet(), "text/css; charset=utf-8")
        self._js, self._lang_js = (
            self._asset(
                name, "js", (_ASSETS / f"{name}.js").read_bytes(), "text/javascript; charset=utf-8"
            )
            for name in ("page", "lang")
        )
        self._notes = self._notes_files()
        self._tracks = self._asset("tracks", "json", self._search_data(), "application/json")
        self._icons = (_ASSETS / "icons.svg").read_text(encoding="utf-8")
        self._covers = {
            video: (
                self._asset(f"cover-{video}", "jpg", cover.full, "image/jpeg"),
                self._asset(f"thumb-{video}", "jpg", cover.thumb, "image/jpeg"),
            )
            for video, cover in covers.items()
        }

    def _asset(self, name: str, ext: str, body: bytes, content_type: str) -> str:
        """Adds a file and returns its address."""
        path = f"assets/{name}.{hashlib.sha256(body).hexdigest()[:12]}.{ext}"
        self.assets[path] = SiteFile(path, body, content_type, immutable=True)
        return f"/{path}"

    def _stylesheet(self) -> bytes:
        def font(match: re.Match[str]) -> str:
            name = match.group(1)
            body = (_ASSETS / "fonts" / f"{name}.woff2").read_bytes()
            return f"url({self._asset(name, 'woff2', body, _FONT_TYPE).removeprefix('/assets/')})"

        css = re.sub(
            r"url\(([\w-]+)\.woff2\)", font, (_ASSETS / "page.css").read_text(encoding="utf-8")
        )
        # Here and not in a style attribute, so the CSP can forbid inline styles.
        for slot, theme in enumerate(self._data.themes, start=1):
            css += f".t{slot}{{--c:{theme.color}}}\n"
        return css.encode()

    def _notes_files(self) -> dict[int, str]:
        """Addresses of the episodes' notes, loaded when one of their tracks is played."""
        files = {}
        for episode in self._data.episodes:
            notes = [_notes(track) for track in episode.tracks]
            if any(notes):
                name = f"notes-{episode.number}"
                files[episode.number] = self._asset(name, "json", _json(notes), "application/json")
        return files

    def _search_data(self) -> bytes:
        rows = [
            [t.title, t.artists, t.spotify_id, t.video_id, _start(t), e.number, i]
            for e in self._data.episodes
            for i, t in enumerate(e.tracks, start=1)
        ]
        return _json({"tracks": rows, "notes": self._notes})

    def _date(self, day: date) -> Text:
        year = day.year != self._year
        return Text(
            ru=f"{day.day} {_MONTHS_RU[day.month - 1]}" + (f" {day.year}" if year else ""),
            en=f"{_MONTHS_EN[day.month - 1]} {day.day}" + (f", {day.year}" if year else ""),
        )

    def _summary(self, episode: Episode, *, picked: bool) -> Text:
        """ "20 tracks out of 500, December 26" """
        n = len(episode.tracks)
        day = self._date(episode.date)
        out_of = episode.picked_from if picked else None
        return Text(
            ru=_plural_ru(n, "трек", "трека", "треков")
            + (f" из {out_of}" if out_of else "")
            + f", {day.ru}",
            en=f"{n} track{'' if n == 1 else 's'}"
            + (f" out of {out_of}" if out_of else "")
            + f", {day.en}",
        )

    def _href(self, number: int | None = None) -> str:
        return f"/{self._prefix}{number or ''}"

    def page(self, path: str, episode: Episode | None, *, is_root: bool) -> SiteFile:
        tagline = self._data.tagline
        if is_root or episode is None:
            first, _, rest = tagline.en.partition(" ")
            lead = first.lower() if first.istitle() else first
            title = Text(f"CLOUDER: {tagline.ru}", f"CLOUDER: {lead} {rest}".rstrip())
            about = "Weekly playlists, the new episode and every track from it, free to listen."
        else:
            title = episode.title
            about = f"{self._summary(episode, picked=True).en}. {tagline.en}."
        address = "/" if is_root or episode is None else f"/{episode.number}"
        brand = f'<img src="{self._avatar}" alt="" width="48" height="48"><span>CLOUDER</span>'
        body = (
            f'<div class="wrap"><header class="hd"><h1><a class="brand" href="{self._href()}">'
            f"{brand}</a></h1>{self._socials()}"
            f'<p class="tag">{_both(tagline.ru, tagline.en)}</p>'
            '<button class="lng" id="lng" type="button">'
            '<span lang="ru">EN<span class="vh">, switch to English</span></span>'
            '<span lang="en">RU<span class="vh">, переключить на русский</span></span>'
            f"</button></header><main>{self._themes()}"
        )
        if episode:
            body += self._episode(episode) + self._others(episode, is_root=is_root)
        body += f"</main></div>{self._player()}"
        attrs = f' data-tracks="{self._tracks}"'
        if episode:
            attrs += f' data-episode="{episode.number}"'
            if episode.number in self._notes:
                attrs += f' data-notes="{self._notes[episode.number]}"'
        return self._file(
            path, self._document(title, about, address, body, attrs=attrs, episode=episode)
        )

    def not_found(self) -> SiteFile:
        body = (
            '<main class="lost"><p class="poster" aria-hidden="true">404</p>'
            f"<h1>{_both('Такой страницы нет', 'There is no such page')}</h1>"
            f'<a class="btn hi" href="/">{_both("К новому выпуску", "To the new episode")}</a></main>'
        )
        title = Text("CLOUDER: такой страницы нет", "CLOUDER: no such page")
        html = self._document(title, "", None, body)
        return self._file("404.html", html)

    def _file(self, path: str, html: str) -> SiteFile:
        return SiteFile(
            self._prefix + path, html.encode(), "text/html; charset=utf-8", immutable=False
        )

    def _document(
        self,
        title: Text,
        about: str,
        address: str | None,
        body: str,
        *,
        attrs: str = "",
        episode: Episode | None = None,
    ) -> str:
        """`address` is None for a page that has none of its own (404)."""
        head = ""
        if address is None or self._prefix:
            head += '<meta name="robots" content="noindex">\n'
        if address is not None:
            url = escape(self._site_url + address)
            head += (
                f'<link rel="canonical" href="{url}">\n'
                f'<meta name="description" content="{escape(about)}">\n'
                '<meta property="og:type" content="website">\n'
                '<meta property="og:site_name" content="CLOUDER">\n'
                f'<meta property="og:url" content="{url}">\n'
                f'<meta property="og:title" content="{escape(title.en)}">\n'
                f'<meta property="og:description" content="{escape(about)}">\n'
                '<meta name="twitter:card" content="summary_large_image">\n'
            )
            cover = self._covers.get(episode.youtube_video_id or "") if episode else None
            if cover:
                image = escape(self._site_url + cover[0])
                head += f'<meta property="og:image" content="{image}">\n'
        script = f'<script src="{self._js}" defer></script>\n' if address is not None else ""
        return (
            '<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
            f"<title>{escape(title.en)}</title>\n{head}"
            '<meta name="theme-color" content="#141a22">\n'
            f'<link rel="icon" href="{self._avatar}">\n'
            f'<link rel="stylesheet" href="{self._css}">\n'
            f'<script src="{self._lang_js}"></script>\n{script}</head>\n'
            f'<body data-title-ru="{escape(title.ru)}" data-title-en="{escape(title.en)}"{attrs}>\n'
            f'{self._icons}<template id="play-icon">{_icon("play")}</template>\n{body}\n'
            "</body>\n</html>\n"
        )

    def _socials(self) -> str:
        links = "".join(
            f'<a href="{escape(self._data.socials[name])}" target="_blank" rel="noopener me"'
            f' aria-label="{_SOCIAL_NAMES[name]}" title="{_SOCIAL_NAMES[name]}">{_icon(name)}</a>'
            for name in SOCIALS
            if self._data.socials.get(name)
        )
        return f'<nav class="soc">{links}</nav>' if links else ""

    def _themes(self) -> str:
        if not self._data.themes:
            return ""
        records = "".join(_theme(i, t) for i, t in enumerate(self._data.themes, start=1))
        return (
            f'<section><h2 class="vh">{_both("Плейлисты", "Playlists")}</h2>'
            f'<ul class="shelf">{records}</ul></section>'
        )

    def _cover(self, episode: Episode) -> str:
        cover = self._covers.get(episode.youtube_video_id or "")
        if not cover:
            return f'<div class="cover blank poster">{episode.number:02}</div>'
        return (
            '<a class="cover" target="_blank" rel="noopener"'
            f' href="https://www.youtube.com/watch?v={episode.youtube_video_id}">'
            f'<img src="{cover[0]}" alt="" width="1280" height="720">'
            f'<span class="play">{_icon("play")}{_both("Смотреть на YouTube", "Watch on YouTube")}</span></a>'
        )

    def _episode(self, episode: Episode) -> str:
        summary = self._summary(episode, picked=True)
        n = len(episode.tracks)
        buttons = _playlist_buttons(episode, episode.title.en)
        if buttons:
            label = _both("Плейлист выпуска", "Episode playlist")
            buttons = f'<h3 class="lab">{label}</h3>{buttons}'
        show_all = ""
        if n > _ROWS_SHOWN:
            label = _both(f"Показать все {n}", f"Show all {n}")
            show_all = f'<button class="btn all" id="all" type="button">{label}</button>'
        rows = "\n".join(_track_row(i, t) for i, t in enumerate(episode.tracks, start=1))
        nothing = _both(
            "Такого трека в выпусках нет. Попробуй имя артиста.",
            "No such track in the episodes. Try the artist name.",
        )
        return (
            f'<section class="ep"><div>{self._cover(episode)}'
            f"<h2>{_both(episode.title.ru, episode.title.en)}</h2>"
            f'<p class="m">{_both(summary.ru, summary.en)}</p>{buttons}</div>'
            f'<div><div class="find"><label for="q">'
            f"{_both('Найти трек из ролика', 'Find a track from the video')}</label>"
            '<input id="q" type="search" autocomplete="off" autocorrect="off" spellcheck="false"'
            ' enterkeyhint="search" placeholder="Title, artist or number"'
            ' data-ru="Название, артист или номер"'
            ' data-en="Title, artist or number"></div>'
            f'<ul class="short" id="list">\n{rows}\n</ul>{show_all}'
            '<ul id="found" hidden></ul>'
            f'<div role="status"><p class="none" id="none" hidden>{nothing}</p></div>'
            "</div></section>"
        )

    def _others(self, current: Episode, *, is_root: bool) -> str:
        others = [e for e in self._data.episodes if e is not current]
        if not others:
            return ""
        cards = ""
        for e in others:
            cover = self._covers.get(e.youtube_video_id or "")
            picture = (
                f'<div class="th"><img src="{cover[1]}" alt="" width="320" height="180"'
                ' loading="lazy"></div>'
                if cover
                else f'<div class="th blank poster" aria-hidden="true">{e.number:02}</div>'
            )
            summary = self._summary(e, picked=False)
            cards += (
                f'<a class="card" href="{self._href(e.number)}">{picture}<div>'
                f"<b>{_both(f'Выпуск {e.number:02}', f'Episode {e.number:02}')}</b>"
                f"<small>{_both(summary.ru, summary.en)}</small></div></a>"
            )
        heading = (
            _both("Прошлые выпуски", "Past episodes")
            if is_root
            else _both("Другие выпуски", "Other episodes")
        )
        return f'<section class="old"><h2>{heading}</h2><div class="g">{cards}</div></section>'

    def _player(self) -> str:
        return (
            '<section class="player" id="player" hidden>'
            f'<h2 class="vh">{_both("Плеер", "Player")}</h2>'
            '<button class="more" id="more" type="button" aria-expanded="false"'
            f' aria-controls="about" hidden>{_both("О треке", "About the track")}'
            f"{_icon('up')}</button>"
            '<div class="about" id="about" hidden><div class="in"><div id="lines"></div>'
            f'<div id="alike"><h3>{_both("Похожи по звуку на", "Sounds like")}'
            ' <span id="like"></span></h3>'
            '<p class="why" id="why"></p><ul id="similar"></ul></div></div></div>'
            '<div class="vid" id="vid"></div>'
            '<div class="now"><p><b id="pt"></b><small id="pa"></small></p>'
            '<button class="x" id="px" type="button"><span aria-hidden="true">&times;</span>'
            f'<span class="vh">{_both("Закрыть плеер", "Close the player")}</span></button>'
            '<a class="btn hi" id="ps" target="_blank" rel="noopener">Spotify</a>'
            '<a class="btn" id="py" target="_blank" rel="noopener">YT Music</a></div></section>'
        )
