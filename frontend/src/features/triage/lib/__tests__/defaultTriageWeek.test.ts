import { describe, expect, it } from 'vitest';
import { defaultTriageWeek } from '../defaultTriageWeek';

// Cap = the last week the platform holds: W41 = Oct 10–16 2026.
const CAP: [number, number] = [2026, 41];

describe('defaultTriageWeek', () => {
  it('without blocks proposes the cap week', () => {
    expect(defaultTriageWeek([], CAP)).toEqual([2026, 41]);
  });

  it('proposes the week after the latest block end', () => {
    expect(defaultTriageWeek(['2026-09-26', '2026-10-02', '2026-09-25'], CAP)).toEqual([
      2026, 40,
    ]);
  });

  it('never proposes a week after the cap', () => {
    expect(defaultTriageWeek(['2026-10-16'], CAP)).toEqual([2026, 41]);
    expect(defaultTriageWeek(['2027-03-01'], CAP)).toEqual([2026, 41]);
  });

  it('continues a custom range that ends mid-week into the next full week', () => {
    // Oct 5 is inside W40 → next week W41.
    expect(defaultTriageWeek(['2026-10-05'], CAP)).toEqual([2026, 41]);
  });

  it('rolls over the year boundary', () => {
    // W52 2026 = Dec 26 2026 – Jan 1 2027 → next is 2027 W1.
    expect(defaultTriageWeek(['2027-01-01'], [2027, 2])).toEqual([2027, 1]);
  });

  it('reaches week 53 in a 53-week year', () => {
    // 2028 has 53 Saturday-weeks; W52 ends Fri 2028-12-29.
    expect(defaultTriageWeek(['2028-12-29'], [2029, 2])).toEqual([2028, 53]);
  });
});
