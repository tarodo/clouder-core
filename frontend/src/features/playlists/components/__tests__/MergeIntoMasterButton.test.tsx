import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { ModalsProvider } from '@mantine/modals';
import { Notifications, notifications } from '@mantine/notifications';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes, useParams } from 'react-router';
import { http, HttpResponse } from 'msw';
import { server } from '../../../../test/setup';
import { tokenStore } from '../../../../auth/tokenStore';
import { testTheme } from '../../../../test/theme';
import { MergeIntoMasterButton } from '../MergeIntoMasterButton';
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
  track_count: 40,
  status: 'active',
  is_master: false,
  created_at: '2026-12-01T00:00:00Z',
  updated_at: '2026-12-01T00:00:00Z',
};
const deep: Playlist = {
  ...base,
  id: 'm1',
  name: 'Deep master',
  is_master: true,
  track_count: 900,
};
const peak: Playlist = {
  ...base,
  id: 'm2',
  name: 'Peak master',
  is_master: true,
  status: 'completed',
};
const other: Playlist = { ...base, id: 'p2', name: 'Week 50' };

let listUrl: string | null = null;
let listCalls = 0;

function serveList(items: Playlist[]) {
  server.use(
    http.get('http://localhost/playlists', ({ request }) => {
      listUrl = request.url;
      listCalls += 1;
      return HttpResponse.json({ items, total: items.length, limit: 200, offset: 0 });
    }),
  );
}

function MasterPage() {
  const { id } = useParams();
  return <p>master page {id}</p>;
}

function renderButton(playlist: Playlist = base) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <MantineProvider theme={testTheme}>
      <ModalsProvider>
        <Notifications />
        <QueryClientProvider client={qc}>
          <MemoryRouter initialEntries={[`/playlists/${playlist.id}`]}>
            <Routes>
              <Route
                path={`/playlists/${playlist.id}`}
                element={<MergeIntoMasterButton playlist={playlist} />}
              />
              <Route path="/playlists/:id" element={<MasterPage />} />
            </Routes>
          </MemoryRouter>
        </QueryClientProvider>
      </ModalsProvider>
    </MantineProvider>,
  );
}

const mergeBtn = () => screen.findByRole('button', { name: /merge into master/i });

beforeEach(() => {
  tokenStore.set('TOK');
  listUrl = null;
  listCalls = 0;
  serveList([base, deep, other, peak]);
});

afterEach(() => {
  notifications.clean();
});

describe('MergeIntoMasterButton', () => {
  it('lists only masters, fetched across all statuses', async () => {
    const user = userEvent.setup();
    renderButton();
    await user.click(await mergeBtn());
    const items = await screen.findAllByRole('menuitem');
    expect(items.map((i) => i.textContent)).toEqual(['Deep master', 'Peak master']);
    const params = new URL(listUrl!).searchParams;
    expect(params.get('limit')).toBe('200');
    expect(params.get('status')).toBeNull();
  });

  it('is hidden on a master', async () => {
    renderButton(deep);
    await new Promise((r) => setTimeout(r, 20));
    // a master is never a merge source: the masters list is not even fetched
    expect(listUrl).toBeNull();
    expect(screen.queryByRole('button', { name: /merge into master/i })).toBeNull();
  });

  it('is hidden when the user has no masters', async () => {
    serveList([base, other]);
    renderButton();
    await waitFor(() => expect(listUrl).not.toBeNull());
    // give the list a chance to land
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByRole('button', { name: /merge into master/i })).toBeNull();
  });

  it('is shown on a completed playlist', async () => {
    renderButton({ ...base, status: 'completed' });
    expect(await mergeBtn()).toBeInTheDocument();
  });

  it('confirms, merges and offers to open the master', async () => {
    const user = userEvent.setup();
    let body: unknown = null;
    server.use(
      http.post('http://localhost/playlists/p1/merge', async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({
          added: 38,
          skipped_duplicates: 2,
          master: { ...deep, track_count: 938 },
          correlation_id: 'c',
        });
      }),
    );
    renderButton();
    await user.click(await mergeBtn());
    await user.click(await screen.findByRole('menuitem', { name: 'Deep master' }));
    const dialog = await screen.findByRole('dialog');
    expect(
      within(dialog).getByText(
        'Add 40 tracks to Deep master? This playlist will be marked completed.',
      ),
    ).toBeInTheDocument();
    expect(within(dialog).getByRole('radio', { name: 'Top' })).toBeChecked();
    await user.click(within(dialog).getByRole('button', { name: 'Merge' }));
    await waitFor(() => expect(body).toEqual({ master_playlist_id: 'm1', placement: 'top' }));
    expect(await screen.findByText('Added 38, 2 were already there')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Open master' }));
    expect(await screen.findByText('master page m1')).toBeInTheDocument();
  });

  it('merges to the bottom when chosen, and starts from Top next time', async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    server.use(
      http.post('http://localhost/playlists/p1/merge', async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json({ added: 40, skipped_duplicates: 0, master: deep });
      }),
    );
    renderButton();
    await user.click(await mergeBtn());
    await user.click(await screen.findByRole('menuitem', { name: 'Deep master' }));
    const dialog = await screen.findByRole('dialog');
    await user.click(within(dialog).getByRole('radio', { name: 'Bottom' }));
    await user.click(within(dialog).getByRole('button', { name: 'Merge' }));
    await waitFor(() =>
      expect(bodies).toEqual([{ master_playlist_id: 'm1', placement: 'bottom' }]),
    );
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    await user.click(await mergeBtn());
    await user.click(await screen.findByRole('menuitem', { name: 'Deep master' }));
    expect(
      within(await screen.findByRole('dialog')).getByRole('radio', { name: 'Top' }),
    ).toBeChecked();
  });

  it.each([
    [422, 'invalid_state', 'Source playlist is a master'],
    [400, 'playlist_track_limit', 'Master would exceed 5000 tracks'],
  ])('shows the server message on %s %s', async (status, code, message) => {
    const user = userEvent.setup();
    server.use(
      http.post('http://localhost/playlists/p1/merge', () =>
        HttpResponse.json({ error_code: code, message }, { status }),
      ),
    );
    renderButton();
    await user.click(await mergeBtn());
    await user.click(await screen.findByRole('menuitem', { name: 'Deep master' }));
    await user.click(
      within(await screen.findByRole('dialog')).getByRole('button', { name: 'Merge' }),
    );
    expect(await screen.findByText(message)).toBeInTheDocument();
  });

  it('refetches the playlists list after a failed merge', async () => {
    const user = userEvent.setup();
    server.use(
      http.post('http://localhost/playlists/p1/merge', () =>
        HttpResponse.json({ error_code: 'playlist_not_found', message: 'gone' }, { status: 404 }),
      ),
    );
    renderButton();
    await user.click(await mergeBtn());
    await user.click(await screen.findByRole('menuitem', { name: 'Deep master' }));
    await waitFor(() => expect(listCalls).toBe(1));
    await user.click(
      within(await screen.findByRole('dialog')).getByRole('button', { name: 'Merge' }),
    );
    await waitFor(() => expect(listCalls).toBe(2));
  });
});
