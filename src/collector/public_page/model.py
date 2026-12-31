"""What the public page shows, and the rules for what the owner may type in."""

from __future__ import annotations

import base64
import hashlib
import json
import re
from dataclasses import asdict, dataclass, replace
from datetime import date
from urllib.parse import parse_qs, urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

THEME_SLOTS = 3
_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}
_SOCIAL_HOSTS = {
    "youtube": {"youtube.com"},
    "instagram": {"instagram.com"},
    "tiktok": {"tiktok.com"},
    "telegram": {"t.me", "telegram.me"},
}
SOCIALS = tuple(_SOCIAL_HOSTS)
INK = "#0c0c0c"  # the record and the letters on a sleeve
_MIN_CONTRAST = 4.5
_MAX_AVATAR_BYTES = 100_000


@dataclass(frozen=True)
class Text:
    ru: str
    en: str


@dataclass(frozen=True)
class Line:
    """One artist or label of a track, in one sentence."""

    name: str
    text: Text


@dataclass(frozen=True)
class Notes:
    lines: tuple[Line, ...]
    similar: tuple[Track, ...]
    compared: int  # tracks the similar ones were chosen from


@dataclass(frozen=True)
class Track:
    title: str
    artists: str
    spotify_id: str | None
    video_id: str | None
    length_ms: int | None
    notes: Notes | None = None


@dataclass(frozen=True)
class Theme:
    playlist_id: str
    name: str
    color: str
    description: Text
    spotify_playlist_id: str | None
    ytmusic_playlist_id: str | None
    needs_republish: bool = False


@dataclass(frozen=True)
class Episode:
    playlist_id: str
    playlist_name: str
    number: int
    date: date
    title: Text
    picked_from: int | None
    youtube_video_id: str | None
    spotify_playlist_id: str | None
    ytmusic_playlist_id: str | None
    needs_republish: bool
    tracks: tuple[Track, ...]


@dataclass(frozen=True)
class PageData:
    tagline: Text
    socials: dict[str, str]
    themes: tuple[Theme, ...]
    episodes: tuple[Episode, ...]  # newest first
    avatar: str | None = None  # base64 JPEG; None = the portrait shipped with the page
    notes_pending: int = 0  # tracks whose notes aren't ready


def parse_youtube_id(value: str) -> str | None:
    """The video id of a YouTube link (watch, short, live, embed, youtu.be) or a bare id."""
    value = value.strip()
    if _VIDEO_ID.fullmatch(value):
        return value
    try:
        url = urlsplit(value)
        host = (url.hostname or "").lower()
    except ValueError:
        return None
    if url.scheme not in ("http", "https"):
        return None
    parts = [p for p in url.path.split("/") if p]
    candidate = ""
    if host in ("youtu.be", "www.youtu.be") and parts:
        candidate = parts[0]
    elif host in _YOUTUBE_HOSTS:
        if parts == ["watch"]:
            candidate = parse_qs(url.query).get("v", [""])[0]
        elif len(parts) == 2 and parts[0] in ("shorts", "live", "embed"):
            candidate = parts[1]
    return candidate if _VIDEO_ID.fullmatch(candidate) else None


def track_title(title: str, mix_name: str | None) -> str:
    mix = (mix_name or "").strip()
    if not mix or mix.lower() == "original mix" or f"({mix.lower()})" in title.lower():
        return title
    return f"{title} ({mix})"


def page_digest(data: PageData, design: str) -> str:
    """Changes when what the page shows, or the page's own code (`design`), does."""
    data = replace(  # without what the page doesn't show
        data,
        themes=tuple(replace(t, needs_republish=False) for t in data.themes),
        episodes=tuple(replace(e, needs_republish=False, playlist_name="") for e in data.episodes),
        notes_pending=0,
    )
    content = json.dumps(asdict(data), default=str, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(f"{design}\n{content}".encode()).hexdigest()


def _luminance(color: str) -> float:
    channels = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a: str, b: str) -> float:
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class TextIn(_Input):
    ru: str = Field(min_length=1, max_length=200)
    en: str = Field(min_length=1, max_length=200)


class ThemeIn(_Input):
    playlist_id: str = Field(min_length=1, max_length=36)
    name: str = Field(min_length=1, max_length=20)
    color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    description: TextIn

    @field_validator("name")
    @classmethod
    def _two_lines(cls, value: str) -> str:
        if len(value.split()) > 2:
            raise ValueError("A theme name is one or two words: each word is a line on the sleeve.")
        return value

    @field_validator("color")
    @classmethod
    def _readable(cls, value: str) -> str:
        if _contrast(value, INK) < _MIN_CONTRAST:
            raise ValueError("Pick a lighter colour: the letters are unreadable on it.")
        return value.lower()


class PageSettingsIn(_Input):
    tagline: TextIn
    socials: dict[str, str]
    themes: list[ThemeIn | None] = Field(min_length=THEME_SLOTS, max_length=THEME_SLOTS)
    avatar: str | None = None

    @field_validator("avatar")
    @classmethod
    def _small_jpeg(cls, value: str | None) -> str | None:
        if not value:
            return None
        try:
            image = base64.b64decode(value, validate=True)
        except ValueError:
            image = b""
        if not image.startswith(b"\xff\xd8\xff") or len(image) > _MAX_AVATAR_BYTES:
            raise ValueError("The avatar must be a JPEG of at most 100 KB.")
        return value

    @field_validator("socials")
    @classmethod
    def _own_hosts(cls, value: dict[str, str]) -> dict[str, str]:
        links: dict[str, str] = {}
        for name, raw in value.items():
            if name not in _SOCIAL_HOSTS:
                raise ValueError(f"Unknown social network: {name}.")
            link = raw.strip()
            if not link:
                continue
            url = urlsplit(link)
            host = (url.hostname or "").lower().removeprefix("www.")
            if url.scheme != "https" or host not in _SOCIAL_HOSTS[name]:
                raise ValueError(f"Paste the full https link to the {name} profile.")
            links[name] = link
        return links

    @model_validator(mode="after")
    def _one_slot_each(self) -> PageSettingsIn:
        ids = [t.playlist_id for t in self.themes if t]
        if len(ids) != len(set(ids)):
            raise ValueError("A playlist can take only one theme slot.")
        return self


class PageLineIn(_Input):
    # Absent: the text stays. Empty: the translator's again.
    ru: str | None = Field(default=None, max_length=200)
    hidden: bool


class EpisodeIn(_Input):
    number: int = Field(ge=1, le=9999)
    date: date
    title_ru: str = Field(min_length=1, max_length=120)
    title_en: str = Field(min_length=1, max_length=120)
    picked_from: int | None = Field(default=None, ge=1, le=1_000_000)
    youtube_url: str | None = None

    @field_validator("youtube_url")
    @classmethod
    def _youtube_only(cls, value: str | None) -> str | None:
        if not value:
            return None
        if parse_youtube_id(value) is None:
            raise ValueError("That isn't a link to a YouTube video.")
        return value

    @property
    def youtube_video_id(self) -> str | None:
        return parse_youtube_id(self.youtube_url) if self.youtube_url else None
