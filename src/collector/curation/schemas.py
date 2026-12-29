"""Request schemas for curation HTTP endpoints (spec-C)."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .playlists_service import TrackPlacement

YT_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


class CreateCategoryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1)


class RenameCategoryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1)


class ReorderCategoriesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category_ids: list[str]


class AddTrackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    track_id: str = Field(min_length=1)
    # Undo of a removal: put the row back as it was (order by added_at, block link).
    added_at: datetime | None = None
    source_triage_block_id: str | None = Field(default=None, min_length=1)


# ----------------------- spec-D triage schemas -----------------------


class CreateTriageBlockIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    style_id: str = Field(..., min_length=36, max_length=36)
    name: str = Field(..., min_length=1, max_length=128)
    date_from: date
    date_to: date
    old_offset_weeks: int = Field(default=0, ge=0, le=520)
    include_disliked_labels: bool = Field(default=True)
    include_disliked_artists: bool = Field(default=True)
    compilations_to_not: bool = Field(default=True)
    include_favorites: bool = Field(default=True)
    ai_to_discard: bool = Field(default=True)
    # the AI level (1-3) from which a label's / an artist's tracks go to NOT; None = off
    ai_labels_min_level: int | None = Field(default=None, ge=1, le=3)
    ai_artists_min_level: int | None = Field(default=None, ge=1, le=3)

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("name must not be blank")
        return v

    @model_validator(mode="after")
    def _check_date_range(self) -> CreateTriageBlockIn:
        if self.date_to < self.date_from:
            raise ValueError("date_to must be >= date_from")
        return self


class MoveTracksIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    from_bucket_id: str = Field(..., min_length=36, max_length=36)
    to_bucket_id: str = Field(..., min_length=36, max_length=36)
    track_ids: list[str] = Field(..., min_length=1, max_length=1000)

    @field_validator("track_ids")
    @classmethod
    def _all_uuid_shape(cls, v: list[str]) -> list[str]:
        for t in v:
            if len(t) != 36:
                raise ValueError(f"track_id must be 36 chars: {t!r}")
        return v


class TransferTracksIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_bucket_id: str = Field(..., min_length=36, max_length=36)
    track_ids: list[str] = Field(..., min_length=1, max_length=1000)

    @field_validator("track_ids")
    @classmethod
    def _all_uuid_shape(cls, v: list[str]) -> list[str]:
        for t in v:
            if len(t) != 36:
                raise ValueError(f"track_id must be 36 chars: {t!r}")
        return v


# ----------------------- Playlists (spec 2026-05-11) -----------------------


class CreatePlaylistIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(..., min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=300)
    is_public: bool = True  # new playlists are public by default (toggle to change)
    is_master: bool = False


class PatchPlaylistIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=300)
    is_public: bool | None = None
    status: Literal["active", "completed"] | None = None
    is_master: bool | None = None

    @model_validator(mode="after")
    def _at_least_one_field(self) -> PatchPlaylistIn:
        if (
            self.name is None
            and self.description is None
            and self.is_public is None
            and self.status is None
            and self.is_master is None
        ):
            raise ValueError(
                "At least one of name/description/is_public/status/is_master must be set"
            )
        return self


class AddTracksIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    track_ids: list[str] = Field(..., min_length=1, max_length=1000)
    placement: TrackPlacement = "bottom"


class ReorderPlaylistTracksIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    track_ids: list[str]


class MergeIntoMasterIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    master_playlist_id: str = Field(..., min_length=1)
    placement: TrackPlacement = "top"


class MoveTrackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    track_id: str = Field(..., min_length=1)
    position: int = Field(..., ge=0)


class ImportSpotifyTracksIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    spotify_refs: list[str] = Field(..., min_length=1, max_length=50)


class ImportSpotifyPlaylistIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    spotify_ref: str = Field(..., min_length=1)
    name: str | None = Field(default=None, max_length=100)


class PublishPlaylistIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm_overwrite: bool = False


class CoverUploadUrlIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content_type: str = Field(..., pattern=r"^image/jpeg$")


# ----------------------- YT Music match review -----------------------


class ResolveMatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vendor: str = Field(..., min_length=1)
    action: Literal["accept", "reject"]
    vendor_track_id: str | None = None

    @model_validator(mode="after")
    def _check_accept_has_valid_id(self) -> ResolveMatchIn:
        if self.action == "accept" and (
            not self.vendor_track_id or not YT_VIDEO_ID_RE.match(self.vendor_track_id)
        ):
            raise ValueError("accept requires a valid 11-char vendor_track_id")
        return self
