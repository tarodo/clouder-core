import { notifications } from '@mantine/notifications';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterEach, describe, expect, it } from 'vitest';
import { server } from '../../../../test/setup';
import type { PublicPageLine } from '../../lib/types';
import { LinesEditor } from '../LinesEditor';
import { Shell } from './fixtures';

const ACID: PublicPageLine = {
  kind: 'artist',
  id: 'a1',
  name: 'Acid Lab',
  en: 'Dark rollers.',
  ru: 'Тёмные роллеры.',
  edited: false,
  hidden: false,
};
const AGN7: PublicPageLine = {
  ...ACID,
  kind: 'label',
  id: 'l1',
  name: 'AGN7 Audio',
  en: 'Jungle.',
  ru: null,
};

function serveLines(lines: PublicPageLine[]) {
  const calls: { path: string; body: unknown }[] = [];
  server.use(
    http.get('http://localhost/admin/public-page/lines', () => HttpResponse.json({ items: lines })),
    http.put('http://localhost/admin/public-page/lines/:kind/:id', async ({ request, params }) => {
      const body = (await request.json()) as { ru?: string | null; hidden: boolean };
      calls.push({ path: new URL(request.url).pathname, body });
      const line = lines.find((l) => l.id === params.id)!;
      return HttpResponse.json({ ...line, ...body, edited: body.ru !== undefined && body.ru !== line.ru });
    }),
  );
  return calls;
}

async function openEditor() {
  render(<LinesEditor />, { wrapper: Shell });
  await userEvent.click(await screen.findByRole('button', { name: /Descriptions/ }));
  return screen.findByRole('group', { name: 'Acid Lab' });
}

afterEach(() => notifications.clean());

describe('LinesEditor', () => {
  it('stays closed and says how many there are', async () => {
    serveLines([ACID, AGN7]);
    render(<LinesEditor />, { wrapper: Shell });
    const control = await screen.findByRole('button', { name: /Descriptions/ });
    expect(control).toHaveTextContent('2');
    expect(control).toHaveAttribute('aria-expanded', 'false');
  });

  it('saves a corrected text', async () => {
    const calls = serveLines([ACID, AGN7]);
    const line = await openEditor();
    expect(within(line).getByText('Dark rollers.')).toBeInTheDocument();
    const save = within(line).getByRole('button', { name: 'Save' });
    expect(save).toBeDisabled();
    const text = within(line).getByRole('textbox');
    await userEvent.clear(text);
    await userEvent.type(text, 'Мрачные роллеры.');
    await userEvent.click(save);
    await waitFor(() =>
      expect(calls).toEqual([
        {
          path: '/admin/public-page/lines/artist/a1',
          body: { ru: 'Мрачные роллеры.', hidden: false },
        },
      ]),
    );
    expect(await within(line).findByText('Your text')).toBeInTheDocument();
    expect(save).toBeDisabled();
  });

  it('hides a line at once, keeping a text that is still being typed', async () => {
    const calls = serveLines([ACID]);
    const line = await openEditor();
    await userEvent.type(within(line).getByRole('textbox'), ' Ещё');
    await userEvent.click(within(line).getByRole('switch', { name: 'On the page' }));
    await waitFor(() =>
      expect(calls).toEqual([
        { path: '/admin/public-page/lines/artist/a1', body: { hidden: true } },
      ]),
    );
    await waitFor(() => expect(within(line).getByRole('switch')).not.toBeChecked());
    expect(within(line).getByRole('textbox')).toHaveValue('Тёмные роллеры. Ещё');
  });

  it('shows what was translated since the screen was opened', async () => {
    const lines = [{ ...ACID, ru: null as string | null }];
    serveLines(lines);
    render(<LinesEditor />, { wrapper: Shell });
    const control = await screen.findByRole('button', { name: /Descriptions/ });
    lines[0]!.ru = 'Тёмные роллеры.';
    await userEvent.click(control);
    await waitFor(() => expect(screen.getByRole('textbox')).toHaveValue('Тёмные роллеры.'));
  });

  it('marks what is not translated yet and shows a refusal', async () => {
    serveLines([ACID, AGN7]);
    await openEditor();
    const label = screen.getByRole('group', { name: 'AGN7 Audio' });
    expect(within(label).getByPlaceholderText('Not translated yet')).toHaveValue('');
    server.use(
      http.put('http://localhost/admin/public-page/lines/:kind/:id', () =>
        HttpResponse.json(
          { error_code: 'page_line_not_found', message: "The page doesn't show this description." },
          { status: 404 },
        ),
      ),
    );
    await userEvent.type(within(label).getByRole('textbox'), 'Джангл.');
    await userEvent.click(within(label).getByRole('button', { name: 'Save' }));
    expect(await screen.findByText("The page doesn't show this description.")).toBeInTheDocument();
    expect(within(label).getByRole('textbox')).toHaveValue('Джангл.');
  });

  it('is absent while there is nothing to describe', async () => {
    serveLines([]);
    const { container } = render(<LinesEditor />, { wrapper: Shell });
    await waitFor(() => expect(container.querySelector('[data-pending]')).toBeNull());
    expect(screen.queryByRole('button', { name: /Descriptions/ })).toBeNull();
  });
});
