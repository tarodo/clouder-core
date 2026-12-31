"""Checks the page, builds it and puts it online without ever breaking the live one.

Order of writes: assets, episode pages, `index.html`, then the pages of removed
episodes are deleted. Assets have content-based names, so a failure at any point
before `index.html` leaves the old front page working.
"""

from __future__ import annotations

import secrets
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime
from threading import Event
from typing import Any

from collector.curation import (
    PublicPageBuildError,
    PublicPageNotConfiguredError,
    PublicPageNotReadyError,
)
from collector.logging_utils import log_event
from collector.settings import PublicPageSettings

from . import notes_job
from .model import Episode, PageData, Theme, page_digest
from .render import ASSETS_DIGEST, Cover, Site, SiteFile, build_site
from .repository import PageRow, PublicPageRepository

WORKERS = 16
# The whole run has 30 s, API Gateway's limit; past it the owner gets no reason at all.
_TIMEOUT_SECONDS = 4
_COVER_SIZES = ("maxresdefault", "sddefault", "hqdefault")
_THUMB_SIZES = ("mqdefault", "hqdefault")


@dataclass(frozen=True)
class Issue:
    code: str
    message: str


@dataclass(frozen=True)
class Report:
    problems: list[Issue] = field(default_factory=list)  # publishing stops
    warnings: list[Issue] = field(default_factory=list)


def _label(item: Theme | Episode) -> str:
    if isinstance(item, Theme):
        return f"Theme {item.name}"
    return f"Episode {item.number:02} ({item.playlist_name})"


def check(data: PageData, page: PageRow | None) -> Report:
    """What the database alone can tell. No network."""
    report = Report()

    def problem(code: str, message: str) -> None:
        report.problems.append(Issue(code, message))

    def warning(code: str, message: str) -> None:
        report.warnings.append(Issue(code, message))

    if not (page and page.settings):
        problem("no_settings", "Save the page's settings first: Admin, Public page.")
    shown = {t.playlist_id for t in data.themes}
    for theme in (page.settings if page else {}).get("themes", []):
        if theme and theme["playlist_id"] not in shown:
            problem(
                "theme_gone",
                f"Theme {theme['name']}: its playlist was deleted or is no longer a master.",
            )
    items: list[Theme | Episode] = [*data.themes, *data.episodes]
    for item in items:
        kind = "theme" if isinstance(item, Theme) else "episode"
        if isinstance(item, Episode):
            if not item.youtube_video_id:
                problem("episode_no_video", f"{_label(item)}: add the YouTube link.")
            if not item.tracks:
                problem("episode_no_tracks", f"{_label(item)}: the playlist has no tracks.")
        if not item.spotify_playlist_id and not item.ytmusic_playlist_id:
            problem(
                f"{kind}_not_published",
                f"{_label(item)}: publish the playlist to Spotify or YouTube Music first.",
            )
        if item.needs_republish:
            warning(
                "needs_republish",
                f"{_label(item)}: the playlist has changes that aren't published yet.",
            )
    if not data.episodes:
        problem("no_episode", "There is no episode yet: mark a playlist as one.")
    for episode in data.episodes:
        for code, service, missing in (
            ("no_spotify_match", "Spotify", [t for t in episode.tracks if not t.spotify_id]),
            ("no_youtube_match", "YouTube", [t for t in episode.tracks if not t.video_id]),
        ):
            if missing:
                names = ", ".join(t.title for t in missing)
                warning(code, f"{_label(episode)}: no {service} match for {names}.")
    return report


class Publisher:
    def __init__(
        self,
        repo: PublicPageRepository,
        s3: Any,
        cloudfront: Any,
        http: Any,
        settings: PublicPageSettings,
        request_notes: Callable[[str], None],
    ) -> None:
        self._repo = repo
        self._s3 = s3
        self._cloudfront = cloudfront
        self._http = http
        self._settings = settings
        self._request_notes = request_notes

    def preview(self, user_id: str) -> tuple[str, Report]:
        """Builds the page at a private address, even when it isn't ready."""
        data, report = self._prepare(user_id)
        covers = self._covers(data.episodes)
        for episode in data.episodes:
            if episode.youtube_video_id and episode.youtube_video_id not in covers:
                report.problems.append(Issue("no_cover", self._no_cover(episode)))
        prefix = f"_preview/{secrets.token_urlsafe(12)}"
        site = build_site(data, covers, self._settings.url, prefix)
        self._upload(site, "no-store")
        return f"{self._settings.url.rstrip('/')}/{prefix}/", report

    def publish(self, user_id: str, now: datetime) -> tuple[str, Report]:
        data, report = self._prepare(user_id)
        if report.problems:
            raise PublicPageNotReadyError([asdict(p) for p in report.problems])
        covers = self._covers(data.episodes)
        for episode in data.episodes:
            if episode.youtube_video_id not in covers:
                raise PublicPageBuildError(self._no_cover(episode))
        self._upload(build_site(data, covers, self._settings.url), "public, max-age=60")
        try:
            self._repo.mark_published(user_id, page_digest(data, ASSETS_DIGEST), now)
            self._delete_removed({e.number for e in data.episodes})
            self._cloudfront.create_invalidation(
                DistributionId=self._settings.distribution_id,
                InvalidationBatch={
                    "CallerReference": f"{now.isoformat()}-{secrets.token_hex(4)}",
                    "Paths": {"Quantity": 1, "Items": ["/*"]},
                },
            )
        except Exception as exc:  # the new page is online already: say so, don't fail
            log_event("ERROR", "public_page_cleanup_failed", error_message=str(exc))
            report.warnings.append(
                Issue(
                    "cleanup_failed",
                    "The page is updated, but old copies may stay visible for a while."
                    " Update it again later.",
                )
            )
        return f"{self._settings.url.rstrip('/')}/", report

    def _prepare(self, user_id: str) -> tuple[PageData, Report]:
        if not self._settings.is_configured:
            raise PublicPageNotConfiguredError("The public site is not set up in this environment.")
        self._repo.ensure_owner(user_id)
        data = self._repo.load(user_id)
        report = check(data, self._repo.get_page(user_id))
        self._check_links(data, report)
        if data.notes_pending:
            self._request_notes(user_id)
            tracks = f"{data.notes_pending} track{'' if data.notes_pending == 1 else 's'}"
            report.warnings.append(
                Issue(
                    "notes_pending",
                    f"Notes for {tracks} are being prepared. Preview again in a minute.",
                )
            )
        return data, report

    def _check_links(self, data: PageData, report: Report) -> None:
        """Asks each service, without a login, whether the linked playlists exist."""
        items: list[Theme | Episode] = [*data.themes, *data.episodes[:1]]
        links = []
        for item in items:
            if item.spotify_playlist_id:
                url = f"https://open.spotify.com/playlist/{item.spotify_playlist_id}"
                links.append((item, "Spotify", "https://open.spotify.com/oembed", url))
            if item.ytmusic_playlist_id:
                url = f"https://www.youtube.com/playlist?list={item.ytmusic_playlist_id}"
                links.append((item, "YouTube Music", "https://www.youtube.com/oembed", url))

        def status(link: tuple[Theme | Episode, str, str, str]) -> int | None:
            _, _, service, url = link
            try:
                response = self._http.get(
                    service, params={"url": url, "format": "json"}, timeout=_TIMEOUT_SECONDS
                )
            except Exception:
                return None
            return int(response.status_code)

        with ThreadPoolExecutor(WORKERS) as pool:
            for (item, name, _, _), code in zip(links, pool.map(status, links), strict=True):
                if code == 404:
                    report.problems.append(
                        Issue("link_dead", f"{_label(item)}: the {name} playlist doesn't open.")
                    )
                elif code != 200:
                    report.warnings.append(
                        Issue("link_unchecked", f"{_label(item)}: couldn't check the {name} link.")
                    )

    def _covers(self, episodes: Iterable[Episode]) -> dict[str, Cover]:
        """Covers by video id, fetched every time: the owner may replace one on YouTube."""
        videos = [e.youtube_video_id for e in episodes if e.youtube_video_id]
        silent = Event()  # one unanswered request is enough: don't wait again for each cover
        with ThreadPoolExecutor(WORKERS) as pool:
            full = pool.map(lambda v: self._image(v, _COVER_SIZES, silent), videos)
            thumbs = pool.map(lambda v: self._image(v, _THUMB_SIZES, silent), videos)
            return {
                video: Cover(image, thumb)
                for video, image, thumb in zip(videos, full, thumbs, strict=True)
                if image and thumb
            }

    def _image(self, video: str, sizes: tuple[str, ...], silent: Event) -> bytes | None:
        for size in sizes:
            if silent.is_set():
                return None
            try:
                response = self._http.get(
                    f"https://i.ytimg.com/vi/{video}/{size}.jpg", timeout=_TIMEOUT_SECONDS
                )
            except Exception:
                silent.set()
                return None
            if response.status_code == 200 and response.content.startswith(b"\xff\xd8\xff"):
                return bytes(response.content)
        return None

    def _no_cover(self, episode: Episode) -> str:
        return f"{_label(episode)}: couldn't get the cover from YouTube. Is the video public?"

    def _upload(self, site: Site, page_cache: str) -> None:
        def put(file: SiteFile) -> None:
            self._s3.put_object(
                Bucket=self._settings.bucket,
                Key=file.path,
                Body=file.body,
                ContentType=file.content_type,
                CacheControl=(
                    "public, max-age=31536000, immutable" if file.immutable else page_cache
                ),
            )

        try:
            with ThreadPoolExecutor(WORKERS) as pool:
                for group in (site.assets, site.pages, [site.index]):
                    list(pool.map(put, group))
        except Exception as exc:
            log_event("ERROR", "public_page_upload_failed", error_message=str(exc))
            raise PublicPageBuildError("Couldn't upload the page. The old one is intact.") from exc

    def _delete_removed(self, numbers: set[int]) -> None:
        listing = self._s3.list_objects_v2(Bucket=self._settings.bucket, Delimiter="/")
        folders = [p["Prefix"].rstrip("/") for p in listing.get("CommonPrefixes", [])]
        gone = [f for f in folders if f.isdigit() and int(f) not in numbers]
        if gone:
            result = self._s3.delete_objects(
                Bucket=self._settings.bucket,
                Delete={"Objects": [{"Key": f"{f}/index.html"} for f in gone], "Quiet": True},
            )
            if result.get("Errors"):  # S3 reports these without failing the call
                raise RuntimeError(str(result["Errors"]))


def create_default_publisher(repo: PublicPageRepository) -> Publisher:
    import boto3
    import requests
    from botocore.config import Config

    from collector.settings import get_public_page_settings

    # boto3 waits a minute by default, longer than the request lives.
    config = Config(
        max_pool_connections=WORKERS,
        connect_timeout=2,
        read_timeout=4,
        retries={"total_max_attempts": 2, "mode": "standard"},
    )
    return Publisher(
        repo=repo,
        s3=boto3.client("s3", config=config),
        cloudfront=boto3.client("cloudfront", config=config),
        http=requests,
        settings=get_public_page_settings(),
        request_notes=notes_job.request,
    )
