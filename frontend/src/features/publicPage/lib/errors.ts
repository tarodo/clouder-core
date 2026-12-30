import { ApiError } from '../../../api/error';
import type { Issue } from './types';

/** The server's own words when it refused on purpose; null for anything unexpected. */
export function serverMessage(err: unknown): string | null {
  if (!(err instanceof ApiError) || err.code === 'unknown' || err.code === 'internal_error') {
    return null;
  }
  return err.message.replace(/^[\w.]+: (Value error, )?/, '');
}

export function problemsOf(err: unknown): Issue[] {
  const raw = err instanceof ApiError ? (err.raw as { problems?: Issue[] } | null) : null;
  return raw?.problems ?? [];
}
