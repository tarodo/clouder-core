import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MantineProvider } from '@mantine/core';
import { I18nextProvider } from 'react-i18next';
import { createMemoryRouter, RouterProvider, type RouteObject } from 'react-router';
import i18n from '../../i18n';
import { router } from '../router';

describe('/auth/premium-required route', () => {
  it('renders the Premium banner for a signed-in user (no auth-redirect loader)', async () => {
    const route = (router.routes as RouteObject[]).find((r) => r.path === '/auth/premium-required');
    expect(route).toBeDefined();
    expect(route?.loader).toBeUndefined();

    const mem = createMemoryRouter([{ ...route!, errorElement: undefined }], {
      initialEntries: ['/auth/premium-required'],
    });
    render(
      <I18nextProvider i18n={i18n}>
        <MantineProvider>
          <RouterProvider router={mem} />
        </MantineProvider>
      </I18nextProvider>,
    );
    expect(await screen.findByText('CLOUDER requires Spotify Premium.')).toBeInTheDocument();
  });
});
