"""SQLAlchemy models used as schema source of truth for Alembic."""

from __future__ import annotations

from datetime import date as date_type
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    REAL,
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    PrimaryKeyConstraint,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


# The AI level of a label / artist from its counts (migration 46): 1 = at least one flagged track,
# 2 = 25-50% of the checked ones, 3 = over half.
AI_LEVEL = (
    "CASE WHEN ai_tracks = 0 THEN NULL WHEN ai_tracks * 2 > ai_checked THEN 3"
    " WHEN ai_tracks * 4 >= ai_checked THEN 2 ELSE 1 END"
)


class IngestRun(Base):
    __tablename__ = "ingest_runs"

    run_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    style_id: Mapped[int] = mapped_column(Integer, nullable=False)
    iso_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    iso_week: Mapped[int | None] = mapped_column(Integer, nullable=True)
    week_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    week_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    period_start: Mapped[date_type | None] = mapped_column(Date, nullable=True)
    period_end: Mapped[date_type | None] = mapped_column(Date, nullable=True)
    is_custom_range: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    raw_s3_key: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    item_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    processed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text)
    meta: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))


class SourceEntity(Base):
    __tablename__ = "source_entities"
    __table_args__ = (
        PrimaryKeyConstraint("source", "entity_type", "external_id"),
        Index("idx_source_entities_run", "last_run_id"),
    )

    source: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    external_id: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str | None] = mapped_column(Text)
    normalized_name: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_run_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("ingest_runs.run_id"), nullable=True
    )


class SourceRelation(Base):
    __tablename__ = "source_relations"
    __table_args__ = (
        PrimaryKeyConstraint(
            "source",
            "from_entity_type",
            "from_external_id",
            "relation_type",
            "to_entity_type",
            "to_external_id",
        ),
    )

    source: Mapped[str] = mapped_column(String(32), nullable=False)
    from_entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    from_external_id: Mapped[str] = mapped_column(String(64), nullable=False)
    relation_type: Mapped[str] = mapped_column(String(64), nullable=False)
    to_entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    to_external_id: Mapped[str] = mapped_column(String(64), nullable=False)
    last_run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("ingest_runs.run_id"), nullable=False
    )


class ClouderArtist(Base):
    __tablename__ = "clouder_artists"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_name: Mapped[str] = mapped_column(Text, nullable=False)
    is_ai_suspected: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    # AI reputation (migration 46): track counts and the level generated from them
    ai_total: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    ai_checked: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    ai_tracks: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    ai_level: Mapped[int | None] = mapped_column(SmallInteger, Computed(AI_LEVEL, persisted=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ClouderLabel(Base):
    __tablename__ = "clouder_labels"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_name: Mapped[str] = mapped_column(Text, nullable=False)
    is_ai_suspected: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    # AI reputation (migration 46): track counts and the level generated from them
    ai_total: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    ai_checked: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    ai_tracks: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    ai_level: Mapped[int | None] = mapped_column(SmallInteger, Computed(AI_LEVEL, persisted=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ClouderStyle(Base):
    __tablename__ = "clouder_styles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_name: Mapped[str] = mapped_column(Text, nullable=False)
    is_hidden: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("FALSE"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ClouderAlbum(Base):
    __tablename__ = "clouder_albums"
    __table_args__ = (
        Index("idx_album_match", "normalized_title", "release_date", "label_id"),
        Index("ix_clouder_albums_label", "label_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_title: Mapped[str] = mapped_column(Text, nullable=False)
    release_date: Mapped[date_type | None] = mapped_column(Date)
    label_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("clouder_labels.id"))
    release_type: Mapped[str | None] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ClouderTrack(Base):
    __tablename__ = "clouder_tracks"
    __table_args__ = (
        Index("idx_tracks_isrc", "isrc", postgresql_where=text("isrc IS NOT NULL")),
        Index(
            "idx_tracks_spotify_id",
            "spotify_id",
            postgresql_where=text("spotify_id IS NOT NULL"),
        ),
        Index(
            "idx_tracks_spotify_release_date",
            "spotify_release_date",
            postgresql_where=text("spotify_release_date IS NOT NULL"),
        ),
        Index(
            "ix_clouder_tracks_youtube_unsearched",
            text("publish_date DESC NULLS LAST"),
            text("created_at DESC"),
            "id",
            postgresql_where=text("youtube_searched_at IS NULL"),
        ),
        # Kept by triggers on track_analyses / vendor_track_map (migration 52).
        Index(
            "ix_clouder_tracks_analysis_pending",
            text("publish_date DESC NULLS LAST"),
            text("created_at DESC"),
            "id",
            postgresql_include=["length_ms"],
            postgresql_where=text("analysis_pending"),
        ),
        Index("ix_clouder_tracks_album", "album_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_title: Mapped[str] = mapped_column(Text, nullable=False)
    mix_name: Mapped[str | None] = mapped_column(Text)
    isrc: Mapped[str | None] = mapped_column(String(64))
    bpm: Mapped[int | None] = mapped_column(Integer)
    length_ms: Mapped[int | None] = mapped_column(Integer)
    publish_date: Mapped[date_type | None] = mapped_column(Date)
    album_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("clouder_albums.id"))
    style_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("clouder_styles.id"))
    spotify_id: Mapped[str | None] = mapped_column(String(64))
    spotify_searched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    youtube_searched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    release_type: Mapped[str | None] = mapped_column(String(16))
    key_name: Mapped[str | None] = mapped_column(Text)
    key_camelot: Mapped[str | None] = mapped_column(String(8))
    spotify_release_date: Mapped[date_type | None] = mapped_column(Date)
    is_ai_suspected: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    origin: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'beatport'"))
    analysis_pending: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ClouderTrackArtist(Base):
    __tablename__ = "clouder_track_artists"
    __table_args__ = (
        PrimaryKeyConstraint("track_id", "artist_id", "role"),
        Index("ix_clouder_track_artists_artist", "artist_id"),
    )

    track_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("clouder_tracks.id"), nullable=False
    )
    artist_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("clouder_artists.id"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False, server_default=text("'main'"))


class IdentityMap(Base):
    __tablename__ = "identity_map"
    __table_args__ = (
        PrimaryKeyConstraint("source", "entity_type", "external_id"),
        Index("idx_identity_map_clouder", "clouder_entity_type", "clouder_id"),
    )

    source: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    external_id: Mapped[str] = mapped_column(String(64), nullable=False)
    clouder_entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    clouder_id: Mapped[str] = mapped_column(String(36), nullable=False)
    match_type: Mapped[str] = mapped_column(String(32), nullable=False)
    confidence: Mapped[Decimal] = mapped_column(Numeric(4, 3), nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class VendorTrackMap(Base):
    __tablename__ = "vendor_track_map"
    __table_args__ = (
        PrimaryKeyConstraint("clouder_track_id", "vendor", name="pk_vendor_track_map"),
        Index("idx_vtm_vendor_track", "vendor", "clouder_track_id"),
    )

    clouder_track_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("clouder_tracks.id"), nullable=False
    )
    vendor: Mapped[str] = mapped_column(String(32), nullable=False)
    vendor_track_id: Mapped[str] = mapped_column(String(128), nullable=False)
    match_type: Mapped[str] = mapped_column(String(32), nullable=False)
    confidence: Mapped[Decimal] = mapped_column(Numeric(4, 3), nullable=False)
    matched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)


class MatchReviewQueue(Base):
    __tablename__ = "match_review_queue"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    clouder_track_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("clouder_tracks.id"), nullable=False
    )
    vendor: Mapped[str] = mapped_column(String(32), nullable=False)
    candidates: Mapped[dict] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class User(Base):
    __tablename__ = "users"
    __table_args__ = (Index("idx_users_spotify_id", "spotify_id", unique=True),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    spotify_id: Mapped[str] = mapped_column(String(64), nullable=False)
    display_name: Mapped[str | None] = mapped_column(Text)
    email: Mapped[str | None] = mapped_column(Text)
    is_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("FALSE"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class UserStylePref(Base):
    __tablename__ = "clouder_user_style_prefs"
    __table_args__ = (
        PrimaryKeyConstraint("user_id", "style_id", name="pk_user_style_prefs"),
        Index("idx_user_style_prefs_user_position", "user_id", "position"),
        CheckConstraint("position >= 0", name="ck_user_style_prefs_position_nonneg"),
    )

    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE", name="fk_user_style_prefs_user"),
        nullable=False,
    )
    style_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("clouder_styles.id", ondelete="CASCADE", name="fk_user_style_prefs_style"),
        nullable=False,
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class UserSession(Base):
    __tablename__ = "user_sessions"
    __table_args__ = (
        Index("idx_user_sessions_user", "user_id"),
        Index("idx_user_sessions_expires", "expires_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    refresh_token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    user_agent: Mapped[str | None] = mapped_column(Text)
    ip_address: Mapped[str | None] = mapped_column(String(45))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserVendorToken(Base):
    __tablename__ = "user_vendor_tokens"
    __table_args__ = (PrimaryKeyConstraint("user_id", "vendor", name="pk_user_vendor_tokens"),)

    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    vendor: Mapped[str] = mapped_column(String(32), nullable=False)
    access_token_enc: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    refresh_token_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    data_key_enc: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    scope: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class TriageBlock(Base):
    __tablename__ = "triage_blocks"
    __table_args__ = (
        Index(
            "idx_triage_blocks_user_style_status",
            "user_id",
            "style_id",
            "status",
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "idx_triage_blocks_user_created",
            "user_id",
            text("created_at DESC"),
            postgresql_where=text("deleted_at IS NULL"),
        ),
        CheckConstraint("date_to >= date_from", name="ck_triage_blocks_date_range"),
        CheckConstraint(
            "status IN ('IN_PROGRESS','FINALIZED')",
            name="ck_triage_blocks_status",
        ),
        CheckConstraint(
            "old_offset_weeks >= 0",
            name="ck_triage_blocks_old_offset_weeks_nonneg",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    style_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("clouder_styles.id"), nullable=False
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    date_from: Mapped[date_type] = mapped_column(Date, nullable=False)
    date_to: Mapped[date_type] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'IN_PROGRESS'")
    )
    old_offset_weeks: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    include_disliked_labels: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    include_disliked_artists: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    compilations_to_not: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("TRUE")
    )
    include_favorites: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    ai_to_discard: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("TRUE")
    )
    # the AI level from which creation sends a label's / an artist's tracks to NOT; NULL = off
    ai_labels_min_level: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    ai_artists_min_level: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finalized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TriageBucket(Base):
    __tablename__ = "triage_buckets"
    __table_args__ = (
        Index("idx_triage_buckets_block", "triage_block_id"),
        Index(
            "idx_triage_buckets_category",
            "category_id",
            postgresql_where=text("category_id IS NOT NULL"),
        ),
        Index(
            "uq_triage_buckets_block_category",
            "triage_block_id",
            "category_id",
            unique=True,
            postgresql_where=text("category_id IS NOT NULL"),
        ),
        Index(
            "uq_triage_buckets_block_type_tech",
            "triage_block_id",
            "bucket_type",
            unique=True,
            postgresql_where=text("bucket_type <> 'STAGING'"),
        ),
        CheckConstraint(
            "bucket_type IN ('NEW','OLD','NOT','DISCARD','UNCLASSIFIED','STAGING','FAV')",
            name="ck_triage_buckets_type",
        ),
        CheckConstraint(
            "(bucket_type = 'STAGING') = (category_id IS NOT NULL)",
            name="ck_triage_buckets_staging_category",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    triage_block_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("triage_blocks.id", ondelete="CASCADE"),
        nullable=False,
    )
    bucket_type: Mapped[str] = mapped_column(String(16), nullable=False)
    category_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("categories.id", ondelete="RESTRICT")
    )
    inactive: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("FALSE"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class TriageBucketTrack(Base):
    __tablename__ = "triage_bucket_tracks"
    __table_args__ = (
        Index(
            "idx_triage_bucket_tracks_bucket_added",
            "triage_bucket_id",
            text("added_at DESC"),
            "track_id",
        ),
    )

    triage_bucket_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("triage_buckets.id", ondelete="CASCADE"),
        primary_key=True,
    )
    track_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("clouder_tracks.id"), primary_key=True
    )
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class UserTag(Base):
    __tablename__ = "user_tags"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "normalized_name",
            name="uq_user_tags_user_normalized_name",
        ),
        Index("idx_user_tags_user_id", "user_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE", name="fk_user_tags_user"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_name: Mapped[str] = mapped_column(Text, nullable=False)
    color: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class TrackTag(Base):
    __tablename__ = "track_tags"
    __table_args__ = (
        Index("idx_track_tags_user_tag", "user_id", "tag_id"),
        Index("idx_track_tags_user_track", "user_id", "track_id"),
    )

    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE", name="fk_track_tags_user"),
        primary_key=True,
    )
    track_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("clouder_tracks.id", ondelete="CASCADE", name="fk_track_tags_track"),
        primary_key=True,
    )
    tag_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("user_tags.id", ondelete="CASCADE", name="fk_track_tags_tag"),
        primary_key=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Playlist(Base):
    __tablename__ = "playlists"
    __table_args__ = (
        Index(
            "idx_playlists_user_created",
            "user_id",
            text("created_at DESC"),
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "uq_playlists_user_normname",
            "user_id",
            "normalized_name",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "idx_playlists_spotify_playlist_id",
            "spotify_playlist_id",
            postgresql_where=text("spotify_playlist_id IS NOT NULL"),
        ),
        Index(
            "idx_playlists_user_active",
            "user_id",
            text("created_at DESC"),
            postgresql_where=text("deleted_at IS NULL AND status = 'active'"),
        ),
        CheckConstraint("status IN ('active','completed')", name="ck_playlists_status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_name: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_public: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("FALSE"))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'active'"))
    is_master: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("FALSE"))
    cover_s3_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    cover_uploaded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    spotify_playlist_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    needs_republish: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("FALSE")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PlaylistTrack(Base):
    __tablename__ = "playlist_tracks"
    __table_args__ = (
        CheckConstraint("position >= 0", name="ck_playlist_tracks_position"),
        UniqueConstraint(
            "playlist_id",
            "position",
            name="uq_playlist_tracks_playlist_position",
            deferrable=True,
            initially="DEFERRED",
        ),
        Index("idx_playlist_tracks_playlist_position", "playlist_id", "position"),
    )

    playlist_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("playlists.id", ondelete="CASCADE"),
        primary_key=True,
    )
    track_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("clouder_tracks.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PublicPage(Base):
    """Settings of the one public page; `singleton` allows a single row."""

    __tablename__ = "public_pages"
    __table_args__ = (
        UniqueConstraint("singleton", name="uq_public_pages_singleton"),
        CheckConstraint("singleton", name="ck_public_pages_singleton"),
    )

    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), primary_key=True)
    singleton: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("TRUE"))
    settings: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'"))
    published_digest: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PlaylistEpisode(Base):
    """A playlist shown on the public page as an episode."""

    __tablename__ = "playlist_episodes"
    __table_args__ = (
        UniqueConstraint("user_id", "number", name="uq_playlist_episodes_user_number"),
        CheckConstraint("number > 0", name="ck_playlist_episodes_number"),
    )

    playlist_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("playlists.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    episode_date: Mapped[date_type] = mapped_column(Date, nullable=False)
    title_ru: Mapped[str] = mapped_column(Text, nullable=False)
    title_en: Mapped[str] = mapped_column(Text, nullable=False)
    picked_from: Mapped[int | None] = mapped_column(Integer, nullable=True)
    youtube_video_id: Mapped[str | None] = mapped_column(String(11), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PublicPageSimilar(Base):
    """The similar tracks an episode's track shows on the public page: counted once, then kept."""

    __tablename__ = "public_page_similar"

    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), primary_key=True)
    track_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("clouder_tracks.id", ondelete="CASCADE"), primary_key=True
    )
    similar_ids: Mapped[list] = mapped_column(JSONB, nullable=False)
    compared: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PublicPageLine(Base):
    """The Russian text of an artist's or label's description, and the owner's say on it."""

    __tablename__ = "public_page_lines"
    __table_args__ = (
        CheckConstraint("kind IN ('artist', 'label')", name="ck_public_page_lines_kind"),
    )

    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), primary_key=True)
    kind: Mapped[str] = mapped_column(String(8), primary_key=True)
    entity_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    ru: Mapped[str | None] = mapped_column(Text, nullable=True)
    edited: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("FALSE"))
    hidden: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("FALSE"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class UserImportedTrack(Base):
    __tablename__ = "user_imported_tracks"
    __table_args__ = (Index("idx_user_imported_tracks_user", "user_id"),)

    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    track_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("clouder_tracks.id", ondelete="CASCADE"),
        primary_key=True,
    )
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AudioFeature(Base):
    __tablename__ = "audio_features"

    video_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    version: Mapped[str] = mapped_column(String(16), nullable=False)
    audio_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AudioWaveform(Base):
    __tablename__ = "audio_waveforms"

    video_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    version: Mapped[str] = mapped_column(String(16), nullable=False)
    audio_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    data: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class MlModel(Base):
    """Per-(user, style) model. version 0 = requested, never trained."""

    __tablename__ = "ml_models"

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    style_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("clouder_styles.id", ondelete="CASCADE"), primary_key=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    trained_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    retrain_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    n_labels: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    n_keep: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    keep_threshold: Mapped[float | None] = mapped_column(REAL, nullable=True)
    classes: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    metrics: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    artifact_key: Mapped[str | None] = mapped_column(Text, nullable=True)


class TrackPrediction(Base):
    __tablename__ = "track_predictions"

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    style_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    track_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("clouder_tracks.id", ondelete="CASCADE"), primary_key=True
    )
    model_version: Mapped[int] = mapped_column(Integer, nullable=False)
    keep_score: Mapped[float | None] = mapped_column(REAL, nullable=True)
    keep: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    categories: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    scored_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
