import { shiftWeek, weekOfDate, type SaturdayWeek } from '../../../lib/saturdayWeek';

/**
 * Week a new triage block should cover: the week after the one holding the
 * latest block's `date_to` (any status), or `cap` when the style has no
 * blocks yet. Never later than `cap`, the last week the platform holds.
 */
export function defaultTriageWeek(blockDateTos: string[], cap: SaturdayWeek): SaturdayWeek {
  if (blockDateTos.length === 0) return cap;
  // ISO `YYYY-MM-DD` strings sort chronologically.
  const latest = blockDateTos.reduce((a, b) => (a > b ? a : b));
  const next = shiftWeek(weekOfDate(new Date(`${latest}T00:00:00Z`)), 1);
  return next[0] > cap[0] || (next[0] === cap[0] && next[1] > cap[1]) ? cap : next;
}
