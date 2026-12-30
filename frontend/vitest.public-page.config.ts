import { defineConfig } from 'vitest/config';

/**
 * The public page (src/collector/public_page) in a real browser: Node tests that drive
 * Playwright against scripts/preview_public_page.py, which serves it like production.
 *
 * Run with: pnpm test:public-page
 * Needs a local browser, so CI doesn't run it (as with test:browser).
 */
export default defineConfig({
  test: { include: ['public-page-tests/**/*.spec.ts'], testTimeout: 20_000, hookTimeout: 30_000 },
});
