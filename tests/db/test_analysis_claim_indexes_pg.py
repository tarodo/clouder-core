"""The claim walk's covering indexes exist as the migration defines them (2026-12 outage:
the walk read the vendor_track_map and track_analyses heaps, past the gateway's 30 s).

The track_analyses probe needs the lease columns in the primary key itself: next to a plain
key, a twin covering index costs the same for a one-row probe (the planner rounds the heap
fetches of a partly visible table up to one page) and loses the tie."""

from __future__ import annotations


def test_claim_walk_indexes_cover_its_columns(pg) -> None:
    rows = pg.execute(
        "SELECT indexname, indexdef FROM pg_indexes WHERE indexname IN"
        " ('ix_clouder_tracks_by_release', 'ix_vendor_track_map_ytmusic',"
        " 'pk_track_analyses', 'ix_track_analyses_claim')"
    )
    defs = {r["indexname"]: r["indexdef"] for r in rows}
    assert (
        "(publish_date DESC NULLS LAST, created_at DESC, id) INCLUDE (length_ms)"
        in defs["ix_clouder_tracks_by_release"]
    )
    assert (
        "(clouder_track_id) INCLUDE (vendor_track_id) WHERE ((vendor)::text = 'ytmusic'"
        in defs["ix_vendor_track_map_ytmusic"]
    )
    assert (
        "UNIQUE INDEX pk_track_analyses ON public.track_analyses USING btree"
        " (track_id, analyzer) INCLUDE (status, leased_until, lease_id)"
        in defs["pk_track_analyses"]
    )
    assert "ix_track_analyses_claim" not in defs
