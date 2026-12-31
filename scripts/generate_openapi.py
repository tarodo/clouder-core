#!/usr/bin/env python3
"""Generate docs/api/openapi.yaml from pydantic schemas + a manual route table.

Usage:
    PYTHONPATH=src python scripts/generate_openapi.py

Strategy:
    - Import CollectRequestIn from collector.schemas; embed its JSON Schema.
    - For all other request/response bodies, declare inline schemas here
      because they're not (yet) backed by pydantic models.
    - Routes are declared as a single ROUTES table — keep in sync with
      infra/api_gateway.tf and infra/auth.tf when adding new endpoints.

Output: docs/api/openapi.yaml (OpenAPI 3.1).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

from collector.curation.schemas import (
    CreateTriageBlockIn,
    MoveTracksIn,
    TransferTracksIn,
)
from collector.public_page.model import EpisodeIn, PageLineIn, PageSettingsIn
from collector.schemas import (
    AdminIngestRequestIn,
    AnalysisClaimRequest,
    AnalysisFeaturesRequest,
    AnalysisRequeueRequest,
    AnalysisResultsRequest,
    AnalysisWaveformsRequest,
    AutoIngestSettingsIn,
    CollectRequestIn,
)

# ── shared response schemas ────────────────────────────────────────────────

ERROR_RESPONSE = {
    "type": "object",
    "required": ["error_code", "message"],
    "properties": {
        "error_code": {"type": "string"},
        "message": {"type": "string"},
        "correlation_id": {"type": "string"},
        "upgrade_url": {
            "type": "string",
            "description": "Present only on premium_required (HTTP 403).",
        },
    },
}

PAGINATION_PARAMS = [
    {
        "name": "limit",
        "in": "query",
        "schema": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50},
    },
    {
        "name": "offset",
        "in": "query",
        "schema": {"type": "integer", "minimum": 0, "default": 0},
    },
    {
        "name": "search",
        "in": "query",
        "schema": {"type": "string"},
        "description": "Substring match on normalized name/title (case-insensitive).",
    },
]

LIST_RESPONSE_TEMPLATE = {
    "type": "object",
    "required": ["items", "total", "limit", "offset"],
    "properties": {
        "items": {"type": "array", "items": {"type": "object"}},
        "total": {"type": "integer"},
        "limit": {"type": "integer"},
        "offset": {"type": "integer"},
        "correlation_id": {"type": "string"},
    },
}

CATEGORY_RESPONSE = {
    "type": "object",
    "required": [
        "id",
        "style_id",
        "style_name",
        "name",
        "position",
        "track_count",
        "created_at",
        "updated_at",
    ],
    "properties": {
        "id": {"type": "string", "format": "uuid"},
        "style_id": {"type": "string", "format": "uuid"},
        "style_name": {"type": "string"},
        "name": {"type": "string"},
        "position": {"type": "integer"},
        "track_count": {"type": "integer"},
        "created_at": {"type": "string"},
        "updated_at": {"type": "string"},
        "correlation_id": {"type": "string"},
    },
}

CATEGORY_LIST_RESPONSE = {
    "type": "object",
    "required": ["items", "total", "limit", "offset"],
    "properties": {
        "items": {"type": "array", "items": CATEGORY_RESPONSE},
        "total": {"type": "integer"},
        "limit": {"type": "integer"},
        "offset": {"type": "integer"},
        "correlation_id": {"type": "string"},
    },
}

AI_VERDICT = {
    "type": ["string", "null"],
    "enum": ["high", "medium", "low", None],
    "description": (
        "AI level (flag = row ok and ai_detected true): high = ai_lofcz and ai_deezer"
        " both flagged, medium = only ai_lofcz, low = only ai_deezer, null = neither"
        " or not analyzed yet."
    ),
}

ENTITY_STATS = {
    "type": "object",
    "description": "The catalog tracks of a label / an artist, and how many of them the caller put "
    "in their categories and playlists (live, not deleted; a track counts once).",
    "required": ["tracks", "in_categories", "in_playlists"],
    "properties": {
        "tracks": {"type": "integer"},
        "in_categories": {"type": "integer"},
        "in_playlists": {"type": "integer"},
    },
}

AI_REP = {
    "type": ["object", "null"],
    "description": (
        "AI reputation of a label or artist: of its tracks in CLOUDER (total), the ones"
        " ai_lofcz or ai_deezer checked and the flagged ones (ai). level 1 = at least one,"
        " 2 = 25-50% of the checked, 3 = over half; null = no flagged track."
    ),
    "required": ["level", "ai", "checked", "total"],
    "properties": {
        "level": {"type": "integer", "enum": [1, 2, 3]},
        "ai": {"type": "integer"},
        "checked": {"type": "integer"},
        "total": {"type": "integer"},
    },
}

CATEGORY_TRACK_RESPONSE = {
    "type": "object",
    "description": (
        "Full clouder_tracks row plus added_at and source_triage_block_id "
        "(NULL for direct adds, set by spec-D triage finalize)."
    ),
    "properties": {
        "id": {"type": "string", "format": "uuid"},
        "title": {"type": "string"},
        "mix_name": {"type": ["string", "null"]},
        "isrc": {"type": ["string", "null"]},
        "bpm": {"type": ["integer", "null"]},
        "length_ms": {"type": ["integer", "null"]},
        "key_name": {"type": ["string", "null"]},
        "key_camelot": {"type": ["string", "null"]},
        "publish_date": {"type": ["string", "null"]},
        "spotify_id": {"type": ["string", "null"]},
        "release_type": {"type": ["string", "null"]},
        "ai_verdict": AI_VERDICT,
        "artists": {"type": "array", "items": {"type": "string"}},
        "added_at": {"type": "string"},
        "source_triage_block_id": {"type": ["string", "null"]},
        "used_in_playlist": {
            "type": "boolean",
            "description": "True if this track is already in at least one of the user's playlists.",
        },
        "comment_count": {
            "type": ["integer", "null"],
            "description": (
                "YouTube comments collected for the track's video (one page: 100 means 100 or more);"
                " null when not collected, disabled or failed."
            ),
        },
        "tags": {
            "type": "array",
            "description": "User-tags attached to this track (always present, may be empty).",
            "items": {
                "type": "object",
                "required": ["id", "name", "color"],
                "properties": {
                    "id": {"type": "string", "format": "uuid"},
                    "name": {"type": "string"},
                    "color": {
                        "type": ["string", "null"],
                        "pattern": "^#[0-9A-Fa-f]{6}$",
                    },
                },
            },
        },
    },
}

CATEGORY_TRACKS_LIST_RESPONSE = {
    "type": "object",
    "required": ["items", "total", "limit", "offset"],
    "properties": {
        "items": {"type": "array", "items": CATEGORY_TRACK_RESPONSE},
        "total": {"type": "integer"},
        "limit": {"type": "integer"},
        "offset": {"type": "integer"},
        "correlation_id": {"type": "string"},
    },
}

TAG_RESPONSE = {
    "type": "object",
    "required": ["id", "name", "color", "created_at", "updated_at"],
    "properties": {
        "id": {"type": "string", "format": "uuid"},
        "name": {"type": "string"},
        "color": {"type": ["string", "null"], "pattern": "^#[0-9A-Fa-f]{6}$"},
        "created_at": {"type": "string"},
        "updated_at": {"type": "string"},
    },
}

COMMENT_RESPONSE: dict[str, Any] = {
    "type": "object",
    "required": ["author_name", "author_avatar_url", "text", "like_count", "published_at"],
    "properties": {
        "author_name": {"type": "string"},
        "author_avatar_url": {"type": "string", "nullable": True},
        "text": {"type": "string"},
        "like_count": {"type": "integer"},
        "published_at": {"type": "string", "format": "date-time", "nullable": True},
    },
}

TRACK_COMMENTS_RESPONSE: dict[str, Any] = {
    "type": "object",
    "required": ["status", "comment_count", "video_url", "comments"],
    "properties": {
        "status": {
            "type": "string",
            "enum": ["pending", "collected", "empty", "disabled", "failed"],
        },
        "comment_count": {"type": "integer"},
        "video_url": {"type": "string", "nullable": True},
        "comments": {"type": "array", "items": COMMENT_RESPONSE},
    },
}

PLAYLIST_TRACK_COMMENTS: dict[str, Any] = {
    "type": "object",
    "required": ["track_id", "status", "comment_count", "video_url", "comments"],
    "properties": {
        "track_id": {"type": "string"},
        "status": {
            "type": "string",
            "enum": ["pending", "collected", "empty", "disabled", "failed"],
        },
        "comment_count": {"type": "integer"},
        "video_url": {"type": "string", "nullable": True},
        "comments": {"type": "array", "items": COMMENT_RESPONSE},
    },
}

PLAYLIST_COMMENTS_RESPONSE: dict[str, Any] = {
    "type": "object",
    "required": ["tracks"],
    "properties": {
        "tracks": {"type": "array", "items": PLAYLIST_TRACK_COMMENTS},
        "correlation_id": {"type": "string"},
    },
}

PLAYLIST_EXPORT_COMMENT: dict[str, Any] = {
    "type": "object",
    "required": ["author", "text", "like_count", "published_at"],
    "properties": {
        "author": {"type": "string"},
        "text": {"type": "string"},
        "like_count": {"type": "integer"},
        "published_at": {"type": "string", "nullable": True},
    },
}

PLAYLIST_EXPORT_TRACK: dict[str, Any] = {
    "type": "object",
    "required": ["title", "artists", "comments"],
    "properties": {
        "title": {"type": "string"},
        "mix_name": {"type": "string", "nullable": True},
        "artists": {"type": "array", "items": {"type": "string"}},
        "label": {"type": "string", "nullable": True},
        "isrc": {"type": "string", "nullable": True},
        "beatport_url": {"type": "string", "nullable": True},
        "spotify_url": {"type": "string", "nullable": True},
        "youtube_music_url": {"type": "string", "nullable": True},
        "comments": {"type": "array", "items": PLAYLIST_EXPORT_COMMENT},
    },
}

PLAYLIST_EXPORT_ENTITY: dict[str, Any] = {
    "type": "object",
    "required": ["id", "name", "info"],
    "properties": {
        "id": {"type": "string", "format": "uuid"},
        "name": {"type": "string"},
        "info": {
            "type": "object",
            "nullable": True,
            "additionalProperties": True,
            "description": (
                "Merged enrichment blob, admin-only fields stripped. "
                "Null when the entity has no enrichment row."
            ),
        },
    },
}

PLAYLIST_EXPORT_RESPONSE: dict[str, Any] = {
    "type": "object",
    "required": ["playlist", "track_count", "tracks", "artists", "labels"],
    "properties": {
        "playlist": {"type": "string"},
        "track_count": {"type": "integer"},
        "tracks": {"type": "array", "items": PLAYLIST_EXPORT_TRACK},
        "artists": {"type": "array", "items": PLAYLIST_EXPORT_ENTITY},
        "labels": {"type": "array", "items": PLAYLIST_EXPORT_ENTITY},
        "correlation_id": {"type": "string"},
    },
}

TAG_LIST_RESPONSE = {
    "type": "object",
    "required": ["items", "total", "limit", "offset"],
    "properties": {
        "items": {"type": "array", "items": TAG_RESPONSE},
        "total": {"type": "integer"},
        "limit": {"type": "integer"},
        "offset": {"type": "integer"},
    },
}

TRACK_TAGS_RESPONSE = {
    "type": "object",
    "required": ["tags"],
    "properties": {
        "tags": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "name", "color"],
                "properties": {
                    "id": {"type": "string", "format": "uuid"},
                    "name": {"type": "string"},
                    "color": {"type": ["string", "null"], "pattern": "^#[0-9A-Fa-f]{6}$"},
                },
            },
        },
    },
}

SET_TRACK_TAGS_RESPONSE = {
    "type": "object",
    "required": ["tags"],
    "properties": {
        "tags": {"type": "array", "items": TAG_RESPONSE},
    },
}

ADD_TRACK_RESPONSE = {
    "type": "object",
    "required": ["result", "added_at"],
    "properties": {
        "result": {
            "type": "string",
            "enum": ["added", "already_present"],
        },
        "added_at": {"type": "string"},
        "source_triage_block_id": {"type": ["string", "null"]},
        "correlation_id": {"type": "string"},
    },
}

REORDER_RESPONSE = {
    "type": "object",
    "required": ["items"],
    "properties": {
        "items": {"type": "array", "items": CATEGORY_RESPONSE},
        "correlation_id": {"type": "string"},
    },
}

# ── triage (spec-D) response shapes ───────────────────────────────────────

TRIAGE_BUCKET_ROW = {
    "type": "object",
    "required": ["id", "bucket_type", "inactive", "track_count"],
    "properties": {
        "id": {"type": "string", "format": "uuid"},
        "bucket_type": {
            "type": "string",
            "enum": [
                "NEW",
                "OLD",
                "NOT",
                "DISCARD",
                "UNCLASSIFIED",
                "STAGING",
            ],
        },
        "category_id": {
            "type": ["string", "null"],
            "format": "uuid",
            "description": (
                "NULL for the five technical buckets; populated for STAGING "
                "buckets that mirror a clouder_categories row."
            ),
        },
        "category_name": {"type": ["string", "null"]},
        "inactive": {
            "type": "boolean",
            "description": (
                "True when the linked category was soft-deleted after the "
                "STAGING bucket was created."
            ),
        },
        "track_count": {"type": "integer"},
    },
}

TRIAGE_BLOCK_DETAIL = {
    "type": "object",
    "required": [
        "id",
        "style_id",
        "style_name",
        "name",
        "date_from",
        "date_to",
        "status",
        "created_at",
        "updated_at",
        "buckets",
    ],
    "properties": {
        "id": {"type": "string", "format": "uuid"},
        "style_id": {"type": "string", "format": "uuid"},
        "style_name": {"type": "string"},
        "name": {"type": "string"},
        "date_from": {"type": "string", "format": "date"},
        "date_to": {"type": "string", "format": "date"},
        "status": {
            "type": "string",
            "enum": ["IN_PROGRESS", "FINALIZED"],
        },
        "created_at": {"type": "string"},
        "updated_at": {"type": "string"},
        "finalized_at": {"type": ["string", "null"]},
        "old_offset_weeks": {"type": "integer"},
        "include_disliked_labels": {"type": "boolean"},
        "include_disliked_artists": {"type": "boolean"},
        "compilations_to_not": {"type": "boolean"},
        "include_favorites": {"type": "boolean"},
        "ai_to_discard": {"type": "boolean"},
        "ai_labels_min_level": {"type": ["integer", "null"], "enum": [1, 2, 3, None]},
        "ai_artists_min_level": {"type": ["integer", "null"], "enum": [1, 2, 3, None]},
        "model": {
            "type": ["object", "null"],
            "required": ["trained_at", "n_labels", "first_hit", "first_n"],
            "properties": {
                "trained_at": {"type": "string"},
                "n_labels": {"type": "integer"},
                "first_hit": {"type": ["number", "null"]},
                "first_n": {"type": "integer"},
            },
        },
        "buckets": {
            "type": "array",
            "items": TRIAGE_BUCKET_ROW,
        },
        "correlation_id": {"type": "string"},
    },
}

TRIAGE_BLOCK_SUMMARY = {
    "type": "object",
    "required": [
        "id",
        "style_id",
        "style_name",
        "name",
        "date_from",
        "date_to",
        "status",
        "created_at",
        "updated_at",
        "track_count",
    ],
    "properties": {
        "id": {"type": "string", "format": "uuid"},
        "style_id": {"type": "string", "format": "uuid"},
        "style_name": {"type": "string"},
        "name": {"type": "string"},
        "date_from": {"type": "string", "format": "date"},
        "date_to": {"type": "string", "format": "date"},
        "status": {
            "type": "string",
            "enum": ["IN_PROGRESS", "FINALIZED"],
        },
        "created_at": {"type": "string"},
        "updated_at": {"type": "string"},
        "finalized_at": {"type": ["string", "null"]},
        "track_count": {"type": "integer"},
    },
}

TRIAGE_BLOCK_LIST_RESPONSE = {
    "type": "object",
    "required": ["items", "total", "limit", "offset"],
    "properties": {
        "items": {"type": "array", "items": TRIAGE_BLOCK_SUMMARY},
        "total": {"type": "integer"},
        "limit": {"type": "integer"},
        "offset": {"type": "integer"},
        "correlation_id": {"type": "string"},
    },
}

BUCKET_TRACK_ROW = {
    "type": "object",
    "required": [
        "track_id",
        "title",
        "artists",
        "ai_verdict",
        "ai_checked",
        "profiled",
        "added_at",
    ],
    "properties": {
        "track_id": {"type": "string", "format": "uuid"},
        "title": {"type": "string"},
        "mix_name": {"type": ["string", "null"]},
        "isrc": {"type": ["string", "null"]},
        "bpm": {"type": ["integer", "null"]},
        "length_ms": {"type": ["integer", "null"]},
        "key_name": {"type": ["string", "null"]},
        "key_camelot": {"type": ["string", "null"]},
        "publish_date": {"type": ["string", "null"]},
        "spotify_release_date": {"type": ["string", "null"]},
        "spotify_id": {"type": ["string", "null"]},
        "release_type": {"type": ["string", "null"]},
        "ai_verdict": AI_VERDICT,
        "ai_checked": {
            "type": "boolean",
            "description": "The AI detector pair checked the track (an ok result from either).",
        },
        "profiled": {"type": "boolean", "description": "The light audio profile read the track."},
        "artists": {"type": "array", "items": {"type": "string"}},
        "added_at": {"type": "string"},
        "label_ai": AI_REP,
        "prediction": {
            "type": ["object", "null"],
            "required": ["keep", "category_ids", "unsure"],
            "properties": {
                "keep": {"type": ["boolean", "null"]},
                "category_ids": {"type": "array", "items": {"type": "string"}},
                "unsure": {"type": "boolean"},
            },
        },
    },
}

BUCKET_TRACKS_LIST_RESPONSE = {
    "type": "object",
    "required": ["items", "total", "limit", "offset"],
    "properties": {
        "items": {"type": "array", "items": BUCKET_TRACK_ROW},
        "total": {"type": "integer"},
        "limit": {"type": "integer"},
        "offset": {"type": "integer"},
        "correlation_id": {"type": "string"},
    },
}

PLAYLIST_TRACK_RESPONSE = {
    "type": "object",
    "required": [
        "track_id",
        "title",
        "artists",
        "ai_verdict",
        "added_at",
    ],
    "properties": {
        "track_id": {"type": "string", "format": "uuid"},
        "position": {"type": "integer"},
        "title": {"type": "string"},
        "mix_name": {"type": ["string", "null"]},
        "isrc": {"type": ["string", "null"]},
        "bpm": {"type": ["integer", "null"]},
        "length_ms": {"type": ["integer", "null"]},
        "key_name": {"type": ["string", "null"]},
        "key_camelot": {"type": ["string", "null"]},
        "spotify_release_date": {"type": ["string", "null"]},
        "spotify_id": {"type": ["string", "null"]},
        "origin": {"type": "string"},
        "ai_verdict": AI_VERDICT,
        "artists": {"type": "array", "items": {"type": "object"}},
        "added_at": {"type": "string"},
        "label": {
            "type": "object",
            "nullable": True,
        },
        "beatport_track_id": {"type": ["string", "null"]},
        "beatport_slug": {"type": ["string", "null"]},
        "comment_count": {
            "type": ["integer", "null"],
            "description": (
                "YouTube comments collected for the track's video (one page: 100 means 100 or more);"
                " null when not collected, disabled or failed."
            ),
        },
        "tags": {
            "type": "array",
            "description": "User-tags attached to this track (always present, may be empty).",
            "items": {
                "type": "object",
                "required": ["id", "name", "color"],
                "properties": {
                    "id": {"type": "string", "format": "uuid"},
                    "name": {"type": "string"},
                    "color": {
                        "type": ["string", "null"],
                        "pattern": "^#[0-9A-Fa-f]{6}$",
                    },
                },
            },
        },
        "ytmusic": {
            "type": "object",
            "nullable": True,
            "properties": {
                "status": {
                    "type": "string",
                    "enum": ["matched", "pending", "needs_review", "not_found"],
                },
                "video_id": {"type": "string", "nullable": True},
                "url": {"type": "string", "nullable": True},
                "confidence": {"type": "number", "nullable": True},
            },
            "required": ["status"],
        },
    },
}

PLAYLIST_TRACKS_LIST_RESPONSE = {
    "type": "object",
    "required": ["items", "total", "limit", "offset"],
    "properties": {
        "items": {"type": "array", "items": PLAYLIST_TRACK_RESPONSE},
        "total": {"type": "integer"},
        "limit": {"type": "integer"},
        "offset": {"type": "integer"},
        "correlation_id": {"type": "string"},
    },
}

MOVE_TRACKS_OUT = {
    "type": "object",
    "required": ["moved"],
    "properties": {
        "moved": {"type": "integer"},
        "correlation_id": {"type": "string"},
    },
}

TRANSFER_TRACKS_OUT = {
    "type": "object",
    "required": ["transferred"],
    "properties": {
        "transferred": {"type": "integer"},
        "correlation_id": {"type": "string"},
    },
}

FINALIZE_OUT = {
    "type": "object",
    "required": ["block", "promoted"],
    "properties": {
        "block": TRIAGE_BLOCK_DETAIL,
        "promoted": {
            "type": "object",
            "additionalProperties": {"type": "integer"},
            "description": ("Per-category promoted track counts keyed by category_id."),
        },
        "correlation_id": {"type": "string"},
    },
}

USER_PROFILE = {
    "type": "object",
    "required": ["id", "spotify_id", "is_admin"],
    "properties": {
        "id": {"type": "string"},
        "spotify_id": {"type": "string"},
        "display_name": {"type": "string", "nullable": True},
        "email": {"type": "string", "nullable": True},
        "is_admin": {"type": "boolean"},
    },
}

SESSION_ROW = {
    "type": "object",
    "required": ["id", "created_at", "last_used_at", "current"],
    "properties": {
        "id": {"type": "string"},
        "created_at": {"type": "string", "format": "date-time"},
        "last_used_at": {"type": "string", "format": "date-time"},
        "user_agent": {"type": "string", "nullable": True},
        "current": {"type": "boolean"},
    },
}

TOKEN_RESPONSE = {
    "type": "object",
    "required": ["access_token", "spotify_access_token", "expires_in"],
    "properties": {
        "access_token": {
            "type": "string",
            "description": "HS256 JWT; pass as `Authorization: Bearer <token>`.",
        },
        "spotify_access_token": {
            "type": "string",
            "description": "Spotify Web Playback SDK access token (Spotify-issued).",
        },
        "expires_in": {
            "type": "integer",
            "description": "Lifetime of access_token in seconds.",
        },
        "user": {"$ref": "#/components/schemas/UserProfile"},
        "correlation_id": {"type": "string"},
    },
}

_AUTO_INGEST_RUN_PAIR = {
    "type": "object",
    "required": ["style_id", "week_year", "week_number", "ok"],
    "properties": {
        "style_id": {"type": "integer"},
        "week_year": {"type": "integer"},
        "week_number": {"type": "integer"},
        "ok": {"type": "boolean"},
        "run_id": {"type": "string"},
        "item_count": {"type": "integer", "nullable": True},
        "error": {"type": "string"},
    },
}

SPOTIFY_SEARCH_STATUS = {
    "type": "object",
    "required": ["status", "paused_until", "queue", "tracks"],
    "properties": {
        "status": {
            "type": "string",
            "enum": ["running", "queued", "paused", "idle"],
            "description": "running: a worker holds a message; queued: a message waits; "
            "paused: Spotify banned the app until paused_until; idle: nothing to do.",
        },
        "paused_until": {"type": ["string", "null"], "format": "date-time"},
        "queue": {
            "type": "object",
            "required": ["waiting_messages", "in_flight", "delayed"],
            "properties": {
                "waiting_messages": {"type": "integer"},
                "in_flight": {"type": "integer"},
                "delayed": {"type": "integer"},
            },
        },
        "tracks": {
            "type": "object",
            "description": "The catalog split into found + not_found + waiting + no_isrc = total. "
            "A search error hands the track back, so there is no error bucket.",
            "required": [
                "total",
                "found",
                "not_found",
                "waiting",
                "no_isrc",
                "searched_last_10_min",
            ],
            "properties": {
                "total": {"type": "integer", "description": "Catalog (Beatport) tracks."},
                "found": {"type": "integer", "description": "Tracks with a Spotify id."},
                "not_found": {
                    "type": "integer",
                    "description": "Searched without a Spotify match.",
                },
                "waiting": {
                    "type": "integer",
                    "description": "Tracks with an ISRC never searched yet.",
                },
                "no_isrc": {
                    "type": "integer",
                    "description": "No ISRC, so never searched.",
                },
                "searched_last_10_min": {"type": "integer"},
            },
        },
    },
}

YOUTUBE_SEARCH_STATUS = {
    "type": "object",
    "required": ["status", "paused_until", "queue", "tracks", "results"],
    "properties": {
        "status": {
            "type": "string",
            "enum": ["running", "queued", "paused", "idle"],
            "description": "running: a worker holds a message; queued: a message waits; "
            "paused: YouTube refused us (ban / error streak) until paused_until; idle: done.",
        },
        "paused_until": {"type": ["string", "null"], "format": "date-time"},
        "queue": {
            "type": "object",
            "required": ["waiting_messages", "in_flight", "delayed"],
            "properties": {
                "waiting_messages": {"type": "integer"},
                "in_flight": {"type": "integer"},
                "delayed": {"type": "integer"},
            },
        },
        "tracks": {
            "type": "object",
            "required": ["total", "waiting", "searched_last_10_min"],
            "properties": {
                "total": {"type": "integer", "description": "Catalog (Beatport) tracks."},
                "waiting": {
                    "type": "integer",
                    "description": "Catalog tracks not searched yet (newest releases go first).",
                },
                "searched_last_10_min": {"type": "integer"},
            },
        },
        "results": {
            "type": "object",
            "description": "Each catalog track in one bucket: matched + needs_review + not_found "
            "+ error + tracks.waiting = tracks.total.",
            "required": ["matched", "needs_review", "not_found", "error", "videos"],
            "properties": {
                "matched": {"type": "integer", "description": "Tracks with a YT Music match."},
                "needs_review": {"type": "integer", "description": "Unmatched, review pending."},
                "not_found": {"type": "integer", "description": "Not on YT Music."},
                "error": {
                    "type": "integer",
                    "description": "Searched, but the outcome was never stored.",
                },
                "videos": {"type": "integer", "description": "Tracks with a video for comments."},
            },
        },
    },
}

YOUTUBE_REVIEW = {
    "type": "object",
    "required": ["style_name", "week_year", "week_number", "tracks"],
    "properties": {
        "style_name": {"type": ["string", "null"], "description": "null when nothing is open."},
        "week_year": {"type": "integer"},
        "week_number": {"type": "integer"},
        "tracks": {
            "type": "array",
            "description": "Open YT Music reviews, newest release first (at most 200).",
            "items": {
                "type": "object",
                "required": [
                    "track_id",
                    "title",
                    "mix_name",
                    "artists",
                    "length_ms",
                    "spotify_url",
                    "candidates",
                ],
                "properties": {
                    "track_id": {"type": "string"},
                    "title": {"type": "string"},
                    "mix_name": {"type": ["string", "null"]},
                    "artists": {"type": "string"},
                    "length_ms": {"type": ["integer", "null"]},
                    "spotify_url": {"type": ["string", "null"]},
                    "candidates": {
                        "type": "array",
                        "description": "Best first.",
                        "items": {
                            "type": "object",
                            "required": [
                                "vendor_track_id",
                                "title",
                                "artists",
                                "album",
                                "duration_ms",
                                "url",
                                "score",
                            ],
                            "properties": {
                                "vendor_track_id": {"type": "string"},
                                "title": {"type": "string"},
                                "artists": {"type": "array", "items": {"type": "string"}},
                                "album": {"type": ["string", "null"]},
                                "duration_ms": {"type": ["integer", "null"]},
                                "url": {"type": "string"},
                                "score": {"type": ["number", "null"]},
                            },
                        },
                    },
                },
            },
        },
    },
}

_ANALYZER_NAMES = {"type": "array", "items": {"type": "string"}}

ANALYSIS_CLAIM_RESPONSE = {
    "type": "object",
    "required": ["lease_id", "lease_expires_at", "tracks"],
    "properties": {
        "lease_id": {"type": "string", "format": "uuid"},
        "lease_expires_at": {"type": "string", "format": "date-time"},
        "tracks": {
            "type": "array",
            "description": "Empty = no work left. Newest tracks first.",
            "items": {
                "type": "object",
                "required": ["track_id", "video_id", "length_ms", "analyzers"],
                "properties": {
                    "track_id": {"type": "string"},
                    "video_id": {
                        "type": "string",
                        "description": "Id of the track's matched video.",
                    },
                    "length_ms": {"type": ["integer", "null"]},
                    "analyzers": {
                        **_ANALYZER_NAMES,
                        "description": "The requested analyzers this track still lacks.",
                    },
                },
            },
        },
    },
}

ANALYSIS_RESULTS_RESPONSE = {
    "type": "object",
    "required": ["accepted", "rejected"],
    "properties": {
        "accepted": {"type": "integer"},
        "rejected": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["track_id", "analyzer", "reason"],
                "properties": {
                    "track_id": {"type": "string"},
                    "analyzer": {"type": "string"},
                    "reason": {"type": "string", "enum": ["lease_lost"]},
                },
            },
        },
    },
}

ANALYSIS_FEATURES_RESPONSE = {
    "type": "object",
    "required": ["accepted", "rejected"],
    "properties": {
        "accepted": {"type": "integer"},
        "rejected": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["video_id", "reason"],
                "properties": {
                    "video_id": {"type": "string"},
                    "reason": {"type": "string", "enum": ["bad_vector"]},
                },
            },
        },
    },
}

ANALYSIS_WAVEFORMS_RESPONSE = {
    "type": "object",
    "required": ["accepted", "rejected"],
    "properties": {
        "accepted": {"type": "integer"},
        "rejected": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["video_id", "reason"],
                "properties": {
                    "video_id": {"type": "string"},
                    "reason": {"type": "string", "enum": ["bad_waveform"]},
                },
            },
        },
    },
}

TRACK_WAVEFORM_RESPONSE: dict[str, Any] = {
    "type": "object",
    "required": ["waveform"],
    "properties": {
        "waveform": {
            "description": (
                "Null until the analyzer has read the track's video, or when the Spotify "
                "track differs from it in length by more than 3 s."
            ),
            "type": ["object", "null"],
            "required": ["duration_ms", "data"],
            "properties": {
                "duration_ms": {"type": "integer", "description": "Length of the analyzed audio."},
                "data": {
                    "type": "string",
                    "description": (
                        "Base64 of 3 bands (20-250 Hz, 250 Hz-4 kHz, 4-16 kHz) x 600 time bins "
                        "of u8 dB against the band's loudest bin (0 = 36 dB below it), band "
                        "after band."
                    ),
                },
            },
        },
    },
}

_NAMED_REF = {
    "type": "object",
    "required": ["id", "name"],
    "properties": {"id": {"type": "string"}, "name": {"type": "string"}},
}

ENTITY_TRACKS_RESPONSE: dict[str, Any] = {
    "type": "object",
    "required": ["items", "total", "limit", "offset"],
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "required": [
                    "id",
                    "title",
                    "mix_name",
                    "artists",
                    "label",
                    "style",
                    "bpm",
                    "length_ms",
                    "key_name",
                    "key_camelot",
                    "release_date",
                    "spotify_id",
                    "ai_verdict",
                    "categories",
                    "playlists",
                ],
                "properties": {
                    "id": {"type": "string"},
                    "title": {"type": "string"},
                    "mix_name": {"type": ["string", "null"]},
                    "artists": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "required": ["id", "name", "ai"],
                            "properties": {
                                "id": {"type": "string"},
                                "name": {"type": "string"},
                                "ai": AI_REP,
                            },
                        },
                    },
                    "label": {
                        "type": ["object", "null"],
                        "required": ["id", "name", "ai"],
                        "properties": {
                            "id": {"type": "string"},
                            "name": {"type": "string"},
                            "ai": AI_REP,
                        },
                    },
                    "style": {**_NAMED_REF, "type": ["object", "null"]},
                    "bpm": {"type": ["integer", "null"]},
                    "length_ms": {"type": ["integer", "null"]},
                    "key_name": {"type": ["string", "null"]},
                    "key_camelot": {"type": ["string", "null"]},
                    "release_date": {
                        "type": ["string", "null"],
                        "format": "date",
                        "description": "Beatport publish date, else the Spotify release date.",
                    },
                    "spotify_id": {"type": ["string", "null"]},
                    "ai_verdict": {
                        "type": ["string", "null"],
                        "enum": ["high", "medium", "low", None],
                    },
                    "categories": {
                        "type": "array",
                        "description": "The caller's live categories holding the track.",
                        "items": _NAMED_REF,
                    },
                    "playlists": {
                        "type": "array",
                        "description": "The caller's live playlists holding the track.",
                        "items": _NAMED_REF,
                    },
                },
            },
        },
        "total": {"type": "integer"},
        "limit": {"type": "integer"},
        "offset": {"type": "integer"},
    },
}


ENTITY_TRACK: dict[str, Any] = ENTITY_TRACKS_RESPONSE["properties"]["items"]["items"]
SIMILAR_TRACK: dict[str, Any] = {
    **ENTITY_TRACK,
    "required": [*ENTITY_TRACK["required"], "discarded"],
    "properties": {
        **ENTITY_TRACK["properties"],
        "discarded": {
            "type": "boolean",
            "description": "The caller put it in DISCARD and never kept it.",
        },
    },
}
_SIMILAR_ORDER = (
    "Up to 50 tracks of the same style, never AI-flagged, one per recording (video): the caller's "
    "keeps first (in a category or staged, else not discarded and predicted keep by the caller's "
    "model of the style), then by sound similarity."
)
TRACK_SIMILAR_RESPONSE: dict[str, Any] = {
    "type": "object",
    "required": ["seed", "profiled", "items"],
    "properties": {
        "seed": {
            **SIMILAR_TRACK,
            "type": ["object", "null"],
            "description": "Null: no such track.",
        },
        "profiled": {
            "type": "boolean",
            "description": "False: the seed has no sound profile yet, or no style; no items.",
        },
        "items": {"type": "array", "items": SIMILAR_TRACK},
    },
}
ARTIST_SIMILAR_RESPONSE: dict[str, Any] = {
    "type": "object",
    "required": ["profiled", "style", "styles", "items"],
    "properties": {
        "profiled": {
            "type": "boolean",
            "description": "False: the artist has no profiled tracks in the style; no items.",
        },
        "style": {**_NAMED_REF, "type": ["object", "null"], "description": "The style used."},
        "styles": {
            "type": "array",
            "description": "The artist's styles with profiled non-AI tracks, most first.",
            "items": {
                "type": "object",
                "required": ["id", "name", "count"],
                "properties": {
                    "id": {"type": "string"},
                    "name": {"type": "string"},
                    "count": {"type": "integer"},
                },
            },
        },
        "items": {"type": "array", "items": SIMILAR_TRACK},
    },
}


def _similar_routes() -> list[dict[str, Any]]:
    return [
        {
            "method": "get",
            "path": "/tracks/{track_id}/similar",
            "auth": AUTH,
            "summary": "Tracks that sound like this one, for the similar page's player.",
            "description": _SIMILAR_ORDER + " The seed comes back with its own row.",
            "parameters": [
                {"name": "track_id", "in": "path", "required": True, "schema": {"type": "string"}}
            ],
            "responses": {
                "200": _make_response(
                    200, "The seed and its similar tracks.", TRACK_SIMILAR_RESPONSE
                ),
                **COMMON_AUTH_ERRORS,
            },
        },
        {
            "method": "get",
            "path": "/artists/{artist_id}/similar",
            "auth": AUTH,
            "summary": "Tracks that sound like this artist (the centroid of its tracks), in one style.",
            "description": _SIMILAR_ORDER
            + " The artist's own tracks are left out. Query: `style_id` (default: the artist's most "
            "profiled style).",
            "parameters": [
                {"name": "artist_id", "in": "path", "required": True, "schema": {"type": "string"}},
                {
                    "name": "style_id",
                    "in": "query",
                    "required": False,
                    "schema": {"type": "string"},
                },
            ],
            "responses": {
                "200": _make_response(200, "The artist's similar tracks.", ARTIST_SIMILAR_RESPONSE),
                **COMMON_AUTH_ERRORS,
            },
        },
    ]


def _entity_tracks_route(kind: str) -> dict[str, Any]:
    param = f"{kind}_id"
    return {
        "method": "get",
        "path": f"/{kind}s/{{{param}}}/tracks",
        "auth": AUTH,
        "summary": f"The {kind}'s tracks for its page's player, newest release first.",
        "description": (
            "Each track carries the caller's own live categories and playlists it sits in. "
            "Query: `limit` (default 50, max 200), `offset`."
        ),
        "parameters": [
            {"name": param, "in": "path", "required": True, "schema": {"type": "string"}},
            {"name": "limit", "in": "query", "required": False, "schema": {"type": "integer"}},
            {"name": "offset", "in": "query", "required": False, "schema": {"type": "integer"}},
        ],
        "responses": {
            "200": _make_response(200, f"A page of the {kind}'s tracks.", ENTITY_TRACKS_RESPONSE),
            "400": _error(400, "validation_error (limit, offset)."),
            **COMMON_AUTH_ERRORS,
        },
    }


ANALYSIS_STATUS = {
    "type": "object",
    "required": [
        "last_claim_at",
        "last_result_at",
        "analyzers",
        "pair",
        "queue",
        "profile",
        "models",
    ],
    "properties": {
        "last_claim_at": {"type": ["string", "null"], "format": "date-time"},
        "last_result_at": {"type": ["string", "null"], "format": "date-time"},
        "pair": {
            "type": "object",
            "description": "Matched tracks per AI level (ai_lofcz + ai_deezer); a flag "
            "counts even when the other detector failed, as the badge does.",
            "required": ["high", "medium", "low", "clean"],
            "properties": {
                "high": {"type": "integer", "description": "Both flagged."},
                "medium": {"type": "integer", "description": "Only ai_lofcz flagged."},
                "low": {"type": "integer", "description": "Only ai_deezer flagged."},
                "clean": {"type": "integer", "description": "Both ok, neither flagged."},
            },
        },
        "queue": {
            "type": "object",
            "description": "The matched tracks the pair (ai_lofcz + ai_deezer) has not "
            "settled: pair levels + waiting + in_progress + failed + unusable = total.",
            "required": ["total", "waiting", "in_progress", "failed", "unusable"],
            "properties": {
                "total": {"type": "integer", "description": "Tracks with a matched video."},
                "waiting": {"type": "integer", "description": "Not settled, no live lease."},
                "in_progress": {"type": "integer", "description": "Under a live lease."},
                "failed": {"type": "integer", "description": "Unflagged, either failed."},
                "unusable": {
                    "type": "integer",
                    "description": "Unflagged, either unusable_source, neither failed.",
                },
            },
        },
        "profile": {
            "type": "object",
            "description": "The matched tracks per light_profile state; the buckets sum to total.",
            "required": ["total", "waiting", "in_progress", "profiled", "failed", "unusable"],
            "properties": {
                "total": {"type": "integer", "description": "Tracks with a matched video."},
                "waiting": {
                    "type": "integer",
                    "description": "No light_profile row or an expired lease.",
                },
                "in_progress": {"type": "integer", "description": "Under a live lease."},
                "profiled": {"type": "integer", "description": "light_profile ok."},
                "failed": {"type": "integer", "description": "light_profile failed."},
                "unusable": {"type": "integer", "description": "light_profile unusable_source."},
            },
        },
        "models": {
            "type": "object",
            "description": "Trained triage models (version > 0).",
            "required": ["count", "last_trained_at", "items"],
            "properties": {
                "count": {"type": "integer"},
                "last_trained_at": {"type": ["string", "null"], "format": "date-time"},
                "items": {
                    "type": "array",
                    "description": "One row per (user, style) with an ml_models row or a "
                    "non-deleted triage block; metrics are null without a model.",
                    "items": {
                        "type": "object",
                        "required": [
                            "user_id",
                            "user_name",
                            "style_id",
                            "style_name",
                            "version",
                            "trained_at",
                            "retrain_pending",
                            "labels_since_training",
                            "n_labels",
                            "n_keep",
                            "rows_total",
                            "keep_auc",
                            "category_bacc",
                            "n_classes",
                            "first_hit",
                            "first_n",
                            "max_rss_mb",
                            "predictions",
                        ],
                        "properties": {
                            "user_id": {"type": "string"},
                            "user_name": {
                                "type": "string",
                                "description": "display_name, else email, else the id's "
                                "first 8 chars.",
                            },
                            "style_id": {"type": "string"},
                            "style_name": {"type": "string"},
                            "version": {
                                "type": "integer",
                                "description": "0 = no model yet.",
                            },
                            "trained_at": {"type": ["string", "null"], "format": "date-time"},
                            "retrain_pending": {
                                "type": "boolean",
                                "description": "A retrain request newer than trained_at and "
                                "under an hour old.",
                            },
                            "labels_since_training": {
                                "type": ["integer", "null"],
                                "description": "Labels toward the first model (150); null "
                                "once a model exists.",
                            },
                            "n_labels": {"type": ["integer", "null"]},
                            "n_keep": {"type": ["integer", "null"]},
                            "rows_total": {
                                "type": ["integer", "null"],
                                "description": "Labelled rows before the training cap.",
                            },
                            "keep_auc": {"type": ["number", "null"]},
                            "category_bacc": {"type": ["number", "null"]},
                            "n_classes": {"type": ["integer", "null"]},
                            "first_hit": {"type": ["number", "null"]},
                            "first_n": {"type": ["integer", "null"]},
                            "max_rss_mb": {
                                "type": ["integer", "null"],
                                "description": "The worker's peak memory at the last retrain.",
                            },
                            "predictions": {"type": "integer"},
                        },
                    },
                },
            },
        },
        "analyzers": {
            "type": "array",
            "items": {
                "type": "object",
                "required": [
                    "name",
                    "due",
                    "leased",
                    "ok",
                    "ai_detected",
                    "failed",
                    "unusable_source",
                    "last_result_at",
                ],
                "properties": {
                    "name": {"type": "string"},
                    "due": {
                        "type": "integer",
                        "description": "Tracks with a matched video still lacking this analyzer.",
                    },
                    "leased": {"type": "integer"},
                    "ok": {"type": "integer"},
                    "ai_detected": {"type": "integer", "description": "AI analyzers only."},
                    "failed": {"type": "integer"},
                    "last_result_at": {
                        "type": ["string", "null"],
                        "format": "date-time",
                        "description": "When this analyzer last stored a result.",
                    },
                    "unusable_source": {"type": "integer"},
                },
            },
        },
    },
}

ANALYSIS_REQUEUE_RESPONSE = {
    "type": "object",
    "required": ["requeued"],
    "properties": {"requeued": {"type": "integer"}},
}

PUBLIC_PAGE_ISSUES = {
    "type": "array",
    "items": {
        "type": "object",
        "required": ["code", "message"],
        "properties": {"code": {"type": "string"}, "message": {"type": "string"}},
    },
}
_ISSUES_REF = {"$ref": "#/components/schemas/PublicPageIssues"}
_NULL_STRING = {"type": ["string", "null"]}

PUBLIC_PAGE_EPISODE = {
    "type": "object",
    "required": [
        "playlist_id",
        "playlist_name",
        "number",
        "date",
        "title_ru",
        "title_en",
        "picked_from",
        "youtube_url",
        "track_count",
    ],
    "properties": {
        "playlist_id": {"type": "string"},
        "playlist_name": {"type": "string"},
        "number": {"type": "integer"},
        "date": {"type": "string", "format": "date"},
        "title_ru": {"type": "string"},
        "title_en": {"type": "string"},
        "picked_from": {"type": ["integer", "null"]},
        "youtube_url": _NULL_STRING,
        "track_count": {"type": "integer"},
    },
}

PUBLIC_PAGE_LINE = {
    "type": "object",
    "required": ["kind", "id", "name", "en", "ru", "edited", "hidden"],
    "properties": {
        "kind": {"type": "string", "enum": ["artist", "label"]},
        "id": {"type": "string"},
        "name": {"type": "string"},
        "en": {"type": "string"},
        "ru": {**_NULL_STRING, "description": "Null until translated: the page shows English."},
        "edited": {
            "type": "boolean",
            "description": "The owner's own text, never translated over.",
        },
        "hidden": {"type": "boolean"},
    },
}

PUBLIC_PAGE_STATE = {
    "type": "object",
    "required": [
        "settings",
        "episodes",
        "next_number",
        "url",
        "last_published_at",
        "changed",
        "problems",
        "warnings",
    ],
    "properties": {
        "settings": {
            "anyOf": [{"$ref": "#/components/schemas/PublicPageSettingsIn"}, {"type": "null"}],
            "description": "Null until saved for the first time.",
        },
        "episodes": {
            "type": "array",
            "items": {"$ref": "#/components/schemas/PublicPageEpisode"},
            "description": "Newest first.",
        },
        "next_number": {"type": "integer"},
        "url": {**_NULL_STRING, "description": "Null when the site isn't set up."},
        "last_published_at": _NULL_STRING,
        "changed": {
            "type": "boolean",
            "description": "The site differs from what publishing now would give.",
        },
        "problems": _ISSUES_REF,
        "warnings": _ISSUES_REF,
    },
}

AUTO_INGEST_STATE = {
    "type": "object",
    "required": ["settings", "planned_runs", "last_run", "running", "due_week", "stuck"],
    "properties": {
        "settings": {
            "type": "object",
            "required": [
                "enabled",
                "mode",
                "fixed_times",
                "runs_per_day",
                "timezone",
                "periods_per_run",
                "backfill_floor",
                "updated_at",
            ],
            "properties": {
                "enabled": {"type": "boolean"},
                "mode": {"type": "string", "enum": ["fixed", "random"]},
                "fixed_times": {"type": "array", "items": {"type": "string"}},
                "runs_per_day": {"type": "integer"},
                "timezone": {"type": "string"},
                "periods_per_run": {"type": "integer"},
                "backfill_floor": {"type": "string", "format": "date"},
                "updated_at": {"type": "string", "nullable": True},
            },
        },
        "planned_runs": {"type": "array", "items": {"type": "string", "format": "date-time"}},
        "last_run": {
            "type": "object",
            "nullable": True,
            "description": "The last run's summary, or the running one's progress (in_progress).",
            "required": ["at", "manual", "pairs"],
            "properties": {
                "at": {"type": "string", "format": "date-time"},
                "manual": {"type": "boolean"},
                "ok": {"type": "boolean"},
                "in_progress": {"type": "boolean"},
                "current": {
                    "type": "object",
                    "nullable": True,
                    "description": "The period being fetched; null while logging in.",
                    "required": ["style_id", "week_year", "week_number"],
                    "properties": {
                        "style_id": {"type": "integer"},
                        "week_year": {"type": "integer"},
                        "week_number": {"type": "integer"},
                    },
                },
                "total": {"type": "integer", "nullable": True},
                "failed_step": {
                    "type": "string",
                    "description": "Set when login failed (credentials | login | authorize | token).",
                },
                "status": {"type": ["integer", "string"], "nullable": True},
                "due_week": {"type": "array", "items": {"type": "integer"}},
                "pairs": {"type": "array", "items": _AUTO_INGEST_RUN_PAIR},
            },
        },
        "running": {"type": "boolean", "description": "A run holds the lease right now."},
        "due_week": {
            "type": "object",
            "required": ["week_year", "week_number"],
            "properties": {"week_year": {"type": "integer"}, "week_number": {"type": "integer"}},
        },
        "stuck": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["style_id", "week_year", "week_number"],
                "properties": {
                    "style_id": {"type": "integer"},
                    "week_year": {"type": "integer"},
                    "week_number": {"type": "integer"},
                    "last_attempt_at": {"type": "string", "nullable": True},
                    "last_error": {"type": "string", "nullable": True},
                },
            },
        },
    },
}

RUN_RESPONSE = {
    "type": "object",
    "required": ["run_id", "status"],
    "properties": {
        "run_id": {"type": "string", "format": "uuid"},
        "status": {
            "type": "string",
            "enum": [
                "RAW_SAVED",
                "QUEUED",
                "PROCESSING",
                "COMPLETED",
                "FAILED",
            ],
        },
        "processed_counts": {
            "type": "object",
            "properties": {
                "processed": {"type": "integer"},
                "total": {"type": "integer"},
            },
        },
        "error": {
            "type": "object",
            "nullable": True,
            "properties": {
                "code": {"type": "string"},
                "message": {"type": "string"},
                "phase": {"type": "string"},
            },
        },
        "started_at": {"type": "string", "format": "date-time", "nullable": True},
        "finished_at": {"type": "string", "format": "date-time", "nullable": True},
    },
}

COLLECT_RESPONSE = {
    "type": "object",
    "properties": {
        "run_id": {"type": "string", "format": "uuid"},
        "iso_year": {"type": "integer"},
        "iso_week": {"type": "integer"},
        "s3_object_key": {"type": "string"},
        "item_count": {"type": "integer"},
        "duration_ms": {"type": "integer"},
        "run_status": {"type": "string"},
        "processing_status": {
            "type": "string",
            "enum": ["QUEUED", "FAILED_TO_QUEUE"],
        },
        "processing_outcome": {"type": "string"},
        "processing_reason": {"type": "string", "nullable": True},
    },
}

ME_RESPONSE = {
    "allOf": [
        {"$ref": "#/components/schemas/UserProfile"},
        {
            "type": "object",
            "required": ["sessions", "ytmusic_connected"],
            "properties": {
                "sessions": {
                    "type": "array",
                    "items": {"$ref": "#/components/schemas/SessionRow"},
                },
                "ytmusic_connected": {"type": "boolean"},
            },
        },
    ]
}

REFRESH_RESPONSE = {
    "type": "object",
    "required": ["access_token", "spotify_access_token", "expires_in"],
    "properties": {
        "access_token": {"type": "string"},
        "spotify_access_token": {"type": "string"},
        "expires_in": {"type": "integer"},
        "correlation_id": {"type": "string"},
    },
}

LABEL_ENRICH_REQUEST = {
    "type": "object",
    "required": [
        "labels",
        "vendors",
        "models",
        "prompt_slug",
        "prompt_version",
        "merge_vendor",
        "merge_model",
    ],
    "properties": {
        "labels": {
            "type": "array",
            "minItems": 1,
            "maxItems": 100,
            "items": {
                "type": "object",
                "properties": {
                    "label_id": {"type": "string"},
                    "label_name": {"type": "string", "minLength": 1, "maxLength": 256},
                    "style": {"type": "string", "minLength": 1, "maxLength": 128},
                },
                "additionalProperties": False,
                "description": "Either label_id (resolves from clouder_labels) or label_name+style (creates if missing).",
            },
        },
        "vendors": {
            "type": "array",
            "minItems": 1,
            "items": {"type": "string", "enum": ["gemini", "openai", "tavily_deepseek"]},
        },
        "models": {
            "type": "object",
            "additionalProperties": {"type": "string"},
        },
        "prompt_slug": {"type": "string", "minLength": 1},
        "prompt_version": {"type": "string", "minLength": 1},
        "merge_vendor": {"type": "string", "enum": ["deepseek"]},
        "merge_model": {"type": "string", "minLength": 1},
    },
    "additionalProperties": False,
}

LABEL_ENRICH_ACCEPTED_RESPONSE = {
    "type": "object",
    "required": ["run_id", "queued_labels"],
    "properties": {
        "run_id": {"type": "string", "format": "uuid"},
        "queued_labels": {"type": "integer", "minimum": 1},
    },
}

LABEL_ENRICH_RUN_RESPONSE = {
    "type": "object",
    "required": ["id", "status", "cells_total", "cells_ok", "cells_error"],
    "properties": {
        "id": {"type": "string", "format": "uuid"},
        "status": {"type": "string", "enum": ["queued", "running", "completed", "failed"]},
        "prompt_slug": {"type": "string"},
        "prompt_version": {"type": "string"},
        "vendors": {"type": "array", "items": {"type": "string"}},
        "models": {"type": "object", "additionalProperties": {"type": "string"}},
        "merge_vendor": {"type": "string"},
        "merge_model": {"type": "string"},
        "requested_labels": {"type": "integer"},
        "cells_total": {"type": "integer"},
        "cells_ok": {"type": "integer"},
        "cells_error": {"type": "integer"},
        "cost_usd": {"type": "number"},
        "source": {"type": "string", "enum": ["manual", "auto"]},
        "created_at": {"type": "string", "format": "date-time"},
        "started_at": {"type": ["string", "null"], "format": "date-time"},
        "finished_at": {"type": ["string", "null"], "format": "date-time"},
        "cells": {
            "type": "array",
            "items": {
                "type": "object",
                "required": [
                    "cell_id",
                    "label_id",
                    "label_name",
                    "vendor",
                    "status",
                    "latency_ms",
                    "cost_usd",
                ],
                "properties": {
                    "cell_id": {"type": "string"},
                    "label_id": {"type": "string"},
                    "label_name": {"type": "string"},
                    "vendor": {"type": "string"},
                    "status": {"type": "string", "enum": ["ok", "error"]},
                    "latency_ms": {"type": "integer"},
                    "cost_usd": {"type": "number"},
                    "error_message": {"type": ["string", "null"]},
                },
            },
        },
    },
}

LABEL_SUMMARY = {
    "type": "object",
    "required": ["id", "name", "style", "status", "track_count"],
    "properties": {
        "id": {"type": "string"},
        "name": {"type": "string"},
        "style": {"type": "string"},
        "status": {
            "type": "string",
            "enum": ["none", "queued", "running", "completed", "failed", "outdated"],
        },
        "track_count": {"type": "integer"},
        "info": {
            "type": ["object", "null"],
            "properties": {
                "tagline": {"type": ["string", "null"]},
                "country": {"type": ["string", "null"]},
                "founded_year": {"type": ["integer", "null"]},
                "primary_styles": {"type": "array", "items": {"type": "string"}},
                "activity": {
                    "type": "string",
                    "enum": ["unknown", "dormant", "low", "steady", "high", "fire_hose"],
                },
                "ai_content": {
                    "type": ["string", "null"],
                    "enum": ["unknown", "none_detected", "suspected", "confirmed", None],
                },
                "updated_at": {"type": "string", "format": "date-time"},
            },
        },
        "my_preference": {
            "type": ["string", "null"],
            "enum": ["liked", "disliked", None],
        },
        "ai": AI_REP,
    },
}

LABELS_LIST_RESPONSE = {
    "type": "object",
    "required": ["items", "total", "page", "limit"],
    "properties": {
        "items": {
            "type": "array",
            "items": {"$ref": "#/components/schemas/LabelSummary"},
        },
        "total": {"type": "integer"},
        "page": {"type": "integer"},
        "limit": {"type": "integer"},
    },
}

LABEL_DETAIL_RESPONSE = {
    "type": "object",
    "description": "Sanitized LabelInfo (admin-only fields stripped) plus my_preference.",
    "properties": {
        "my_preference": {
            "type": ["string", "null"],
            "enum": ["liked", "disliked", None],
        },
        "ai": AI_REP,
        "stats": ENTITY_STATS,
    },
    "additionalProperties": True,
}

MY_LABEL_PREFERENCES_RESPONSE = {
    "type": "object",
    "required": ["items", "total", "page", "limit"],
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "name", "my_preference"],
                "properties": {
                    "id": {"type": "string"},
                    "name": {"type": "string"},
                    "my_preference": {
                        "type": "string",
                        "enum": ["liked", "disliked"],
                    },
                },
            },
        },
        "total": {"type": "integer"},
        "page": {"type": "integer"},
        "limit": {"type": "integer"},
    },
}

BACKLOG_LABEL = {
    "type": "object",
    "required": ["id", "name", "style", "status", "track_count"],
    "properties": {
        "id": {"type": "string"},
        "name": {"type": "string"},
        "style": {"type": "string"},
        "status": {"type": "string", "enum": ["none", "completed", "outdated"]},
        "track_count": {"type": "integer"},
        "last_attempted_at": {"type": ["string", "null"], "format": "date-time"},
    },
}

BACKLOG_RESPONSE = {
    "type": "object",
    "required": ["items", "total_estimate"],
    "properties": {
        "items": {
            "type": "array",
            "items": {"$ref": "#/components/schemas/BacklogLabel"},
        },
        "next_cursor": {"type": ["string", "null"]},
        "total_estimate": {"type": "integer"},
    },
}

RUNS_LIST_RESPONSE = {
    "type": "object",
    "required": ["items"],
    "properties": {
        "items": {
            "type": "array",
            "items": {"$ref": "#/components/schemas/LabelEnrichRunResponse"},
        },
        "next_cursor": {"type": ["string", "null"]},
    },
}

LABEL_HISTORY_CELL = {
    "type": "object",
    "required": ["cell_id", "run_id", "vendor", "status"],
    "properties": {
        "cell_id": {"type": "string", "format": "uuid"},
        "run_id": {"type": "string", "format": "uuid"},
        "run_status": {"type": "string"},
        "run_created_at": {"type": "string", "format": "date-time"},
        "prompt_slug": {"type": "string"},
        "prompt_version": {"type": "string"},
        "vendor": {"type": "string"},
        "model": {"type": "string"},
        "status": {"type": "string", "enum": ["ok", "error"]},
        "latency_ms": {"type": ["integer", "null"]},
        "cost_usd": {"type": ["number", "null"]},
        "error_message": {"type": ["string", "null"]},
        "parsed": {"type": ["object", "null"], "additionalProperties": True},
        "citations": {
            "type": ["array", "null"],
            "items": {"type": "object", "additionalProperties": True},
        },
    },
}

LABEL_HISTORY_RESPONSE = {
    "type": "object",
    "required": ["items"],
    "properties": {
        "items": {
            "type": "array",
            "items": {"$ref": "#/components/schemas/LabelHistoryCell"},
        },
    },
}

ENRICHMENT_OPTIONS = {
    "type": "object",
    "required": ["vendors", "prompt_versions", "default_models", "merge"],
    "properties": {
        "vendors": {"type": "array", "items": {"type": "string"}},
        "prompt_versions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "slug": {"type": "string"},
                    "version": {"type": "string"},
                    "is_default": {"type": "boolean"},
                },
            },
        },
        "default_models": {
            "type": "object",
            "additionalProperties": {"type": "string"},
        },
        "merge": {
            "type": "object",
            "properties": {
                "vendor": {"type": "string"},
                "default_model": {"type": "string"},
            },
        },
    },
}

LABEL_INFO_RESPONSE = {
    "type": "object",
    "required": [
        "label_id",
        "label_name",
        "merged",
        "status",
        "ai_content",
        "ai_confidence",
        "updated_at",
    ],
    "properties": {
        "label_id": {"type": "string", "format": "uuid"},
        "label_name": {"type": "string"},
        "last_run_id": {"type": "string", "format": "uuid"},
        "prompt_slug": {"type": "string"},
        "prompt_version": {"type": "string"},
        "merged": {"type": "object"},
        "provenance": {"type": "object"},
        "ai_content": {"type": "string"},
        "ai_confidence": {"type": "number"},
        "status": {"type": "string"},
        "primary_styles": {"type": "array", "items": {"type": "string"}},
        "tagline": {"type": ["string", "null"]},
        "country": {"type": ["string", "null"]},
        "founded_year": {"type": ["integer", "null"]},
        "activity": {"type": ["string", "null"]},
        "last_release_date": {"type": ["string", "null"], "format": "date"},
        "updated_at": {"type": "string", "format": "date-time"},
    },
}

# ── artist enrichment schemas ──────────────────────────────────────────────

ARTIST_ENRICH_REQUEST = {
    "type": "object",
    "required": [
        "artists",
        "vendors",
        "models",
        "prompt_slug",
        "prompt_version",
        "merge_vendor",
        "merge_model",
    ],
    "properties": {
        "artists": {
            "type": "array",
            "minItems": 1,
            "maxItems": 100,
            "items": {
                "type": "object",
                "properties": {
                    "artist_id": {"type": "string"},
                    "artist_name": {"type": "string", "minLength": 1, "maxLength": 256},
                    "style": {"type": "string", "minLength": 1, "maxLength": 128},
                },
                "additionalProperties": False,
                "description": "Either artist_id (resolves from clouder_artists) or artist_name+style (creates if missing).",
            },
        },
        "vendors": {
            "type": "array",
            "minItems": 1,
            "items": {"type": "string", "enum": ["gemini", "openai", "tavily_deepseek"]},
        },
        "models": {
            "type": "object",
            "additionalProperties": {"type": "string"},
        },
        "prompt_slug": {"type": "string", "minLength": 1},
        "prompt_version": {"type": "string", "minLength": 1},
        "merge_vendor": {"type": "string", "enum": ["deepseek"]},
        "merge_model": {"type": "string", "minLength": 1},
    },
    "additionalProperties": False,
}

ARTIST_ENRICH_ACCEPTED_RESPONSE = {
    "type": "object",
    "required": ["run_id", "queued_artists"],
    "properties": {
        "run_id": {"type": "string", "format": "uuid"},
        "queued_artists": {"type": "integer", "minimum": 1},
    },
}

ARTIST_ENRICH_RUN_RESPONSE = {
    "type": "object",
    "required": ["id", "status", "cells_total", "cells_ok", "cells_error"],
    "properties": {
        "id": {"type": "string", "format": "uuid"},
        "status": {"type": "string", "enum": ["queued", "running", "completed", "failed"]},
        "prompt_slug": {"type": "string"},
        "prompt_version": {"type": "string"},
        "vendors": {"type": "array", "items": {"type": "string"}},
        "models": {"type": "object", "additionalProperties": {"type": "string"}},
        "merge_vendor": {"type": "string"},
        "merge_model": {"type": "string"},
        "requested_artists": {"type": "integer"},
        "cells_total": {"type": "integer"},
        "cells_ok": {"type": "integer"},
        "cells_error": {"type": "integer"},
        "cost_usd": {"type": "number"},
        "source": {"type": "string", "enum": ["manual", "auto"]},
        "created_at": {"type": "string", "format": "date-time"},
        "started_at": {"type": ["string", "null"], "format": "date-time"},
        "finished_at": {"type": ["string", "null"], "format": "date-time"},
        "cells": {
            "type": "array",
            "items": {
                "type": "object",
                "required": [
                    "cell_id",
                    "artist_id",
                    "artist_name",
                    "vendor",
                    "status",
                    "latency_ms",
                    "cost_usd",
                ],
                "properties": {
                    "cell_id": {"type": "string"},
                    "artist_id": {"type": "string"},
                    "artist_name": {"type": "string"},
                    "vendor": {"type": "string"},
                    "status": {"type": "string", "enum": ["ok", "error"]},
                    "latency_ms": {"type": "integer"},
                    "cost_usd": {"type": "number"},
                    "error_message": {"type": ["string", "null"]},
                },
            },
        },
    },
}

ARTIST_SUMMARY = {
    "type": "object",
    "required": ["id", "name", "style", "status", "track_count"],
    "properties": {
        "id": {"type": "string"},
        "name": {"type": "string"},
        "style": {"type": "string"},
        "status": {
            "type": "string",
            "enum": ["none", "queued", "running", "completed", "failed", "outdated"],
        },
        "track_count": {"type": "integer"},
        "info": {
            "type": ["object", "null"],
            "properties": {
                "tagline": {"type": ["string", "null"]},
                "country": {"type": ["string", "null"]},
                "active_since": {"type": ["integer", "null"]},
                "primary_styles": {"type": "array", "items": {"type": "string"}},
                "artist_type": {
                    "type": "string",
                    "enum": ["solo", "duo", "group", "alias_project", "unknown"],
                },
                "ai_content": {
                    "type": ["string", "null"],
                    "enum": ["unknown", "none_detected", "suspected", "confirmed", None],
                },
                "updated_at": {"type": "string", "format": "date-time"},
            },
        },
        "my_preference": {
            "type": ["string", "null"],
            "enum": ["liked", "disliked", None],
        },
        "ai": AI_REP,
    },
}

ARTISTS_LIST_RESPONSE = {
    "type": "object",
    "required": ["items", "total", "page", "limit"],
    "properties": {
        "items": {
            "type": "array",
            "items": {"$ref": "#/components/schemas/ArtistSummary"},
        },
        "total": {"type": "integer"},
        "page": {"type": "integer"},
        "limit": {"type": "integer"},
    },
}

ARTIST_DETAIL_RESPONSE = {
    "type": "object",
    "description": "Sanitized ArtistInfo (admin-only fields stripped) plus my_preference.",
    "properties": {
        "my_preference": {
            "type": ["string", "null"],
            "enum": ["liked", "disliked", None],
        },
        "ai": AI_REP,
        "stats": ENTITY_STATS,
    },
    "additionalProperties": True,
}

MY_ARTIST_PREFERENCES_RESPONSE = {
    "type": "object",
    "required": ["items", "total", "page", "limit"],
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "name", "my_preference"],
                "properties": {
                    "id": {"type": "string"},
                    "name": {"type": "string"},
                    "my_preference": {
                        "type": "string",
                        "enum": ["liked", "disliked"],
                    },
                },
            },
        },
        "total": {"type": "integer"},
        "page": {"type": "integer"},
        "limit": {"type": "integer"},
    },
}

BACKLOG_ARTIST = {
    "type": "object",
    "required": ["id", "name", "style", "status", "track_count"],
    "properties": {
        "id": {"type": "string"},
        "name": {"type": "string"},
        "style": {"type": "string"},
        "status": {"type": "string", "enum": ["none", "completed", "outdated"]},
        "track_count": {"type": "integer"},
        "last_attempted_at": {"type": ["string", "null"], "format": "date-time"},
    },
}

BACKLOG_ARTIST_RESPONSE = {
    "type": "object",
    "required": ["items", "total_estimate"],
    "properties": {
        "items": {
            "type": "array",
            "items": {"$ref": "#/components/schemas/BacklogArtist"},
        },
        "next_cursor": {"type": ["string", "null"]},
        "total_estimate": {"type": "integer"},
    },
}

ARTIST_RUNS_LIST_RESPONSE = {
    "type": "object",
    "required": ["items"],
    "properties": {
        "items": {
            "type": "array",
            "items": {"$ref": "#/components/schemas/ArtistEnrichRunResponse"},
        },
        "next_cursor": {"type": ["string", "null"]},
    },
}

ARTIST_HISTORY_CELL = {
    "type": "object",
    "required": ["cell_id", "run_id", "vendor", "status"],
    "properties": {
        "cell_id": {"type": "string", "format": "uuid"},
        "run_id": {"type": "string", "format": "uuid"},
        "run_status": {"type": "string"},
        "run_created_at": {"type": "string", "format": "date-time"},
        "prompt_slug": {"type": "string"},
        "prompt_version": {"type": "string"},
        "vendor": {"type": "string"},
        "model": {"type": "string"},
        "status": {"type": "string", "enum": ["ok", "error"]},
        "latency_ms": {"type": ["integer", "null"]},
        "cost_usd": {"type": ["number", "null"]},
        "error_message": {"type": ["string", "null"]},
        "parsed": {"type": ["object", "null"], "additionalProperties": True},
        "citations": {
            "type": ["array", "null"],
            "items": {"type": "object", "additionalProperties": True},
        },
    },
}

ARTIST_HISTORY_RESPONSE = {
    "type": "object",
    "required": ["items"],
    "properties": {
        "items": {
            "type": "array",
            "items": {"$ref": "#/components/schemas/ArtistHistoryCell"},
        },
    },
}

ARTIST_INFO_RESPONSE = {
    "type": "object",
    "required": [
        "artist_id",
        "artist_name",
        "merged",
        "status",
        "ai_content",
        "ai_confidence",
        "updated_at",
    ],
    "properties": {
        "artist_id": {"type": "string", "format": "uuid"},
        "artist_name": {"type": "string"},
        "last_run_id": {"type": "string", "format": "uuid"},
        "prompt_slug": {"type": "string"},
        "prompt_version": {"type": "string"},
        "merged": {"type": "object"},
        "provenance": {"type": "object"},
        "ai_content": {"type": "string"},
        "ai_confidence": {"type": "number"},
        "status": {"type": "string"},
        "primary_styles": {"type": "array", "items": {"type": "string"}},
        "tagline": {"type": ["string", "null"]},
        "country": {"type": ["string", "null"]},
        "active_since": {"type": ["integer", "null"]},
        "artist_type": {"type": ["string", "null"]},
        "updated_at": {"type": "string", "format": "date-time"},
    },
}


# ── telemetry (analytics ingest, spec §3.1) ───────────────────────────────
TELEMETRY_ENVELOPE = {
    "type": "object",
    "required": ["event_name", "event_id", "session_id", "ts_client"],
    "description": (
        "One behavior/playback event. `context.user_id` is server-stamped from "
        "the authorizer and any client value is ignored; `props` keys are "
        "allowlisted per event_name server-side (schema-on-read)."
    ),
    "properties": {
        "event_name": {
            "type": "string",
            "enum": [
                "triage_session_start",
                "triage_session_end",
                "track_view",
                "track_categorized",
                "playback_play",
                "playback_pause",
                "playback_seek",
                "playback_ended",
                "playback_skip",
                "hotkey_used",
                "playlist_add",
                "playlist_reorder",
                "playlist_publish",
            ],
        },
        "event_id": {"type": "string", "description": "Client ULID; idempotency key."},
        "session_id": {"type": "string", "description": "Fresh per tab; not persisted."},
        "ts_client": {"type": "string", "format": "date-time"},
        "context": {
            "type": "object",
            "properties": {
                "device": {
                    "type": ["string", "null"],
                    "enum": ["desktop", "mobile", "tablet", None],
                },
                "route": {
                    "type": ["string", "null"],
                    "description": "Matched route pattern (no PII).",
                },
                "app_version": {"type": ["string", "null"]},
            },
            "additionalProperties": False,
        },
        "props": {"type": "object", "description": "Per-event payload; allowlisted server-side."},
    },
    "additionalProperties": False,
}


# ── routes ────────────────────────────────────────────────────────────────

PUBLIC = "public"
AUTH = "user"
ADMIN = "admin"
SERVICE = "service"


def _make_response(status: int, description: str, schema: dict | None = None) -> dict:
    response: dict[str, Any] = {"description": description}
    if schema is not None:
        response["content"] = {"application/json": {"schema": schema}}
    return response


def _error(code: int, description: str) -> dict:
    return _make_response(code, description, {"$ref": "#/components/schemas/ErrorResponse"})


COMMON_AUTH_ERRORS = {
    "401": _error(401, "Missing or invalid bearer token."),
    "403": _error(403, "Authenticated but lacks required role (admin)."),
}

PERSONAL_ANALYTICS_PARAMS = [
    {
        "name": "tz_offset_min",
        "in": "query",
        "required": False,
        "schema": {"type": "integer", "minimum": -840, "maximum": 840},
        "description": "Browser UTC offset in minutes (east-positive); local days. Default 0.",
    },
    {
        "name": "user_id",
        "in": "query",
        "required": False,
        "schema": {"type": "string"},
        "description": "Admins only: user to scope to. Defaults to the caller.",
    },
]

ROUTES: list[dict[str, Any]] = [
    # ── auth ───────────────────────────────────────────────────────────
    {
        "method": "get",
        "path": "/auth/login",
        "auth": PUBLIC,
        "summary": "Start Spotify OAuth flow.",
        "description": (
            "Generates PKCE state + verifier cookies, then 302-redirects to "
            "`accounts.spotify.com/authorize`. Cookies are HttpOnly Secure SameSite=Lax, max_age=600."
        ),
        "parameters": [
            {
                "name": "redirect_uri",
                "in": "query",
                "schema": {"type": "string"},
                "description": "Optional frontend-relative path to bounce back to after successful login. Must be in ALLOWED_FRONTEND_REDIRECTS.",
            }
        ],
        "responses": {
            "302": {
                "description": "Redirect to Spotify consent.",
                "headers": {
                    "Location": {"schema": {"type": "string", "format": "uri"}},
                    "Set-Cookie": {
                        "schema": {"type": "string"},
                        "description": "Sets oauth_state and oauth_verifier cookies.",
                    },
                },
            },
            "400": _error(400, "redirect_uri not in allow-list."),
        },
    },
    {
        "method": "get",
        "path": "/auth/callback",
        "auth": PUBLIC,
        "summary": "Complete Spotify OAuth flow.",
        "description": (
            "Validates state cookie, exchanges code for Spotify tokens, blocks non-Premium users, "
            "creates session, issues JWT access+refresh tokens. Sets refresh_token cookie "
            "(HttpOnly Secure SameSite=Strict, Path=/auth/refresh, max_age=7d)."
        ),
        "parameters": [
            {"name": "code", "in": "query", "required": True, "schema": {"type": "string"}},
            {"name": "state", "in": "query", "required": True, "schema": {"type": "string"}},
        ],
        "responses": {
            "200": _make_response(
                200,
                "Login succeeded. Returns JWT and Spotify access token.",
                {"$ref": "#/components/schemas/TokenResponse"},
            ),
            "400": _error(400, "csrf_state_mismatch."),
            "403": _error(
                403,
                "premium_required. Body includes upgrade_url. No DB write performed.",
            ),
            "502": _error(502, "oauth_exchange_failed (Spotify HTTP error)."),
        },
    },
    {
        "method": "post",
        "path": "/auth/refresh",
        "auth": PUBLIC,
        "summary": "Rotate access + refresh tokens.",
        "description": (
            "Reads refresh-JWT from cookie, verifies session, decrypts stored Spotify "
            "refresh-token via KMS, calls Spotify refresh-grant, re-encrypts new tokens, "
            "rotates session. Sets new refresh_token cookie."
        ),
        "responses": {
            "200": _make_response(
                200,
                "New JWT and Spotify access token issued.",
                {"$ref": "#/components/schemas/RefreshResponse"},
            ),
            "401": _error(
                401,
                "refresh_invalid (missing/expired/invalid cookie), refresh_replay_detected "
                "(old refresh token reused — all sessions revoked), or spotify_revoked "
                "(Spotify returned invalid_grant; vendor token deleted, re-OAuth required).",
            ),
        },
    },
    {
        "method": "post",
        "path": "/auth/logout",
        "auth": PUBLIC,
        "summary": "Log out current session.",
        "description": (
            "Reads refresh-JWT cookie, marks session as revoked. Idempotent: returns 204 "
            "even if cookie is missing or invalid."
        ),
        "responses": {"204": {"description": "Logged out (or no-op if no valid session)."}},
    },
    # ── /me + session management ────────────────────────────────────
    {
        "method": "get",
        "path": "/me",
        "auth": AUTH,
        "summary": "Current user profile + active sessions.",
        "responses": {
            "200": _make_response(
                200,
                "User and active sessions.",
                {"$ref": "#/components/schemas/MeResponse"},
            ),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "delete",
        "path": "/me/sessions/{session_id}",
        "auth": AUTH,
        "summary": "Revoke one of the current user's sessions.",
        "description": "Cannot revoke the current session (use /auth/logout instead).",
        "parameters": [
            {
                "name": "session_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string"},
            }
        ],
        "responses": {
            "204": {"description": "Session revoked."},
            "400": _error(400, "cannot_revoke_current."),
            "404": _error(
                404,
                "Session does not belong to the calling user (or does not exist).",
            ),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "post",
        "path": "/auth/ytmusic/device-code",
        "auth": AUTH,
        "summary": "Start YouTube Music device-flow OAuth.",
        "description": "Returns a user_code + verification_url; client shows it and polls /auth/ytmusic/poll.",
        "responses": {
            "200": _make_response(200, "Device code issued.", {"type": "object"}),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "post",
        "path": "/auth/ytmusic/poll",
        "auth": AUTH,
        "summary": "Poll for YouTube Music device-flow completion.",
        "description": "Exchanges the device_code. 202 while pending; 200 once the account is linked.",
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "properties": {"device_code": {"type": "string"}},
                        "required": ["device_code"],
                        "additionalProperties": False,
                    }
                }
            },
        },
        "responses": {
            "200": _make_response(200, "Account linked.", {"type": "object"}),
            "202": {"description": "authorization_pending or slow_down — keep polling."},
            "422": _error(422, "device code expired — restart."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "delete",
        "path": "/auth/ytmusic",
        "auth": AUTH,
        "summary": "Disconnect the user's YouTube Music account.",
        "responses": {
            "200": _make_response(200, "Disconnected.", {"type": "object"}),
            **COMMON_AUTH_ERRORS,
        },
    },
    # ── ingest (admin only) ────────────────────────────────────────
    {
        "method": "post",
        "path": "/collect_bp_releases",
        "auth": ADMIN,
        "summary": "Trigger Beatport weekly releases ingest.",
        "description": (
            "Fetches Beatport releases for the given ISO week + style, writes raw "
            "snapshot to S3, enqueues canonicalization."
        ),
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {"$ref": "#/components/schemas/CollectRequestIn"},
                }
            },
        },
        "request_example": {
            "iso_year": 2026,
            "iso_week": 17,
            "style_id": 90,
            "bp_token": "REDACTED",
        },
        "responses": {
            "200": _make_response(
                200,
                "Run created. Ingest enqueued (or skipped if disabled).",
                {"$ref": "#/components/schemas/CollectResponse"},
            ),
            "400": _error(400, "validation_error."),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
            "502": _error(502, "beatport_unavailable / spotify_unavailable."),
        },
    },
    {
        "method": "post",
        "path": "/admin/beatport/ingest",
        "auth": ADMIN,
        "summary": "Admin: trigger Beatport ingest with Saturday-week or custom range.",
        "description": (
            "Saturday-week semantics. If `period_start` and `period_end` are "
            "omitted, the server computes them from `(week_year, week_number)`. "
            "If both are present the run is recorded with `is_custom_range = true`. "
            "The server logs in to Beatport with the auto-ingest credentials; the "
            "client never sends a Beatport token."
        ),
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {"$ref": "#/components/schemas/AdminIngestRequestIn"},
                }
            },
        },
        "request_example": {
            "style_id": 90,
            "week_year": 2026,
            "week_number": 17,
        },
        "responses": {
            "200": _make_response(
                200,
                "Run created.",
                {"$ref": "#/components/schemas/CollectResponse"},
            ),
            "400": _error(400, "validation_error."),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
            "502": _error(502, "beatport_login_failed / beatport_unavailable."),
            "503": _error(503, "beatport_credentials_unavailable."),
        },
    },
    {
        "method": "get",
        "path": "/admin/users",
        "auth": ADMIN,
        "summary": "Admin: list all users for picker.",
        "responses": {
            "200": _make_response(
                200,
                "User list.",
                {"type": "object"},
            ),
            "503": _error(503, "db_not_configured."),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    {
        "method": "get",
        "path": "/admin/coverage",
        "auth": ADMIN,
        "summary": "Admin: ingest coverage matrix for one Saturday-year.",
        "parameters": [
            {
                "name": "week_year",
                "in": "query",
                "required": True,
                "schema": {"type": "integer", "minimum": 2000, "maximum": 2100},
            }
        ],
        "responses": {
            "200": _make_response(
                200,
                "Coverage payload (per-style cells + spotify_weeks, youtube_weeks and "
                "analysis_weeks per-week stats). Hidden styles are included with "
                "is_hidden=true.",
                {"type": "object"},
            ),
            "400": _error(400, "validation_error."),
            "503": _error(503, "db_not_configured."),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    {
        "method": "patch",
        "path": "/admin/styles/{style_id}",
        "auth": ADMIN,
        "summary": "Admin: hide or show a style.",
        "description": (
            "A hidden style disappears from GET /styles (selectors, the "
            "catalog, the caller's own selection) and from the coverage "
            "matrix view. Tracks, runs and user selections are kept, so "
            "un-hiding restores everything."
        ),
        "parameters": [
            {
                "name": "style_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            }
        ],
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": ["is_hidden"],
                        "properties": {"is_hidden": {"type": "boolean"}},
                        "additionalProperties": False,
                    }
                }
            },
        },
        "request_example": {"is_hidden": True},
        "responses": {
            "200": _make_response(
                200,
                "Visibility updated.",
                {
                    "type": "object",
                    "required": ["style_id", "is_hidden"],
                    "properties": {
                        "style_id": {"type": "string", "format": "uuid"},
                        "is_hidden": {"type": "boolean"},
                        "correlation_id": {"type": "string"},
                    },
                },
            ),
            "400": _error(400, "validation_error."),
            "404": _error(404, "style_not_found."),
            "503": _error(503, "db_not_configured."),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    {
        "method": "post",
        "path": "/admin/spotify/retry-not-found",
        "auth": ADMIN,
        "summary": "Admin: re-run Spotify search for not-found tracks in a publish-date range.",
        "description": (
            "Resets spotify_searched_at for not-found tracks (with ISRC) whose "
            "Beatport publish_date falls in the range, then enqueues a regular "
            "spotify-search message. Tracks temporarily leave the not-found "
            "list and return only if the search misses again."
        ),
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": ["publish_date_from", "publish_date_to"],
                        "properties": {
                            "publish_date_from": {"type": "string", "format": "date"},
                            "publish_date_to": {"type": "string", "format": "date"},
                        },
                        "additionalProperties": False,
                    }
                }
            },
        },
        "request_example": {
            "publish_date_from": "2026-06-01",
            "publish_date_to": "2026-06-30",
        },
        "responses": {
            "200": _make_response(200, "Tracks reset and search enqueued.", {"type": "object"}),
            "400": _error(400, "validation_error."),
            "500": _error(500, "enqueue_failed."),
            "503": _error(503, "db_not_configured."),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    {
        "method": "get",
        "path": "/admin/runs",
        "auth": ADMIN,
        "summary": "Admin: list runs for one (style, week_year, week_number) cell.",
        "parameters": [
            {"name": "style_id", "in": "query", "required": True, "schema": {"type": "integer"}},
            {"name": "week_year", "in": "query", "required": True, "schema": {"type": "integer"}},
            {"name": "week_number", "in": "query", "required": True, "schema": {"type": "integer"}},
        ],
        "responses": {
            "200": _make_response(200, "Runs (DESC by started_at).", {"type": "object"}),
            "400": _error(400, "validation_error."),
            "503": _error(503, "db_not_configured."),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    {
        "method": "get",
        "path": "/runs/{run_id}",
        "auth": AUTH,
        "summary": "Get status of an ingest run.",
        "parameters": [
            {
                "name": "run_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            }
        ],
        "responses": {
            "200": _make_response(
                200,
                "Run status.",
                {"$ref": "#/components/schemas/RunResponse"},
            ),
            "404": _error(404, "Run not found."),
            "503": _error(503, "db_not_configured (AURORA_* env vars missing)."),
            **COMMON_AUTH_ERRORS,
        },
    },
    # ── label enrichment (admin only) ──────────────────────────────
    {
        "method": "post",
        "path": "/admin/labels/enrich",
        "auth": ADMIN,
        "summary": "Admin: enqueue label enrichment for up to 100 labels.",
        "description": (
            "Creates a `label_enrich_runs` row, fans out per-(label, vendor) cells "
            "onto the label-enrichment SQS queue. Returns 202 with the run id and "
            "the count of queued labels."
        ),
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": LABEL_ENRICH_REQUEST,
                }
            },
        },
        "responses": {
            "202": _make_response(
                202,
                "Enrichment run accepted and queued.",
                LABEL_ENRICH_ACCEPTED_RESPONSE,
            ),
            "400": _error(400, "validation_error."),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    {
        "method": "post",
        "path": "/admin/labels/{label_id}/enrich-auto",
        "auth": ADMIN,
        "summary": "Admin: enqueue one label using saved auto-search settings.",
        "description": (
            "Reads the registered auto-enrich config for labels, creates a run, "
            "and enqueues this label onto the label-enrichment SQS queue. Returns "
            "202 with the run id. 409 if no auto-enrich config is set up."
        ),
        "parameters": [
            {
                "name": "label_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            }
        ],
        "responses": {
            "202": _make_response(
                202,
                "Enrichment run accepted and queued.",
                LABEL_ENRICH_ACCEPTED_RESPONSE,
            ),
            "404": _error(404, "label_not_found."),
            "409": _error(409, "auto_config_missing."),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    {
        "method": "get",
        "path": "/admin/labels/enrich-runs/{run_id}",
        "auth": ADMIN,
        "summary": "Admin: get status + counters for a label-enrichment run.",
        "parameters": [
            {
                "name": "run_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            }
        ],
        "responses": {
            "200": _make_response(
                200,
                "Run row with progress counters.",
                LABEL_ENRICH_RUN_RESPONSE,
            ),
            "404": _error(404, "Run not found."),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    {
        "method": "get",
        "path": "/admin/labels/{label_id}",
        "auth": ADMIN,
        "summary": "Admin: get enriched label info (merged AI content + provenance).",
        "parameters": [
            {
                "name": "label_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            }
        ],
        "responses": {
            "200": _make_response(
                200,
                "Label info with merged enrichment fields.",
                LABEL_INFO_RESPONSE,
            ),
            "404": _error(404, "Label not found."),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    {
        "method": "get",
        "path": "/admin/labels/{label_id}/history",
        "auth": ADMIN,
        "tags": ["labels-admin"],
        "summary": "Admin: per-label enrichment history (every cell across every run).",
        "parameters": [
            {
                "name": "label_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            }
        ],
        "responses": {
            "200": _make_response(
                200,
                "Per-label cells, ordered by run created_at DESC.",
                {"$ref": "#/components/schemas/LabelHistoryResponse"},
            ),
            "403": _error(403, "admin_required."),
            **COMMON_AUTH_ERRORS,
        },
    },
    # ── user-facing label browse ──────────────────────────────────
    {
        "method": "get",
        "path": "/labels",
        "auth": AUTH,
        "summary": "List labels for browsing.",
        "description": (
            "Paginated label list. Filters: style (dominant style), q (name "
            "prefix), sort (name|recent). Page-based pagination."
        ),
        "parameters": [
            {"name": "style", "in": "query", "schema": {"type": "string"}},
            {"name": "q", "in": "query", "schema": {"type": "string"}},
            {
                "name": "sort",
                "in": "query",
                "schema": {"type": "string", "enum": ["name", "recent"]},
            },
            {
                "name": "page",
                "in": "query",
                "schema": {"type": "integer", "minimum": 1, "default": 1},
            },
            {
                "name": "limit",
                "in": "query",
                "schema": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 200,
                    "default": 50,
                },
            },
            {
                "name": "my",
                "in": "query",
                "schema": {
                    "type": "string",
                    "enum": ["all", "liked", "disliked", "unrated"],
                    "default": "all",
                },
            },
        ],
        "responses": {
            "200": _make_response(
                200,
                "Paginated labels.",
                {"$ref": "#/components/schemas/LabelsListResponse"},
            ),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "get",
        "path": "/labels/{label_id}",
        "auth": AUTH,
        "summary": "Get user-facing label detail.",
        "description": (
            "Returns sanitized LabelInfo for completed enrichments. For an "
            "existing label without an enrichment row, returns a minimal "
            "{label_name, my_preference} payload so preference buttons still "
            "render. 404 only when the label does not exist."
        ),
        "parameters": [
            {
                "name": "label_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string"},
            }
        ],
        "responses": {
            "200": _make_response(
                200,
                "Label info.",
                {"$ref": "#/components/schemas/LabelDetail"},
            ),
            "404": _error(404, "label_not_found."),
            **COMMON_AUTH_ERRORS,
        },
    },
    _entity_tracks_route("label"),
    {
        "method": "get",
        "path": "/admin/labels/backlog",
        "auth": ADMIN,
        "summary": "Admin: list labels missing enrichment.",
        "description": (
            "Labels with no info, failed, or completed-but-outdated. "
            "Cursor-paginated. Sorted by track_count DESC."
        ),
        "parameters": [
            {"name": "style", "in": "query", "schema": {"type": "string"}},
            {
                "name": "status",
                "in": "query",
                "schema": {"type": "string", "enum": ["all", "none", "completed", "outdated"]},
            },
            {"name": "cursor", "in": "query", "schema": {"type": "string"}},
            {
                "name": "limit",
                "in": "query",
                "schema": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 200,
                    "default": 100,
                },
            },
        ],
        "responses": {
            "200": _make_response(
                200,
                "Backlog page.",
                {"$ref": "#/components/schemas/BacklogResponse"},
            ),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    {
        "method": "get",
        "path": "/admin/labels/enrich-runs",
        "auth": ADMIN,
        "summary": "Admin: list enrichment runs.",
        "parameters": [
            {
                "name": "status",
                "in": "query",
                "schema": {
                    "type": "string",
                    "enum": ["queued", "running", "completed", "failed"],
                },
            },
            {"name": "cursor", "in": "query", "schema": {"type": "string"}},
            {
                "name": "limit",
                "in": "query",
                "schema": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 200,
                    "default": 50,
                },
            },
            {
                "name": "source",
                "in": "query",
                "required": False,
                "schema": {"type": "string", "enum": ["manual", "auto"]},
            },
        ],
        "responses": {
            "200": _make_response(
                200,
                "Runs list.",
                {"$ref": "#/components/schemas/RunsListResponse"},
            ),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    {
        "method": "get",
        "path": "/admin/labels/enrich/options",
        "auth": ADMIN,
        "summary": "Admin: static config for the enqueue form.",
        "responses": {
            "200": _make_response(
                200,
                "Form options.",
                {"$ref": "#/components/schemas/EnrichmentOptions"},
            ),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    {
        "method": "get",
        "path": "/admin/auto-enrich/labels",
        "auth": ADMIN,
        "summary": "Admin: get auto-enrichment config for labels + form options.",
        "responses": {
            "200": _make_response(
                200,
                "Saved config (or defaults) plus the model/prompt options.",
                {
                    "type": "object",
                    "required": ["config", "options"],
                    "properties": {
                        "config": {
                            "type": "object",
                            "required": ["enabled", "vendors", "models", "merge_vendor"],
                            "properties": {
                                "enabled": {"type": "boolean"},
                                "vendors": {"type": "array", "items": {"type": "string"}},
                                "models": {
                                    "type": "object",
                                    "additionalProperties": {"type": "string"},
                                },
                                "prompt_slug": {"type": "string", "nullable": True},
                                "prompt_version": {"type": "string", "nullable": True},
                                "merge_vendor": {"type": "string"},
                                "merge_model": {"type": "string", "nullable": True},
                            },
                        },
                        "options": {"$ref": "#/components/schemas/EnrichmentOptions"},
                    },
                },
            ),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    {
        "method": "put",
        "path": "/admin/auto-enrich/labels",
        "auth": ADMIN,
        "summary": "Admin: upsert auto-enrichment config for labels.",
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": ["enabled"],
                        "properties": {
                            "enabled": {"type": "boolean"},
                            "vendors": {"type": "array", "items": {"type": "string"}},
                            "models": {
                                "type": "object",
                                "additionalProperties": {"type": "string"},
                            },
                            "prompt_slug": {"type": "string", "nullable": True},
                            "prompt_version": {"type": "string", "nullable": True},
                            "merge_vendor": {"type": "string", "enum": ["deepseek"]},
                            "merge_model": {"type": "string", "nullable": True},
                        },
                    },
                }
            },
        },
        "responses": {
            "204": {"description": "Config saved."},
            "400": _error(400, "validation_error."),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    {
        "method": "get",
        "path": "/admin/auto-ingest",
        "auth": ADMIN,
        "summary": "Admin: auto-ingest settings, planned runs, last run, due week, stuck pairs.",
        "responses": {
            "200": _make_response(
                200, "Auto-ingest state.", {"$ref": "#/components/schemas/AutoIngestState"}
            ),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    {
        "method": "put",
        "path": "/admin/auto-ingest",
        "auth": ADMIN,
        "summary": "Admin: save auto-ingest settings and replan today's runs.",
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {"$ref": "#/components/schemas/AutoIngestSettingsIn"}
                }
            },
        },
        "responses": {
            "200": _make_response(
                200,
                "Saved state (replanning runs asynchronously).",
                {"$ref": "#/components/schemas/AutoIngestState"},
            ),
            "400": _error(400, "validation_error."),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    {
        "method": "get",
        "path": "/admin/spotify/search-status",
        "auth": ADMIN,
        "summary": "Admin: Spotify search state — queue, pause and track backlog.",
        "responses": {
            "200": _make_response(
                200, "Search status.", {"$ref": "#/components/schemas/SpotifySearchStatus"}
            ),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    {
        "method": "get",
        "path": "/admin/youtube/search-status",
        "auth": ADMIN,
        "summary": "Admin: YouTube search state — queue, pause, backlog and outcomes.",
        "responses": {
            "200": _make_response(
                200, "Search status.", {"$ref": "#/components/schemas/YoutubeSearchStatus"}
            ),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    {
        "method": "get",
        "path": "/admin/youtube/review",
        "auth": ADMIN,
        "summary": "Admin: open YT Music reviews of one Coverage cell (style, Saturday-week).",
        "parameters": [
            {
                "name": "style_id",
                "in": "query",
                "required": True,
                "description": "Beatport style id.",
                "schema": {"type": "integer"},
            },
            {
                "name": "week_year",
                "in": "query",
                "required": True,
                "schema": {"type": "integer", "minimum": 2000, "maximum": 2100},
            },
            {
                "name": "week_number",
                "in": "query",
                "required": True,
                "schema": {"type": "integer", "minimum": 1, "maximum": 53},
            },
        ],
        "responses": {
            "200": _make_response(
                200, "Open reviews.", {"$ref": "#/components/schemas/YoutubeReview"}
            ),
            "400": _error(400, "validation_error."),
            "503": _error(503, "db_not_configured."),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    {
        "method": "post",
        "path": "/admin/youtube/review/{track_id}",
        "auth": ADMIN,
        "summary": "Admin: accept a YT Music candidate for a track, or mark it not on YT Music.",
        "parameters": [
            {"name": "track_id", "in": "path", "required": True, "schema": {"type": "string"}}
        ],
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": ["action"],
                        "properties": {
                            "action": {"type": "string", "enum": ["accept", "reject"]},
                            "vendor_track_id": {
                                "type": "string",
                                "description": "The 11-char video id; required on accept.",
                            },
                        },
                    }
                }
            },
        },
        "request_example": {"action": "accept", "vendor_track_id": "dQw4w9WgXcQ"},
        "responses": {
            "200": _make_response(
                200,
                "Resolved.",
                {
                    "type": "object",
                    "required": ["track_id", "action"],
                    "properties": {
                        "track_id": {"type": "string"},
                        "action": {"type": "string", "enum": ["accept", "reject"]},
                    },
                },
            ),
            "400": _error(400, "validation_error."),
            "503": _error(503, "db_not_configured."),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    {
        "method": "get",
        "path": "/admin/analysis/status",
        "auth": ADMIN,
        "summary": "Admin: audio analysis state — worker heartbeat and per-analyzer counts.",
        "responses": {
            "200": _make_response(
                200, "Analysis status.", {"$ref": "#/components/schemas/AnalysisStatus"}
            ),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "post",
        "path": "/admin/analysis/requeue",
        "auth": ADMIN,
        "summary": "Admin: hand finished tracks to the analyzer again (live leases kept).",
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {"$ref": "#/components/schemas/AnalysisRequeueRequest"}
                }
            },
        },
        "request_example": {"analyzer": "ai_lofcz", "scope": "recent", "days": 7},
        "responses": {
            "200": _make_response(
                200, "Rows deleted.", {"$ref": "#/components/schemas/AnalysisRequeueResponse"}
            ),
            "400": _error(400, "validation_error."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "post",
        "path": "/v1/analysis/claim",
        "auth": SERVICE,
        "summary": "Analyzer: lease tracks that miss any of the given analyzers "
        "(30 min by default, up to 24 h).",
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {"$ref": "#/components/schemas/AnalysisClaimRequest"}
                }
            },
        },
        "request_example": {"limit": 20, "analyzers": ["ai_lofcz"]},
        "responses": {
            "200": _make_response(
                200, "Leased tracks.", {"$ref": "#/components/schemas/AnalysisClaimResponse"}
            ),
            "400": _error(400, "validation_error."),
            "401": _error(401, "Missing or invalid service token."),
        },
    },
    {
        "method": "post",
        "path": "/v1/analysis/results",
        "auth": SERVICE,
        "summary": "Analyzer: post results under a lease; lost leases come back rejected.",
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {"$ref": "#/components/schemas/AnalysisResultsRequest"}
                }
            },
        },
        "responses": {
            "200": _make_response(
                200, "Stored results.", {"$ref": "#/components/schemas/AnalysisResultsResponse"}
            ),
            "400": _error(400, "validation_error (field limits, AI result shape)."),
            "401": _error(401, "Missing or invalid service token."),
        },
    },
    {
        "method": "post",
        "path": "/v1/analysis/features",
        "auth": SERVICE,
        "summary": "Analyzer: upload light-1 audio profiles (one per video); bad vectors come back rejected.",
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {"$ref": "#/components/schemas/AnalysisFeaturesRequest"}
                }
            },
        },
        "responses": {
            "200": _make_response(
                200,
                "Stored profiles; the same version and sha again is a no-op.",
                {"$ref": "#/components/schemas/AnalysisFeaturesResponse"},
            ),
            "400": _error(400, "validation_error."),
            "401": _error(401, "Missing or invalid service token."),
            "503": _error(503, "features_not_configured (no AUDIO_FEATURES_BUCKET)."),
        },
    },
    {
        "method": "post",
        "path": "/v1/analysis/waveforms",
        "auth": SERVICE,
        "summary": "Analyzer: upload wave-1 waveforms (one per video); bad data comes back rejected.",
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {"$ref": "#/components/schemas/AnalysisWaveformsRequest"}
                }
            },
        },
        "responses": {
            "200": _make_response(
                200,
                "Stored waveforms; the same version and sha again is a no-op.",
                {"$ref": "#/components/schemas/AnalysisWaveformsResponse"},
            ),
            "400": _error(400, "validation_error."),
            "401": _error(401, "Missing or invalid service token."),
        },
    },
    {
        "method": "get",
        "path": "/tracks/{track_id}/waveform",
        "auth": AUTH,
        "summary": "The player's waveform of a track (null when there is none to draw).",
        "parameters": [
            {
                "name": "track_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "responses": {
            "200": _make_response(200, "The track's waveform.", TRACK_WAVEFORM_RESPONSE),
            **COMMON_AUTH_ERRORS,
        },
    },
    # ── public page (ADR-0033) ────────────────────────────────────
    {
        "method": "get",
        "path": "/admin/public-page",
        "auth": ADMIN,
        "summary": "Admin: public page settings, episodes, and what stops publishing.",
        "responses": {
            "200": _make_response(
                200, "Page state.", {"$ref": "#/components/schemas/PublicPageState"}
            ),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required or public_page_owned (another admin's page)."),
        },
    },
    {
        "method": "put",
        "path": "/admin/public-page",
        "auth": ADMIN,
        "summary": "Admin: save public page settings (the site changes only on publish).",
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {"$ref": "#/components/schemas/PublicPageSettingsIn"}
                }
            },
        },
        "responses": {
            "200": _make_response(
                200, "Saved state.", {"$ref": "#/components/schemas/PublicPageState"}
            ),
            "404": _error(404, "playlist_not_found (a theme's playlist)."),
            "422": _error(422, "validation_error, or invalid_state (a theme isn't a master)."),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required or public_page_owned."),
        },
    },
    {
        "method": "post",
        "path": "/admin/public-page/preview",
        "auth": ADMIN,
        "summary": "Admin: build the page at a private address that lives for a day.",
        "responses": {
            "200": _make_response(
                200,
                "Built; `problems` would stop publishing.",
                {
                    "type": "object",
                    "required": ["url", "problems", "warnings"],
                    "properties": {
                        "url": {"type": "string"},
                        "problems": _ISSUES_REF,
                        "warnings": _ISSUES_REF,
                    },
                },
            ),
            "502": _error(502, "public_page_build_failed."),
            "503": _error(503, "public_page_not_configured."),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required or public_page_owned."),
        },
    },
    {
        "method": "post",
        "path": "/admin/public-page/publish",
        "auth": ADMIN,
        "summary": "Admin: check, build and put the page online.",
        "responses": {
            "200": _make_response(
                200,
                "Published.",
                {
                    "type": "object",
                    "required": ["url", "warnings", "last_published_at"],
                    "properties": {
                        "url": {"type": "string"},
                        "warnings": _ISSUES_REF,
                        "last_published_at": {"type": "string"},
                    },
                },
            ),
            "422": _error(422, "public_page_not_ready; `problems` lists everything to fix."),
            "502": _error(502, "public_page_build_failed; the live page is intact."),
            "503": _error(503, "public_page_not_configured."),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required or public_page_owned."),
        },
    },
    {
        "method": "put",
        "path": "/playlists/{id}/episode",
        "auth": ADMIN,
        "summary": "Admin: mark a playlist as an episode of the public page, or edit it.",
        "parameters": [
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/EpisodeIn"}}},
        },
        "responses": {
            "200": _make_response(
                200, "The episode.", {"$ref": "#/components/schemas/PublicPageEpisode"}
            ),
            "404": _error(404, "playlist_not_found."),
            "409": _error(409, "episode_number_taken."),
            "422": _error(422, "validation_error, or invalid_state (a master playlist)."),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required or public_page_owned."),
        },
    },
    {
        "method": "get",
        "path": "/admin/public-page/lines",
        "auth": ADMIN,
        "summary": "Admin: artist and label descriptions the public page shows, newest episode first.",
        "responses": {
            "200": _make_response(
                200,
                "Descriptions.",
                {
                    "type": "object",
                    "required": ["items"],
                    "properties": {
                        "items": {
                            "type": "array",
                            "items": {"$ref": "#/components/schemas/PublicPageLine"},
                        }
                    },
                },
            ),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required or public_page_owned."),
        },
    },
    {
        "method": "put",
        "path": "/admin/public-page/lines/{kind}/{id}",
        "auth": ADMIN,
        "summary": "Admin: correct the Russian text of a description or hide it.",
        "parameters": [
            {
                "name": "kind",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "enum": ["artist", "label"]},
            },
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string"},
            },
        ],
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {"schema": {"$ref": "#/components/schemas/PublicPageLineIn"}}
            },
        },
        "responses": {
            "200": _make_response(
                200, "The description.", {"$ref": "#/components/schemas/PublicPageLine"}
            ),
            "404": _error(404, "page_line_not_found (nothing on the page has it)."),
            "422": _error(422, "validation_error."),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required or public_page_owned."),
        },
    },
    {
        "method": "delete",
        "path": "/playlists/{id}/episode",
        "auth": ADMIN,
        "summary": "Admin: unmark an episode; the page drops it at the next publish.",
        "parameters": [
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "responses": {
            "204": {"description": "Unmarked."},
            "404": _error(404, "episode_not_found."),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required or public_page_owned."),
        },
    },
    {
        "method": "post",
        "path": "/admin/auto-ingest/run",
        "auth": ADMIN,
        "summary": "Admin: start an auto-ingest run now (asynchronous, also when disabled).",
        "responses": {
            "202": _make_response(
                202,
                "Run started.",
                {
                    "type": "object",
                    "required": ["accepted"],
                    "properties": {"accepted": {"type": "boolean"}},
                },
            ),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    # ── canonical core (any authenticated user) ───────────────────
    *[
        {
            "method": "get",
            "path": f"/{entity}",
            "auth": AUTH,
            "summary": f"List {entity} (paginated).",
            "parameters": PAGINATION_PARAMS,
            "responses": {
                "200": _make_response(
                    200,
                    "Paginated items.",
                    LIST_RESPONSE_TEMPLATE,
                ),
                "400": _error(400, "validation_error (limit/offset out of range)."),
                "503": _error(503, "db_not_configured."),
                **COMMON_AUTH_ERRORS,
            },
        }
        for entity in ("tracks", "albums")
    ],
    {
        "method": "get",
        "path": "/styles",
        "auth": AUTH,
        "summary": "List styles (paginated).",
        "description": (
            "Returns the caller's selected styles ordered by their own "
            "position. When the caller has selected nothing, returns the "
            "whole catalog. `scope=all` returns the whole catalog annotated "
            "with `selected` and `position`. Styles hidden by an admin are "
            "never returned. Each item carries `ingested_to`: the last day "
            "of the style's latest completed ingest (null when never "
            "ingested) — a triage block can't end after it."
        ),
        "parameters": [
            *PAGINATION_PARAMS,
            {
                "name": "scope",
                "in": "query",
                "required": False,
                "schema": {"type": "string", "enum": ["all"]},
                "description": "`all` returns the full catalog with selection flags.",
            },
        ],
        "responses": {
            "200": _make_response(200, "Paginated items.", LIST_RESPONSE_TEMPLATE),
            "400": _error(400, "validation_error (limit/offset/scope)."),
            "503": _error(503, "db_not_configured."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "put",
        "path": "/me/styles",
        "auth": AUTH,
        "summary": "Replace the caller's style selection.",
        "description": (
            "Array order becomes the display order. An empty array clears "
            "the selection, which makes every style visible again."
        ),
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "properties": {
                            "style_ids": {
                                "type": "array",
                                "maxItems": 100,
                                "items": {"type": "string"},
                            },
                        },
                        "required": ["style_ids"],
                        "additionalProperties": False,
                    }
                }
            },
        },
        "responses": {
            "204": {"description": "Selection replaced."},
            "400": _error(400, "validation_error (shape, duplicates, unknown id)."),
            "503": _error(503, "db_not_configured."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "get",
        "path": "/tracks/spotify-not-found",
        "auth": ADMIN,
        "summary": "List tracks searched on Spotify but not matched.",
        "parameters": [
            *PAGINATION_PARAMS,
            {
                "name": "publish_date_from",
                "in": "query",
                "required": False,
                "schema": {"type": "string", "format": "date"},
            },
            {
                "name": "publish_date_to",
                "in": "query",
                "required": False,
                "schema": {"type": "string", "format": "date"},
            },
        ],
        "responses": {
            "200": _make_response(200, "Paginated items.", LIST_RESPONSE_TEMPLATE),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    # ── curation: categories (spec-C) ──────────────────────────────
    {
        "method": "post",
        "path": "/styles/{style_id}/categories",
        "auth": AUTH,
        "summary": "Create a category in a style (spec-C Layer 1).",
        "description": (
            "Aurora-only. UUID issued server-side. position assigned at MAX(position)+1 "
            "within (user_id, style_id, deleted_at IS NULL)."
        ),
        "parameters": [
            {
                "name": "style_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": ["name"],
                        "properties": {"name": {"type": "string", "minLength": 1, "maxLength": 64}},
                        "additionalProperties": False,
                    }
                }
            },
        },
        "request_example": {"name": "Tribal essentials"},
        "responses": {
            "201": _make_response(201, "Category created.", CATEGORY_RESPONSE),
            "404": _error(404, "style_not_found."),
            "409": _error(409, "name_conflict (normalized name already exists in style)."),
            "422": _error(422, "validation_error (empty/whitespace/>64/control chars)."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "get",
        "path": "/styles/{style_id}/categories",
        "auth": AUTH,
        "summary": "List categories of a style (paginated, ordered by position).",
        "parameters": [
            {
                "name": "style_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
            *PAGINATION_PARAMS,
        ],
        "responses": {
            "200": _make_response(200, "Paginated categories.", CATEGORY_LIST_RESPONSE),
            "404": _error(404, "style_not_found."),
            "422": _error(422, "validation_error (limit/offset out of range)."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "put",
        "path": "/styles/{style_id}/categories/order",
        "auth": AUTH,
        "summary": "Replace category order in a style (full-list).",
        "description": (
            "Body must be the exact set of non-deleted categories in this style. "
            "422 order_mismatch on extra/missing/duplicate ids."
        ),
        "parameters": [
            {
                "name": "style_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": ["category_ids"],
                        "properties": {
                            "category_ids": {
                                "type": "array",
                                "items": {"type": "string", "format": "uuid"},
                            }
                        },
                        "additionalProperties": False,
                    }
                }
            },
        },
        "request_example": {
            "category_ids": [
                "11111111-1111-1111-1111-111111111111",
                "22222222-2222-2222-2222-222222222222",
                "33333333-3333-3333-3333-333333333333",
            ]
        },
        "responses": {
            "200": _make_response(
                200, "Reordered categories in their new order.", REORDER_RESPONSE
            ),
            "404": _error(404, "style_not_found."),
            "422": _error(422, "order_mismatch (set of ids does not equal the alive set)."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "get",
        "path": "/categories",
        "auth": AUTH,
        "summary": "List all of the user's categories across styles.",
        "parameters": PAGINATION_PARAMS,
        "responses": {
            "200": _make_response(200, "Paginated categories.", CATEGORY_LIST_RESPONSE),
            "422": _error(422, "validation_error (limit/offset out of range)."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "get",
        "path": "/categories/{id}",
        "auth": AUTH,
        "summary": "Get one category.",
        "parameters": [
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "responses": {
            "200": _make_response(200, "Category.", CATEGORY_RESPONSE),
            "404": _error(404, "category_not_found."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "patch",
        "path": "/categories/{id}",
        "auth": AUTH,
        "summary": "Rename category. style_id is immutable.",
        "parameters": [
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": ["name"],
                        "properties": {"name": {"type": "string", "minLength": 1, "maxLength": 64}},
                        "additionalProperties": False,
                    }
                }
            },
        },
        "request_example": {"name": "Renamed category"},
        "responses": {
            "200": _make_response(200, "Renamed category.", CATEGORY_RESPONSE),
            "404": _error(404, "category_not_found."),
            "409": _error(409, "name_conflict."),
            "422": _error(422, "validation_error."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "delete",
        "path": "/categories/{id}",
        "auth": AUTH,
        "summary": "Soft-delete category. Tracks remain in category_tracks but are filtered.",
        "parameters": [
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "responses": {
            "204": {"description": "Soft-deleted."},
            "404": _error(404, "category_not_found (or already deleted)."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "get",
        "path": "/categories/{id}/tracks",
        "auth": AUTH,
        "summary": "List tracks in a category.",
        "parameters": [
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
            *PAGINATION_PARAMS,
            {
                "name": "search",
                "in": "query",
                "schema": {"type": "string"},
                "description": "Lowercased + trimmed before matching against clouder_tracks.normalized_title (ILIKE %term%).",
            },
            {
                "name": "tags",
                "in": "query",
                "schema": {"type": "string"},
                "description": (
                    "CSV of user_tag UUIDs. Filters the page to tracks carrying "
                    "the listed tag(s) per `match`. Unknown tag ids are silently "
                    "ignored. Empty / absent → no tag filtering."
                ),
            },
            {
                "name": "match",
                "in": "query",
                "schema": {"type": "string", "enum": ["all", "any"]},
                "description": (
                    "Tag-set semantics. `all` (default) = every listed tag must "
                    "be present on the track. `any` = at least one match suffices."
                ),
            },
            {
                "name": "fresh",
                "in": "query",
                "schema": {"type": "integer", "enum": [0, 1]},
                "description": "Hide tracks already used in any playlist. 1=on, 0/absent=off.",
            },
        ],
        "responses": {
            "200": _make_response(200, "Paginated tracks.", CATEGORY_TRACKS_LIST_RESPONSE),
            "400": _error(400, "invalid_match (match must be 'all' or 'any')."),
            "404": _error(404, "category_not_found."),
            "422": _error(422, "validation_error (limit/offset out of range)."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "post",
        "path": "/categories/{id}/tracks",
        "auth": AUTH,
        "summary": "Add a track to a category. Idempotent on (category_id, track_id).",
        "description": (
            "201 with result='added' if newly inserted; 200 with result='already_present' "
            "if the (category, track) pair already exists. First-write-wins on added_at + source. "
            "Undo of a removal passes the removed row's added_at (clamped to now) and "
            "source_triage_block_id (must be the caller's block) to put it back in place."
        ),
        "parameters": [
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": ["track_id"],
                        "properties": {
                            "track_id": {"type": "string", "format": "uuid"},
                            "added_at": {
                                "type": "string",
                                "description": "Restore only: the removed row's added_at.",
                            },
                            "source_triage_block_id": {
                                "type": "string",
                                "format": "uuid",
                                "description": "Restore only: the removed row's triage block.",
                            },
                        },
                        "additionalProperties": False,
                    }
                }
            },
        },
        "request_example": {"track_id": "aaaaaaaa-1111-1111-1111-111111111111"},
        "responses": {
            "201": _make_response(201, "Track added.", ADD_TRACK_RESPONSE),
            "200": _make_response(
                200, "Track already in category (no change).", ADD_TRACK_RESPONSE
            ),
            "404": _error(404, "category_not_found, track_not_found or triage_block_not_found."),
            "422": _error(422, "validation_error."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "delete",
        "path": "/categories/{id}/tracks/{track_id}",
        "auth": AUTH,
        "summary": "Remove a track from a category (hard delete of the membership row).",
        "parameters": [
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
            {
                "name": "track_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "responses": {
            "204": {"description": "Track removed."},
            "404": _error(404, "category_not_found or track_not_in_category."),
            **COMMON_AUTH_ERRORS,
        },
    },
    # ── curation: triage blocks (spec-D) ───────────────────────────
    {
        "method": "post",
        "path": "/triage/blocks",
        "auth": AUTH,
        "summary": "Create a triage block + 5 technical buckets + STAGING per category.",
        "description": (
            "Aurora-only. Snapshots `clouder_categories` for the style into STAGING "
            "buckets at create time; subsequent category renames/deletes do not "
            "retroactively mutate the block. Tracks are classified into "
            "NEW/OLD/NOT/UNCLASSIFIED by `spotify_release_date` + `release_type` "
            "vs `date_from` (R4 in the spec). `date_to` can't be after the "
            "style's `ingested_to` (see `GET /styles`)."
        ),
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "$ref": "#/components/schemas/CreateTriageBlockIn",
                    }
                }
            },
        },
        "request_example": {
            "style_id": "11111111-1111-1111-1111-111111111111",
            "name": "House — week 17",
            "date_from": "2026-04-21",
            "date_to": "2026-04-28",
        },
        "responses": {
            "201": _make_response(201, "Block created.", TRIAGE_BLOCK_DETAIL),
            "404": _error(404, "style_not_found."),
            "422": _error(
                422,
                "validation_error (blank name, date_to < date_from, "
                "date_to after the style's last ingested day, etc.).",
            ),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "get",
        "path": "/triage/blocks",
        "auth": AUTH,
        "summary": "List the user's triage blocks across styles (paginated).",
        "parameters": [
            *PAGINATION_PARAMS,
            {
                "name": "status",
                "in": "query",
                "schema": {"type": "string", "enum": ["IN_PROGRESS", "FINALIZED"]},
                "description": "Optional status filter.",
            },
        ],
        "responses": {
            "200": _make_response(
                200, "Paginated triage block summaries.", TRIAGE_BLOCK_LIST_RESPONSE
            ),
            "422": _error(422, "validation_error (limit/offset/status invalid)."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "get",
        "path": "/styles/{style_id}/triage/blocks",
        "auth": AUTH,
        "summary": "List the user's triage blocks for a style (paginated).",
        "parameters": [
            {
                "name": "style_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
            *PAGINATION_PARAMS,
            {
                "name": "status",
                "in": "query",
                "schema": {"type": "string", "enum": ["IN_PROGRESS", "FINALIZED"]},
                "description": "Optional status filter.",
            },
        ],
        "responses": {
            "200": _make_response(
                200, "Paginated triage block summaries.", TRIAGE_BLOCK_LIST_RESPONSE
            ),
            "422": _error(422, "validation_error (limit/offset/status invalid)."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "get",
        "path": "/triage/blocks/{id}",
        "auth": AUTH,
        "summary": "Get one triage block with its buckets + per-bucket counts.",
        "parameters": [
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "responses": {
            "200": _make_response(200, "Triage block detail.", TRIAGE_BLOCK_DETAIL),
            "404": _error(404, "triage_block_not_found."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "get",
        "path": "/triage/blocks/{id}/buckets/{bucket_id}/tracks",
        "auth": AUTH,
        "summary": "List tracks in a bucket (paginated, optional search).",
        "parameters": [
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
            {
                "name": "bucket_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
            *PAGINATION_PARAMS,
        ],
        "responses": {
            "200": _make_response(200, "Paginated bucket tracks.", BUCKET_TRACKS_LIST_RESPONSE),
            "404": _error(404, "triage_block_not_found or bucket_not_found."),
            "422": _error(422, "validation_error (limit/offset out of range)."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "post",
        "path": "/triage/blocks/{id}/move",
        "auth": AUTH,
        "summary": "Move tracks between two buckets within one triage block.",
        "description": (
            "Both buckets must belong to the same block. Capped at "
            "1000 track_ids per call. Idempotent: tracks already in `to_bucket_id` "
            "are silently no-op (counted in `moved` only when actually moved)."
        ),
        "parameters": [
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "$ref": "#/components/schemas/MoveTracksIn",
                    }
                }
            },
        },
        "request_example": {
            "from_bucket_id": "11111111-1111-1111-1111-111111111111",
            "to_bucket_id": "22222222-2222-2222-2222-222222222222",
            "track_ids": [
                "aaaaaaaa-1111-1111-1111-111111111111",
                "bbbbbbbb-2222-2222-2222-222222222222",
            ],
        },
        "responses": {
            "200": _make_response(200, "Tracks moved.", MOVE_TRACKS_OUT),
            "404": _error(404, "triage_block_not_found / bucket_not_found / tracks_not_in_source."),
            "409": _error(409, "invalid_state (block is FINALIZED) or inactive_bucket."),
            "422": _error(422, "validation_error (track_ids empty / >1000 / non-uuid)."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "post",
        "path": "/triage/blocks/{src_id}/transfer",
        "auth": AUTH,
        "summary": "Transfer tracks from one IN_PROGRESS block to a bucket in another.",
        "description": (
            "Source and target blocks must share the same style. Target block must "
            "be IN_PROGRESS and the target bucket must not be inactive. Tracks "
            "leave the source block entirely (deleted from source bucket membership)."
        ),
        "parameters": [
            {
                "name": "src_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "$ref": "#/components/schemas/TransferTracksIn",
                    }
                }
            },
        },
        "request_example": {
            "target_bucket_id": "44444444-4444-4444-4444-444444444444",
            "track_ids": ["aaaaaaaa-1111-1111-1111-111111111111"],
        },
        "responses": {
            "200": _make_response(200, "Tracks transferred.", TRANSFER_TRACKS_OUT),
            "404": _error(404, "triage_block_not_found / bucket_not_found / tracks_not_in_source."),
            "409": _error(
                409,
                "invalid_state (target block not IN_PROGRESS), inactive_bucket, or style_mismatch.",
            ),
            "422": _error(422, "validation_error."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "post",
        "path": "/triage/blocks/{id}/finalize",
        "auth": AUTH,
        "summary": "Finalize triage block and promote STAGING tracks into clouder_categories.",
        "description": (
            "Promotes every track in each STAGING bucket into the linked "
            "`clouder_categories` row via category_tracks (idempotent insert). "
            "Sets `source_triage_block_id` on each newly added category_tracks "
            "row. Block status flips to FINALIZED. Idempotent on repeated calls."
        ),
        "parameters": [
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "responses": {
            "200": _make_response(200, "Triage block finalized.", FINALIZE_OUT),
            "404": _error(404, "triage_block_not_found."),
            "409": _error(
                409,
                "inactive_staging_finalize (one or more STAGING buckets reference "
                "a soft-deleted category — UI must transfer/empty them first).",
            ),
            "503": _error(503, "db_not_configured."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "delete",
        "path": "/triage/blocks/{id}",
        "auth": AUTH,
        "summary": "Soft-delete a triage block.",
        "description": (
            "Sets `deleted_at` on the triage_blocks row; bucket and track-membership "
            "rows are filtered by the join, not hard-deleted. Idempotent: returns "
            "404 only if the block never existed for this user."
        ),
        "parameters": [
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "responses": {
            "204": {"description": "Triage block soft-deleted."},
            "404": _error(404, "triage_block_not_found (or already deleted)."),
            **COMMON_AUTH_ERRORS,
        },
    },
    # ── track-tags: vocabulary CRUD (spec 2026-05-11) ───────────────
    {
        "method": "post",
        "path": "/tags",
        "auth": AUTH,
        "summary": "Create a user tag.",
        "description": (
            "Per-user vocabulary entry. `name` is preserved as entered; "
            "`normalized_name` (server-derived `lower(trim(name))`) is unique "
            "per user."
        ),
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": ["name"],
                        "properties": {
                            "name": {"type": "string", "minLength": 1, "maxLength": 64},
                            "color": {"type": ["string", "null"], "pattern": "^#[0-9A-Fa-f]{6}$"},
                        },
                        "additionalProperties": False,
                    }
                }
            },
        },
        "request_example": {"name": "Vocal", "color": "#ff8800"},
        "responses": {
            "201": _make_response(201, "Tag created.", TAG_RESPONSE),
            "400": _error(400, "invalid_name or invalid_color."),
            "409": _error(409, "tag_name_conflict (case-insensitive duplicate)."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "get",
        "path": "/tags",
        "auth": AUTH,
        "summary": "List the user's tags (paginated, optional prefix search).",
        "parameters": [
            *PAGINATION_PARAMS,
            {
                "name": "search",
                "in": "query",
                "schema": {"type": "string"},
                "description": "Lowercased prefix match against normalized_name.",
            },
        ],
        "responses": {
            "200": _make_response(200, "Paginated tags.", TAG_LIST_RESPONSE),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "patch",
        "path": "/tags/{tag_id}",
        "auth": AUTH,
        "summary": "Rename or recolour a tag (partial update).",
        "parameters": [
            {
                "name": "tag_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string", "minLength": 1, "maxLength": 64},
                            "color": {"type": ["string", "null"], "pattern": "^#[0-9A-Fa-f]{6}$"},
                        },
                        "additionalProperties": False,
                    }
                }
            },
        },
        "request_example": {"name": "Vocal F"},
        "responses": {
            "200": _make_response(200, "Tag updated.", TAG_RESPONSE),
            "400": _error(400, "invalid_name, invalid_color, or invalid_payload."),
            "404": _error(404, "tag_not_found."),
            "409": _error(409, "tag_name_conflict."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "delete",
        "path": "/tags/{tag_id}",
        "auth": AUTH,
        "summary": "Delete a tag (cascades to all track_tags rows).",
        "parameters": [
            {
                "name": "tag_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "responses": {
            "204": {"description": "Tag deleted."},
            "404": _error(404, "tag_not_found."),
            **COMMON_AUTH_ERRORS,
        },
    },
    # ── track-tags: per-track ops (spec 2026-05-11) ─────────────────
    {
        "method": "get",
        "path": "/tracks/{track_id}/tags",
        "auth": AUTH,
        "summary": "List the user's tags attached to a track.",
        "parameters": [
            {
                "name": "track_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "responses": {
            "200": _make_response(200, "Tag list (may be empty).", TRACK_TAGS_RESPONSE),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "get",
        "path": "/tracks/{track_id}/comments",
        "auth": AUTH,
        "summary": "List collected external comments for a track (first N).",
        "description": (
            "Returns YouTube comments collected for the track's matched video. "
            "`status` is pending until collection completes. Query: `platform` "
            "(default youtube), `limit` (default 5, max 100)."
        ),
        "parameters": [
            {
                "name": "track_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
            {"name": "platform", "in": "query", "required": False, "schema": {"type": "string"}},
            {"name": "limit", "in": "query", "required": False, "schema": {"type": "integer"}},
        ],
        "responses": {
            "200": _make_response(200, "Track comments.", TRACK_COMMENTS_RESPONSE),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "put",
        "path": "/tracks/{track_id}/tags",
        "auth": AUTH,
        "summary": "Replace all tags on a track (transactional set).",
        "description": (
            "Empty array `[]` clears all tags. Track must currently sit in at "
            "least one of the user's active categories — tracks inside triage "
            "blocks cannot be tagged."
        ),
        "parameters": [
            {
                "name": "track_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": ["tag_ids"],
                        "properties": {
                            "tag_ids": {
                                "type": "array",
                                "maxItems": 50,
                                "uniqueItems": True,
                                "items": {"type": "string", "format": "uuid"},
                            },
                        },
                        "additionalProperties": False,
                    }
                }
            },
        },
        "request_example": {
            "tag_ids": [
                "11111111-1111-1111-1111-111111111111",
                "22222222-2222-2222-2222-222222222222",
            ]
        },
        "responses": {
            "200": _make_response(200, "Updated tag set.", SET_TRACK_TAGS_RESPONSE),
            "400": _error(400, "invalid_tag_ids or too_many_tags."),
            "404": _error(404, "tag_not_found (one of tag_ids is foreign)."),
            "422": _error(
                422,
                "track_not_in_any_category (none of the user's categories or open triage blocks).",
            ),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "post",
        "path": "/tracks/{track_id}/tags",
        "auth": AUTH,
        "summary": "Attach a single tag to a track (idempotent).",
        "parameters": [
            {
                "name": "track_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": ["tag_id"],
                        "properties": {"tag_id": {"type": "string", "format": "uuid"}},
                        "additionalProperties": False,
                    }
                }
            },
        },
        "request_example": {"tag_id": "11111111-1111-1111-1111-111111111111"},
        "responses": {
            "201": _make_response(
                201, "Updated tag set (idempotent on conflict).", SET_TRACK_TAGS_RESPONSE
            ),
            "400": _error(400, "invalid_tag_ids."),
            "404": _error(404, "tag_not_found."),
            "422": _error(
                422,
                "track_not_in_any_category (none of the user's categories or open triage blocks).",
            ),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "delete",
        "path": "/tracks/{track_id}/tags/{tag_id}",
        "auth": AUTH,
        "summary": "Detach a tag from a track (idempotent — 204 either way).",
        "parameters": [
            {
                "name": "track_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
            {
                "name": "tag_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "responses": {
            "204": {"description": "Tag detached (or was already absent)."},
            **COMMON_AUTH_ERRORS,
        },
    },
    # ── playlists (spec 2026-05-11) ─────────────────────────────────
    {
        "method": "post",
        "path": "/playlists",
        "auth": AUTH,
        "summary": "Create a playlist.",
        "description": (
            "Creates a new playlist for the authenticated user. `name` must be "
            "unique per user (case-insensitive after trim). Hard cap on the "
            "number of playlists per user enforced server-side."
        ),
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": ["name"],
                        "properties": {
                            "name": {"type": "string", "minLength": 1, "maxLength": 100},
                            "description": {"type": ["string", "null"], "maxLength": 300},
                            "is_public": {"type": "boolean", "default": False},
                            "is_master": {"type": "boolean", "default": False},
                        },
                        "additionalProperties": False,
                    }
                }
            },
        },
        "request_example": {
            "name": "Saturday techno",
            "description": "rolling weekly mix",
            "is_public": False,
        },
        "responses": {
            "201": _make_response(201, "Playlist created.", {"type": "object"}),
            "400": _error(400, "validation_error."),
            "409": _error(409, "playlist_name_conflict (case-insensitive duplicate)."),
            "429": _error(429, "playlist_limit_reached."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "get",
        "path": "/playlists",
        "auth": AUTH,
        "summary": "List the user's playlists (paginated, optional status filter).",
        "parameters": [
            *PAGINATION_PARAMS,
            {
                "name": "status",
                "in": "query",
                "required": False,
                "schema": {"type": "string", "enum": ["active", "completed"]},
                "description": "Optional status filter. Omit to return all.",
            },
        ],
        "responses": {
            "200": _make_response(200, "Paginated playlists.", LIST_RESPONSE_TEMPLATE),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "get",
        "path": "/playlists/{id}",
        "auth": AUTH,
        "summary": "Fetch a single playlist by id.",
        "parameters": [
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "responses": {
            "200": _make_response(200, "Playlist found.", {"type": "object"}),
            "404": _error(404, "playlist_not_found."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "patch",
        "path": "/playlists/{id}",
        "auth": AUTH,
        "summary": "Rename or update playlist metadata (partial update).",
        "parameters": [
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string", "minLength": 1, "maxLength": 100},
                            "description": {"type": ["string", "null"], "maxLength": 300},
                            "is_public": {"type": "boolean"},
                            "is_master": {"type": "boolean"},
                            "status": {"type": "string", "enum": ["active", "completed"]},
                        },
                        "additionalProperties": False,
                    }
                }
            },
        },
        "request_example": {"name": "Saturday techno v2"},
        "responses": {
            "200": _make_response(200, "Playlist updated.", {"type": "object"}),
            "400": _error(400, "validation_error or invalid_payload."),
            "404": _error(404, "playlist_not_found."),
            "409": _error(409, "playlist_name_conflict."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "delete",
        "path": "/playlists/{id}",
        "auth": AUTH,
        "summary": "Delete a playlist (cascades to tracks/cover/publish state).",
        "parameters": [
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "responses": {
            "204": {"description": "Playlist deleted."},
            "404": _error(404, "playlist_not_found."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "get",
        "path": "/playlists/{id}/tracks",
        "auth": AUTH,
        "summary": "List tracks in a playlist (paginated, ordered by position).",
        "parameters": [
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
            *PAGINATION_PARAMS,
        ],
        "responses": {
            "200": _make_response(200, "Paginated playlist tracks.", PLAYLIST_TRACKS_LIST_RESPONSE),
            "404": _error(404, "playlist_not_found."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "get",
        "path": "/playlists/{id}/comments",
        "auth": AUTH,
        "summary": "Bulk-fetch collected comments for all tracks in a playlist.",
        "description": (
            "Returns one entry per playlist track with its comment status, count, "
            "video URL, and the collected comments. `status` is pending until "
            "collection completes for that track. Query: `platform` (default youtube)."
        ),
        "parameters": [
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
            {"name": "platform", "in": "query", "required": False, "schema": {"type": "string"}},
        ],
        "responses": {
            "200": _make_response(
                200, "Per-track comments for the playlist.", PLAYLIST_COMMENTS_RESPONSE
            ),
            "404": _error(404, "playlist_not_found."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "get",
        "path": "/playlists/{id}/export",
        "auth": AUTH,
        "summary": "Full playlist export (tracks, comments, artist/label enrichment).",
        "description": (
            "One-shot payload for the Copy-playlist button. `tracks` carries the "
            "per-track fields (title, artists, label, ISRC, Beatport/Spotify/YT Music "
            "links, up to 15 top YouTube comments); `artists` and `labels` list every "
            "entity in the playlist once, each with its merged enrichment blob "
            "(`info`, null when the entity has not been enriched). Admin-only "
            "enrichment fields are stripped. Deliberately heavy — fetch on demand, "
            "not on playlist render."
        ),
        "parameters": [
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "responses": {
            "200": _make_response(200, "Export payload.", PLAYLIST_EXPORT_RESPONSE),
            "404": _error(404, "playlist_not_found."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "post",
        "path": "/playlists/{id}/tracks",
        "auth": AUTH,
        "summary": "Add tracks to the playlist.",
        "description": (
            "Tracks must be in the user's scope (category or triage block). "
            "Added as one block, in the given order, at the end of the playlist "
            "(`placement: bottom`, default) or at its top (`placement: top`). "
            "Tracks already in the playlist are skipped and keep their position."
        ),
        "parameters": [
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": ["track_ids"],
                        "properties": {
                            "track_ids": {
                                "type": "array",
                                "minItems": 1,
                                "maxItems": 1000,
                                "items": {"type": "string", "format": "uuid"},
                            },
                            "placement": {
                                "type": "string",
                                "enum": ["top", "bottom"],
                                "default": "bottom",
                            },
                        },
                        "additionalProperties": False,
                    }
                }
            },
        },
        "request_example": {"track_ids": ["11111111-1111-1111-1111-111111111111"]},
        "responses": {
            "201": _make_response(201, "Tracks added.", {"type": "object"}),
            "400": _error(400, "validation_error."),
            "404": _error(404, "playlist_not_found or track_not_in_user_scope."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "delete",
        "path": "/playlists/{id}/tracks/{track_id}",
        "auth": AUTH,
        "summary": "Remove a track from a playlist (idempotent — 204 either way).",
        "parameters": [
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
            {
                "name": "track_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "responses": {
            "204": {"description": "Track removed (or was already absent)."},
            "404": _error(404, "playlist_not_found."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "post",
        "path": "/playlists/{id}/tracks/order",
        "auth": AUTH,
        "summary": "Reorder all tracks in a playlist (full-list reorder).",
        "description": (
            "Body must list every current track_id in the new desired order. "
            "Rejected with 400 `order_mismatch` if the set of ids does not "
            "match the current membership exactly."
        ),
        "parameters": [
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": ["track_ids"],
                        "properties": {
                            "track_ids": {
                                "type": "array",
                                "uniqueItems": True,
                                "items": {"type": "string", "format": "uuid"},
                            },
                        },
                        "additionalProperties": False,
                    }
                }
            },
        },
        "request_example": {
            "track_ids": [
                "11111111-1111-1111-1111-111111111111",
                "22222222-2222-2222-2222-222222222222",
            ]
        },
        "responses": {
            "200": _make_response(200, "Reorder applied.", {"type": "object"}),
            "400": _error(400, "validation_error or order_mismatch."),
            "404": _error(404, "playlist_not_found."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "post",
        "path": "/playlists/{id}/merge",
        "auth": AUTH,
        "summary": "Merge a playlist's tracks into a master playlist.",
        "description": (
            "Copies tracks of the source playlist missing from the master to its "
            "top (`placement: top`, default) or end (`placement: bottom`); "
            "duplicates are skipped and keep their position. Source must not be a master; target "
            "must be a master (422 `invalid_state` otherwise)."
        ),
        "parameters": [
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": ["master_playlist_id"],
                        "properties": {
                            "master_playlist_id": {"type": "string", "format": "uuid"},
                            "placement": {
                                "type": "string",
                                "enum": ["top", "bottom"],
                                "default": "top",
                            },
                        },
                        "additionalProperties": False,
                    }
                }
            },
        },
        "request_example": {"master_playlist_id": "11111111-1111-1111-1111-111111111111"},
        "responses": {
            "200": _make_response(
                200,
                "Merge applied.",
                {
                    "type": "object",
                    "required": ["added", "skipped_duplicates", "master", "correlation_id"],
                    "properties": {
                        "added": {"type": "integer"},
                        "skipped_duplicates": {"type": "integer"},
                        "master": {"type": "object"},
                        "correlation_id": {"type": "string"},
                    },
                },
            ),
            "400": _error(400, "playlist_track_limit (master track cap exceeded)."),
            "404": _error(404, "playlist_not_found."),
            "422": _error(422, "invalid_state or validation_error."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "post",
        "path": "/playlists/{id}/tracks/move",
        "auth": AUTH,
        "summary": "Move one track to a new position in a playlist.",
        "parameters": [
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": ["track_id", "position"],
                        "properties": {
                            "track_id": {"type": "string", "format": "uuid"},
                            "position": {"type": "integer", "minimum": 0},
                        },
                        "additionalProperties": False,
                    }
                }
            },
        },
        "request_example": {
            "track_id": "11111111-1111-1111-1111-111111111111",
            "position": 0,
        },
        "responses": {
            "204": {"description": "Track moved."},
            "404": _error(404, "playlist_not_found."),
            "422": _error(422, "validation_error."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "post",
        "path": "/playlists/{id}/cover/upload-url",
        "auth": AUTH,
        "summary": "Issue a presigned S3 PUT URL for cover upload.",
        "description": (
            "Returns a short-lived presigned PUT URL targeting `covers/<user>/<playlist>/...` "
            "in the raw bucket. Client must follow up with `POST /cover/confirm` once the "
            "upload completes."
        ),
        "parameters": [
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": ["content_type"],
                        "properties": {
                            "content_type": {"type": "string", "enum": ["image/jpeg", "image/png"]},
                        },
                        "additionalProperties": False,
                    }
                }
            },
        },
        "request_example": {"content_type": "image/jpeg"},
        "responses": {
            "200": _make_response(200, "Presigned upload URL issued.", {"type": "object"}),
            "400": _error(400, "validation_error (invalid content_type)."),
            "404": _error(404, "playlist_not_found."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "post",
        "path": "/playlists/{id}/cover/confirm",
        "auth": AUTH,
        "summary": "Confirm cover upload completed; persist S3 key on playlist.",
        "description": (
            "HEADs the S3 object to verify size/content-type, then stores the "
            "cover key on the playlist. Rejects oversized or missing objects."
        ),
        "parameters": [
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": ["s3_key"],
                        "properties": {"s3_key": {"type": "string"}},
                        "additionalProperties": False,
                    }
                }
            },
        },
        "responses": {
            "200": _make_response(200, "Cover persisted.", {"type": "object"}),
            "400": _error(400, "cover_missing or cover_too_large."),
            "404": _error(404, "playlist_not_found."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "delete",
        "path": "/playlists/{id}/cover",
        "auth": AUTH,
        "summary": "Clear the playlist cover.",
        "parameters": [
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "responses": {
            "200": _make_response(200, "Cover cleared (idempotent).", {"type": "object"}),
            "404": _error(404, "playlist_not_found."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "post",
        "path": "/playlists/{id}/tracks/import-spotify",
        "auth": AUTH,
        "summary": "Import tracks from a Spotify playlist URL/URI.",
        "description": (
            "Resolves the Spotify playlist via the user's stored OAuth token, "
            "upserts vendor refs into clouder_tracks, and appends them to the "
            "target playlist (deduped against existing membership)."
        ),
        "parameters": [
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": ["spotify_ref"],
                        "properties": {
                            "spotify_ref": {
                                "type": "string",
                                "description": "Spotify playlist URL, URI, or bare id.",
                            },
                        },
                        "additionalProperties": False,
                    }
                }
            },
        },
        "request_example": {
            "spotify_ref": "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M"
        },
        "responses": {
            "201": _make_response(201, "Import accepted; returns counts.", {"type": "object"}),
            "400": _error(400, "invalid_spotify_ref."),
            "404": _error(404, "playlist_not_found."),
            "412": _error(412, "spotify_not_authorized (user has no Spotify OAuth token)."),
            "502": _error(502, "spotify_upstream_error."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "post",
        "path": "/playlists/import-spotify-playlist",
        "auth": AUTH,
        "summary": "Import a whole Spotify playlist as a new mirror playlist.",
        "description": (
            "Reads the Spotify playlist via the user's stored OAuth token "
            "(requires playlist-read-private/collaborative for private playlists), "
            "creates a new clouder playlist mirroring its name, imports up to 200 "
            "tracks (persisting artists), and enqueues YT Music matching."
        ),
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": ["spotify_ref"],
                        "properties": {
                            "spotify_ref": {
                                "type": "string",
                                "description": "Spotify playlist URL, URI, or bare id.",
                            },
                            "name": {
                                "type": "string",
                                "description": "Optional name override (defaults to the Spotify playlist name).",
                            },
                        },
                        "additionalProperties": False,
                    }
                }
            },
        },
        "request_example": {
            "spotify_ref": "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M"
        },
        "responses": {
            "201": _make_response(
                201, "Mirror playlist created; returns counts.", {"type": "object"}
            ),
            "400": _error(400, "invalid_spotify_ref."),
            "404": _error(404, "playlist_not_found."),
            "409": _error(409, "playlist name already exists."),
            "412": _error(412, "spotify_not_authorized / spotify_scope_insufficient."),
            "502": _error(502, "spotify_upstream_error."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "post",
        "path": "/playlists/{id}/publish",
        "auth": AUTH,
        "summary": "Publish the playlist to the user's Spotify account.",
        "description": (
            "Creates or overwrites the linked Spotify playlist with the current "
            "track list and metadata (name, description, cover). On overwrite "
            "the client must pass `confirm_overwrite=true` to acknowledge "
            "destructive replacement of remote contents."
        ),
        "parameters": [
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "requestBody": {
            "required": False,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "properties": {
                            "confirm_overwrite": {"type": "boolean", "default": False},
                        },
                        "additionalProperties": False,
                    }
                }
            },
        },
        "request_example": {"confirm_overwrite": True},
        "responses": {
            "200": _make_response(
                200, "Playlist published; returns Spotify playlist id.", {"type": "object"}
            ),
            "400": _error(400, "nothing_to_publish (playlist has no tracks)."),
            "404": _error(404, "playlist_not_found."),
            "409": _error(409, "confirm_overwrite_required."),
            "412": _error(412, "spotify_not_authorized."),
            "502": _error(502, "spotify_upstream_error."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "post",
        "path": "/playlists/{id}/publish-ytmusic",
        "auth": AUTH,
        "summary": "Publish the playlist to the user's YouTube Music account.",
        "description": (
            "Creates or overwrites the linked YouTube Music playlist with the "
            "current matched tracks (video ids from vendor_track_map) and "
            "metadata (name, description, privacy). Unmatched tracks are "
            "skipped. On overwrite the client must pass `confirm_overwrite=true`."
        ),
        "parameters": [
            {
                "name": "id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            },
        ],
        "requestBody": {
            "required": False,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "properties": {
                            "confirm_overwrite": {"type": "boolean", "default": False},
                        },
                        "additionalProperties": False,
                    }
                }
            },
        },
        "request_example": {"confirm_overwrite": True},
        "responses": {
            "200": _make_response(
                200, "Playlist published; returns YouTube Music playlist id.", {"type": "object"}
            ),
            "400": _error(400, "nothing_to_publish (no matched YouTube Music tracks)."),
            "404": _error(404, "playlist_not_found."),
            "409": _error(409, "confirm_overwrite_required."),
            "412": _error(412, "ytmusic_not_authorized (YouTube Music not connected)."),
            "502": _error(502, "ytmusic_api_error."),
            **COMMON_AUTH_ERRORS,
        },
    },
    # ── ytmusic match review (spec 2026-05-30) ──────────────────────
    {
        "method": "get",
        "path": "/playlists/{id}/tracks/{track_id}/match-candidates",
        "auth": AUTH,
        "summary": "List YT Music match candidates for a playlist track.",
        "description": (
            "Returns vendor-specific match candidates for the given track. "
            "404 if no open match-review record exists for this track."
        ),
        "parameters": [
            {"name": "id", "in": "path", "required": True, "schema": {"type": "string"}},
            {"name": "track_id", "in": "path", "required": True, "schema": {"type": "string"}},
            {
                "name": "vendor",
                "in": "query",
                "required": False,
                "schema": {"type": "string", "default": "ytmusic"},
            },
        ],
        "responses": {
            "200": _make_response(
                200,
                "Match candidates for the vendor.",
                {
                    "type": "object",
                    "required": ["vendor", "candidates"],
                    "properties": {
                        "vendor": {"type": "string"},
                        "candidates": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "required": ["vendor_track_id", "title", "artists", "url"],
                                "properties": {
                                    "vendor_track_id": {"type": "string"},
                                    "title": {"type": "string"},
                                    "artists": {"type": "array", "items": {"type": "string"}},
                                    "album": {"type": ["string", "null"]},
                                    "duration_ms": {"type": ["integer", "null"]},
                                    "url": {"type": "string"},
                                    "score": {"type": ["number", "null"]},
                                },
                            },
                        },
                    },
                },
            ),
            "404": _error(404, "no_open_review, playlist_not_found, or track_not_in_user_scope."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "post",
        "path": "/playlists/{id}/tracks/{track_id}/match-resolve",
        "auth": AUTH,
        "summary": "Accept or reject a YT Music match candidate.",
        "description": (
            "Resolves the open match-review for the given track. "
            "`action=accept` requires `vendor_track_id`. "
            "422 on invalid payload; 404 if the playlist or track is not in scope "
            "for this user."
        ),
        "parameters": [
            {"name": "id", "in": "path", "required": True, "schema": {"type": "string"}},
            {"name": "track_id", "in": "path", "required": True, "schema": {"type": "string"}},
        ],
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": ["vendor", "action"],
                        "properties": {
                            "vendor": {"type": "string"},
                            "action": {"type": "string", "enum": ["accept", "reject"]},
                            "vendor_track_id": {"type": ["string", "null"]},
                        },
                    }
                }
            },
        },
        "request_example": {
            "vendor": "ytmusic",
            "action": "accept",
            "vendor_track_id": "dQw4w9WgXcQ",
        },
        "responses": {
            "200": _make_response(
                200,
                "Match resolved. Returns updated ytmusic vendor link.",
                {
                    "type": "object",
                    "required": ["ytmusic"],
                    "properties": {
                        "ytmusic": {
                            "type": "object",
                            "nullable": True,
                            "properties": {
                                "status": {
                                    "type": "string",
                                    "enum": ["matched", "pending", "needs_review", "not_found"],
                                },
                                "video_id": {"type": ["string", "null"]},
                                "url": {"type": ["string", "null"]},
                                "confidence": {"type": ["number", "null"]},
                            },
                        },
                    },
                },
            ),
            "404": _error(404, "playlist_not_found or track_not_in_user_scope."),
            "422": _error(
                422,
                "validation_error (invalid body, or missing/invalid vendor_track_id for accept).",
            ),
            **COMMON_AUTH_ERRORS,
        },
    },
    # ── user label preferences ───────────────────────────────────────
    {
        "method": "put",
        "path": "/labels/{label_id}/preference",
        "auth": AUTH,
        "summary": "Set or clear the current user's label preference.",
        "description": (
            'Body: {"status": "liked" | "disliked" | "none"}. "none" deletes the row. Returns 204.'
        ),
        "parameters": [
            {
                "name": "label_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string"},
            }
        ],
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": ["status"],
                        "properties": {
                            "status": {
                                "type": "string",
                                "enum": ["liked", "disliked", "none"],
                            }
                        },
                    }
                }
            },
        },
        "responses": {
            "204": {"description": "Preference updated."},
            "404": _error(404, "label_not_found."),
            "422": _error(422, "invalid status."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "get",
        "path": "/me/label-preferences",
        "auth": AUTH,
        "summary": "List the current user's labelled labels.",
        "parameters": [
            {
                "name": "status",
                "in": "query",
                "schema": {
                    "type": "string",
                    "enum": ["liked", "disliked"],
                    "default": "liked",
                },
            },
            {
                "name": "page",
                "in": "query",
                "schema": {"type": "integer", "minimum": 1, "default": 1},
            },
            {
                "name": "limit",
                "in": "query",
                "schema": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 200,
                    "default": 50,
                },
            },
        ],
        "responses": {
            "200": _make_response(
                200,
                "Paginated user label preferences.",
                {"$ref": "#/components/schemas/MyLabelPreferencesResponse"},
            ),
            **COMMON_AUTH_ERRORS,
        },
    },
    # ── artist enrichment (admin only) ──────────────────────────────
    {
        "method": "post",
        "path": "/admin/artists/enrich",
        "auth": ADMIN,
        "summary": "Admin: enqueue artist enrichment for up to 100 artists.",
        "description": (
            "Creates an `artist_enrich_runs` row, fans out per-(artist, vendor) cells "
            "onto the artist-enrichment SQS queue. Returns 202 with the run id and "
            "the count of queued artists."
        ),
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": ARTIST_ENRICH_REQUEST,
                }
            },
        },
        "responses": {
            "202": _make_response(
                202,
                "Enrichment run accepted and queued.",
                ARTIST_ENRICH_ACCEPTED_RESPONSE,
            ),
            "400": _error(400, "validation_error."),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    {
        "method": "post",
        "path": "/admin/artists/{artist_id}/enrich-auto",
        "auth": ADMIN,
        "summary": "Admin: enqueue one artist using saved auto-search settings.",
        "description": (
            "Reads the registered auto-enrich config for artists, creates a run, "
            "and enqueues this artist onto the artist-enrichment SQS queue. Returns "
            "202 with the run id. 409 if no auto-enrich config is set up."
        ),
        "parameters": [
            {
                "name": "artist_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            }
        ],
        "responses": {
            "202": _make_response(
                202,
                "Enrichment run accepted and queued.",
                ARTIST_ENRICH_ACCEPTED_RESPONSE,
            ),
            "404": _error(404, "artist_not_found."),
            "409": _error(409, "auto_config_missing."),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    {
        "method": "get",
        "path": "/admin/artists/enrich-runs/{run_id}",
        "auth": ADMIN,
        "summary": "Admin: get status + counters for an artist-enrichment run.",
        "parameters": [
            {
                "name": "run_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            }
        ],
        "responses": {
            "200": _make_response(
                200,
                "Run row with progress counters.",
                ARTIST_ENRICH_RUN_RESPONSE,
            ),
            "404": _error(404, "Run not found."),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    {
        "method": "get",
        "path": "/admin/artists/{artist_id}",
        "auth": ADMIN,
        "summary": "Admin: get enriched artist info (merged AI content + provenance).",
        "parameters": [
            {
                "name": "artist_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            }
        ],
        "responses": {
            "200": _make_response(
                200,
                "Artist info with merged enrichment fields.",
                ARTIST_INFO_RESPONSE,
            ),
            "404": _error(404, "Artist not found."),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    {
        "method": "get",
        "path": "/admin/artists/{artist_id}/history",
        "auth": ADMIN,
        "tags": ["artists-admin"],
        "summary": "Admin: per-artist enrichment history (every cell across every run).",
        "parameters": [
            {
                "name": "artist_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string", "format": "uuid"},
            }
        ],
        "responses": {
            "200": _make_response(
                200,
                "Per-artist cells, ordered by run created_at DESC.",
                {"$ref": "#/components/schemas/ArtistHistoryResponse"},
            ),
            "403": _error(403, "admin_required."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "get",
        "path": "/admin/artists/backlog",
        "auth": ADMIN,
        "summary": "Admin: list artists missing enrichment.",
        "description": (
            "Artists with no info, failed, or completed-but-outdated. "
            "Cursor-paginated. Sorted by track_count DESC."
        ),
        "parameters": [
            {"name": "style", "in": "query", "schema": {"type": "string"}},
            {
                "name": "status",
                "in": "query",
                "schema": {"type": "string", "enum": ["all", "none", "completed", "outdated"]},
            },
            {"name": "cursor", "in": "query", "schema": {"type": "string"}},
            {
                "name": "limit",
                "in": "query",
                "schema": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 200,
                    "default": 100,
                },
            },
        ],
        "responses": {
            "200": _make_response(
                200,
                "Backlog page.",
                {"$ref": "#/components/schemas/BacklogArtistResponse"},
            ),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    {
        "method": "get",
        "path": "/admin/artists/enrich-runs",
        "auth": ADMIN,
        "summary": "Admin: list artist enrichment runs.",
        "parameters": [
            {
                "name": "status",
                "in": "query",
                "schema": {
                    "type": "string",
                    "enum": ["queued", "running", "completed", "failed"],
                },
            },
            {"name": "cursor", "in": "query", "schema": {"type": "string"}},
            {
                "name": "limit",
                "in": "query",
                "schema": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 200,
                    "default": 50,
                },
            },
            {
                "name": "source",
                "in": "query",
                "required": False,
                "schema": {"type": "string", "enum": ["manual", "auto"]},
            },
        ],
        "responses": {
            "200": _make_response(
                200,
                "Artist runs list.",
                {"$ref": "#/components/schemas/ArtistRunsListResponse"},
            ),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    {
        "method": "get",
        "path": "/admin/artists/enrich/options",
        "auth": ADMIN,
        "summary": "Admin: static config for the artist enqueue form.",
        "responses": {
            "200": _make_response(
                200,
                "Form options.",
                {"$ref": "#/components/schemas/EnrichmentOptions"},
            ),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    {
        "method": "get",
        "path": "/admin/auto-enrich/artists",
        "auth": ADMIN,
        "summary": "Admin: get auto-enrichment config for artists + form options.",
        "responses": {
            "200": _make_response(
                200,
                "Saved config (or defaults) plus the model/prompt options.",
                {
                    "type": "object",
                    "required": ["config", "options"],
                    "properties": {
                        "config": {
                            "type": "object",
                            "required": ["enabled", "vendors", "models", "merge_vendor"],
                            "properties": {
                                "enabled": {"type": "boolean"},
                                "vendors": {"type": "array", "items": {"type": "string"}},
                                "models": {
                                    "type": "object",
                                    "additionalProperties": {"type": "string"},
                                },
                                "prompt_slug": {"type": "string", "nullable": True},
                                "prompt_version": {"type": "string", "nullable": True},
                                "merge_vendor": {"type": "string"},
                                "merge_model": {"type": "string", "nullable": True},
                            },
                        },
                        "options": {"$ref": "#/components/schemas/EnrichmentOptions"},
                    },
                },
            ),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    {
        "method": "put",
        "path": "/admin/auto-enrich/artists",
        "auth": ADMIN,
        "summary": "Admin: upsert auto-enrichment config for artists.",
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": ["enabled"],
                        "properties": {
                            "enabled": {"type": "boolean"},
                            "vendors": {"type": "array", "items": {"type": "string"}},
                            "models": {
                                "type": "object",
                                "additionalProperties": {"type": "string"},
                            },
                            "prompt_slug": {"type": "string", "nullable": True},
                            "prompt_version": {"type": "string", "nullable": True},
                            "merge_vendor": {"type": "string", "enum": ["deepseek"]},
                            "merge_model": {"type": "string", "nullable": True},
                        },
                    },
                }
            },
        },
        "responses": {
            "204": {"description": "Config saved."},
            "400": _error(400, "validation_error."),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required."),
        },
    },
    # ── user-facing artist browse ──────────────────────────────────
    {
        "method": "get",
        "path": "/artists",
        "auth": AUTH,
        "summary": "List artists for browsing.",
        "description": (
            "Paginated artist list. Filters: style (dominant style), q (name "
            "prefix), sort (name|recent). Page-based pagination."
        ),
        "parameters": [
            {"name": "style", "in": "query", "schema": {"type": "string"}},
            {"name": "q", "in": "query", "schema": {"type": "string"}},
            {
                "name": "sort",
                "in": "query",
                "schema": {"type": "string", "enum": ["name", "recent"]},
            },
            {
                "name": "page",
                "in": "query",
                "schema": {"type": "integer", "minimum": 1, "default": 1},
            },
            {
                "name": "limit",
                "in": "query",
                "schema": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 200,
                    "default": 50,
                },
            },
            {
                "name": "my",
                "in": "query",
                "schema": {
                    "type": "string",
                    "enum": ["all", "liked", "disliked", "unrated"],
                    "default": "all",
                },
            },
        ],
        "responses": {
            "200": _make_response(
                200,
                "Paginated artists.",
                {"$ref": "#/components/schemas/ArtistsListResponse"},
            ),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "get",
        "path": "/artists/{artist_id}",
        "auth": AUTH,
        "summary": "Get user-facing artist detail.",
        "description": (
            "Returns sanitized ArtistInfo for completed enrichments. For an "
            "existing artist without an enrichment row, returns a minimal "
            "{artist_name, my_preference} payload so preference buttons still "
            "render. 404 only when the artist does not exist."
        ),
        "parameters": [
            {
                "name": "artist_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string"},
            }
        ],
        "responses": {
            "200": _make_response(
                200,
                "Artist info.",
                {"$ref": "#/components/schemas/ArtistDetail"},
            ),
            "404": _error(404, "artist_not_found."),
            **COMMON_AUTH_ERRORS,
        },
    },
    _entity_tracks_route("artist"),
    *_similar_routes(),
    # ── user artist preferences ───────────────────────────────────────
    {
        "method": "put",
        "path": "/artists/{artist_id}/preference",
        "auth": AUTH,
        "summary": "Set or clear the current user's artist preference.",
        "description": (
            'Body: {"status": "liked" | "disliked" | "none"}. "none" deletes the row. Returns 204.'
        ),
        "parameters": [
            {
                "name": "artist_id",
                "in": "path",
                "required": True,
                "schema": {"type": "string"},
            }
        ],
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": ["status"],
                        "properties": {
                            "status": {
                                "type": "string",
                                "enum": ["liked", "disliked", "none"],
                            }
                        },
                    }
                }
            },
        },
        "responses": {
            "204": {"description": "Preference updated."},
            "404": _error(404, "artist_not_found."),
            "422": _error(422, "invalid status."),
            **COMMON_AUTH_ERRORS,
        },
    },
    {
        "method": "get",
        "path": "/me/artist-preferences",
        "auth": AUTH,
        "summary": "List the current user's rated artists.",
        "parameters": [
            {
                "name": "status",
                "in": "query",
                "schema": {
                    "type": "string",
                    "enum": ["liked", "disliked"],
                    "default": "liked",
                },
            },
            {
                "name": "page",
                "in": "query",
                "schema": {"type": "integer", "minimum": 1, "default": 1},
            },
            {
                "name": "limit",
                "in": "query",
                "schema": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 200,
                    "default": 50,
                },
            },
        ],
        "responses": {
            "200": _make_response(
                200,
                "Paginated user artist preferences.",
                {"$ref": "#/components/schemas/MyArtistPreferencesResponse"},
            ),
            **COMMON_AUTH_ERRORS,
        },
    },
    # ── telemetry (analytics ingest) ───────────────────────────────────────
    {
        "method": "post",
        "path": "/v1/telemetry",
        "auth": AUTH,
        "summary": "Ingest telemetry events.",
        "description": (
            "Accepts a batch of behavior/playback events. The server stamps "
            "user_id (from the authorizer) + ts_server and forwards valid events "
            "to the analytics pipeline. Invalid events are dropped individually; "
            "the batch still returns 202 with accepted/rejected counts. A 256KB "
            "body cap is enforced in the Lambda (operational guard, like the "
            "503 cold-start note) and is not part of this contract."
        ),
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": ["events"],
                        "properties": {
                            "events": {
                                "type": "array",
                                "maxItems": 256,
                                "items": {"$ref": "#/components/schemas/TelemetryEnvelope"},
                            }
                        },
                        "additionalProperties": False,
                    }
                }
            },
        },
        "responses": {
            "202": _make_response(
                202,
                "Accepted. Counts of stored vs dropped events.",
                {
                    "type": "object",
                    "required": ["accepted", "rejected"],
                    "properties": {
                        "accepted": {"type": "integer"},
                        "rejected": {"type": "integer"},
                    },
                },
            ),
            "400": _error(400, "Unparseable body or batch over 256 events."),
            **COMMON_AUTH_ERRORS,
        },
    },
    # ── personal analytics (analytics-api: listening; collector: funnel) ──
    {
        "method": "get",
        "path": "/v1/analytics/listening",
        "auth": AUTH,
        "summary": "Listening time + distinct tracks: today / 7 days / 30 days.",
        "description": "Read live from bronze_events. Per-play time = gap to the next "
        "play, capped at track duration. Returns `totals.{day,week,month}` "
        "and a zero-filled 30-day `daily` series.",
        "parameters": PERSONAL_ANALYTICS_PARAMS,
        "responses": {
            "200": _make_response(200, "Listening totals + daily series.", {"type": "object"}),
            "400": _error(400, "invalid_params."),
            "502": _error(502, "Athena query failed."),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required (another user's data)."),
        },
    },
    {
        "method": "get",
        "path": "/v1/analytics/time-per-track",
        "auth": AUTH,
        "summary": "Listen-time percentiles per stage x style.",
        "description": "p50/p90 of per-play listen time (playing stretches, capped at track "
        "length) per stage (triage / category / playlist) and style, plus an "
        "all-styles row (`style_id` = `*`); unknown style = null. Style comes "
        "from the nightly catalog snapshot.",
        "parameters": [
            {
                "name": "days",
                "in": "query",
                "required": False,
                "schema": {"type": "integer", "enum": [30, 90]},
                "description": "Window in days. Default 30.",
            },
            {
                "name": "user_id",
                "in": "query",
                "required": False,
                "schema": {"type": "string"},
                "description": "Admins only: user to scope to. Defaults to the caller.",
            },
        ],
        "responses": {
            "200": _make_response(200, "Rows per style with a cell per stage.", {"type": "object"}),
            "400": _error(400, "invalid_params."),
            "502": _error(502, "Athena query failed."),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required (another user's data)."),
        },
    },
    {
        "method": "get",
        "path": "/v1/analytics/funnel",
        "auth": AUTH,
        "summary": "Curation funnel for today / 7 days / 30 days.",
        "description": "Distinct tracks per stage, dated by when the work happened: `triaged` "
        "(moved out of NEW in triage), `categorized` (staged to a category, open "
        "or finalized block, or added outside triage), `playlisted` (added to a playlist).",
        "parameters": PERSONAL_ANALYTICS_PARAMS,
        "responses": {
            "200": _make_response(200, "Funnel stages.", {"type": "object"}),
            "400": _error(400, "invalid_params."),
            "503": _error(503, "db_not_configured."),
            **COMMON_AUTH_ERRORS,
            "403": _error(403, "admin_required (another user's data)."),
        },
    },
]


# ── builder ───────────────────────────────────────────────────────────


def _security_for(auth: str) -> list[dict[str, Any]]:
    if auth == PUBLIC:
        return []
    if auth == SERVICE:
        return [{"ServiceToken": []}]
    return [{"BearerAuth": []}]


def _operation(route: dict) -> dict:
    op: dict[str, Any] = {
        "summary": route["summary"],
        "responses": route["responses"],
    }
    if "description" in route:
        op["description"] = route["description"]
    if "parameters" in route:
        op["parameters"] = route["parameters"]
    if "requestBody" in route:
        op["requestBody"] = route["requestBody"]
        if "request_example" in route:
            op["requestBody"]["content"]["application/json"]["example"] = route["request_example"]
    op["security"] = _security_for(route["auth"])
    op["tags"] = {
        PUBLIC: ["auth"],
        AUTH: ["user"],
        ADMIN: ["admin"],
        SERVICE: ["service"],
    }[route["auth"]]
    return op


def _collect_pydantic_schemas() -> dict[str, Any]:
    """Pull JSON Schemas from pydantic models, rewriting refs into the OpenAPI namespace."""
    schemas: dict[str, Any] = {}
    for name, model in (
        ("AdminIngestRequestIn", AdminIngestRequestIn),
        ("AnalysisClaimRequest", AnalysisClaimRequest),
        ("AnalysisFeaturesRequest", AnalysisFeaturesRequest),
        ("AnalysisRequeueRequest", AnalysisRequeueRequest),
        ("AnalysisResultsRequest", AnalysisResultsRequest),
        ("AnalysisWaveformsRequest", AnalysisWaveformsRequest),
        ("AutoIngestSettingsIn", AutoIngestSettingsIn),
        ("CollectRequestIn", CollectRequestIn),
        ("CreateTriageBlockIn", CreateTriageBlockIn),
        ("EpisodeIn", EpisodeIn),
        ("MoveTracksIn", MoveTracksIn),
        ("PublicPageLineIn", PageLineIn),
        ("PublicPageSettingsIn", PageSettingsIn),
        ("TransferTracksIn", TransferTracksIn),
    ):
        js = model.model_json_schema(ref_template="#/components/schemas/{model}")
        # Promote any nested $defs into top-level components.schemas.
        if "$defs" in js:
            for sub_name, sub in js.pop("$defs").items():
                schemas[sub_name] = sub
        schemas[name] = js
    return schemas


_DEFAULT_SERVER_URL = "https://{api_id}.execute-api.{region}.amazonaws.com"


def _build_server() -> dict[str, Any]:
    url = os.environ.get("OPENAPI_SERVER_URL", _DEFAULT_SERVER_URL)
    is_template = url == _DEFAULT_SERVER_URL
    server: dict[str, Any] = {
        "url": url,
        "description": (
            "Default API Gateway invoke URL template. Override via the "
            "OPENAPI_SERVER_URL env var when regenerating to embed a concrete "
            "staging or prod URL (`terraform output -raw api_endpoint`)."
            if is_template
            else "API Gateway invoke URL embedded at spec generation time."
        ),
    }
    if is_template:
        server["variables"] = {
            "api_id": {"default": "<api-id>"},
            "region": {"default": "us-east-1"},
        }
    return server


def build_openapi() -> dict[str, Any]:
    pyd_schemas = _collect_pydantic_schemas()

    paths: dict[str, dict[str, dict]] = {}
    for route in ROUTES:
        path = route["path"]
        method = route["method"]
        paths.setdefault(path, {})[method] = _operation(route)

    return {
        "openapi": "3.1.0",
        "info": {
            "title": "Clouder Core API",
            "version": "1.0.0",
            "description": (
                "Beatport ingest pipeline + Spotify OAuth user auth (spec-A) "
                "+ category/triage curation (spec-C/D).\n\n"
                "## Authentication\n\n"
                "All endpoints except `/auth/login` and `/auth/callback` require a "
                "JWT Bearer token in `Authorization: Bearer <token>`.\n\n"
                "**How to get a token (manual / Postman flow):**\n"
                "1. Open `GET /auth/login` in a browser → redirects to Spotify consent.\n"
                "2. After approve, Spotify redirects to `/auth/callback?code=...&state=...`.\n"
                "3. Callback returns JSON `{access_token, spotify_access_token, expires_in, user, correlation_id}` "
                "and sets the refresh JWT as an HttpOnly cookie scoped to `/auth/refresh`.\n"
                "4. Use `access_token` in `Authorization: Bearer ...` for every subsequent call.\n"
                "5. When `access_token` expires (default 30m), `POST /auth/refresh` (no body — "
                "the refresh JWT is read from the cookie) → new access token plus a rotated refresh cookie.\n\n"
                "## Admin endpoints\n\n"
                "`POST /collect_bp_releases` and `GET /tracks/spotify-not-found` require "
                "`is_admin=true` on the JWT, set from the `ADMIN_SPOTIFY_IDS` env var on each login.\n\n"
                "## Error envelope\n\n"
                "All domain errors return `{error_code, message, correlation_id}`. "
                'API Gateway 503 (cold-start timeout) returns `{"message":"Service Unavailable"}` '
                "(capital S/U) — retry the request after a few seconds.\n\n"
                "**Generated** by `scripts/generate_openapi.py` — do not edit by hand."
            ),
        },
        "servers": [_build_server()],
        "tags": [
            {"name": "auth", "description": "Public OAuth + session-cookie endpoints."},
            {"name": "user", "description": "Routes for any authenticated user."},
            {"name": "admin", "description": "Admin-gated ingest endpoints."},
            {
                "name": "service",
                "description": "Machine routes for the external audio analyzer (service token).",
            },
        ],
        "paths": paths,
        "components": {
            "securitySchemes": {
                "BearerAuth": {
                    "type": "http",
                    "scheme": "bearer",
                    "bearerFormat": "JWT",
                    "description": "HS256 JWT issued by /auth/callback or /auth/refresh.",
                },
                "ServiceToken": {
                    "type": "http",
                    "scheme": "bearer",
                    "bearerFormat": "svc_<token>",
                    "description": "The analyzer's service token; only /v1/analysis/* accept it.",
                },
            },
            "schemas": {
                **pyd_schemas,
                "ErrorResponse": ERROR_RESPONSE,
                "UserProfile": USER_PROFILE,
                "SessionRow": SESSION_ROW,
                "TokenResponse": TOKEN_RESPONSE,
                "RefreshResponse": REFRESH_RESPONSE,
                "MeResponse": ME_RESPONSE,
                "RunResponse": RUN_RESPONSE,
                "AutoIngestState": AUTO_INGEST_STATE,
                "PublicPageState": PUBLIC_PAGE_STATE,
                "PublicPageEpisode": PUBLIC_PAGE_EPISODE,
                "PublicPageLine": PUBLIC_PAGE_LINE,
                "PublicPageIssues": PUBLIC_PAGE_ISSUES,
                "SpotifySearchStatus": SPOTIFY_SEARCH_STATUS,
                "YoutubeSearchStatus": YOUTUBE_SEARCH_STATUS,
                "YoutubeReview": YOUTUBE_REVIEW,
                "AnalysisClaimResponse": ANALYSIS_CLAIM_RESPONSE,
                "AnalysisResultsResponse": ANALYSIS_RESULTS_RESPONSE,
                "AnalysisFeaturesResponse": ANALYSIS_FEATURES_RESPONSE,
                "AnalysisWaveformsResponse": ANALYSIS_WAVEFORMS_RESPONSE,
                "AnalysisStatus": ANALYSIS_STATUS,
                "AnalysisRequeueResponse": ANALYSIS_REQUEUE_RESPONSE,
                "CollectResponse": COLLECT_RESPONSE,
                "LabelEnrichRunResponse": LABEL_ENRICH_RUN_RESPONSE,
                "LabelSummary": LABEL_SUMMARY,
                "LabelsListResponse": LABELS_LIST_RESPONSE,
                "LabelDetail": LABEL_DETAIL_RESPONSE,
                "MyLabelPreferencesResponse": MY_LABEL_PREFERENCES_RESPONSE,
                "BacklogLabel": BACKLOG_LABEL,
                "BacklogResponse": BACKLOG_RESPONSE,
                "RunsListResponse": RUNS_LIST_RESPONSE,
                "EnrichmentOptions": ENRICHMENT_OPTIONS,
                "LabelHistoryCell": LABEL_HISTORY_CELL,
                "LabelHistoryResponse": LABEL_HISTORY_RESPONSE,
                "ArtistEnrichRunResponse": ARTIST_ENRICH_RUN_RESPONSE,
                "ArtistSummary": ARTIST_SUMMARY,
                "ArtistsListResponse": ARTISTS_LIST_RESPONSE,
                "ArtistDetail": ARTIST_DETAIL_RESPONSE,
                "MyArtistPreferencesResponse": MY_ARTIST_PREFERENCES_RESPONSE,
                "BacklogArtist": BACKLOG_ARTIST,
                "BacklogArtistResponse": BACKLOG_ARTIST_RESPONSE,
                "ArtistRunsListResponse": ARTIST_RUNS_LIST_RESPONSE,
                "ArtistHistoryCell": ARTIST_HISTORY_CELL,
                "ArtistHistoryResponse": ARTIST_HISTORY_RESPONSE,
                "PlaylistTrackResponse": PLAYLIST_TRACK_RESPONSE,
                "PlaylistTrackComments": PLAYLIST_TRACK_COMMENTS,
                "PlaylistCommentsResponse": PLAYLIST_COMMENTS_RESPONSE,
                "TelemetryEnvelope": TELEMETRY_ENVELOPE,
            },
        },
    }


def main() -> int:
    spec = build_openapi()
    out = Path(__file__).resolve().parents[1] / "docs" / "api" / "openapi.yaml"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        "# AUTO-GENERATED by scripts/generate_openapi.py — do not edit by hand.\n"
        + yaml.safe_dump(spec, sort_keys=False, default_flow_style=False, allow_unicode=True)
    )
    print(f"wrote {out}  ({out.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
