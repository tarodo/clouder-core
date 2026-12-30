import React from 'react';
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MantineProvider } from '@mantine/core';
import { ModalsProvider } from '@mantine/modals';
import { Notifications } from '@mantine/notifications';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createMemoryRouter, RouterProvider } from 'react-router';
import { http, HttpResponse } from 'msw';
import { server } from '../../../../test/setup';
import { tokenStore } from '../../../../auth/tokenStore';

// PlaylistDetailPage now calls usePlayback() + usePlaylistPlayerQueue() on
// mount. The PlaybackProvider lives in the authenticated layout, not in this
// test harness, so stub usePlayback with a minimal noop value.
// jsdom's matchMedia stub returns matches:false → isDesktop is false → only
// the tiles list renders (not the desktop split/panel), matching pre-split
// behaviour and avoiding the need to stub the PlayerPanel hooks.
vi.mock('../../../playback/usePlayback', () => ({
  usePlayback: () => ({
    queue: { source: null, tracks: [], cursor: 0, status: 'idle' as const },
    track: { current: null, positionMs: 0, durationMs: 0 },
    sdk: { ready: false, error: null },
    controls: {
      prewarm: async () => {},
      play: async () => {},
      pause: async () => {},
      togglePlayPause: async () => {},
      next: async () => {},
      prev: async () => {},
      seekMs: async () => {},
      seekPct: async () => {},
      bindQueue: () => {},
      clearQueue: () => {},
      cancelPendingAdvance: () => {},
      openSpotifyExternal: () => {},
    },
    devices: {
      list: [],
      active: null,
      cloderTabId: null,
      isLoading: false,
      error: null,
      isOpen: false,
      pickerAnchor: null,
      open: () => {},
      close: () => {},
      refresh: async () => {},
      pick: async () => {},
    },
  }),
}));

import { PlaylistDetailPage, toPlaybackTrack } from '../PlaylistDetailPage';
import { AuthContext, type AuthContextValue } from '../../../../auth/AuthProvider';
import { episode, pageState } from '../../../publicPage/components/__tests__/fixtures';
import { testTheme } from '../../../../test/theme';

function Wrapper({ children }: { children: React.ReactNode }) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity }, mutations: { retry: false } },
  });
  const router = createMemoryRouter(
    [{ path: '/playlists/:id', element: children }],
    { initialEntries: ['/playlists/p1'] },
  );
  return (
    <QueryClientProvider client={qc}>
      <MantineProvider theme={testTheme}>
        <ModalsProvider>
          <Notifications position="top-right" />
          <RouterProvider router={router} />
        </ModalsProvider>
      </MantineProvider>
    </QueryClientProvider>
  );
}

const seedPlaylist = {
  id: 'p1',
  user_id: 'u1',
  name: 'Saturday techno',
  description: 'rolling weekly mix',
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
  track_count: 1,
  status: 'active' as const,
  created_at: '2026-05-12T00:00:00Z',
  updated_at: '2026-05-12T00:00:00Z',
};

const seedTracks = {
  items: [
    {
      track_id: 't1',
      position: 0,
      added_at: '2026-05-12T00:00:00Z',
      title: 'Test Track',
      spotify_id: null,
      isrc: null,
      length_ms: 222_000,
      origin: 'beatport' as const,
      mix_name: null,
      artists: [],
      label: null,
      bpm: null,
      spotify_release_date: null,
      tags: [],
    },
  ],
  total: 1,
  limit: 200,
  offset: 0,
};

beforeEach(() => {
  tokenStore.set('TOK');
  server.use(
    http.get('http://localhost/playlists/p1', () => HttpResponse.json(seedPlaylist)),
    http.get('http://localhost/playlists/p1/tracks', () => HttpResponse.json(seedTracks)),
    http.get('http://localhost/styles', () =>
      HttpResponse.json({ items: [], total: 0, limit: 200, offset: 0 }),
    ),
  );
});

describe('PlaylistDetailPage', () => {
  it('Delete sits in the actions menu and asks to confirm', async () => {
    render(
      <Wrapper>
        <PlaylistDetailPage />
      </Wrapper>,
    );
    await userEvent.click(await screen.findByRole('button', { name: 'Playlist actions' }));
    await userEvent.click(await screen.findByRole('menuitem', { name: 'Delete' }));
    expect(await screen.findByRole('dialog')).toBeInTheDocument();
  });

  it('renders title, stats, and the single track row', async () => {
    render(
      <Wrapper>
        <PlaylistDetailPage />
      </Wrapper>,
    );
    await waitFor(() =>
      expect(screen.getByRole('heading', { level: 1, name: 'Saturday techno' })).toBeInTheDocument(),
    );
    expect(await screen.findByText('Test Track')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Publish to Spotify/i })).toBeInTheDocument();
  });

  it('renders Re-publish + drift badge when already published and dirty', async () => {
    server.use(
      http.get('http://localhost/playlists/p1', () =>
        HttpResponse.json({
          ...seedPlaylist,
          spotify_playlist_id: 'sp1',
          last_published_at: '2026-05-12T00:00:00Z',
          needs_republish: true,
        }),
      ),
    );
    render(
      <Wrapper>
        <PlaylistDetailPage />
      </Wrapper>,
    );
    await waitFor(() =>
      expect(screen.getByRole('button', { name: /Re-publish to Spotify/i })).toBeInTheDocument(),
    );
    expect(screen.getByText(/Needs republish/i)).toBeInTheDocument();
  });

  it('renders YT Music drift badge when ytmusic_needs_republish is true', async () => {
    server.use(
      http.get('http://localhost/playlists/p1', () =>
        HttpResponse.json({
          ...seedPlaylist,
          ytmusic_playlist_id: 'yt1',
          ytmusic_last_published_at: '2026-05-12T00:00:00Z',
          ytmusic_needs_republish: true,
          needs_republish: false,
        }),
      ),
    );
    render(
      <Wrapper>
        <PlaylistDetailPage />
      </Wrapper>,
    );
    await waitFor(() =>
      expect(screen.getByRole('heading', { level: 1, name: 'Saturday techno' })).toBeInTheDocument(),
    );
    expect(screen.getByText('YT Music · needs republish')).toBeInTheDocument();
    expect(screen.queryByText('Needs republish')).not.toBeInTheDocument();
  });
});

describe('PlaylistDetailPage — paging', () => {
  it('shows Load more with the count left when items.length < total', async () => {
    server.use(
      http.get('http://localhost/playlists/p1/tracks', ({ request }) => {
        const offset = Number(new URL(request.url).searchParams.get('offset'));
        const item = { ...seedTracks.items[0], track_id: `t${offset}`, title: `Track ${offset}` };
        return HttpResponse.json({ items: [item], total: 451, limit: 200, offset });
      }),
    );
    render(
      <Wrapper>
        <PlaylistDetailPage />
      </Wrapper>,
    );
    expect(await screen.findByRole('button', { name: 'Load more (450 left)' })).toBeInTheDocument();
  });

  it('hides Load more when every track is loaded', async () => {
    render(
      <Wrapper>
        <PlaylistDetailPage />
      </Wrapper>,
    );
    expect(await screen.findByText('Test Track')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Load more/ })).not.toBeInTheDocument();
  });
});

describe('the public page on a playlist', () => {
  const auth = (isAdmin: boolean): AuthContextValue => ({
    state: {
      status: 'authenticated',
      user: {
        id: 'u1',
        spotify_id: 's',
        display_name: 'N',
        is_admin: isAdmin,
        ytmusic_connected: false,
      },
      expiresAt: 0,
      spotifyAccessToken: null,
    },
    signIn: () => {},
    signOut: async () => {},
    refresh: async () => true,
  });

  function show(isAdmin: boolean, playlist: object = seedPlaylist) {
    let asked = 0;
    server.use(
      http.get('http://localhost/playlists/p1', () => HttpResponse.json(playlist)),
      http.get('http://localhost/admin/public-page', () => {
        asked += 1;
        return HttpResponse.json(pageState({ episodes: [episode()] }));
      }),
    );
    render(
      <AuthContext.Provider value={auth(isAdmin)}>
        <Wrapper>
          <PlaylistDetailPage />
        </Wrapper>
      </AuthContext.Provider>,
    );
    return () => asked;
  }

  it('is there for an admin, and deleting an episode mentions it', async () => {
    show(true, { ...seedPlaylist, is_master: false });
    expect(await screen.findByRole('button', { name: 'Episode 03' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Playlist actions' }));
    await userEvent.click(await screen.findByRole('menuitem', { name: /delete/i }));
    expect(await screen.findByText(/This is episode 03 of the public page/)).toBeInTheDocument();
  });

  it.each([
    ['another user', false, false],
    ['a master playlist', true, true],
  ])('is absent for %s', async (_who, isAdmin, isMaster) => {
    const asked = show(isAdmin, { ...seedPlaylist, is_master: isMaster });
    expect(await screen.findByText('Test Track')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /episode/i })).not.toBeInTheDocument();
    expect(asked()).toBe(0);
  });
});

describe('toPlaybackTrack', () => {
  it.each(['high', 'medium', 'low', null] as const)('carries ai_verdict=%s to the player', (verdict) => {
    const track = toPlaybackTrack({
      track_id: 't1',
      position: 0,
      added_at: '2026-01-01T00:00:00Z',
      title: 'T',
      spotify_id: null,
      isrc: null,
      length_ms: 1000,
      origin: 'beatport',
      mix_name: null,
      artists: [{ id: 'a1', name: 'A' }],
      label: null,
      bpm: null,
      spotify_release_date: null,
      ai_verdict: verdict,
      tags: [],
    });
    expect(track.ai_verdict).toBe(verdict);
  });
});
