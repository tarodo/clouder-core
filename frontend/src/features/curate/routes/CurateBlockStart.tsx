import { Navigate, useParams } from 'react-router';
import { useTriageBlock } from '../../triage/hooks/useTriageBlock';
import { CurateSkeleton } from '../components/CurateSkeleton';
import { nextSuggestedBucket } from '../lib/nextSuggestedBucket';

/** Straight into listening: opens the block's first bucket worth curating.
 * Nothing to curate (or the block is gone) → the block page. */
export function CurateBlockStart() {
  const { styleId = '', blockId = '' } = useParams<{ styleId: string; blockId: string }>();
  const block = useTriageBlock(blockId);
  if (block.isLoading) return <CurateSkeleton />;
  const bucket =
    block.data?.status === 'IN_PROGRESS' ? nextSuggestedBucket(block.data.buckets, '') : null;
  if (!bucket) return <Navigate to={`/triage/${styleId}/${blockId}`} replace />;
  return <Navigate to={`/curate/${styleId}/${blockId}/${bucket.id}`} replace />;
}
