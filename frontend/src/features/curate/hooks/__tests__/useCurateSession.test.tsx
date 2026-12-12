import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { renderHook, act, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MantineProvider } from '@mantine/core';
import { http, HttpResponse } from 'msw';
import { server } from '../../../../test/setup';
import { tokenStore } from '../../../../auth/tokenStore';
import { testTheme } from '../../../../test/theme';
import { PENDING_ADVANCE_MS, useCurateSession } from '../useCurateSession';
import {
  LAST_CURATE_LOCATION_KEY,
  LAST_CURATE_STYLE_KEY,
} from '../../lib/lastCurateLocation';

const playMock = vi.fn(async () => {});
const bindQueueMock = vi.fn();
const cancelPendingAdvanceMock = vi.fn();

vi.mock('../../../playback/usePlayback', () => ({
  usePlayback: () => ({
    queue: { source: null, tracks: [], cursor: 0, status: 'idle' as const },
    track: { current: null, positionMs: 0, durationMs: 0 },
    sdk: { ready: false, error: null },
    controls: {
      play: playMock,
      pause: vi.fn(async () => {}),
      togglePlayPause: vi.fn(async () => {}),
      next: vi.fn(async () => {}),
      prev: vi.fn(async () => {}),
      seekMs: vi.fn(async () => {}),
      seekPct: vi.fn(async () => {}),
      bindQueue: bindQueueMock,
      clearQueue: vi.fn(),
      cancelPendingAdvance: cancelPendingAdvanceMock,
      prewarm: vi.fn().mockResolvedValue(undefined),
      openSpotifyExternal: vi.fn(),
    },
  }),
}));

function makeClient() {
  return new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity }, mutations: { retry: false } },
  });
}

function wrap(qc: QueryClient) {
  return ({ children }: { children: React.ReactNode }) => (
    <QueryClientProvider client={qc}>
      <MantineProvider theme={testTheme}>{children}</MantineProvider>
    </QueryClientProvider>
  );
}

const block = {
  id: 'b1',
  style_id: 's1',
  style_name: 'House',
  name: 'W17',
  date_from: '2026-04-21',
  date_to: '2026-04-28',
  status: 'IN_PROGRESS' as const,
  created_at: '2026-04-21T00:00:00Z',
  updated_at: '2026-04-21T00:00:00Z',
  finalized_at: null,
  buckets: [
    { id: 'src', bucket_type: 'NEW' as const, inactive: false, track_count: 3 },
    { id: 'dst1', bucket_type: 'STAGING' as const, inactive: false, track_count: 0,
      category_id: 'c1', category_name: 'Big Room' },
    { id: 'dst2', bucket_type: 'STAGING' as const, inactive: false, track_count: 0,
      category_id: 'c2', category_name: 'Hard Techno' },
    { id: 'b-old', bucket_type: 'OLD' as const, inactive: false, track_count: 0 },
  ],
};

function tracksPage(ids: string[]) {
  return {
    items: ids.map((id) => ({
      track_id: id,
      title: `Track ${id}`,
      mix_name: null,
      isrc: null,
      bpm: 124,
      length_ms: 360000,
      publish_date: '2026-04-15',
      spotify_release_date: '2026-04-15',
      spotify_id: `sp-${id}`,
      release_type: 'single',
      artists: ['Artist A'],
      label_id: null,
      label_name: 'Label X',
      added_at: '2026-04-21T00:00:00Z',
    })),
    total: ids.length,
    limit: 50,
    offset: 0,
  };
}

function defaultHandlers() {
  return [
    http.get('http://localhost/triage/blocks/b1', () => HttpResponse.json(block)),
    http.get('http://localhost/triage/blocks/b1/buckets/src/tracks', () =>
      HttpResponse.json(tracksPage(['t1', 't2', 't3'])),
    ),
    http.post('http://localhost/triage/blocks/b1/move', () =>
      HttpResponse.json({ moved: 1, correlation_id: 'cid-x' }),
    ),
  ];
}

describe('useCurateSession — initial state', () => {
  beforeEach(() => {
    tokenStore.set('TOK');
    localStorage.clear();
    server.use(...defaultHandlers());
  });
  afterEach(() => localStorage.clear());

  it('starts in loading then becomes active with the first track', async () => {
    const qc = makeClient();
    const { result } = renderHook(
      () => useCurateSession({ blockId: 'b1', bucketId: 'src', styleId: 's1' }),
      { wrapper: wrap(qc) },
    );

    expect(result.current.status).toBe('loading');
    await waitFor(() => expect(result.current.status).toBe('active'));
    expect(result.current.queue).toHaveLength(3);
    expect(result.current.currentTrack?.track_id).toBe('t1');
    expect(result.current.currentIndex).toBe(0);
    expect(result.current.totalAssigned).toBe(0);
    expect(result.current.canUndo).toBe(false);
    expect(result.current.lastTappedBucketId).toBeNull();
    expect(result.current.destinations.map((d) => d.id)).toEqual(['dst1', 'dst2', 'b-old']);
  });

  it('becomes empty when the source bucket has zero tracks', async () => {
    server.use(
      http.get('http://localhost/triage/blocks/b1/buckets/src/tracks', () =>
        HttpResponse.json({ items: [], total: 0, limit: 50, offset: 0 }),
      ),
    );
    const qc = makeClient();
    const { result } = renderHook(
      () => useCurateSession({ blockId: 'b1', bucketId: 'src', styleId: 's1' }),
      { wrapper: wrap(qc) },
    );
    await waitFor(() => expect(result.current.status).toBe('empty'));
    expect(result.current.currentTrack).toBeNull();
  });
});

describe('useCurateSession — assign + advance', () => {
  beforeEach(() => {
    tokenStore.set('TOK');
    localStorage.clear();
    server.use(...defaultHandlers());
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });
  afterEach(() => {
    vi.useRealTimers();
    localStorage.clear();
  });

  it('schedules advance after the hold on assign and writes localStorage on success', async () => {
    const qc = makeClient();
    const { result } = renderHook(
      () => useCurateSession({ blockId: 'b1', bucketId: 'src', styleId: 's1' }),
      { wrapper: wrap(qc) },
    );
    await waitFor(() => expect(result.current.status).toBe('active'));

    act(() => {
      result.current.assign('dst1');
    });
    expect(result.current.lastTappedBucketId).toBe('dst1');
    expect(result.current.canUndo).toBe(true);
    expect(result.current.totalAssigned).toBe(1);
    // currentIndex stays at 0; queue shrunk by optimistic apply so currentTrack
    // is now t2 (was t1 pre-assign). ADVANCE is a no-op — see reducer comment.
    expect(result.current.currentIndex).toBe(0);
    // Optimistic apply propagates via TQ5 microtask scheduler — wait for it.
    await waitFor(() => expect(result.current.currentTrack?.track_id).toBe('t2'));

    await act(async () => {
      await vi.advanceTimersByTimeAsync(80);
    });
    expect(result.current.lastTappedBucketId).toBeNull();
    expect(result.current.currentIndex).toBe(0);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(120); // well past the hold
    });
    // No state change after the hold because ADVANCE is no-op; queue + index unchanged.
    expect(result.current.currentIndex).toBe(0);
    expect(result.current.currentTrack?.track_id).toBe('t2');

    // localStorage updated by onSuccess
    await waitFor(() => {
      expect(localStorage.getItem(LAST_CURATE_STYLE_KEY)).toBe('s1');
      const stored = JSON.parse(localStorage.getItem(LAST_CURATE_LOCATION_KEY) ?? '{}');
      expect(stored.s1).toMatchObject({ blockId: 'b1', bucketId: 'src' });
    });
  });

  it('double-tap with different destination — first reverted, second applied, single advance', async () => {
    let firstSeen = false;
    server.use(
      http.post('http://localhost/triage/blocks/b1/move', () => {
        firstSeen = true;
        return HttpResponse.json({ moved: 1, correlation_id: 'cid' });
      }),
    );
    const qc = makeClient();
    const { result } = renderHook(
      () => useCurateSession({ blockId: 'b1', bucketId: 'src', styleId: 's1' }),
      { wrapper: wrap(qc) },
    );
    await waitFor(() => expect(result.current.status).toBe('active'));

    act(() => result.current.assign('dst1'));
    expect(result.current.totalAssigned).toBe(1);
    act(() => result.current.assign('dst2'));
    expect(result.current.lastTappedBucketId).toBe('dst2');
    // totalAssigned stays at 1 — replace doesn't double-count
    expect(result.current.totalAssigned).toBe(1);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(200);
    });
    // After ADVANCE no-op: currentIndex still 0, queue shrunk via optimistic
    // apply (t1 removed, only one track was actually consumed because the
    // double-tap rolled the first move back before applying the second).
    expect(result.current.currentIndex).toBe(0);
    expect(result.current.currentTrack?.track_id).toBe('t2');
    expect(firstSeen).toBe(true);
  });

  it('double-tap with same destination — no rollback, single advance, timer reset', async () => {
    const qc = makeClient();
    const { result } = renderHook(
      () => useCurateSession({ blockId: 'b1', bucketId: 'src', styleId: 's1' }),
      { wrapper: wrap(qc) },
    );
    await waitFor(() => expect(result.current.status).toBe('active'));

    act(() => result.current.assign('dst1'));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(PENDING_ADVANCE_MS - 10); // not yet
    });
    expect(result.current.currentIndex).toBe(0);

    act(() => result.current.assign('dst1'));
    // Timer reset — wait almost a full hold again, still no advance
    await act(async () => {
      await vi.advanceTimersByTimeAsync(PENDING_ADVANCE_MS - 1);
    });
    expect(result.current.currentIndex).toBe(0);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2);
    });
    // ADVANCE no-op: currentIndex stays at 0; queue shrunk so currentTrack = t2.
    expect(result.current.currentIndex).toBe(0);
    expect(result.current.currentTrack?.track_id).toBe('t2');
    expect(result.current.totalAssigned).toBe(1);
  });

  it('rejects assign to the source bucket itself (no-op)', async () => {
    const qc = makeClient();
    const { result } = renderHook(
      () => useCurateSession({ blockId: 'b1', bucketId: 'src', styleId: 's1' }),
      { wrapper: wrap(qc) },
    );
    await waitFor(() => expect(result.current.status).toBe('active'));
    act(() => result.current.assign('src'));
    expect(result.current.canUndo).toBe(false);
    expect(result.current.totalAssigned).toBe(0);
  });
});

describe('useCurateSession — undo + skip + prev', () => {
  beforeEach(() => {
    tokenStore.set('TOK');
    localStorage.clear();
    server.use(...defaultHandlers());
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });
  afterEach(() => {
    vi.useRealTimers();
    localStorage.clear();
  });

  it('undo within window cancels the advance and restores state', async () => {
    const qc = makeClient();
    const { result } = renderHook(
      () => useCurateSession({ blockId: 'b1', bucketId: 'src', styleId: 's1' }),
      { wrapper: wrap(qc) },
    );
    await waitFor(() => expect(result.current.status).toBe('active'));
    act(() => result.current.assign('dst1'));
    act(() => result.current.undo());
    await act(async () => {
      await vi.advanceTimersByTimeAsync(300);
    });
    expect(result.current.currentIndex).toBe(0);
    expect(result.current.canUndo).toBe(false);
    expect(result.current.totalAssigned).toBe(0);
  });

  it('undo after advance restores index to the just-undone track', async () => {
    const qc = makeClient();
    const { result } = renderHook(
      () => useCurateSession({ blockId: 'b1', bucketId: 'src', styleId: 's1' }),
      { wrapper: wrap(qc) },
    );
    await waitFor(() => expect(result.current.status).toBe('active'));
    act(() => result.current.assign('dst1'));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });
    // After ADVANCE no-op: index stays 0 but queue shrunk → currentTrack = t2.
    expect(result.current.currentIndex).toBe(0);
    expect(result.current.currentTrack?.track_id).toBe('t2');
    act(() => result.current.undo());
    // Undo restores t1; UNDO_AFTER sets currentIndex = lastOp.trackIndex = 0.
    expect(result.current.currentIndex).toBe(0);
    expect(result.current.currentTrack?.track_id).toBe('t1');
    expect(result.current.canUndo).toBe(false);
    expect(result.current.totalAssigned).toBe(0);
  });

  it('undo with no lastOp is a no-op', async () => {
    const qc = makeClient();
    const { result } = renderHook(
      () => useCurateSession({ blockId: 'b1', bucketId: 'src', styleId: 's1' }),
      { wrapper: wrap(qc) },
    );
    await waitFor(() => expect(result.current.status).toBe('active'));
    act(() => result.current.undo());
    expect(result.current.currentIndex).toBe(0);
  });

  it('skip advances index without assigning', async () => {
    const qc = makeClient();
    const { result } = renderHook(
      () => useCurateSession({ blockId: 'b1', bucketId: 'src', styleId: 's1' }),
      { wrapper: wrap(qc) },
    );
    await waitFor(() => expect(result.current.status).toBe('active'));
    act(() => result.current.skip());
    expect(result.current.currentIndex).toBe(1);
    expect(result.current.canUndo).toBe(false);
    expect(result.current.totalAssigned).toBe(0);
  });

  it('prev decrements index but never below 0', async () => {
    const qc = makeClient();
    const { result } = renderHook(
      () => useCurateSession({ blockId: 'b1', bucketId: 'src', styleId: 's1' }),
      { wrapper: wrap(qc) },
    );
    await waitFor(() => expect(result.current.status).toBe('active'));
    act(() => result.current.skip());
    expect(result.current.currentIndex).toBe(1);
    act(() => result.current.prev());
    act(() => result.current.prev());
    expect(result.current.currentIndex).toBe(0);
  });
});

describe('useCurateSession — error path', () => {
  beforeEach(() => {
    tokenStore.set('TOK');
    localStorage.clear();
    server.use(
      http.get('http://localhost/triage/blocks/b1', () => HttpResponse.json(block)),
      http.get('http://localhost/triage/blocks/b1/buckets/src/tracks', () =>
        HttpResponse.json(tracksPage(['t1', 't2'])),
      ),
      http.post('http://localhost/triage/blocks/b1/move', () =>
        HttpResponse.json(
          { error_code: 'tracks_not_in_source', message: 'race', correlation_id: 'x' },
          { status: 422 },
        ),
      ),
    );
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });
  afterEach(() => {
    vi.useRealTimers();
    localStorage.clear();
  });

  it('on 422 tracks_not_in_source: clears lastOp and pending timer', async () => {
    const qc = makeClient();
    const { result } = renderHook(
      () => useCurateSession({ blockId: 'b1', bucketId: 'src', styleId: 's1' }),
      { wrapper: wrap(qc) },
    );
    await waitFor(() => expect(result.current.status).toBe('active'));
    act(() => result.current.assign('dst1'));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(250);
    });
    // Mutation onError fires; reducer should clean up
    await waitFor(() => expect(result.current.canUndo).toBe(false));
    expect(result.current.totalAssigned).toBe(0);
  });
});

describe('useCurateSession — playback integration', () => {
  beforeEach(() => {
    tokenStore.set('TOK');
    localStorage.clear();
    playMock.mockClear();
    bindQueueMock.mockClear();
    cancelPendingAdvanceMock.mockClear();
    server.use(...defaultHandlers());
  });
  afterEach(() => {
    localStorage.clear();
  });

  it('calls playback.bindQueue on mount with current tracks/cursor', async () => {
    const qc = makeClient();
    const { result } = renderHook(
      () => useCurateSession({ blockId: 'b1', bucketId: 'src', styleId: 's1' }),
      { wrapper: wrap(qc) },
    );
    await waitFor(() => expect(result.current.status).toBe('active'));

    await waitFor(() => expect(bindQueueMock).toHaveBeenCalled());
    const calls = bindQueueMock.mock.calls;
    const lastArgs = calls[calls.length - 1];
    expect(lastArgs).toBeDefined();
    const lastCall = lastArgs![0];
    expect(lastCall.source).toEqual({ type: 'bucket', blockId: 'b1', bucketId: 'src' });
    expect(lastCall.cursor).toBe(0);
    expect(typeof lastCall.onCursorChange).toBe('function');
    expect(lastCall.tracks).toHaveLength(3);
    expect(lastCall.tracks[0]).toMatchObject({
      id: 't1',
      title: 'Track t1',
      spotify_id: 'sp-t1',
      duration_ms: 360000,
    });
  });

  it('the hold after assign fires playback.controls.play', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const qc = makeClient();
      const { result } = renderHook(
        () => useCurateSession({ blockId: 'b1', bucketId: 'src', styleId: 's1' }),
        { wrapper: wrap(qc) },
      );
      await waitFor(() => expect(result.current.status).toBe('active'));

      playMock.mockClear();
      act(() => result.current.assign('dst1'));
      expect(playMock).not.toHaveBeenCalled();

      await act(async () => {
        await vi.advanceTimersByTimeAsync(220);
      });
      expect(playMock).toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });

  it('undo within the hold calls playback.cancelPendingAdvance', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const qc = makeClient();
      const { result } = renderHook(
        () => useCurateSession({ blockId: 'b1', bucketId: 'src', styleId: 's1' }),
        { wrapper: wrap(qc) },
      );
      await waitFor(() => expect(result.current.status).toBe('active'));

      cancelPendingAdvanceMock.mockClear();
      act(() => result.current.assign('dst1'));
      act(() => result.current.undo());
      expect(cancelPendingAdvanceMock).toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });
});

describe('useCurateSession — Force mode (toggle + resets)', () => {
  beforeEach(() => {
    tokenStore.set('TOK');
    localStorage.clear();
    server.use(...defaultHandlers());
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });
  afterEach(() => {
    vi.useRealTimers();
    localStorage.clear();
  });

  it('forceMode starts false; toggleForce flips it', async () => {
    const qc = makeClient();
    const { result } = renderHook(
      () => useCurateSession({ blockId: 'b1', bucketId: 'src', styleId: 's1' }),
      { wrapper: wrap(qc) },
    );
    await waitFor(() => expect(result.current.status).toBe('active'));
    expect(result.current.forceMode).toBe(false);
    act(() => result.current.toggleForce());
    expect(result.current.forceMode).toBe(true);
    act(() => result.current.toggleForce());
    expect(result.current.forceMode).toBe(false);
  });

  it('skip resets forceMode', async () => {
    const qc = makeClient();
    const { result } = renderHook(
      () => useCurateSession({ blockId: 'b1', bucketId: 'src', styleId: 's1' }),
      { wrapper: wrap(qc) },
    );
    await waitFor(() => expect(result.current.status).toBe('active'));
    act(() => result.current.toggleForce());
    expect(result.current.forceMode).toBe(true);
    act(() => result.current.skip());
    expect(result.current.forceMode).toBe(false);
  });

  it('prev resets forceMode', async () => {
    const qc = makeClient();
    const { result } = renderHook(
      () => useCurateSession({ blockId: 'b1', bucketId: 'src', styleId: 's1' }),
      { wrapper: wrap(qc) },
    );
    await waitFor(() => expect(result.current.status).toBe('active'));
    act(() => result.current.toggleForce());
    expect(result.current.forceMode).toBe(true);
    act(() => result.current.prev());
    expect(result.current.forceMode).toBe(false);
  });

  it('after Force-tap on staging then advance, ADVANCE clears forceMode', async () => {
    const qc = makeClient();
    const { result } = renderHook(
      () => useCurateSession({ blockId: 'b1', bucketId: 'src', styleId: 's1' }),
      { wrapper: wrap(qc) },
    );
    await waitFor(() => expect(result.current.status).toBe('active'));
    act(() => result.current.toggleForce());
    expect(result.current.forceMode).toBe(true);
    act(() => result.current.assign('dst1'));
    await act(async () => {
      vi.advanceTimersByTime(250);
    });
    await waitFor(() => expect(result.current.forceMode).toBe(false));
  });

  it('after Force-tap on OLD (no category_id), forceMode resets after advance', async () => {
    const qc = makeClient();
    const { result } = renderHook(
      () => useCurateSession({ blockId: 'b1', bucketId: 'src', styleId: 's1' }),
      { wrapper: wrap(qc) },
    );
    await waitFor(() => expect(result.current.status).toBe('active'));
    act(() => result.current.toggleForce());
    act(() => result.current.assign('b-old'));
    await act(async () => {
      vi.advanceTimersByTime(250);
    });
    await waitFor(() => expect(result.current.forceMode).toBe(false));
  });

  it('forceMode persists on move error (MUTATION_ERROR)', async () => {
    server.use(
      http.post('http://localhost/triage/blocks/b1/move', () =>
        HttpResponse.json(
          { error_code: 'tracks_not_in_source', message: 'gone' },
          { status: 422 },
        ),
      ),
    );
    const qc = makeClient();
    const { result } = renderHook(
      () => useCurateSession({ blockId: 'b1', bucketId: 'src', styleId: 's1' }),
      { wrapper: wrap(qc) },
    );
    await waitFor(() => expect(result.current.status).toBe('active'));
    act(() => result.current.toggleForce());
    act(() => result.current.assign('dst1'));
    await waitFor(() => expect(result.current.lastTappedBucketId).toBeNull());
    expect(result.current.forceMode).toBe(true);
  });
});
