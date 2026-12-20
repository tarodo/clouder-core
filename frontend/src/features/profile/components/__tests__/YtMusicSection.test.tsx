import { describe, it, expect, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MantineProvider } from '@mantine/core';
import { http, HttpResponse } from 'msw';
import { server } from '../../../../test/setup';
import { tokenStore } from '../../../../auth/tokenStore';
import { YtMusicSection } from '../YtMusicSection';

function renderSection() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MantineProvider>
        <YtMusicSection />
      </MantineProvider>
    </QueryClientProvider>,
  );
}

describe('YtMusicSection', () => {
  beforeEach(() => {
    tokenStore.set('TOK');
    server.use(
      http.get('http://localhost/me', () =>
        HttpResponse.json({ id: 'u1', spotify_id: 'sp1', display_name: 'R', is_admin: false, ytmusic_connected: true }),
      ),
      http.post('http://localhost/auth/ytmusic/device-code', () =>
        HttpResponse.json({ device_code: 'd', user_code: 'ABCD-EFGH', verification_url: 'https://google.com/device', interval: 60, expires_in: 900 }),
      ),
    );
  });

  it('lets a connected user reconnect to switch channel', async () => {
    renderSection();
    await userEvent.click(await screen.findByRole('button', { name: 'Switch channel' }));
    expect(await screen.findByText('ABCD-EFGH')).toBeInTheDocument();
  });
});
