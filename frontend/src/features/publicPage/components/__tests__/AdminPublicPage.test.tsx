import { notifications } from '@mantine/notifications';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { server } from '../../../../test/setup';
import { toAvatar } from '../../lib/avatar';
import type { PublicPageSettings } from '../../lib/types';
import { AdminPublicPage } from '../../routes/AdminPublicPage';
import { episode, pageState, serve, Shell } from './fixtures';

vi.mock('../../lib/avatar', () => ({ toAvatar: vi.fn(async () => '/9j/new') }));

const SETTINGS: PublicPageSettings = {
  avatar: '/9j/old',
  tagline: { ru: 'Лучший DnB недели', en: 'The best DnB of the week' },
  socials: { youtube: 'https://www.youtube.com/@x' },
  themes: [
    {
      playlist_id: 'm1',
      name: 'Red Shift',
      color: '#ff4527',
      description: { ru: 'Нейрофанк', en: 'Neurofunk' },
    },
    null,
    null,
  ],
};

beforeEach(() => {
  const items = [
    { id: 'm1', name: 'DnB :: Red Shift', is_master: true },
    { id: 'm2', name: 'DnB :: Deep Mist', is_master: true },
    { id: 'p1', name: 'Week 50', is_master: false },
  ];
  server.use(
    http.get('http://localhost/playlists', () =>
      HttpResponse.json({ items, total: 3, limit: 200, offset: 0 }),
    ),
  );
});
afterEach(() => notifications.clean());

describe('AdminPublicPage', () => {
  it('starts with suggestions: themes find their masters by name', async () => {
    const calls = serve(pageState());
    render(<AdminPublicPage />, { wrapper: Shell });
    expect(await screen.findByLabelText('Tagline, Russian')).toHaveValue('Лучший DnB недели');
    expect(screen.getByText('Not published yet')).toBeInTheDocument();
    // The suggestions aren't saved: publishing now would put an empty page online.
    expect(screen.getByRole('button', { name: 'Update page' })).toBeDisabled();
    await userEvent.type(
      screen.getByLabelText('Instagram'),
      'https://www.instagram.com/clouder',
    );
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(calls).toHaveLength(1));
    const body = calls[0]!.body as PublicPageSettings;
    expect(body.themes.map((s) => s?.playlist_id ?? null)).toEqual(['m1', null, 'm2']);
    expect(body.themes[0]).toMatchObject({ name: 'Red Shift', color: '#ff4527' });
    expect(body.socials.instagram).toBe('https://www.instagram.com/clouder');
    expect(body.avatar).toBeNull();
  });

  it('changes the avatar and puts the default back', async () => {
    const calls = serve(pageState({ settings: SETTINGS }));
    render(<AdminPublicPage />, { wrapper: Shell });
    const avatar = await screen.findByAltText('Avatar');
    expect(avatar).toHaveAttribute('src', 'data:image/jpeg;base64,/9j/old');
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();

    const file = new File(['x'], 'me.png', { type: 'image/png' });
    const input = document.querySelector<HTMLInputElement>('input[type="file"]')!;
    await userEvent.upload(input, file);
    expect(toAvatar).toHaveBeenCalledWith(file);
    await waitFor(() =>
      expect(screen.getByAltText('Avatar')).toHaveAttribute('src', 'data:image/jpeg;base64,/9j/new'),
    );
    expect(screen.getByRole('button', { name: 'Update page' })).toBeDisabled();
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(calls).toHaveLength(1));
    expect((calls[0]!.body as PublicPageSettings).avatar).toBe('/9j/new');
    await waitFor(() => expect(screen.getByRole('button', { name: 'Update page' })).toBeEnabled());

    await userEvent.click(screen.getByRole('button', { name: 'Back to the default' }));
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(calls).toHaveLength(2));
    expect((calls[1]!.body as PublicPageSettings).avatar).toBeNull();
  });

  it('checks a filled slot and shows the refusal in plain words', async () => {
    const calls = serve(pageState({ settings: SETTINGS }));
    render(<AdminPublicPage />, { wrapper: Shell });
    const name = await screen.findByLabelText('Name on the sleeve');
    await userEvent.clear(name);
    await userEvent.type(name, 'One Two Three');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByText('One or two words')).toBeInTheDocument();
    expect(calls).toHaveLength(0);

    server.use(
      http.put('http://localhost/admin/public-page', () =>
        HttpResponse.json(
          {
            error_code: 'validation_error',
            message: 'socials: Value error, Paste the full https link to the tiktok profile.',
          },
          { status: 422 },
        ),
      ),
    );
    await userEvent.type(name, '{Backspace>6/}');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(
      await screen.findByText('Paste the full https link to the tiktok profile.'),
    ).toBeInTheDocument();
  });

  it('lists episodes with links to their playlists', async () => {
    serve(
      pageState({
        settings: SETTINGS,
        episodes: [episode()],
        last_published_at: '2026-12-30T12:00:00+00:00',
        changed: true,
      }),
    );
    render(<AdminPublicPage />, { wrapper: Shell });
    expect(await screen.findByRole('link', { name: 'Week 50' })).toHaveAttribute(
      'href',
      '/playlists/p1',
    );
    expect(screen.getByText("Changes aren't on the page yet")).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /example\.com/ })).toHaveAttribute(
      'href',
      'https://example.com/',
    );
  });

  it("tells a second admin that the page isn't theirs", async () => {
    server.use(
      http.get('http://localhost/admin/public-page', () =>
        HttpResponse.json(
          { error_code: 'public_page_owned', message: 'The public page belongs to another admin.' },
          { status: 403 },
        ),
      ),
    );
    render(<AdminPublicPage />, { wrapper: Shell });
    expect(await screen.findByText('The public page belongs to another admin.')).toBeInTheDocument();
  });
});
