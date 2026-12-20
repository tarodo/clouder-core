import { useCallback, useRef, useState } from 'react';
import { useQuery, type UseQueryResult } from '@tanstack/react-query';
import { api } from '../../../api/client';
import type { PaginatedPlaylistTracks } from '../lib/playlistTypes';
import { playlistTracksKey } from '../lib/queryKeys';

const PAGE_SIZE = 200; // server cap

export type PlaylistTracksQuery = UseQueryResult<PaginatedPlaylistTracks> & {
  loadMore: () => void;
  hasMore: boolean;
  isLoadingMore: boolean;
};

/**
 * Loaded pages are fetched one by one and concatenated into ONE cache entry
 * shaped like a single page from offset 0, so every hook that reads or
 * optimistically edits `playlistTracksKey` keeps working, and invalidations
 * refetch all loaded pages instead of collapsing back to the first one.
 */
export function usePlaylistTracks(id: string | undefined): PlaylistTracksQuery {
  // Read by queryFn at fetch time, so refetches triggered from anywhere
  // (invalidateQueries) see the current page count. `pages` is committed only
  // by a fetch that completed; `extra` is a pending "Load more" request.
  // Keyed by id so another playlist starts from one page.
  const pagesRef = useRef({ id, pages: 1, extra: 0 });
  const [isLoadingMore, setIsLoadingMore] = useState(false);

  const query = useQuery({
    queryKey: playlistTracksKey(id ?? ''),
    queryFn: async ({ signal }): Promise<PaginatedPlaylistTracks> => {
      const cur = pagesRef.current.id === id ? pagesRef.current : { pages: 1, extra: 0 };
      const pages = cur.pages + cur.extra;
      const items: PaginatedPlaylistTracks['items'] = [];
      const seen = new Set<string>();
      let total = 0;
      for (let p = 0; p < pages; p++) {
        const page = await api<PaginatedPlaylistTracks>(
          `/playlists/${id}/tracks?limit=${PAGE_SIZE}&offset=${p * PAGE_SIZE}`,
          { signal },
        );
        // A move landing between page fetches can shift a track across the
        // page boundary; keep its first occurrence so keys stay unique.
        for (const tr of page.items) {
          if (!seen.has(tr.track_id)) {
            seen.add(tr.track_id);
            items.push(tr);
          }
        }
        total = page.total;
        if (p * PAGE_SIZE + page.items.length >= total) break;
      }
      if (!signal.aborted) pagesRef.current = { id, pages, extra: 0 };
      return { items, total, limit: PAGE_SIZE, offset: 0 };
    },
    enabled: !!id,
  });

  const { refetch } = query;
  const loadMore = useCallback(() => {
    const cur = pagesRef.current.id === id ? pagesRef.current : { pages: 1 };
    pagesRef.current = { id, pages: cur.pages, extra: 1 };
    setIsLoadingMore(true);
    void refetch().finally(() => {
      // cancelled or failed: drop the request instead of keeping it bumped
      if (pagesRef.current.id === id) pagesRef.current = { ...pagesRef.current, extra: 0 };
      setIsLoadingMore(false);
    });
  }, [id, refetch]);

  const hasMore = !!query.data && query.data.items.length < query.data.total;
  return Object.assign(query, { loadMore, hasMore, isLoadingMore });
}
