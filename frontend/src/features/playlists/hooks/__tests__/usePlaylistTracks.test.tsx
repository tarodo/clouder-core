import React from 'react';
import { describe, it, expect } from 'vitest';
import { renderHook, act, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { http, HttpResponse, delay } from 'msw';
import { server } from '../../../../test/setup';
import { usePlaylistTracks } from '../usePlaylistTracks';
import { playlistTracksKey } from '../../lib/queryKeys';
import type { PlaylistTrack } from '../../lib/playlistTypes';

function makeTrack(i: number): PlaylistTrack {
  return {
    track_id: `t${i}`,
    position: i,
    added_at: '2026-01-01T00:00:00Z',
    title: `Track ${i}`,
    spotify_id: null,
    isrc: null,
    length_ms: null,
    origin: 'beatport',
    mix_name: null,
    artists: [],
    label: null,
    bpm: null,
    spotify_release_date: null,
    tags: [],
  };
}

const ALL = Array.from({ length: 450 }, (_, i) => makeTrack(i));

describe('usePlaylistTracks', () => {
  it('refetch keeps loaded pages', async () => {
    server.use(
      http.get('http://localhost/playlists/p1/tracks', ({ request }) => {
        const url = new URL(request.url);
        const limit = Number(url.searchParams.get('limit'));
        const offset = Number(url.searchParams.get('offset'));
        return HttpResponse.json({
          items: ALL.slice(offset, offset + limit),
          total: ALL.length,
          limit,
          offset,
        });
      }),
    );
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { result } = renderHook(() => usePlaylistTracks('p1'), {
      wrapper: ({ children }: { children: React.ReactNode }) => (
        <QueryClientProvider client={qc}>{children}</QueryClientProvider>
      ),
    });

    await waitFor(() => expect(result.current.data?.items).toHaveLength(200));
    expect(result.current.hasMore).toBe(true);

    act(() => result.current.loadMore());
    await waitFor(() => expect(result.current.data?.items).toHaveLength(400));
    act(() => result.current.loadMore());
    await waitFor(() => expect(result.current.data?.items).toHaveLength(450));
    expect(result.current.hasMore).toBe(false);
    await waitFor(() => expect(result.current.isLoadingMore).toBe(false));

    await act(async () => {
      await qc.invalidateQueries({ queryKey: playlistTracksKey('p1') });
    });
    expect(result.current.data?.items).toHaveLength(450);
    expect(result.current.data?.items.map((t) => t.track_id)).toEqual(
      ALL.map((t) => t.track_id),
    );
    expect(result.current.data?.offset).toBe(0);
    expect(result.current.hasMore).toBe(false);
  });

  it('dedupes by track_id when a track shifted between page fetches', async () => {
    // page 2 starts with the last track of page 1, as if a move landed in between
    server.use(
      http.get('http://localhost/playlists/p1/tracks', ({ request }) => {
        const offset = Number(new URL(request.url).searchParams.get('offset'));
        const items = offset === 0 ? ALL.slice(0, 200) : ALL.slice(199, 250);
        return HttpResponse.json({ items, total: 250, limit: 200, offset });
      }),
    );
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { result } = renderHook(() => usePlaylistTracks('p1'), {
      wrapper: ({ children }: { children: React.ReactNode }) => (
        <QueryClientProvider client={qc}>{children}</QueryClientProvider>
      ),
    });
    await waitFor(() => expect(result.current.data?.items).toHaveLength(200));
    act(() => result.current.loadMore());
    await waitFor(() => expect(result.current.data?.items).toHaveLength(250));
    const ids = result.current.data!.items.map((t) => t.track_id);
    expect(new Set(ids).size).toBe(ids.length);
    expect(ids[199]).toBe('t199');
  });

  it('a cancelled Load more does not stick', async () => {
    server.use(
      http.get('http://localhost/playlists/p1/tracks', async ({ request }) => {
        const url = new URL(request.url);
        const limit = Number(url.searchParams.get('limit'));
        const offset = Number(url.searchParams.get('offset'));
        if (offset > 0) await delay(50);
        return HttpResponse.json({
          items: ALL.slice(offset, offset + limit),
          total: ALL.length,
          limit,
          offset,
        });
      }),
    );
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { result } = renderHook(() => usePlaylistTracks('p1'), {
      wrapper: ({ children }: { children: React.ReactNode }) => (
        <QueryClientProvider client={qc}>{children}</QueryClientProvider>
      ),
    });
    await waitFor(() => expect(result.current.data?.items).toHaveLength(200));

    act(() => result.current.loadMore());
    await act(async () => {
      await new Promise((r) => setTimeout(r, 10)); // page 0 refetched, page 1 in flight
      await qc.cancelQueries({ queryKey: playlistTracksKey('p1') });
    });
    await waitFor(() => expect(result.current.isLoadingMore).toBe(false));
    await new Promise((r) => setTimeout(r, 80)); // let the aborted page settle

    await act(async () => {
      await qc.invalidateQueries({ queryKey: playlistTracksKey('p1') });
    });
    expect(result.current.data?.items).toHaveLength(200);
    expect(result.current.hasMore).toBe(true);
  });
});
