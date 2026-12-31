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
  context.setDefaultTimeout(5_000); // a missing element fails here, by name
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

  // The button of its notes makes the player taller: still visible.
  await more(page).waitFor();
  const [after, taller] = [
    (await row(page, 'The Second').boundingBox())!,
    (await page.locator('#player').boundingBox())!,
  ];
  expect(after.y + after.height).toBeLessThanOrEqual(taller.y);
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

const more = (page: Page) => page.getByRole('button', { name: 'About the track' });
const about = (page: Page) => page.locator('#about');

test('about the track: opens above the player and closes three ways', async () => {
  const { page, problems } = await open();
  expect(await more(page).isVisible()).toBe(false);
  await row(page, 'Hammerhead').click();
  await more(page).waitFor();
  expect(await about(page).isVisible()).toBe(false); // an extra: nothing opens by itself
  await more(page).click();
  expect(await more(page).getAttribute('aria-expanded')).toBe('true');
  expect(await page.locator('#lines p').allInnerTexts()).toEqual([
    'Acid Lab · Dark rollers from Germany.',
    'AGN7 Audio · Michigan-based label championing dystopian drumfunk and jungle.',
  ]);
  expect(await page.locator('#alike h3').innerText()).toBe('Sounds like Hammerhead');
  expect(await page.locator('#why').innerText()).toBe(
    'CLOUDER compared the sound of 37,000 DnB tracks',
  );
  await page.keyboard.press('Escape');
  expect(await about(page).isVisible()).toBe(false);
  expect(await page.locator('#player').isVisible()).toBe(true);
  await more(page).click();
  await more(page).click();
  expect(await about(page).isVisible()).toBe(false);
  await more(page).click();
  await page.getByRole('button', { name: 'Close the player' }).click();
  expect(await about(page).isVisible()).toBe(false);
  await row(page, 'Hammerhead').click();
  await more(page).waitFor();
  expect(await about(page).isVisible()).toBe(false); // a new visit starts closed
  expect(problems).toEqual([]);
});

test('similar tracks play in turn while the notes stay', async () => {
  const { page } = await open();
  await row(page, 'Hammerhead').click();
  await more(page).click();
  const similar = page.locator('#similar .tr');
  expect(await similar.locator('b').allInnerTexts()).toEqual([
    'A.T.M',
    'Soteria',
    'Nadir',
    'Street Urchin',
    'Just A Noise',
  ]);
  const seen: string[] = [];
  for (let i = 0; i < 5; i++) {
    await similar.nth(i).locator('button').click();
    seen.push(new globalThis.URL((await page.locator('#vid iframe').getAttribute('src'))!).pathname);
    expect(await similar.nth(i).getAttribute('class')).toContain('on');
    expect(await page.locator('#alike h3').innerText()).toBe('Sounds like Hammerhead');
  }
  expect(seen).toEqual([1, 2, 3, 4, 5].map((n) => `/embed/simvideo00${n}`));
  expect(await page.locator('#pt').innerText()).toBe('Just A Noise');
  expect(await page.locator('#ps').getAttribute('href')).toContain('simsp5');
  expect(await about(page).isVisible()).toBe(true);
  expect(await more(page).isVisible()).toBe(true);
  await similar.nth(2).locator('button').click();
  expect(await page.locator('#ps').isVisible()).toBe(false); // not on Spotify
});

test('notes follow the track, also one found in another episode', async () => {
  const { page } = await open('/', { viewport: DESKTOP });
  await row(page, 'Hammerhead').click();
  await more(page).click();
  // The list goes on above the open panel: scroll the next track there.
  await row(page, 'Vostok').evaluate((e) => scrollBy(0, e.getBoundingClientRect().top - 110));
  await row(page, 'Vostok').locator('button').click(); // has none
  await page.waitForLoadState('networkidle');
  expect(await more(page).isVisible()).toBe(false);
  expect(await about(page).isVisible()).toBe(false);

  await page.locator('#q').fill('winslow');
  await page.locator('#found em', { hasText: 'Episode 02' }).waitFor();
  await page.locator('#found .tr', { hasText: 'Episode 02' }).locator('button').click();
  await more(page).click();
  expect(await page.locator('#lines p').allInnerTexts()).toEqual([
    '</b> & "Friends" · Line </script>.',
  ]);
  expect(await page.locator('#alike').isVisible()).toBe(false);
  await page.locator('#found .tr', { hasText: 'Episode 01' }).locator('button').click();
  await page.waitForLoadState('networkidle');
  expect(await more(page).isVisible()).toBe(false);
});

test('the last tapped track wins, however slow the notes are', async () => {
  const { page } = await open('/', {}, (p) =>
    p.route('**/notes-3.*.json', async (r) => {
      await new Promise((done) => setTimeout(done, 400));
      return r.continue();
    }),
  );
  await row(page, 'Hammerhead').click();
  await row(page, 'Vostok').click();
  await page.waitForTimeout(700);
  expect(await page.locator('#pt').innerText()).toBe('Vostok');
  expect(await more(page).isVisible()).toBe(false);
});

/** Holds the notes of *episode* back until the returned function is called. */
async function holdNotes(page: Page, episode: number) {
  let release = () => {};
  const held = new Promise<void>((done) => (release = done));
  await page.route(`**/notes-${episode}.*.json`, async (r) => {
    await held;
    return r.continue();
  });
  return release;
}

test('notes that come late leave a visitor who scrolled on where they are', async () => {
  let release = () => {};
  const { page } = await open('/', {}, async (p) => {
    release = await holdNotes(p, 3);
  });
  await page.getByRole('button', { name: 'Show all 20' }).click();
  await row(page, 'Hammerhead').click();
  const at = await page.evaluate(() => {
    scrollBy(0, 500);
    return scrollY;
  });
  release();
  await more(page).waitFor();
  expect(await page.evaluate(() => scrollY)).toBe(at);
});

test('while notes of another episode load, the previous ones are gone', async () => {
  let release = () => {};
  const { page } = await open('/', {}, async (p) => {
    release = await holdNotes(p, 2);
  });
  await row(page, 'Hammerhead').click();
  await more(page).click();
  await more(page).click(); // the list is free again
  await page.locator('#q').fill('winslow');
  await page.locator('#found em', { hasText: 'Episode 02' }).waitFor();
  await page.locator('#found .tr', { hasText: 'Episode 02' }).locator('button').click();
  expect(await more(page).isVisible()).toBe(false);
  expect(await about(page).isVisible()).toBe(false);
  release();
  await more(page).click();
  expect(await page.locator('#lines p').count()).toBe(1);
});

test('without the notes file tracks play, and the next tap tries again', async () => {
  let broken = true;
  const { page } = await open('/', {}, (p) =>
    p.route('**/notes-3.*.json', (r) => (broken ? r.abort() : r.continue())),
  );
  await row(page, 'Hammerhead').click();
  await page.waitForLoadState('networkidle');
  expect(await page.locator('#vid iframe').count()).toBe(1);
  expect(await more(page).isVisible()).toBe(false);
  broken = false;
  await row(page, 'Hammerhead').click();
  await more(page).waitFor();
});

test.each([
  ['small phone', { width: 320, height: 568 }],
  ['phone', PHONE],
  ['desktop', DESKTOP],
])('%s: long notes fit between the top of the screen and the player', async (_name, viewport) => {
  const { page } = await open('/', { viewport });
  await page.getByRole('button', { name: 'Show all 20' }).click();
  await row(page, 'From The Ashes').click();
  await more(page).click();
  const panel = (await about(page).boundingBox())!;
  const player = (await page.locator('#player').boundingBox())!;
  expect(panel.y).toBeGreaterThanOrEqual(0);
  expect(Math.round(panel.y + panel.height)).toBeLessThanOrEqual(Math.round(player.y) + 1);
  expect(Math.round(player.y + player.height)).toBe(viewport.height);
  const inside = await about(page).evaluate((e) => [e.scrollWidth, e.clientWidth]);
  expect(inside[0]).toBeLessThanOrEqual(inside[1]!);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
    viewport.width,
  );
  // The last of them can be reached and played.
  await page.locator('#similar .tr').last().locator('button').click();
  expect(await page.locator('#vid iframe').getAttribute('src')).toContain('longvideo03');
});

test('the language switch works inside the notes', async () => {
  const { page } = await open('/', { locale: 'ru-RU' });
  await row(page, 'Hammerhead').click();
  await page.getByRole('button', { name: 'О треке' }).click();
  expect(await page.locator('#lines p').first().innerText()).toBe(
    'Acid Lab · Тёмные роллеры из Германии.',
  );
  expect(await page.locator('#alike h3').innerText()).toBe('Похожи по звуку на Hammerhead');
  expect(await page.locator('#why').innerText()).toMatch(
    /^CLOUDER сравнил звук 37\s000 DnB-треков$/,
  );
  await page.evaluate(() => document.getElementById('lng')!.click());
  expect(await page.locator('#lines p').first().innerText()).toBe(
    'Acid Lab · Dark rollers from Germany.',
  );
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
