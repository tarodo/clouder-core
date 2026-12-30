import React from 'react';
import { describe, it, expect, beforeEach } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { ModalsProvider } from '@mantine/modals';
import { Notifications } from '@mantine/notifications';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router';
import { http, HttpResponse } from 'msw';
import { server } from '../../../../test/setup';
import { tokenStore } from '../../../../auth/tokenStore';
import { PlaylistsListPage } from '../PlaylistsListPage';
import { AuthContext } from '../../../../auth/AuthProvider';
import { authValue, episode, pageState } from '../../../publicPage/components/__tests__/fixtures';
import { testTheme } from '../../../../test/theme';

function Wrapper({ children }: { children: React.ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <MantineProvider theme={testTheme}>
      <ModalsProvider>
        <Notifications />
        <QueryClientProvider client={qc}>
          <MemoryRouter initialEntries={['/playlists']}>{children}</MemoryRouter>
        </QueryClientProvider>
      </ModalsProvider>
    </MantineProvider>
  );
}

const seed = [
  {
    id: 'p1',
    user_id: 'u1',
    name: 'Saturday techno',
    description: null,
    is_public: false,
    cover_s3_key: null,
    cover_url: null,
    cover_uploaded_at: null,
    spotify_playlist_id: null,
    last_published_at: null,
    needs_republish: false,
    track_count: 12,
    created_at: '2026-05-12T00:00:00Z',
    updated_at: '2026-05-12T00:00:00Z',
  },
];

const masterSeed = [
  ...seed,
  { ...seed[0], id: 'm1', name: 'Deep master', is_master: true, track_count: 1234 },
];

beforeEach(() => {
  tokenStore.set('TOK');
  server.use(
    http.get('http://localhost/playlists', () =>
      HttpResponse.json({ items: seed, total: 1, limit: 20, offset: 0 }),
    ),
  );
});

describe('PlaylistsListPage', () => {
  it('renders playlist rows', async () => {
    render(
      <Wrapper>
        <PlaylistsListPage />
      </Wrapper>,
    );
    await waitFor(() => expect(screen.getByText('Saturday techno')).toBeInTheDocument());
  });

  it('creates a new playlist via the dialog', async () => {
    const user = userEvent.setup();
    let posted: { name: string } | null = null;
    server.use(
      http.post('http://localhost/playlists', async ({ request }) => {
        posted = (await request.json()) as { name: string };
        return HttpResponse.json(
          {
            id: 'p2',
            user_id: 'u1',
            name: posted.name,
            description: null,
            is_public: false,
            cover_s3_key: null,
            cover_url: null,
            cover_uploaded_at: null,
            spotify_playlist_id: null,
            last_published_at: null,
            needs_republish: false,
            track_count: 0,
            created_at: '2026-05-12T00:00:00Z',
            updated_at: '2026-05-12T00:00:00Z',
          },
          { status: 201 },
        );
      }),
    );

    render(
      <Wrapper>
        <PlaylistsListPage />
      </Wrapper>,
    );
    await waitFor(() => expect(screen.getByText('Saturday techno')).toBeInTheDocument());
    await user.click(screen.getByRole('button', { name: /Create playlist/i }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).queryByLabelText(/public/i)).toBeNull();
    await user.type(within(dialog).getByLabelText('Name'), 'Sunday house');
    await user.click(within(dialog).getByRole('button', { name: 'Create' }));
    await waitFor(() => expect(posted?.name).toBe('Sunday house'));
  });

  it('renders no public/visibility column in the playlist table', async () => {
    render(
      <Wrapper>
        <PlaylistsListPage />
      </Wrapper>,
    );
    await waitFor(() => expect(screen.getByText('Saturday techno')).toBeInTheDocument());
    // the lock icon lived in a "Public" column that is now removed entirely
    expect(screen.queryByRole('columnheader', { name: /public/i })).toBeNull();
  });
});

describe('deleting a playlist that is an episode', () => {
  function show(isAdmin: boolean) {
    let asked = 0;
    server.use(
      http.get('http://localhost/admin/public-page', () => {
        asked += 1;
        return HttpResponse.json(pageState({ episodes: [episode()] }));
      }),
    );
    render(
      <AuthContext.Provider value={authValue(isAdmin)}>
        <Wrapper>
          <PlaylistsListPage />
        </Wrapper>
      </AuthContext.Provider>,
    );
    return () => asked;
  }

  async function openDelete() {
    await userEvent.click(await screen.findByRole('button', { name: /actions/i }));
    await userEvent.click(await screen.findByRole('menuitem', { name: /delete/i }));
    return screen.findByRole('dialog');
  }

  it('says that the public page drops it', async () => {
    const asked = show(true);
    await waitFor(() => expect(asked()).toBe(1));
    expect(await within(await openDelete()).findByText(/episode 03 of the public page/)).toBeVisible();
  });

  it('asks nothing about the page for a regular user', async () => {
    const asked = show(false);
    expect(within(await openDelete()).queryByText(/public page/)).toBeNull();
    expect(asked()).toBe(0);
  });
});

describe('PlaylistsListPage masters', () => {
  it('renders masters in their own section above the rest', async () => {
    server.use(
      http.get('http://localhost/playlists', () =>
        HttpResponse.json({ items: masterSeed, total: 2, limit: 200, offset: 0 }),
      ),
    );
    render(
      <Wrapper>
        <PlaylistsListPage />
      </Wrapper>,
    );
    const heading = await screen.findByRole('heading', { name: 'Masters' });
    const tables = screen.getAllByRole('table');
    expect(tables).toHaveLength(2);
    const [masters, rest] = tables as [HTMLElement, HTMLElement];
    // section heading precedes the masters table, which precedes the rest
    expect(heading.compareDocumentPosition(masters) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(masters.compareDocumentPosition(rest) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(masters).getByText('Deep master')).toBeInTheDocument();
    expect(within(masters).getByText('Master')).toBeInTheDocument();
    expect(within(masters).getByText('1234 / 5000')).toBeInTheDocument();
    expect(within(masters).queryByText('Saturday techno')).toBeNull();
    expect(within(rest).getByText('Saturday techno')).toBeInTheDocument();
    expect(within(rest).getByText('12')).toBeInTheDocument();
    expect(within(rest).queryByText('Master')).toBeNull();
  });

  it('renders a single table without a Masters section when there are no masters', async () => {
    render(
      <Wrapper>
        <PlaylistsListPage />
      </Wrapper>,
    );
    await waitFor(() => expect(screen.getByText('Saturday techno')).toBeInTheDocument());
    expect(screen.queryByRole('heading', { name: 'Masters' })).toBeNull();
    expect(screen.getAllByRole('table')).toHaveLength(1);
  });
});
