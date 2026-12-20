import { useCallback, useRef } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { arrayMove } from '@dnd-kit/sortable';
import { notifications } from '@mantine/notifications';
import { useTranslation } from 'react-i18next';
import { api } from '../../../api/client';
import type { PaginatedPlaylistTracks } from '../lib/playlistTypes';
import { playlistTracksKey } from '../lib/queryKeys';

/**
 * Moves one track to an absolute index. The cache is reordered at once;
 * requests go out one at a time in call order, since each move's index
 * assumes the previous moves already landed.
 */
export function useMovePlaylistTrack(playlistId: string): {
  move: (trackId: string, position: number) => void;
} {
  const qc = useQueryClient();
  const { t } = useTranslation();
  const chainRef = useRef<Promise<void>>(Promise.resolve());

  const move = useCallback(
    (trackId: string, position: number) => {
      const key = playlistTracksKey(playlistId);
      const cur = qc.getQueryData<PaginatedPlaylistTracks>(key);
      const from = cur ? cur.items.findIndex((tr) => tr.track_id === trackId) : -1;
      if (cur && from !== -1) {
        qc.setQueryData<PaginatedPlaylistTracks>(key, {
          ...cur,
          items: arrayMove(cur.items, from, position).map((tr, idx) => ({ ...tr, position: idx })),
        });
      }
      chainRef.current = chainRef.current.then(() =>
        api<void>(`/playlists/${playlistId}/tracks/move`, {
          method: 'POST',
          body: JSON.stringify({ track_id: trackId, position }),
        }).catch(() => {
          void qc.invalidateQueries({ queryKey: key });
          try {
            notifications.show({ message: t('playlists.toast.generic_error'), color: 'red' });
          } catch {
            // notifications may be unmounted in test environments
          }
        }),
      );
    },
    [playlistId, qc, t],
  );

  return { move };
}
