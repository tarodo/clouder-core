import { notifications } from '@mantine/notifications';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { server } from '../../../../test/setup';
import type { PublicPageState } from '../../lib/types';
import { EpisodeButton } from '../EpisodeButton';
import { episode, pageState, serve, Shell, VIDEO } from './fixtures';

async function open(state: PublicPageState) {
  render(<EpisodeButton playlistId="p1" page={state} />, { wrapper: Shell });
  await userEvent.click(screen.getByRole('button', { name: /episode/i }));
  return within(await screen.findByRole('dialog'));
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'], now: new Date(2027, 0, 2, 1) });
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  notifications.clean();
});

describe('EpisodeButton', () => {
  it('suggests the next number, today and the titles', async () => {
    const calls = serve(pageState());
    const form = await open(pageState());
    expect(form.getByLabelText('Number')).toHaveValue('4');
    expect(form.getByLabelText('Date')).toHaveValue('2027-01-02');
    expect(form.getByLabelText('Title, Russian')).toHaveValue('В поисках дропа, выпуск 04');
    expect(form.getByLabelText('Title, English')).toHaveValue('In Search of the Drop 04');
    expect(form.queryByRole('button', { name: 'Update page' })).not.toBeInTheDocument();

    await userEvent.type(form.getByLabelText('Picked from, tracks'), '480');
    await userEvent.type(form.getByLabelText('YouTube video'), 'https://youtu.be/Q4L8aXnnhno');
    await userEvent.click(form.getByRole('button', { name: 'Add to the page' }));
    await waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0]).toEqual({
      what: 'PUT /playlists/p1/episode',
      body: {
        number: 4,
        date: '2027-01-02',
        title_ru: 'В поисках дропа, выпуск 04',
        title_en: 'In Search of the Drop 04',
        picked_from: 480,
        youtube_url: 'https://youtu.be/Q4L8aXnnhno',
      },
    });
  });

  it('keeps a title the owner wrote when the number changes', async () => {
    serve(pageState());
    const form = await open(pageState());
    await userEvent.clear(form.getByLabelText('Title, English'));
    await userEvent.type(form.getByLabelText('Title, English'), 'New Year special');
    await userEvent.type(form.getByLabelText('Number'), '{Backspace}7');
    expect(form.getByLabelText('Title, Russian')).toHaveValue('В поисках дропа, выпуск 07');
    expect(form.getByLabelText('Title, English')).toHaveValue('New Year special');
  });

  it('refuses a link that is not a YouTube video', async () => {
    const calls = serve(pageState());
    const form = await open(pageState());
    await userEvent.type(form.getByLabelText('YouTube video'), 'https://vimeo.com/1');
    await userEvent.click(form.getByRole('button', { name: 'Add to the page' }));
    expect(await form.findByText('Paste a link to a YouTube video')).toBeInTheDocument();
    expect(calls).toHaveLength(0);
  });

  it('shows why the server refused', async () => {
    serve(pageState());
    server.use(
      http.put('http://localhost/playlists/p1/episode', () =>
        HttpResponse.json(
          { error_code: 'episode_number_taken', message: 'Episode 4 is another playlist.' },
          { status: 409 },
        ),
      ),
    );
    const form = await open(pageState());
    await userEvent.click(form.getByRole('button', { name: 'Add to the page' }));
    expect(await screen.findByText('Episode 4 is another playlist.')).toBeInTheDocument();
  });

  it('asks before removing an episode', async () => {
    const state = pageState({ episodes: [episode()] });
    const calls = serve(state);
    const form = await open(state);
    expect(form.getByLabelText('YouTube video')).toHaveValue(VIDEO);
    await userEvent.click(form.getByRole('button', { name: 'Remove from the page' }));
    expect(await screen.findByText(/drops this episode at the next update/)).toBeInTheDocument();
    expect(calls).toHaveLength(0);
    const question = within(screen.getByRole('dialog', { name: 'Remove from the page' }));
    await userEvent.click(question.getByRole('button', { name: 'Remove from the page' }));
    await waitFor(() => expect(calls[0]?.what).toBe('DELETE /playlists/p1/episode'));
  });

  it('previews and updates only what is saved', async () => {
    const state = pageState({ episodes: [episode()] });
    const calls = serve(state);
    const form = await open(state);
    expect(form.getByRole('button', { name: 'Update page' })).toBeEnabled();
    await userEvent.type(form.getByLabelText('Title, English'), '!');
    expect(form.getByRole('button', { name: 'Update page' })).toBeDisabled();
    expect(form.getByRole('button', { name: 'Preview' })).toBeDisabled();
    await userEvent.type(form.getByLabelText('Title, English'), '{Backspace}');
    await userEvent.click(form.getByRole('button', { name: 'Update page' }));
    expect(await screen.findByText('The page is updated.')).toBeInTheDocument();
    expect(calls.map((c) => c.what)).toEqual(['POST /admin/public-page/publish']);
  });

  it('opens the preview tab before asking the server', async () => {
    const state = pageState({ episodes: [episode()] });
    const calls = serve(state);
    const tab = { opener: {}, location: { href: '' }, close: vi.fn() };
    const openTab = vi.spyOn(window, 'open').mockImplementation(() => {
      expect(calls).toHaveLength(0);
      return tab as unknown as Window;
    });
    const form = await open(state);
    await userEvent.click(form.getByRole('button', { name: 'Preview' }));
    await waitFor(() => expect(tab.location.href).toBe('https://example.com/_preview/t/'));
    expect(openTab).toHaveBeenCalledWith('', '_blank');
    expect(tab.opener).toBeNull();
    expect(form.getByRole('link', { name: 'Open the preview' })).toBeInTheDocument();
  });

  it('lists what stops the update, including dead links only the server sees', async () => {
    const known = { code: 'episode_no_tracks', message: 'Episode 03: the playlist has no tracks.' };
    const state = pageState({ episodes: [episode()], problems: [known] });
    serve(state);
    server.use(
      http.post('http://localhost/admin/public-page/publish', () =>
        HttpResponse.json(
          {
            error_code: 'public_page_not_ready',
            message: 'The page is not ready to publish.',
            problems: [known, { code: 'link_dead', message: "Theme Red Shift doesn't open." }],
          },
          { status: 422 },
        ),
      ),
    );
    const form = await open(state);
    expect(form.getByText(known.message)).toBeInTheDocument();
    await userEvent.click(form.getByRole('button', { name: 'Update page' }));
    expect(await form.findByText("Theme Red Shift doesn't open.")).toBeInTheDocument();
    expect(form.getAllByText(known.message)).toHaveLength(1);
  });
});
