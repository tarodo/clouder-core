"""Publishing: what stops it, in what order files go online, what a failure leaves behind."""

from __future__ import annotations

import threading
from dataclasses import replace
from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest
import requests

from collector.curation import (
    PublicPageBuildError,
    PublicPageNotConfiguredError,
    PublicPageNotReadyError,
)
from collector.public_page.model import Episode, PageData, Text, Theme, Track, page_digest
from collector.public_page.publish import WORKERS, Publisher, check, create_default_publisher
from collector.public_page.render import ASSETS_DIGEST
from collector.settings import PublicPageSettings

NOW = datetime(2026, 12, 30, tzinfo=UTC)
JPEG = b"\xff\xd8\xffcover"
SETTINGS = PublicPageSettings(
    PUBLIC_PAGE_BUCKET="b", PUBLIC_PAGE_DISTRIBUTION_ID="D", PUBLIC_PAGE_URL="https://example.com"
)
_THEME = Theme("m1", "Red Shift", "#ff4527", Text("р", "e"), "spr", "ytr")
_TRACK = Track("Vostok", "Lowbreaker", "sp1", "chCs36OYENQ", 200_000)


def _episode(number: int, **over) -> Episode:
    return replace(
        Episode(
            playlist_id=f"p{number}",
            playlist_name=f"Week {number}",
            number=number,
            date=date(2026, 12, 26),
            title=Text("В", "E"),
            picked_from=None,
            youtube_video_id=f"video{number:06}",
            spotify_playlist_id=f"spl{number}",
            ytmusic_playlist_id=f"ypl{number}",
            needs_republish=False,
            tracks=(_TRACK,),
        ),
        **over,
    )


def _data(*episodes: Episode, themes: tuple[Theme, ...] = (_THEME,)) -> PageData:
    return PageData(Text("Т", "The best"), {}, themes, episodes)


def _page(*playlist_ids: str) -> SimpleNamespace:
    themes = [{"playlist_id": p, "name": f"Slot {p}"} for p in playlist_ids]
    return SimpleNamespace(settings={"themes": [*themes, None]})


class FakeRepo:
    def __init__(self, data: PageData, page=None) -> None:
        self.data, self.page, self.published = data, page or _page("m1"), []

    def ensure_owner(self, user_id):
        pass

    def get_page(self, user_id):
        return self.page

    def load(self, user_id):
        return self.data

    def mark_published(self, user_id, digest, now):
        self.published.append(digest)


class FakeS3:
    def __init__(self, *existing: str, fail_on: str = "") -> None:
        self.objects = {key: {} for key in existing}
        self.log: list[str] = []
        self._fail_on, self._lock = fail_on, threading.Lock()

    def put_object(self, *, Bucket, Key, **kw):
        if Key == self._fail_on:
            raise RuntimeError("s3 is down")
        with self._lock:
            self.objects[Key] = kw
            self.log.append(f"put {Key}")

    def list_objects_v2(self, *, Bucket, Delimiter):
        folders = {k.split("/")[0] + "/" for k in self.objects if "/" in k}
        return {"CommonPrefixes": [{"Prefix": p} for p in sorted(folders)]}

    def delete_objects(self, *, Bucket, Delete):
        for item in Delete["Objects"]:
            self.objects.pop(item["Key"], None)
            self.log.append(f"delete {item['Key']}")
        return {}


class FakeCloudFront:
    def __init__(self) -> None:
        self.paths: list[list[str]] = []

    def create_invalidation(self, *, DistributionId, InvalidationBatch):
        self.paths.append(InvalidationBatch["Paths"]["Items"])


class FakeHttp:
    """Answers every URL with 200 and a JPEG unless `answers` has a matching piece."""

    def __init__(self, answers: dict[str, object] | None = None) -> None:
        self.answers, self.urls = answers or {}, []

    def get(self, url, *, params=None, timeout):
        assert timeout <= 5
        full = f"{url}?{params}" if params else url
        self.urls.append(full)
        answer = next((a for piece, a in self.answers.items() if piece in full), 200)
        if isinstance(answer, Exception):
            raise answer
        return SimpleNamespace(status_code=answer, content=JPEG + url.encode())


def _publisher(data: PageData, **over) -> Publisher:
    parts = {
        "repo": FakeRepo(data),
        "s3": FakeS3(),
        "cloudfront": FakeCloudFront(),
        "http": FakeHttp(),
        "settings": SETTINGS,
        "request_notes": lambda user_id: None,
    }
    return Publisher(**(parts | over))


def _codes(issues) -> list[str]:
    return [i.code for i in issues]


def test_a_complete_page_has_nothing_to_report() -> None:
    report = check(_data(_episode(3), _episode(2)), _page("m1"))
    assert report.problems == [] and report.warnings == []


def test_every_problem_is_listed_at_once() -> None:
    unlinked = {"spotify_playlist_id": None, "ytmusic_playlist_id": None}
    data = _data(
        _episode(3, youtube_video_id=None, tracks=()),
        _episode(2, **unlinked),
        themes=(replace(_THEME, **unlinked),),
    )
    report = check(data, _page("m1", "gone"))
    assert _codes(report.problems) == [
        "theme_gone",
        "theme_not_published",
        "episode_no_video",
        "episode_no_tracks",
        "episode_not_published",
    ]
    assert "Slot gone" in report.problems[0].message
    assert "Episode 03" in report.problems[2].message and "Week 3" in report.problems[2].message
    assert _codes(check(_data(), _page("m1")).problems) == ["no_episode"]


@pytest.mark.parametrize("page", [None, SimpleNamespace(settings={})])
def test_unsaved_settings_stop_publishing(page) -> None:
    report = check(_data(_episode(3), themes=()), page)
    assert _codes(report.problems) == ["no_settings"]


def test_one_service_is_enough() -> None:
    data = _data(
        _episode(3, spotify_playlist_id=None), themes=(replace(_THEME, ytmusic_playlist_id=None),)
    )
    assert check(data, _page("m1")).problems == []


def test_unpublished_changes_and_missing_matches_only_warn() -> None:
    data = _data(
        _episode(
            3,
            needs_republish=True,
            tracks=(
                replace(_TRACK, title="Lost A", spotify_id=None),
                replace(_TRACK, title="Lost B", video_id=None),
            ),
        ),
        themes=(replace(_THEME, needs_republish=True),),
    )
    report = check(data, _page("m1"))
    assert report.problems == []
    assert _codes(report.warnings) == [
        "needs_republish",
        "needs_republish",
        "no_spotify_match",
        "no_youtube_match",
    ]
    assert "Lost A" in report.warnings[2].message and "Lost B" not in report.warnings[2].message
    assert "Lost B" in report.warnings[3].message


def test_a_dead_link_blocks_and_an_outage_warns() -> None:
    http = FakeHttp({"spl3": 404, "ypl3": 500, "spr": requests.Timeout("slow")})
    s3 = FakeS3()
    publisher = _publisher(_data(_episode(3), _episode(2)), http=http, s3=s3)
    with pytest.raises(PublicPageNotReadyError) as error:
        publisher.publish("u", NOW)
    assert [p["code"] for p in error.value.problems] == ["link_dead"]
    assert "Spotify" in error.value.problems[0]["message"]
    assert s3.log == []
    asked = [u for u in http.urls if "oembed" in u]
    assert len(asked) == 4 and not any("spl2" in u or "ypl2" in u for u in asked)

    http.answers["spl3"] = 200
    _, report = publisher.publish("u", NOW)
    assert _codes(report.warnings) == ["link_unchecked", "link_unchecked"]


def test_index_goes_last_and_old_pages_go_after_it() -> None:
    s3 = FakeS3("7/index.html", "assets/old.css", "_preview/tok/index.html", "index.html")
    cloudfront, repo = FakeCloudFront(), FakeRepo(_data(_episode(3), _episode(2)))
    url, _ = _publisher(repo.data, repo=repo, s3=s3, cloudfront=cloudfront).publish("u", NOW)
    assert url == "https://example.com/"

    kinds = [
        "asset" if "assets/" in e else "index" if e == "put index.html" else e.split()[0]
        for e in s3.log
    ]
    assert kinds == ["asset"] * kinds.count("asset") + ["put"] * 3 + ["index", "delete"]
    assert s3.log[-1] == "delete 7/index.html"
    assert {"assets/old.css", "_preview/tok/index.html"} <= set(s3.objects)
    assert cloudfront.paths == [["/*"]]
    assert repo.published == [page_digest(repo.data, ASSETS_DIGEST)]

    assert s3.objects["index.html"]["CacheControl"] == "public, max-age=60"
    assert s3.objects["index.html"]["ContentType"] == "text/html; charset=utf-8"
    css = next(v for k, v in s3.objects.items() if k.startswith("assets/page.") and "css" in k)
    assert css["CacheControl"] == "public, max-age=31536000, immutable"


@pytest.mark.parametrize("broken", ["2/index.html", "404.html"])
def test_a_failed_upload_leaves_the_old_front_page(broken: str) -> None:
    s3 = FakeS3("7/index.html", fail_on=broken)
    repo = FakeRepo(_data(_episode(3), _episode(2)))
    with pytest.raises(PublicPageBuildError):
        _publisher(repo.data, repo=repo, s3=s3).publish("u", NOW)
    assert "put index.html" not in s3.log and "7/index.html" in s3.objects
    assert repo.published == []


def test_trouble_after_the_switch_is_a_warning() -> None:
    cloudfront = SimpleNamespace(create_invalidation=lambda **_: 1 / 0)
    repo = FakeRepo(_data(_episode(3)))
    _, report = _publisher(repo.data, repo=repo, cloudfront=cloudfront).publish("u", NOW)
    assert _codes(report.warnings) == ["cleanup_failed"] and repo.published


def test_a_database_error_after_the_switch_is_a_warning_too() -> None:
    repo, s3 = FakeRepo(_data(_episode(3))), FakeS3()
    repo.mark_published = lambda *_: 1 / 0
    _, report = _publisher(repo.data, repo=repo, s3=s3).publish("u", NOW)
    assert "put index.html" in s3.log and _codes(report.warnings) == ["cleanup_failed"]


def test_a_silent_youtube_is_asked_once_per_worker_not_for_every_cover() -> None:
    """Otherwise the waits add up past the 30 s the request has, and no reason is shown."""
    http = FakeHttp({"i.ytimg.com": requests.Timeout("slow")})
    publisher = _publisher(_data(*(_episode(n) for n in range(60, 0, -1))), http=http)
    with pytest.raises(PublicPageBuildError, match="cover"):
        publisher.publish("u", NOW)
    assert len([u for u in http.urls if "i.ytimg.com" in u]) <= WORKERS


def test_the_aws_clients_give_up_before_the_request_does() -> None:
    publisher = create_default_publisher(FakeRepo(_data()))
    for client in (publisher._s3, publisher._cloudfront):
        config = client.meta.config
        attempts = config.retries["total_max_attempts"]
        assert attempts * (config.connect_timeout + config.read_timeout) <= 12


def test_cover_falls_back_to_a_smaller_one() -> None:
    http = FakeHttp({"maxresdefault": 404})
    s3 = FakeS3()
    _publisher(_data(_episode(3)), http=http, s3=s3).publish("u", NOW)
    full = next(v["Body"] for k, v in s3.objects.items() if "/cover-" in k)
    thumb = next(v["Body"] for k, v in s3.objects.items() if "/thumb-" in k)
    assert full.endswith(b"sddefault.jpg") and thumb.endswith(b"mqdefault.jpg")


def test_no_cover_stops_publishing() -> None:
    s3 = FakeS3()
    publisher = _publisher(_data(_episode(3)), http=FakeHttp({"i.ytimg.com": 404}), s3=s3)
    with pytest.raises(PublicPageBuildError, match="Episode 03"):
        publisher.publish("u", NOW)
    assert s3.log == []


def test_preview_shows_a_page_that_is_not_ready() -> None:
    s3, cloudfront = FakeS3("7/index.html"), FakeCloudFront()
    repo = FakeRepo(_data(_episode(3, tracks=()), _episode(2)))
    http = FakeHttp({"video000002": 404})
    url, report = _publisher(repo.data, repo=repo, s3=s3, cloudfront=cloudfront, http=http).preview(
        "u"
    )
    assert url.startswith("https://example.com/_preview/") and url.endswith("/")
    folder = url.removeprefix("https://example.com/")
    assert f"put {folder}index.html" in s3.log and "put index.html" not in s3.log
    assert all(e.startswith((f"put {folder}", "put assets/")) for e in s3.log)
    assert s3.objects[f"{folder}index.html"]["CacheControl"] == "no-store"
    assert _codes(report.problems) == ["episode_no_tracks", "no_cover"]
    assert cloudfront.paths == [] and repo.published == []


@pytest.mark.parametrize("run", ["preview", "publish"])
def test_missing_notes_warn_and_are_asked_for(run) -> None:
    def go(pending: int):
        asked: list[str] = []
        data = replace(_data(_episode(3)), notes_pending=pending)
        publisher = _publisher(data, request_notes=asked.append)
        args = ("u1", NOW) if run == "publish" else ("u1",)
        _, report = getattr(publisher, run)(*args)
        return asked, report

    asked, report = go(3)
    assert asked == ["u1"] and report.problems == []
    (warning,) = report.warnings
    assert warning.code == "notes_pending"
    assert warning.message == ("Notes for 3 tracks are being prepared. Preview again in a minute.")
    assert go(1)[1].warnings[0].message.startswith("Notes for 1 track are ")
    assert go(0) == ([], type(report)())


def test_without_a_bucket_it_says_so() -> None:
    publisher = _publisher(_data(_episode(3)), settings=PublicPageSettings())
    for call in (lambda: publisher.preview("u"), lambda: publisher.publish("u", NOW)):
        with pytest.raises(PublicPageNotConfiguredError):
            call()
