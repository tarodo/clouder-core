"""Public page: input rules and the digest that tells whether the site is out of date."""

from __future__ import annotations

import base64
import dataclasses
from datetime import date

import pytest
from pydantic import ValidationError

from collector.public_page.model import (
    Episode,
    EpisodeIn,
    Line,
    Notes,
    PageData,
    PageSettingsIn,
    Text,
    Track,
    page_digest,
    parse_youtube_id,
    track_title,
)

VID = "Q4L8aXnnhno"


@pytest.mark.parametrize(
    "value",
    [
        VID,
        f"https://www.youtube.com/watch?v={VID}",
        f"https://www.youtube.com/watch?app=desktop&v={VID}&t=10s",
        f"https://m.youtube.com/watch?v={VID}",
        f"https://music.youtube.com/watch?v={VID}",
        f"https://youtu.be/{VID}?si=abc",
        f"https://www.youtube.com/shorts/{VID}",
        f"https://www.youtube.com/live/{VID}?feature=share",
        f"https://www.youtube.com/embed/{VID}",
        f"  https://youtu.be/{VID}  ",
    ],
)
def test_youtube_links_give_the_video_id(value: str) -> None:
    assert parse_youtube_id(value) == VID


@pytest.mark.parametrize(
    "value",
    [
        "",
        "hello",
        f"https://evil.com/watch?v={VID}",
        f"https://youtube.com.evil.com/watch?v={VID}",
        "https://www.youtube.com/playlist?list=PLUZOiVHSESHo",
        "https://www.youtube.com/watch?v=short",
        "https://[broken",
    ],
)
def test_other_links_are_refused(value: str) -> None:
    assert parse_youtube_id(value) is None


@pytest.mark.parametrize(
    ("title", "mix", "expected"),
    [
        ("Blackout", "Futurebound Remix", "Blackout (Futurebound Remix)"),
        ("Vostok", "Original Mix", "Vostok"),
        ("Vostok", None, "Vostok"),
        ("Greed (VIP)", "VIP", "Greed (VIP)"),
    ],
)
def test_track_title_adds_a_meaningful_mix(title: str, mix: str | None, expected: str) -> None:
    assert track_title(title, mix) == expected


def _theme(**over) -> dict:
    return {
        "playlist_id": "p-red",
        "name": "Red Shift",
        "color": "#ff4527",
        "description": {"ru": "Нейрофанк", "en": "Neurofunk"},
    } | over


def _settings(**over) -> dict:
    return {
        "tagline": {"ru": "Лучший DnB недели", "en": "The best DnB of the week"},
        "socials": {"youtube": "https://www.youtube.com/@cLoudER_Roman"},
        "themes": [_theme(), None, None],
    } | over


def test_valid_settings_pass() -> None:
    parsed = PageSettingsIn.model_validate(_settings())
    assert parsed.themes[0] is not None and parsed.themes[0].name == "Red Shift"


@pytest.mark.parametrize(
    "over",
    [
        {"themes": [_theme(color="red"), None, None]},
        {"themes": [_theme(color="#333333"), None, None]},  # letters on the record unreadable
        {"themes": [_theme(name="One Two Three"), None, None]},
        {"themes": [_theme(name="Abcdefghijklmnopqrstu"), None, None]},
        {"themes": [_theme(), _theme(name="Again"), None]},  # one playlist, two slots
        {"themes": [_theme()]},
        {"socials": {"youtube": "http://www.youtube.com/@x"}},
        {"socials": {"instagram": "https://evil.com/x"}},
        {"socials": {"myspace": "https://myspace.com/x"}},
    ],
)
def test_bad_settings_are_refused(over: dict) -> None:
    with pytest.raises(ValidationError):
        PageSettingsIn.model_validate(_settings(**over))


def test_avatar_is_a_small_jpeg() -> None:
    def jpeg(size: int) -> str:
        return base64.b64encode(b"\xff\xd8\xff" + b"x" * size).decode()

    assert PageSettingsIn.model_validate(_settings()).avatar is None
    assert PageSettingsIn.model_validate(_settings(avatar=jpeg(10))).avatar == jpeg(10)
    svg = base64.b64encode(b"<svg onload=alert(1)>").decode()
    for bad in (svg, "not base64!", jpeg(100_000)):
        with pytest.raises(ValidationError):
            PageSettingsIn.model_validate(_settings(avatar=bad))


def _episode_in(**over) -> dict:
    return {
        "number": 4,
        "date": "2027-01-02",
        "title_ru": "В поисках дропа, выпуск 04",
        "title_en": "In Search of the Drop 04",
        "picked_from": 480,
        "youtube_url": f"https://youtu.be/{VID}",
    } | over


def test_episode_input_exposes_the_video_id() -> None:
    assert EpisodeIn.model_validate(_episode_in()).youtube_video_id == VID
    assert EpisodeIn.model_validate(_episode_in(youtube_url=None)).youtube_video_id is None
    assert EpisodeIn.model_validate(_episode_in(youtube_url="")).youtube_video_id is None


@pytest.mark.parametrize(
    "over",
    [{"number": 0}, {"title_ru": "  "}, {"youtube_url": "https://evil.com"}, {"picked_from": 0}],
)
def test_bad_episode_input_is_refused(over: dict) -> None:
    with pytest.raises(ValidationError):
        EpisodeIn.model_validate(_episode_in(**over))


def test_digest_is_stable_and_follows_content_and_design() -> None:
    track = Track("Vostok", "Lowbreaker", "sp", VID, 283_000)
    episode = Episode(
        playlist_id="p",
        playlist_name="Week 50",
        number=3,
        date=date(2026, 12, 26),
        title=Text("Выпуск", "Episode"),
        picked_from=500,
        youtube_video_id=VID,
        spotify_playlist_id="s",
        ytmusic_playlist_id="y",
        needs_republish=False,
        tracks=(track,),
    )
    data = PageData(Text("а", "b"), {}, (), (episode,))
    assert page_digest(data, "design-1") == page_digest(data, "design-1")
    assert page_digest(data, "design-1") != page_digest(data, "design-2")
    renamed = dataclasses.replace(
        data,
        episodes=(
            dataclasses.replace(episode, tracks=(dataclasses.replace(track, title="Other"),)),
        ),
    )
    assert page_digest(data, "design-1") != page_digest(renamed, "design-1")
    noted = dataclasses.replace(track, notes=Notes((Line("A", Text("а", "a")),), (), 0))
    with_notes = dataclasses.replace(
        data, episodes=(dataclasses.replace(episode, tracks=(noted,)),)
    )
    assert page_digest(data, "design-1") != page_digest(with_notes, "design-1")
    unseen = dataclasses.replace(
        data,
        episodes=(dataclasses.replace(episode, needs_republish=True, playlist_name="Renamed"),),
        notes_pending=3,
    )
    assert page_digest(data, "design-1") == page_digest(unseen, "design-1")
