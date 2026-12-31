import type { ReactNode } from 'react';
import { MantineProvider } from '@mantine/core';
import { ModalsProvider } from '@mantine/modals';
import { Notifications } from '@mantine/notifications';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { http, HttpResponse } from 'msw';
import { MemoryRouter } from 'react-router';
import type { AuthContextValue } from '../../../../auth/AuthProvider';
import { server } from '../../../../test/setup';
import { testTheme } from '../../../../test/theme';
import type { PublicPageEpisode, PublicPageState } from '../../lib/types';

export const VIDEO = 'https://www.youtube.com/watch?v=Q4L8aXnnhno';

export function authValue(isAdmin: boolean): AuthContextValue {
  return {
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
  };
}

export function episode(over: Partial<PublicPageEpisode> = {}): PublicPageEpisode {
  return {
    playlist_id: 'p1',
    playlist_name: 'Week 50',
    number: 3,
    date: '2026-12-26',
    title_ru: 'В поисках дропа, выпуск 03',
    title_en: 'In Search of the Drop 03',
    picked_from: 500,
    youtube_url: VIDEO,
    track_count: 20,
    ...over,
  };
}

export function pageState(over: Partial<PublicPageState> = {}): PublicPageState {
  return {
    settings: null,
    episodes: [],
    next_number: 4,
    url: 'https://example.com/',
    last_published_at: null,
    changed: false,
    problems: [],
    warnings: [],
    ...over,
  };
}

/** Serves the page state and records every write as "METHOD path" with its body. */
export function serve(state: PublicPageState) {
  const calls: { what: string; body: unknown }[] = [];
  const base = 'http://localhost';
  const record = async (request: Request) => {
    const text = await request.text();
    calls.push({
      what: `${request.method} ${new URL(request.url).pathname}`,
      body: text ? JSON.parse(text) : null,
    });
  };
  server.use(
    http.get(`${base}/admin/public-page`, () => HttpResponse.json(state)),
    http.get(`${base}/admin/public-page/lines`, () => HttpResponse.json({ items: [] })),
    http.put(`${base}/admin/public-page`, async ({ request }) => {
      await record(request);
      return HttpResponse.json(state);
    }),
    http.post(`${base}/admin/public-page/preview`, async ({ request }) => {
      await record(request);
      return HttpResponse.json({
        url: 'https://example.com/_preview/t/',
        problems: [],
        warnings: [],
      });
    }),
    http.post(`${base}/admin/public-page/publish`, async ({ request }) => {
      await record(request);
      return HttpResponse.json({
        url: 'https://example.com/',
        warnings: [],
        last_published_at: '2026-12-30T12:00:00+00:00',
      });
    }),
    http.put(`${base}/playlists/:id/episode`, async ({ request }) => {
      await record(request);
      return HttpResponse.json(episode());
    }),
    http.delete(`${base}/playlists/:id/episode`, async ({ request }) => {
      await record(request);
      return new HttpResponse(null, { status: 204 });
    }),
  );
  return calls;
}

export function Shell({ children }: { children: ReactNode }) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return (
    <QueryClientProvider client={qc}>
      <MantineProvider theme={testTheme}>
        <ModalsProvider>
          <Notifications />
          <MemoryRouter>{children}</MemoryRouter>
        </ModalsProvider>
      </MantineProvider>
    </QueryClientProvider>
  );
}
