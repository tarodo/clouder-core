import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { renderHook, act, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MantineProvider } from '@mantine/core';
import { Notifications, notifications } from '@mantine/notifications';
import { I18nextProvider } from 'react-i18next';
import { http, HttpResponse, delay } from 'msw';
import { server } from '../../../../test/setup';
import i18n from '../../../../i18n';
import { useMovePlaylistTrack } from '../useMovePlaylistTrack';
import { playlistDetailKey, playlistTracksKey } from '../../lib/queryKeys';
import type { PaginatedPlaylistTracks, PlaylistTrack } from '../../lib/playlistTypes';

function makeWrapper(qc: QueryClient) {
  return function Wrapper({ children }: { children: React.ReactNode }) {
    return (
      <I18nextProvider i18n={i18n}>
        <MantineProvider>
          <Notifications />
          <QueryClientProvider client={qc}>{children}</QueryClientProvider>
        </MantineProvider>
      </I18nextProvider>
    );
  };
}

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

function seed(qc: QueryClient, n: number, total = n) {
  qc.setQueryData<PaginatedPlaylistTracks>(playlistTracksKey('p1'), {
    items: Array.from({ length: n }, (_, i) => makeTrack(i)),
    total,
    limit: 200,
    offset: 0,
  });
}

const URL_MOVE = 'http://localhost/playlists/p1/tracks/move';

describe('useMovePlaylistTrack', () => {
  it('move sends absolute index', async () => {
    const bodies: unknown[] = [];
    server.use(
      http.post(URL_MOVE, async ({ request }) => {
        bodies.push(await request.json());
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    seed(qc, 200, 450);
    const { result } = renderHook(() => useMovePlaylistTrack('p1'), {
      wrapper: makeWrapper(qc),
    });

    act(() => result.current.move('t5', 150));

    const items = qc.getQueryData<PaginatedPlaylistTracks>(playlistTracksKey('p1'))!.items;
    expect(items[150]!.track_id).toBe('t5');
    expect(items[5]!.track_id).toBe('t6');
    expect(items).toHaveLength(200);
    expect(items.map((t) => t.position)).toEqual(items.map((_, i) => i));
    await waitFor(() => expect(bodies).toEqual([{ track_id: 't5', position: 150 }]));
  });

  it('moves are sent in order', async () => {
    const bodies: { track_id: string }[] = [];
    let first = true;
    server.use(
      http.post(URL_MOVE, async ({ request }) => {
        const body = (await request.json()) as { track_id: string };
        // The first request is slow: a parallel sender would let the second overtake it.
        if (first) {
          first = false;
          await delay(50);
        }
        bodies.push(body);
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    seed(qc, 10);
    const { result } = renderHook(() => useMovePlaylistTrack('p1'), {
      wrapper: makeWrapper(qc),
    });

    act(() => {
      result.current.move('t1', 5);
      result.current.move('t2', 0);
    });

    await waitFor(() => expect(bodies).toHaveLength(2));
    expect(bodies.map((b) => b.track_id)).toEqual(['t1', 't2']);
  });

  it('invalidates the tracks cache when a move fails', async () => {
    server.use(
      http.post(URL_MOVE, () =>
        HttpResponse.json({ error_code: 'playlist_not_found', message: 'x' }, { status: 404 }),
      ),
    );
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    seed(qc, 3);
    const invalidateSpy = vi.spyOn(qc, 'invalidateQueries');
    const { result } = renderHook(() => useMovePlaylistTrack('p1'), {
      wrapper: makeWrapper(qc),
    });

    act(() => result.current.move('t0', 2));

    await waitFor(() =>
      expect(invalidateSpy).toHaveBeenCalledWith({ queryKey: playlistTracksKey('p1') }),
    );
  });

  it('invalidates tracks and detail exactly once when the moves drain', async () => {
    server.use(http.post(URL_MOVE, () => new HttpResponse(null, { status: 204 })));
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    seed(qc, 10);
    const invalidateSpy = vi.spyOn(qc, 'invalidateQueries');
    const { result } = renderHook(() => useMovePlaylistTrack('p1'), {
      wrapper: makeWrapper(qc),
    });

    act(() => {
      result.current.move('t1', 5);
      result.current.move('t2', 0);
    });

    await waitFor(() => expect(invalidateSpy).toHaveBeenCalledTimes(2));
    await new Promise((r) => setTimeout(r, 30));
    expect(invalidateSpy.mock.calls.map(([arg]) => arg)).toEqual([
      { queryKey: playlistTracksKey('p1') },
      { queryKey: playlistDetailKey('p1') },
    ]);
  });

  it('a failed move waits for the rest of the batch, then reconciles and toasts once', async () => {
    let releaseSecond!: () => void;
    const secondGate = new Promise<void>((r) => (releaseSecond = r));
    let calls = 0;
    server.use(
      http.post(URL_MOVE, async () => {
        calls += 1;
        if (calls === 1) {
          return HttpResponse.json({ error_code: 'playlist_not_found', message: 'x' }, { status: 404 });
        }
        await secondGate;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    seed(qc, 10);
    const invalidateSpy = vi.spyOn(qc, 'invalidateQueries');
    const showSpy = vi.spyOn(notifications, 'show');
    const { result } = renderHook(() => useMovePlaylistTrack('p1'), {
      wrapper: makeWrapper(qc),
    });

    act(() => {
      result.current.move('t1', 5);
      result.current.move('t2', 0);
    });

    await waitFor(() => expect(calls).toBe(2));
    expect(invalidateSpy).not.toHaveBeenCalled();
    expect(showSpy).not.toHaveBeenCalled();

    releaseSecond();
    await waitFor(() => expect(invalidateSpy).toHaveBeenCalledTimes(2));
    expect(showSpy).toHaveBeenCalledTimes(1);
    expect(showSpy.mock.calls[0]![0]).toMatchObject({ color: 'red' });
    showSpy.mockRestore();
  });
});
