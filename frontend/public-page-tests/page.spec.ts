import { spawn, type ChildProcess } from 'node:child_process';
import { existsSync, mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { chromium, type Browser, type BrowserContextOptions, type Page } from 'playwright';
import { afterAll, afterEach, beforeAll, expect, test } from 'vitest';

const PORT = 4179;
const URL = `http://localhost:${PORT}`;
const ROOT = path.resolve(__dirname, '../..');
const PHONE = { width: 390, height: 844 };
const DESKTOP = { width: 1280, height: 860 };

let server: ChildProcess;
let browser: Browser;

beforeAll(async () => {
  const venv = path.join(ROOT, '.venv/bin/python');
  const out = path.join(mkdtempSync(path.join(tmpdir(), 'public-page-')), 'site');
  server = spawn(
    process.env.PYTHON ?? (existsSync(venv) ? venv : 'python3'),
    ['scripts/preview_public_page.py', out, '--serve', String(PORT)],
    { cwd: ROOT, env: { ...process.env, PYTHONPATH: 'src' }, stdio: ['ignore', 'pipe', 'inherit'] },
  );
  await new Promise<void>((resolve, reject) => {
    server.stdout?.once('data', () => resolve());
    server.once('exit', () => reject(new Error('the preview server did not start')));
  });
  browser = await chromium.launch();
});

afterAll(async () => {
  await browser?.close();
  server?.kill();
});

afterEach(async () => {
  await Promise.all(browser.contexts().map((c) => c.close()));
});

/** Opens a page; YouTube is answered by a stub, other sites are refused and recorded. */
async function open(at = '/', options: BrowserContextOptions = {}, prepare?: (p: Page) => unknown) {
  const context = await browser.newContext({ viewport: PHONE, locale: 'en-US', ...options });
  const page = await context.newPage();
  const outside: string[] = [];
  const problems: string[] = [];
  page.on('pageerror', (e) => problems.push(e.message));
  page.on('console', (m) => m.type() === 'error' && problems.push(m.text()));
  await context.route(
    (url) => url.origin !== URL,
    (route) => {
      outside.push(route.request().url());
      return route.fulfill({ contentType: 'text/html', body: '<p>player</p>' });
    },
  );
  await prepare?.(page);
  await page.goto(URL + at);
  return { page, outside, problems };
}

const row = (page: Page, title: string) => page.locator('.tr:visible', { hasText: title });

test.each([
  ['phone', PHONE],
  ['small phone', { width: 320, height: 568 }],
  ['desktop', DESKTOP],
])('%s: nothing sticks out sideways', async (_name, viewport) => {
  for (const at of ['/', '/2', '/nope']) {
    const { page, problems } = await open(at, { viewport });
    const [content, window] = await page.evaluate(() => [
      document.documentElement.scrollWidth,
      innerWidth,
    ]);
    expect(content).toBeLessThanOrEqual(window);
    if (at !== '/nope') expect(problems).toEqual([]);
  }
});

test('letters over the record take the sleeve colour', async () => {
  const { page } = await open('/', { viewport: DESKTOP });
  await page.evaluate(() => document.fonts.ready);
  const colours = await page.evaluate(() =>
    [...document.querySelectorAll('.sl')].map((sleeve) => {
      const [name, copy] = [...sleeve.querySelectorAll('.poster')] as [Element, Element];
      const box = (e: Element) => e.getBoundingClientRect();
      return {
        aligned: box(name).x === box(copy).x && box(name).y === box(copy).y,
        copy: getComputedStyle(copy).color,
        sleeve: getComputedStyle(sleeve).backgroundColor,
        name: getComputedStyle(name).color,
        clip: getComputedStyle(copy.parentElement!).clipPath.startsWith('circle('),
      };
    }),
  );
  expect(colours).toHaveLength(3);
  for (const c of colours) {
    expect(c).toMatchObject({ aligned: true, clip: true, copy: c.sleeve, name: 'rgb(12, 12, 12)' });
  }
});

test('nothing leaves the site before a tap, and a tap plays the track', async () => {
  const { page, outside, problems } = await open();
  await page.locator('#q').focus();
  await page.mouse.wheel(0, 3000);
  await page.waitForLoadState('networkidle');
  expect(outside).toEqual([]);

  await row(page, 'Smack Dawn').click();
  const frame = page.locator('#vid iframe');
  const src = await frame.getAttribute('src');
  expect(src).toContain('https://www.youtube-nocookie.com/embed/7exFnArtXHM?');
  expect(src).toContain('start=40');
  const box = (await frame.boundingBox())!;
  expect(box.width).toBeGreaterThanOrEqual(200);
  expect(box.height).toBeGreaterThanOrEqual(200);
  expect(await page.locator('#ps').getAttribute('href')).toBe(
    'https://open.spotify.com/track/1S2gjE68tjjLB19lz5BcSB',
  );
  expect(await page.locator('#py').getAttribute('href')).toBe(
    'https://music.youtube.com/watch?v=7exFnArtXHM',
  );
  expect(outside).toHaveLength(1);
  expect(problems).toEqual([]);

  await page.getByRole('button', { name: 'Close the player' }).click();
  expect(await page.locator('#player').isVisible()).toBe(false);
  expect(await page.locator('iframe').count()).toBe(0);
});

test('the tapped row stays visible above the player', async () => {
  const { page } = await open();
  await page.getByRole('button', { name: 'Show all 20' }).click();
  await row(page, 'The Second').click();
  const tapped = (await row(page, 'The Second').boundingBox())!;
  const player = (await page.locator('#player').boundingBox())!;
  const find = (await page.locator('.find').boundingBox())!;
  expect(tapped.y).toBeGreaterThanOrEqual(find.y + find.height);
  expect(tapped.y + tapped.height).toBeLessThanOrEqual(player.y);
});

test('the episode opens on YouTube, not here', async () => {
  const { page } = await open();
  const cover = page.getByRole('link', { name: 'Watch on YouTube' });
  expect(await cover.locator('.play').innerText()).toBe('Watch on YouTube');
  const [tab] = await Promise.all([page.waitForEvent('popup'), cover.click()]);
  expect(tab.url()).toBe('https://www.youtube.com/watch?v=Q4L8aXnnhno');
  expect(page.url()).toBe(`${URL}/`);
  expect(await page.locator('iframe').count()).toBe(0);
});

test('one track at a time', async () => {
  const { page } = await open();
  await row(page, 'Vostok').click();
  await row(page, 'Smack Dawn').click();
  expect(await page.locator('iframe').count()).toBe(1);
  expect(await page.locator('#pt').innerText()).toBe('Smack Dawn');
});

test('search finds words in any order, without accents, in every episode', async () => {
  const { page } = await open();
  const titles = async (query: string) => {
    await page.locator('#q').fill(query);
    await page.waitForLoadState('networkidle');
    return page.locator('#found .tr b').allTextContents();
  };
  expect(await titles('zeta fortune')).toEqual(['Zeta Ceti']);
  expect(await titles('nkz get')).toEqual(['Get Down.']);
  expect(await titles('trac')).toEqual(['Saturday Vibes', 'Saturday Vibes']);
  expect(await titles('senor bloodphase')).toEqual([`Señor </script> & "Friends"`]);
  expect(await page.locator('#found em').innerText()).toBe('Episode 02');
  expect(await titles('zzz')).toEqual([]);
  expect(await page.getByText('No such track in the episodes.').isVisible()).toBe(true);
  expect(await titles('')).toEqual([]);
  expect(await page.locator('#list .tr:visible').count()).toBe(6);
});

test('tracks carry their number, and a number finds them', async () => {
  const numbered = (page: Page, list: string) =>
    page.locator(`${list} .tr`).evaluateAll((rows) =>
      rows.map((r) => `${r.querySelector('.no')?.textContent} ${r.querySelector('b')?.textContent}`),
    );
  const { page } = await open();
  const all = await numbered(page, '#list');
  expect(all).toHaveLength(20);
  expect([all[0], all[19]]).toEqual(['1 Vostok', '20 The Second']);

  const find = async (query: string) => {
    await page.locator('#q').fill(query);
    await page.waitForLoadState('networkidle');
    return numbered(page, '#found');
  };
  expect(await find('20')).toEqual(['20 The Second']);
  expect(await find('№ 07')).toEqual(['7 Souvenirs from Earth']);
  expect(await find('2')).toEqual(['2 Smack Dawn', '2 Bushido']);
  expect(await find('zeta')).toEqual(['8 Zeta Ceti']);
  expect(await find('99')).toEqual([]);

  // On an episode's own page its track comes before the same number elsewhere.
  const second = await open('/2');
  await second.page.locator('#q').fill('2');
  await second.page.waitForLoadState('networkidle');
  expect(await numbered(second.page, '#found')).toEqual(['2 Bushido', '2 Smack Dawn']);
});

test('titles line up whether or not a track can play', async () => {
  const { page } = await open('/2');
  const lefts = await page
    .locator('#list .tr .tx')
    .evaluateAll((texts) => texts.map((t) => Math.round(t.getBoundingClientRect().x)));
  expect(lefts).toHaveLength(3);
  expect(new Set(lefts).size).toBe(1);
});

test('a found track plays; one without a video only links', async () => {
  const { page } = await open();
  await page.locator('#q').fill('bushido');
  await row(page, 'Bushido').waitFor();
  expect(await row(page, 'Bushido').locator('button').count()).toBe(0);
  expect(await row(page, 'Bushido').getByRole('link').getAttribute('href')).toContain('sample2');
  await page.locator('#q').fill('winslow');
  await row(page, 'Saturday Vibes').first().click();
  expect(await page.locator('#vid iframe').count()).toBe(1);
  expect(await row(page, 'Saturday Vibes').first().getAttribute('class')).toContain('on');
});

test('search still covers this episode when the file with the others fails', async () => {
  const { page } = await open('/', {}, (p) => p.route('**/tracks.*.json', (r) => r.abort()));
  await page.locator('#q').fill('zeta');
  expect(await page.locator('#found .tr b').allTextContents()).toEqual(['Zeta Ceti']);
});

test('the language follows the browser and the switch is remembered', async () => {
  const heading = (page: Page) => page.locator('.ep h2').innerText();
  const ru = await open('/', { locale: 'ru-RU' });
  expect(await heading(ru.page)).toBe('В поисках дропа, выпуск 03');
  expect(await ru.page.title()).toBe('CLOUDER: Лучший DnB недели');
  expect(await ru.page.locator('#q').getAttribute('placeholder')).toBe('Название, артист или номер');
  const uk = await open('/', { locale: 'uk-UA' });
  expect(await heading(uk.page)).toBe('In Search of the Drop 03');

  await ru.page.locator('#lng').click();
  expect(await heading(ru.page)).toBe('In Search of the Drop 03');
  await ru.page.reload();
  expect(await heading(ru.page)).toBe('In Search of the Drop 03');
  expect(await ru.page.locator('#q').getAttribute('placeholder')).toBe('Title, artist or number');
});

test('a browser that blocks storage still switches the language', async () => {
  const { page, problems } = await open('/', { locale: 'ru-RU' }, (p) =>
    p.addInitScript(() => {
      Object.defineProperty(window, 'localStorage', {
        get() {
          throw new DOMException('denied', 'SecurityError');
        },
      });
    }),
  );
  expect(await page.locator('.ep h2').innerText()).toContain('выпуск 03');
  await page.locator('#lng').click();
  expect(await page.locator('.ep h2').innerText()).toBe('In Search of the Drop 03');
  await row(page, 'Vostok').click();
  expect(await page.locator('#vid iframe').count()).toBe(1);
  expect(problems).toEqual([]);
});

test('without JavaScript: English, every track, every link', async () => {
  const { page } = await open('/', { javaScriptEnabled: false, locale: 'ru-RU' });
  expect(await page.locator('.ep h2').innerText()).toBe('In Search of the Drop 03');
  expect(await page.locator('.tr:visible').count()).toBe(20);
  expect(await page.locator('.tr .ln a:visible').count()).toBe(40);
  expect(await page.locator('#q').isVisible()).toBe(false);
  expect(await page.locator('#lng').isVisible()).toBe(false);
  const [content, window] = [await page.locator('html').evaluate((e) => e.scrollWidth), 390];
  expect(content).toBeLessThanOrEqual(window);
});

test('an episode address and the 404 page', async () => {
  const { page } = await open('/2');
  expect(await page.locator('.ep h2').innerText()).toBe('In Search of the Drop 02');
  expect(await page.locator('.old h2').innerText()).toBe('Other episodes');
  await page.locator('.card').first().click();
  await page.waitForURL(`${URL}/3`);
  await page.locator('.brand').click();
  await page.waitForURL(`${URL}/`);
  const lost = await open('/nope', { locale: 'ru-RU' });
  expect(await lost.page.locator('h1').innerText()).toBe('Такой страницы нет');
});
