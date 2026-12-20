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
  // (invalidateQueries) see the current page count. Keyed by id so another
  // playlist starts from one page.
  const pagesRef = useRef({ id, pages: 1 });
  const [isLoadingMore, setIsLoadingMore] = useState(false);

  const query = useQuery({
    queryKey: playlistTracksKey(id ?? ''),
    queryFn: async (): Promise<PaginatedPlaylistTracks> => {
      const pages = pagesRef.current.id === id ? pagesRef.current.pages : 1;
      const items: PaginatedPlaylistTracks['items'] = [];
      let total = 0;
      for (let p = 0; p < pages; p++) {
        const page = await api<PaginatedPlaylistTracks>(
          `/playlists/${id}/tracks?limit=${PAGE_SIZE}&offset=${p * PAGE_SIZE}`,
        );
        items.push(...page.items);
        total = page.total;
        if (items.length >= total) break;
      }
      return { items, total, limit: PAGE_SIZE, offset: 0 };
    },
    enabled: !!id,
  });

  const { refetch } = query;
  const loadMore = useCallback(() => {
    const cur = pagesRef.current;
    pagesRef.current = { id, pages: (cur.id === id ? cur.pages : 1) + 1 };
    setIsLoadingMore(true);
    void refetch().finally(() => setIsLoadingMore(false));
  }, [id, refetch]);

  const hasMore = !!query.data && query.data.items.length < query.data.total;
  return Object.assign(query, { loadMore, hasMore, isLoadingMore });
}
