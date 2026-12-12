import { queryOptions } from '@tanstack/react-query';
import { api } from '../../../api/client';
import type {
  PaginatedTriageBlocks,
  TriageBlockSummary,
} from '../../triage/hooks/useTriageBlocksByStyle';

// ponytail: one page of 200 (API max); paginate if a user ever has >200 open blocks.
const PAGE_LIMIT = 200;

export const homeActiveBlocksKey = ['home', 'activeBlocks'] as const;

/** Every open block across styles in one request: one cold Lambda, not one per style. */
export function homeActiveBlocksQueryOptions() {
  return queryOptions({
    queryKey: homeActiveBlocksKey,
    queryFn: async (): Promise<TriageBlockSummary[]> => {
      const params = new URLSearchParams({
        status: 'IN_PROGRESS',
        limit: String(PAGE_LIMIT),
        offset: '0',
      });
      const page = await api<PaginatedTriageBlocks>(`/triage/blocks?${params.toString()}`);
      return page.items;
    },
    staleTime: 30_000,
  });
}
