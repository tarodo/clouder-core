import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../../../api/client';
import type { PaginatedPlaylists } from '../../playlists/lib/playlistTypes';
import type {
  EpisodeBody,
  PreviewResult,
  PublicPageEpisode,
  PublicPageSettings,
  PublicPageState,
  PublishPageResult,
} from '../lib/types';

export const PUBLIC_PAGE_KEY = ['admin', 'publicPage'] as const;

/** Always refetched on mount: playlist edits elsewhere change what is left to publish. */
export function usePublicPage(enabled = true) {
  return useQuery<PublicPageState, Error>({
    queryKey: PUBLIC_PAGE_KEY,
    queryFn: () => api<PublicPageState>('/admin/public-page'),
    staleTime: 0,
    retry: false,
    enabled,
  });
}

/** Under the playlists list key, so creating or renaming a playlist refreshes it. */
export function useMasters() {
  return useQuery({
    queryKey: ['playlists', 'list', 'masters'],
    queryFn: () => api<PaginatedPlaylists>('/playlists?limit=200&offset=0'),
    select: (data) => data.items.filter((p) => p.is_master),
  });
}

export function useSavePublicPage() {
  const qc = useQueryClient();
  return useMutation<PublicPageState, Error, PublicPageSettings>({
    mutationFn: (body) =>
      api<PublicPageState>('/admin/public-page', { method: 'PUT', body: JSON.stringify(body) }),
    onSuccess: (data) => qc.setQueryData(PUBLIC_PAGE_KEY, data),
  });
}

export function useSaveEpisode(playlistId: string) {
  const qc = useQueryClient();
  return useMutation<PublicPageEpisode, Error, EpisodeBody>({
    mutationFn: (body) =>
      api<PublicPageEpisode>(`/playlists/${playlistId}/episode`, {
        method: 'PUT',
        body: JSON.stringify(body),
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: PUBLIC_PAGE_KEY }),
  });
}

export function useDeleteEpisode(playlistId: string) {
  const qc = useQueryClient();
  return useMutation<void, Error, void>({
    mutationFn: () => api<void>(`/playlists/${playlistId}/episode`, { method: 'DELETE' }),
    onSuccess: () => qc.invalidateQueries({ queryKey: PUBLIC_PAGE_KEY }),
  });
}

export function usePreviewPage() {
  return useMutation<PreviewResult, Error, void>({
    mutationFn: () => api<PreviewResult>('/admin/public-page/preview', { method: 'POST' }),
  });
}

export function usePublishPage() {
  const qc = useQueryClient();
  return useMutation<PublishPageResult, Error, void>({
    mutationFn: () => api<PublishPageResult>('/admin/public-page/publish', { method: 'POST' }),
    onSettled: () => qc.invalidateQueries({ queryKey: PUBLIC_PAGE_KEY }),
  });
}
