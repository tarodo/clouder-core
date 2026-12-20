/**
 * Real-browser drag: dnd-kit's sensors and collision detection only work
 * against real layout. Dropping a row reports the dragged track and its new
 * index in the list — one move, not a whole new order.
 */
import type { ReactNode } from 'react';
import { MantineProvider } from '@mantine/core';
import { render } from '@testing-library/react';
import { describe, expect, test, vi } from 'vitest';
import { page, userEvent } from 'vitest/browser';
import '../../../../i18n';

vi.mock('../../../tags', () => ({
  TrackTagsPopover: ({ target }: { target: ReactNode }) => <>{target}</>,
  TagPill: ({ name }: { name: string }) => <span>{name}</span>,
}));

import { PlaylistTracksList } from '../PlaylistTracksList';
import type { PlaylistTrack } from '../../lib/playlistTypes';

const tracks: PlaylistTrack[] = Array.from({ length: 4 }, (_, i) => ({
  track_id: `t${i}`,
  position: i,
  added_at: '2026-05-12T00:00:00Z',
  title: `Track ${i}`,
  spotify_id: null,
  isrc: null,
  length_ms: 300_000,
  origin: 'beatport',
  mix_name: null,
  artists: [{ id: 'a1', name: 'Artist' }],
  label: null,
  bpm: 130,
  spotify_release_date: null,
  tags: [],
}));

describe('PlaylistTracksList — drag', () => {
  test('dropping a row two slots down calls onMove with its new index', async () => {
    await page.viewport(1280, 900);
    const onMove = vi.fn();
    const { getAllByRole } = render(
      <MantineProvider defaultColorScheme="light">
        <PlaylistTracksList tracks={tracks} onMove={onMove} onRemove={vi.fn()} playlistId="p1" />
      </MantineProvider>,
    );

    getAllByRole('button', { name: 'Drag handle' })[0]!.focus();
    await userEvent.keyboard(' ');
    await userEvent.keyboard('{ArrowDown}');
    await userEvent.keyboard('{ArrowDown}');
    await userEvent.keyboard(' ');

    await expect.poll(() => onMove.mock.calls).toEqual([['t0', 2]]);
  });
});
