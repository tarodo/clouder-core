import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider, Table } from '@mantine/core';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router';
import { testTheme } from '../../../../test/theme';
import { PlaylistRow } from '../PlaylistRow';
import type { Playlist } from '../../lib/playlistTypes';

const base: Playlist = {
  id: 'p1',
  user_id: 'u1',
  name: 'Week 51',
  description: null,
  is_public: false,
  cover_s3_key: null,
  cover_url: null,
  cover_uploaded_at: null,
  spotify_playlist_id: null,
  last_published_at: null,
  needs_republish: false,
  ytmusic_playlist_id: null,
  ytmusic_last_published_at: null,
  ytmusic_needs_republish: false,
  track_count: 4,
  status: 'active',
  is_master: false,
  created_at: '2026-12-01T00:00:00Z',
  updated_at: '2026-12-01T00:00:00Z',
};

async function openMenu(playlist: Playlist) {
  const qc = new QueryClient();
  render(
    <MantineProvider theme={testTheme}>
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <Table>
            <Table.Tbody>
              <PlaylistRow
                playlist={playlist}
                onRename={() => {}}
                onEditDescription={() => {}}
                onDelete={() => {}}
              />
            </Table.Tbody>
          </Table>
        </MemoryRouter>
      </QueryClientProvider>
    </MantineProvider>,
  );
  await userEvent.setup().click(screen.getByRole('button', { name: 'Row actions' }));
}

describe('PlaylistRow status toggle', () => {
  it('is offered on a regular playlist', async () => {
    await openMenu(base);
    expect(await screen.findByRole('menuitem', { name: /completed/i })).toBeInTheDocument();
  });

  it('is hidden on a master', async () => {
    await openMenu({ ...base, is_master: true });
    await screen.findByRole('menuitem', { name: /rename/i });
    expect(screen.queryByRole('menuitem', { name: /completed|active/i })).toBeNull();
  });
});
