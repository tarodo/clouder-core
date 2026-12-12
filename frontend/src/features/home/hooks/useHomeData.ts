import { useQuery } from '@tanstack/react-query';
import { useStyles, type Style } from '../../../hooks/useStyles';
import { homeActiveBlocksQueryOptions } from './homeActiveBlocksQueryOptions';
import type { TriageBlockSummary } from '../../triage/hooks/useTriageBlocksByStyle';

export interface HomeData {
  styles: Style[];
  activeBlocks: TriageBlockSummary[];
  activeBlocksCount: number;
  awaitingTriageCount: number;
  topActiveBlocks: TriageBlockSummary[];
}

export interface UseHomeDataResult {
  data: HomeData | undefined;
  isLoading: boolean;
  isError: boolean;
  error?: unknown;
  refetchAll: () => void;
}

export function useHomeData(): UseHomeDataResult {
  const stylesQuery = useStyles();
  const blocksQuery = useQuery(homeActiveBlocksQueryOptions());

  const refetchAll = () => {
    void stylesQuery.refetch();
    void blocksQuery.refetch();
  };

  const failed = stylesQuery.isError ? stylesQuery : blocksQuery.isError ? blocksQuery : null;
  if (failed) {
    return { data: undefined, isLoading: false, isError: true, error: failed.error, refetchAll };
  }
  if (stylesQuery.isPending || blocksQuery.isPending) {
    return { data: undefined, isLoading: true, isError: false, refetchAll };
  }

  const activeBlocks = [...(blocksQuery.data ?? [])].sort((a, b) =>
    a.updated_at < b.updated_at ? 1 : -1,
  );

  return {
    data: {
      styles: stylesQuery.data?.items ?? [],
      activeBlocks,
      activeBlocksCount: activeBlocks.length,
      awaitingTriageCount: activeBlocks.reduce((sum, b) => sum + b.track_count, 0),
      topActiveBlocks: activeBlocks.slice(0, 5),
    },
    isLoading: false,
    isError: false,
    refetchAll,
  };
}
