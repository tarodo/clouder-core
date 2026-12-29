import { useMutation, useQueryClient, type UseMutationResult } from '@tanstack/react-query';
import { api } from '../../../api/client';
import type { Playlist, TrackPlacement } from '../lib/playlistTypes';
import { playlistDetailKey, playlistTracksKey } from '../lib/queryKeys';

export interface MergeResult {
  added: number;
  skipped_duplicates: number;
  master: Playlist;
  correlation_id?: string;
}

export interface MergeInput {
  masterId: string;
  placement: TrackPlacement;
}

export function useMergeIntoMaster(
  sourceId: string,
): UseMutationResult<MergeResult, Error, MergeInput> {
  const qc = useQueryClient();
  return useMutation<MergeResult, Error, MergeInput>({
    mutationFn: ({ masterId, placement }) =>
      api<MergeResult>(`/playlists/${sourceId}/merge`, {
        method: 'POST',
        body: JSON.stringify({ master_playlist_id: masterId, placement }),
      }),
    onSuccess: (data, { masterId }) => {
      // ponytail: not the whole ['playlists'] prefix — that would also refetch
      // every loaded page of the (unchanged) source track list.
      qc.setQueryData(playlistDetailKey(masterId), data.master);
      qc.invalidateQueries({ queryKey: ['playlists', 'list'] });
      qc.invalidateQueries({ queryKey: playlistTracksKey(masterId) });
      qc.invalidateQueries({ queryKey: playlistDetailKey(sourceId) });
    },
  });
}
