import { describe, expect, it, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useParams } from 'react-router';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MantineProvider } from '@mantine/core';
import { http, HttpResponse } from 'msw';
import { server } from '../../../../test/setup';
import { tokenStore } from '../../../../auth/tokenStore';
import { testTheme } from '../../../../test/theme';
import { CurateBlockStart } from '../CurateBlockStart';

function Session() {
  const { bucketId } = useParams();
  return <div data-testid="session">{bucketId}</div>;
}

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <MemoryRouter initialEntries={[path]}>
      <QueryClientProvider client={qc}>
        <MantineProvider theme={testTheme}>
          <Routes>
            <Route path="/curate/:styleId/:blockId" element={<CurateBlockStart />} />
            <Route path="/curate/:styleId/:blockId/:bucketId" element={<Session />} />
            <Route path="/triage/:styleId/:id" element={<div data-testid="block-page" />} />
          </Routes>
        </MantineProvider>
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

const block = (buckets: { id: string; bucket_type: string; track_count: number }[]) => ({
  id: 'b1',
  style_id: 's1',
  style_name: 'House',
  name: 'W17',
  date_from: '2026-04-21',
  date_to: '2026-04-27',
  status: 'IN_PROGRESS',
  created_at: '2026-04-20T00:00:00Z',
  updated_at: '2026-04-20T00:00:00Z',
  finalized_at: null,
  buckets: buckets.map((b) => ({ ...b, inactive: false })),
});

beforeEach(() => tokenStore.set('TOK'));

describe('CurateBlockStart', () => {
  it('opens the first bucket worth curating (FAV before NEW)', async () => {
    server.use(
      http.get('http://localhost/triage/blocks/b1', () =>
        HttpResponse.json(
          block([
            { id: 'new', bucket_type: 'NEW', track_count: 5 },
            { id: 'fav', bucket_type: 'FAV', track_count: 2 },
          ]),
        ),
      ),
    );
    renderAt('/curate/s1/b1');
    expect(await screen.findByTestId('session')).toHaveTextContent('fav');
  });

  it('falls back to the block page when nothing is left to curate', async () => {
    server.use(
      http.get('http://localhost/triage/blocks/b1', () =>
        HttpResponse.json(block([{ id: 'new', bucket_type: 'NEW', track_count: 0 }])),
      ),
    );
    renderAt('/curate/s1/b1');
    expect(await screen.findByTestId('block-page')).toBeInTheDocument();
  });

  it('falls back to the block page when the block fails to load', async () => {
    server.use(
      http.get('http://localhost/triage/blocks/b1', () =>
        HttpResponse.json({ error_code: 'not_found', message: 'x' }, { status: 404 }),
      ),
    );
    renderAt('/curate/s1/b1');
    expect(await screen.findByTestId('block-page')).toBeInTheDocument();
  });
});
