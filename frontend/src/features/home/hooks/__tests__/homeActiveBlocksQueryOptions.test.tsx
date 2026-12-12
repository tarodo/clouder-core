import React from 'react';
import { describe, it, expect, beforeEach } from 'vitest';
import { renderHook, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query';
import { http, HttpResponse } from 'msw';
import { server } from '../../../../test/setup';
import { tokenStore } from '../../../../auth/tokenStore';
import { homeActiveBlocksQueryOptions } from '../homeActiveBlocksQueryOptions';

function wrap() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity } } });
  return ({ children }: { children: React.ReactNode }) => (
    <QueryClientProvider client={qc}>{children}</QueryClientProvider>
  );
}

describe('homeActiveBlocksQueryOptions', () => {
  beforeEach(() => tokenStore.set('TOK'));

  it('fetches IN_PROGRESS blocks of every style in one request', async () => {
    let capturedUrl = '';
    server.use(
      http.get('http://localhost/triage/blocks', ({ request }) => {
        capturedUrl = request.url;
        return HttpResponse.json({
          items: [
            {
              id: 'b1',
              style_id: 's1',
              style_name: 'House',
              name: '2026-W18',
              date_from: '2026-05-04',
              date_to: '2026-05-10',
              status: 'IN_PROGRESS',
              created_at: '2026-05-04T00:00:00Z',
              updated_at: '2026-05-05T00:00:00Z',
              finalized_at: null,
              track_count: 42,
            },
          ],
          total: 1,
          limit: 200,
          offset: 0,
        });
      }),
    );
    const { result } = renderHook(() => useQuery(homeActiveBlocksQueryOptions()), { wrapper: wrap() });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(capturedUrl).toContain('status=IN_PROGRESS');
    expect(capturedUrl).toContain('limit=200');
    expect(result.current.data?.[0]?.id).toBe('b1');
  });
});
