import { useCallback, useEffect, useMemo, useReducer, useRef } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { notifications } from '@mantine/notifications';
import { useTriageBlock, type TriageBlock } from '../../triage/hooks/useTriageBlock';
import { useBucketTracks, type BucketTrack } from '../../triage/hooks/useBucketTracks';
import {
  useMoveTracks,
  takeSnapshot,
  undoMoveDirect,
  type MoveInput,
  type MoveSnapshot,
} from '../../triage/hooks/useMoveTracks';
import { useAddTrackToCategory } from '../../categories/hooks/useAddTrackToCategory';
import { useRemoveTrackFromCategory } from '../../categories/hooks/useRemoveTrackFromCategory';
import type { TriageBucket } from '../../triage/lib/bucketLabels';
import { ApiError } from '../../../api/error';
import {
  writeLastCurateLocation,
  writeLastCurateStyle,
} from '../lib/lastCurateLocation';
import { usePlayback } from '../../playback/usePlayback';
import { toPlaybackTrack } from '../../triage/lib/toPlaybackTrack';
import { suggestedDestinations, suggestionTag } from '../../triage/lib/suggestedDestinations';
import { useTelemetry } from '../../../lib/telemetry/hooks';

export interface UseCurateSessionArgs {
  blockId: string;
  bucketId: string;
  styleId: string;
}

export type CurateStatus = 'loading' | 'active' | 'empty' | 'error';

export interface CurateSession {
  status: CurateStatus;
  queue: BucketTrack[];
  /** Total tracks in the source bucket on the server (not the loaded queue length). */
  totalInBucket: number;
  /** 1-based "current track number" from the user's perspective: counts already-distributed tracks + 1. */
  currentNumber: number;
  currentTrack: BucketTrack | null;
  currentIndex: number;
  totalAssigned: number;
  destinations: TriageBucket[];
  block: TriageBlock | null;
  lastTappedBucketId: string | null;
  canUndo: boolean;
  forceMode: boolean;
  assign: (toBucketId: string) => void;
  undo: () => void;
  skip: () => void;
  prev: () => void;
  openSpotify: () => void;
  toggleForce: () => void;
}

interface LastOp {
  input: MoveInput;
  snapshot: MoveSnapshot;
  trackIndex: number;
  /** The actual track being assigned, captured pre-shrink. Used by undo to
   *  play the restored track without depending on bindQueue rebind timing. */
  track: BucketTrack;
  forceCategoryId: string | null;
}

interface State {
  currentIndex: number;
  totalAssigned: number;
  lastTappedBucketId: string | null;
  lastOp: LastOp | null;
  forceMode: boolean;
}

type Action =
  | { type: 'ASSIGN_BEGIN'; toBucketId: string; lastOp: LastOp }
  | { type: 'ASSIGN_REPLACE_BEGIN'; toBucketId: string; lastOp: LastOp }
  | { type: 'ASSIGN_SAME_DEST_PULSE'; toBucketId: string }
  | { type: 'ADVANCE' }
  | { type: 'CLEAR_PULSE' }
  | { type: 'UNDO_WITHIN' }
  | { type: 'UNDO_AFTER' }
  | { type: 'MUTATION_ERROR' }
  | { type: 'SKIP'; max: number }
  | { type: 'PREV' }
  | { type: 'JUMP_TO'; index: number; max: number }
  | { type: 'RESET_INDEX_FOR_QUEUE_SHRINK'; queueLength: number }
  | { type: 'TOGGLE_FORCE' };

const initialState: State = {
  currentIndex: 0,
  totalAssigned: 0,
  lastTappedBucketId: null,
  lastOp: null,
  forceMode: false,
};

function reducer(state: State, action: Action): State {
  switch (action.type) {
    case 'ASSIGN_BEGIN':
      return {
        ...state,
        lastOp: action.lastOp,
        lastTappedBucketId: action.toBucketId,
        totalAssigned: state.totalAssigned + 1,
      };
    case 'ASSIGN_REPLACE_BEGIN':
      // Double-tap: previous op rolled back imperatively before dispatch.
      // totalAssigned unchanged (we already counted it on the first tap).
      return {
        ...state,
        lastOp: action.lastOp,
        lastTappedBucketId: action.toBucketId,
      };
    case 'ASSIGN_SAME_DEST_PULSE':
      return { ...state, lastTappedBucketId: action.toBucketId };
    case 'ADVANCE':
      // Cursor stays put: useMoveTracks.applyOptimisticMove already removed
      // the assigned track from the bucket-tracks query cache synchronously,
      // so the queue shrunk by 1 and currentIndex now points at the natural
      // next track. Incrementing here would skip ONE track per assign.
      // UNDO_AFTER uses lastOp.trackIndex (captured at assign time) to
      // restore the right index. ADVANCE's only state change is clearing
      // forceMode so a Force-tap doesn't carry over to the next track.
      return state.forceMode ? { ...state, forceMode: false } : state;
    case 'CLEAR_PULSE':
      return { ...state, lastTappedBucketId: null };
    case 'UNDO_WITHIN':
      return {
        ...state,
        lastOp: null,
        lastTappedBucketId: null,
        totalAssigned: Math.max(0, state.totalAssigned - 1),
        forceMode: false,
      };
    case 'UNDO_AFTER':
      if (!state.lastOp) return state;
      return {
        ...state,
        currentIndex: state.lastOp.trackIndex,
        lastOp: null,
        lastTappedBucketId: null,
        totalAssigned: Math.max(0, state.totalAssigned - 1),
        forceMode: false,
      };
    case 'MUTATION_ERROR':
      // forceMode preserved on purpose: the move failed, the user is still
      // looking at the same track, and may retry the same destination tap.
      return {
        ...state,
        lastOp: null,
        lastTappedBucketId: null,
        totalAssigned: Math.max(0, state.totalAssigned - 1),
      };
    case 'SKIP':
      return {
        ...state,
        currentIndex: Math.min(action.max, state.currentIndex + 1),
        forceMode: false,
      };
    case 'PREV':
      return {
        ...state,
        currentIndex: Math.max(0, state.currentIndex - 1),
        forceMode: false,
      };
    case 'JUMP_TO': {
      // External cursor change (e.g. playback auto-advance) clears Force —
      // the contract is "Force is single-shot per track", so a cursor move
      // we did not initiate via assign/skip/prev should not carry Force
      // forward to a track the user has not chosen to act on.
      const max = Math.max(0, action.max - 1);
      const clamped = Math.max(0, Math.min(action.index, max));
      if (clamped === state.currentIndex) {
        return state.forceMode ? { ...state, forceMode: false } : state;
      }
      return { ...state, currentIndex: clamped, forceMode: false };
    }
    case 'RESET_INDEX_FOR_QUEUE_SHRINK':
      if (state.currentIndex >= action.queueLength) {
        return { ...state, currentIndex: Math.max(0, action.queueLength - 1) };
      }
      return state;
    case 'TOGGLE_FORCE':
      return { ...state, forceMode: !state.forceMode };
    default:
      return state;
  }
}

export const PENDING_ADVANCE_MS = 50;
export const PULSE_MS = 80;
/**
 * Pagination prefetch threshold. When the loaded queue drops below this
 * size and another page is available on the server, trigger fetchNextPage.
 * Set to 40 (with PAGE_SIZE=50) so the next fetch starts after ~10 assigns
 * and lands well before the user runs out — the page boundary becomes
 * invisible.
 */
export const QUEUE_REFILL_THRESHOLD = 40;

export function useCurateSession({
  blockId,
  bucketId,
  styleId,
}: UseCurateSessionArgs): CurateSession {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const playback = usePlayback();
  const telemetry = useTelemetry();
  const blockQuery = useTriageBlock(blockId);
  const tracksQuery = useBucketTracks(blockId, bucketId, '');
  const moveMutation = useMoveTracks(blockId, styleId);

  const [state, dispatch] = useReducer(reducer, initialState);
  const pendingTimerRef = useRef<number | null>(null);
  const pulseTimerRef = useRef<number | null>(null);
  const stateRef = useRef(state);
  stateRef.current = state;

  const queue: BucketTrack[] = useMemo(
    () => tracksQuery.data?.pages.flatMap((p) => p.items) ?? [],
    [tracksQuery.data],
  );
  const currentTrack = queue[state.currentIndex] ?? null;

  const currentTrackId = currentTrack?.track_id;
  useEffect(() => {
    if (currentTrackId) telemetry.markShown(currentTrackId);
  }, [currentTrackId, telemetry]);

  const blockBuckets = useMemo(() => blockQuery.data?.buckets ?? [], [blockQuery.data]);
  const destinations = useMemo<TriageBucket[]>(
    () => blockBuckets.filter((b) => b.id !== bucketId),
    [blockBuckets, bucketId],
  );

  const status: CurateStatus = useMemo(() => {
    if (blockQuery.isError || tracksQuery.isError) return 'error';
    if (blockQuery.isLoading || tracksQuery.isLoading) return 'loading';
    const noMore = !tracksQuery.hasNextPage;
    if (queue.length === 0 && noMore) return 'empty';
    if (state.currentIndex >= queue.length && noMore) return 'empty';
    return 'active';
  }, [
    blockQuery.isError,
    blockQuery.isLoading,
    tracksQuery.isError,
    tracksQuery.isLoading,
    tracksQuery.hasNextPage,
    queue.length,
    state.currentIndex,
  ]);

  // Pagination prefetch. Trigger whenever the queue dips below the buffer —
  // independent of currentIndex because optimistic shrink keeps the user at
  // index 0. With PAGE_SIZE=50 and buffer=40, we kick off the next fetch
  // after ~10 assigns and the queue refills before it can drain. Result:
  // queue size stays in the 40–100 range and page boundaries are invisible.
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = tracksQuery;
  useEffect(() => {
    if (hasNextPage && !isFetchingNextPage && queue.length < QUEUE_REFILL_THRESHOLD) {
      fetchNextPage();
    }
  }, [queue.length, hasNextPage, isFetchingNextPage, fetchNextPage]);

  // Queue-shrink reset (e.g. cache invalidation external to a session move).
  // Also covers the page-boundary refill: when queue went from 0 to N because
  // a fresh page just loaded, currentIndex stays at 0 (already correct), but
  // dispatching here keeps the reducer in sync with whatever just happened.
  useEffect(() => {
    dispatch({ type: 'RESET_INDEX_FOR_QUEUE_SHRINK', queueLength: queue.length });
  }, [queue.length]);

  // Page-refill safety: if queue refilled from empty (last loaded track was
  // assigned and a new page landed), explicitly nudge currentIndex back to
  // 0 + clear any stale lastTappedBucketId that survived the empty-state gap.
  // This avoids an observed glitch where the UI would keep rendering the
  // just-distributed track because some intermediate state lingered.
  const prevQueueLengthRef = useRef(queue.length);
  useEffect(() => {
    const prev = prevQueueLengthRef.current;
    if (prev === 0 && queue.length > 0 && state.currentIndex !== 0) {
      // currentIndex shouldn't be > 0 in normal assign-only flow, but if it
      // somehow drifted (skip + queue refill timing), force back to first.
      dispatch({ type: 'PREV' }); // walks back; safe no-op if already at 0
    }
    prevQueueLengthRef.current = queue.length;
  }, [queue.length, state.currentIndex]);

  // Bind queue to PlaybackProvider so the player tracks the curate cursor.
  // Re-fires whenever the loaded queue identity OR the current cursor changes
  // (optimistic shrink, page refill, skip/prev, etc.). PlaybackProvider's
  // bindQueue is referentially stable (useCallback with []) so listing it in
  // deps is safe and required by react-hooks/exhaustive-deps.
  const queueLength = queue.length;
  const playbackTracks = useMemo(() => queue.map(toPlaybackTrack), [queue]);
  const bindQueue = playback.controls.bindQueue;
  useEffect(() => {
    bindQueue({
      source: { type: 'bucket', blockId, bucketId },
      tracks: playbackTracks,
      cursor: state.currentIndex,
      onCursorChange: (i) => dispatch({ type: 'JUMP_TO', index: i, max: queueLength }),
    });
  }, [bindQueue, blockId, bucketId, playbackTracks, state.currentIndex, queueLength]);

  // Auto-play the first track when entering a NEW Curate bucket FROM ANOTHER
  // ONE (bucket-to-bucket transition). On the initial mount per session we
  // do NOT auto-play — otherwise the user's click on Play (which fires its
  // own play API) and the auto-play race produce two competing playback
  // sessions in Spotify Connect, the SDK loses play_token, audio fails to
  // start. autoPlayedBucketRef starts null; the very first effect run marks
  // the current bucket as "seen" and returns. Subsequent buckets fire.
  const sdkReady = playback.sdk.ready;
  const prewarm = playback.controls.prewarm;
  const autoPlayedBucketRef = useRef<string | null>(null);
  useEffect(() => {
    if (autoPlayedBucketRef.current === null) {
      autoPlayedBucketRef.current = bucketId;
      // Pre-warm SDK on the first Curate mount so the eventual user click
      // hits a hot SDK and `activateElement` runs inside the user-gesture
      // window. Idempotent — re-mount is safe.
      void prewarm();
      return;
    }
    if (autoPlayedBucketRef.current === bucketId) return;
    if (!sdkReady) return;
    if (queue.length === 0) return;
    const first = queue[0];
    if (!first?.spotify_id) return;
    autoPlayedBucketRef.current = bucketId;
    void playback.controls.play(0, toPlaybackTrack(first));
  }, [bucketId, sdkReady, queue, playback.controls, prewarm]);

  const cleanupTimers = useCallback(() => {
    if (pendingTimerRef.current !== null) {
      clearTimeout(pendingTimerRef.current);
      pendingTimerRef.current = null;
    }
    if (pulseTimerRef.current !== null) {
      clearTimeout(pulseTimerRef.current);
      pulseTimerRef.current = null;
    }
  }, []);

  // Cleanup on unmount only
  useEffect(() => () => cleanupTimers(), [cleanupTimers]);

  const schedulePulse = useCallback(() => {
    if (pulseTimerRef.current !== null) clearTimeout(pulseTimerRef.current);
    pulseTimerRef.current = window.setTimeout(() => {
      pulseTimerRef.current = null;
      dispatch({ type: 'CLEAR_PULSE' });
    }, PULSE_MS);
  }, []);

  const playRef = useRef(playback.controls.play);
  playRef.current = playback.controls.play;

  const scheduleAdvance = useCallback(() => {
    if (pendingTimerRef.current !== null) clearTimeout(pendingTimerRef.current);
    pendingTimerRef.current = window.setTimeout(() => {
      pendingTimerRef.current = null;
      dispatch({ type: 'ADVANCE' });
      // After the optimistic shrink, queue.tracks[cursor] is the natural next
      // track — play() (no arg) reads the bound cursor and plays it. next()
      // would advance cursor by +1 and skip a track. If spotify_id is null,
      // PlaybackProvider.play is a silent no-op (PB4 skip-null gap).
      void playRef.current();
    }, PENDING_ADVANCE_MS);
  }, []);

  const emitErrorToast = useCallback(
    (err: unknown) => {
      const apiErr = err instanceof ApiError ? err : null;
      const code = apiErr?.code ?? '';
      let messageKey = 'curate.toast.move_failed';
      if (apiErr?.status === 503) messageKey = 'curate.toast.service_unavailable';
      else if (code === 'tracks_not_in_source') messageKey = 'curate.toast.skip_stale';
      else if (code === 'block_not_editable') messageKey = 'curate.toast.block_finalized';
      else if (code === 'triage_block_not_found') messageKey = 'curate.toast.block_not_found';
      else if (code === 'target_bucket_inactive') messageKey = 'curate.toast.destination_inactive';
      notifications.show({
        message: t(messageKey),
        color: code === 'tracks_not_in_source' ? 'blue' : apiErr?.status === 503 ? 'yellow' : 'red',
        autoClose: 4000,
      });
    },
    [t],
  );

  const { mutate: moveMutate } = moveMutation;
  const { mutate: addToCategoryMutate } = useAddTrackToCategory();
  const { mutate: removeFromCategoryMutate } = useRemoveTrackFromCategory();
  const fireMutation = useCallback(
    (input: MoveInput, lastOp: LastOp, categoryKey: string) => {
      // How the tapped button was lit: the grid lights from the block's full bucket list.
      const suggestion = suggestionTag(
        suggestedDestinations(lastOp.track.prediction, blockBuckets),
        input.toBucketId,
      );
      moveMutate(input, {
        onSuccess: () => {
          writeLastCurateLocation(styleId, blockId, bucketId);
          writeLastCurateStyle(styleId);
          const trackId = input.trackIds[0];
          if (trackId) {
            telemetry.track('track_categorized', {
              track_id: trackId,
              decision_ms: telemetry.msSinceShown(trackId),
              category_key: categoryKey,
              action: 'categorized_curate',
              ...(suggestion && { suggestion }),
            });
          }
          // Race guard: if user undid (UNDO_WITHIN clears lastOp) or replaced
          // the op (ASSIGN_REPLACE_BEGIN sets a new lastOp), stateRef.current.lastOp
          // is no longer the captured one — skip the category chain.
          const cur = stateRef.current.lastOp;
          if (!cur || cur !== lastOp) return;
          if (lastOp.forceCategoryId && trackId) {
            addToCategoryMutate(
              { categoryId: lastOp.forceCategoryId, trackId },
              {
                onError: () => {
                  notifications.show({
                    message: t('curate.toast.force_partial'),
                    color: 'yellow',
                    autoClose: 4000,
                  });
                },
              },
            );
          }
        },
        onError: (err) => {
          if (pendingTimerRef.current !== null) {
            clearTimeout(pendingTimerRef.current);
            pendingTimerRef.current = null;
          }
          dispatch({ type: 'MUTATION_ERROR' });
          emitErrorToast(err);
        },
      });
    },
    [
      moveMutate,
      addToCategoryMutate,
      blockId,
      bucketId,
      styleId,
      emitErrorToast,
      t,
      telemetry,
      blockBuckets,
    ],
  );

  const assign = useCallback(
    (toBucketId: string) => {
      const track = queue[stateRef.current.currentIndex] ?? null;
      if (!track) return;
      if (toBucketId === bucketId) return;

      const lastOp = stateRef.current.lastOp;
      const isPending = pendingTimerRef.current !== null;

      const dst = destinations.find((b) => b.id === toBucketId);
      const isForce = stateRef.current.forceMode;
      const forceCategoryId =
        isForce && dst?.category_id ? dst.category_id : null;

      // Same destination during pending window — only restart the timer + pulse.
      if (isPending && lastOp && lastOp.input.toBucketId === toBucketId) {
        scheduleAdvance();
        schedulePulse();
        dispatch({ type: 'ASSIGN_SAME_DEST_PULSE', toBucketId });
        return;
      }

      // Different destination during pending window — undo first.
      if (isPending && lastOp) {
        // Cancel any pending playback advance scheduled by PlaybackProvider
        // BEFORE the rollback so the timer can't fire post-rollback.
        playback.controls.cancelPendingAdvance();
        if (pendingTimerRef.current !== null) {
          clearTimeout(pendingTimerRef.current);
          pendingTimerRef.current = null;
        }
        // Fire-and-forget: rollback restores cache synchronously, inverse HTTP is async.
        void undoMoveDirect(qc, blockId, styleId, lastOp.input, lastOp.snapshot).catch(() => {
          /* if the inverse fails we re-apply the optimistic — see undoMoveDirect */
        });
        // Reuse the SAME track that the first tap was for — `queue[currentIndex]`
        // would point at the next track now (post-rollback the original is at
        // lastOp.trackIndex; the closure's `queue` is stale anyway). User intent
        // is "change destination of THIS track I just tapped".
        const replayTrackId = lastOp.input.trackIds[0] ?? track.track_id;
        const input: MoveInput = {
          fromBucketId: bucketId,
          toBucketId,
          trackIds: [replayTrackId],
        };
        const snapshot = takeSnapshot(qc, blockId, bucketId);
        const newLastOp: LastOp = {
          input,
          snapshot,
          trackIndex: lastOp.trackIndex,
          track: lastOp.track,
          forceCategoryId,
        };
        scheduleAdvance();
        schedulePulse();
        dispatch({
          type: 'ASSIGN_REPLACE_BEGIN',
          toBucketId,
          lastOp: newLastOp,
        });
        fireMutation(input, newLastOp, dst?.bucket_type ?? '');
        return;
      }

      // Fresh assignment.
      const input: MoveInput = {
        fromBucketId: bucketId,
        toBucketId,
        trackIds: [track.track_id],
      };
      const snapshot = takeSnapshot(qc, blockId, bucketId);
      const newLastOp: LastOp = {
        input,
        snapshot,
        trackIndex: stateRef.current.currentIndex,
        track,
        forceCategoryId,
      };
      scheduleAdvance();
      schedulePulse();
      dispatch({
        type: 'ASSIGN_BEGIN',
        toBucketId,
        lastOp: newLastOp,
      });
      fireMutation(input, newLastOp, dst?.bucket_type ?? '');
    },
    [
      queue,
      destinations,
      bucketId,
      blockId,
      styleId,
      qc,
      scheduleAdvance,
      schedulePulse,
      fireMutation,
      playback.controls,
    ],
  );

  const undo = useCallback(() => {
    const lastOp = stateRef.current.lastOp;
    if (!lastOp) return;
    const isPending = pendingTimerRef.current !== null;

    // Always cancel any pending playback advance BEFORE state rollback so the
    // pending-advance timer can't fire post-rollback and play the wrong track.
    playback.controls.cancelPendingAdvance();

    const rollbackForce = () => {
      const trackId = lastOp.input.trackIds[0];
      if (!lastOp.forceCategoryId || !trackId) return;
      removeFromCategoryMutate(
        { categoryId: lastOp.forceCategoryId, trackId },
        {
          onError: () => {
            notifications.show({
              message: t('curate.toast.force_undo_partial'),
              color: 'yellow',
              autoClose: 4000,
            });
          },
        },
      );
    };

    const revertedKey =
      destinations.find((b) => b.id === lastOp.input.toBucketId)?.bucket_type ?? '';
    const undoTrackId = lastOp.input.trackIds[0];

    if (isPending) {
      clearTimeout(pendingTimerRef.current as number);
      pendingTimerRef.current = null;
      if (pulseTimerRef.current !== null) {
        clearTimeout(pulseTimerRef.current);
        pulseTimerRef.current = null;
      }
      void undoMoveDirect(qc, blockId, styleId, lastOp.input, lastOp.snapshot).catch(() => {});
      if (undoTrackId) {
        telemetry.track('track_categorized', {
          track_id: undoTrackId,
          surface: 'curate',
          category_key: revertedKey,
          action: 'undo',
        });
      }
      rollbackForce();
      dispatch({ type: 'UNDO_WITHIN' });
    } else {
      void undoMoveDirect(qc, blockId, styleId, lastOp.input, lastOp.snapshot).catch(() => {});
      if (undoTrackId) {
        telemetry.track('track_categorized', {
          track_id: undoTrackId,
          surface: 'curate',
          category_key: revertedKey,
          action: 'undo',
        });
      }
      rollbackForce();
      dispatch({ type: 'UNDO_AFTER' });
      // Pending hold already fired — SDK is playing the post-shrink track.
      // Pass the captured track directly via overrideTrack so play() doesn't
      // depend on bindQueue rebind timing (it would otherwise read the stale
      // post-shrink queue and play the wrong track).
      const restored = toPlaybackTrack(lastOp.track);
      setTimeout(() => {
        void playRef.current(lastOp.trackIndex, restored);
      }, 0);
    }
  }, [qc, blockId, styleId, playback.controls, removeFromCategoryMutate, t, destinations, telemetry]);

  const toggleForce = useCallback(() => {
    dispatch({ type: 'TOGGLE_FORCE' });
  }, []);

  const skip = useCallback(() => {
    dispatch({ type: 'SKIP', max: queue.length });
  }, [queue.length]);

  const prev = useCallback(() => {
    dispatch({ type: 'PREV' });
  }, []);

  const openSpotify = useCallback(() => {
    if (currentTrack?.spotify_id) {
      window.open(
        `https://open.spotify.com/track/${currentTrack.spotify_id}`,
        '_blank',
        'noopener,noreferrer',
      );
    }
  }, [currentTrack]);

  // Server-side total at the moment page 1 was first loaded. Doesn't shrink
  // with optimistic moves (the source bucket query isn't invalidated on
  // success). Good enough for "Track N of M in BUCKET" since M reflects what
  // the user signed up to triage at session start.
  const totalInBucket = tracksQuery.data?.pages[0]?.total ?? queue.length;
  const currentNumber = Math.min(state.totalAssigned + 1, totalInBucket);

  return {
    status,
    queue,
    totalInBucket,
    currentNumber,
    currentTrack,
    currentIndex: state.currentIndex,
    totalAssigned: state.totalAssigned,
    destinations,
    block: blockQuery.data ?? null,
    lastTappedBucketId: state.lastTappedBucketId,
    canUndo: state.lastOp !== null,
    forceMode: state.forceMode,
    assign,
    undo,
    skip,
    prev,
    openSpotify,
    toggleForce,
  };
}
