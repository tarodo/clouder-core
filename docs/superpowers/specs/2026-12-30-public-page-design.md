# Public page: design

Date: 2026-12-30. Status: approved by the owner 2026-12-30.
Mockup (look approved by the owner 2026-12-30): `2026-12-30-public-page-mockup.html`.

Items marked **(call)** are the author's decisions, not the owner's words. The
owner can overturn any of them.

## Intent

The owner curates DnB playlists and publishes a weekly video, "В поисках дропа"
("In Search of the Drop"). One episode is one long YouTube video plus about 15
Shorts and 15 Reels, most of them about a single track. TikTok is next. Today
every description repeats a stack of links, Instagram and TikTok allow roughly
one clickable link in the profile, and not every viewer uses the same music
service.

Goal: one good-looking page at one permanent address. A viewer who comes from any
video can follow a weekly playlist, watch the episode, and find the track they
just heard, try it on the spot and open it in their own service.

It works when a viewer of a month-old short still finds that track, and when the
owner's weekly work is "paste one link, press one button".

## Goals

- One static public page, plus a permanent address per episode (`/3`).
- Three theme playlists (masters) in the first row: Red Shift, Cloud Drift, Deep
  Mist, each with Spotify and YouTube Music buttons.
- The current episode: cover that plays the YouTube video in place, the episode
  playlist in both services, its tracklist.
- Track search across all episodes.
- Free listening on the page through the YouTube player, with direct links to the
  same track in Spotify and YouTube Music.
- Social profiles as one row of logos.
- Russian and English.
- The owner edits and publishes everything from CLOUDER.

## Non-goals

- No master playlist for episodes. The owner dropped it: episode tracks also go
  into the themes, and each episode has its own playlist.
- No per-episode Instagram or TikTok links. The video lives on YouTube only
  (owner); other networks are profile logos.
- No pages for other CLOUDER users **(call)**. Tables carry `user_id` as
  everywhere else, but only an admin can use the feature and there is one site.
  The admin who first saves the settings owns it; any other admin gets 403, so a
  second admin can't overwrite the page.
- No visit or click tracking in the first version **(call)**. CloudFront request
  counts exist anyway. Adding it later doesn't change the page's structure.
- No page rebuild on a schedule or on playlist changes. The owner presses the
  button.
- No comments, sign-up, or e-mail capture.

## Anti-goals

- The page must not depend on the database, API or any Lambda at view time. A
  viral short must not slow down the owner's work.
- A failed update must not leave a broken or half-updated page online.
- No link on the page may lead to an empty or private playlist.
- The weekly routine must not require copying a tracklist or links by hand.

## Approaches considered

1. **Static files built on demand by CLOUDER** (chosen by the owner). A button in
   CLOUDER reads the database once, renders HTML and puts it on S3 behind
   CloudFront. Fast, survives spikes, works while the backend is down, link
   previews work. Cost: edits appear after the button, not by themselves.
2. **A public route in the existing SPA**, reading an open API. Edits are live, but
   visitors download a heavier app, spikes land on the single `db.t4g.small`, and
   link previews need separate work.
3. **A hand-kept site in `clouder-social`.** Fastest to build, but tracklists and
   links are copied every week, which is the routine this removes.

## The page

The mockup is the reference for layout, type, colours, spacing and behaviour on
phone and desktop. Order from top to bottom:

1. **Header.** Avatar, "CLOUDER", logos (YouTube, Instagram, TikTok, Telegram),
   tagline, language switch. A logo without a URL is not shown.
2. **Themes.** Three record sleeves. On a phone the row scrolls sideways with the
   next sleeve peeking in; on a desktop all three are visible. Where the theme name
   overlaps the record, the letters take the sleeve colour (owner). This must hold
   for any name, not just "Cloud Drift".
3. **Current episode.** Cover with a play button. A tap replaces the cover with
   the YouTube player. Below: title, "20 tracks out of 500, December 26",
   playlist buttons.
4. **Find a track from the video.** Search field, then the tracklist: six rows and
   "Show all N". Search matches title and artist, case-insensitive substring, over
   all episodes. A result from another episode carries its episode label. No match
   shows: "Такого трека в выпусках нет. Попробуй имя артиста."
5. **Past episodes.** Cover, name, track count, date. Each links to its own
   address. The section is hidden while there is only one episode.

### Player

- A tap on a track opens a panel at the bottom of the screen: YouTube player,
  title, artist, "Spotify" and "YT Music" buttons, close button. The owner approved
  its size on a phone.
- YouTube requires a player of at least 200x200 px and forbids hiding it, so audio
  only is not an option.
- Playback starts at 0:40 to skip the intro **(owner saw it and agreed)**. A track
  shorter than 90 s starts at 0:00 **(call)**.
- One player at a time: starting a track stops the episode video and vice versa.
- "Spotify" opens `open.spotify.com/track/<spotify_id>`, "YT Music" opens
  `music.youtube.com/watch?v=<video id>`. A missing id hides its button. A track
  without a video id has no play control; its row still shows the links it has.
- If YouTube refuses to play a track (region, removed), its own message shows in
  the player and the two buttons still work. No extra handling **(call)**.
- Nothing from YouTube loads before a tap **(call)**: faster, and no third-party
  cookies for people who only follow a link. Prefer `youtube-nocookie.com`; the
  check below used `www.youtube.com`, so verify it plays the same tracks.

Checked 2026-12-30 from the owner's network, desktop, signed out: all 20 tracks of
episode 03 play in an embedded YouTube player. Phones and other countries were not
checked.

### Languages

- Both languages are in the same HTML **(call)**. The first visit picks Russian
  when the browser's preferred language is Russian (`ru`, `ru-*`), otherwise
  English (owner). The switch is remembered in `localStorage`.
- Without JavaScript the page is English, with the full tracklist and all links.
- Link-preview text is English, because a preview has one language and Reels
  viewers are the ones outside Russian.

### Addresses

The page sits at the root of its own domain (`cloudermusic.com`,
with no path). The CLOUDER app stays on its current address.

- `/` shows the episode with the highest number.
- `/3` shows episode 3 in the same layout. "Past episodes" becomes "Other
  episodes" ("Другие выпуски") there and lists the rest, newest first **(call)**.
- `/3` works from the first publish and never changes, so it can be used in a video
  description. An unknown address shows a short 404 page that links to `/`.
- `/` has its own preview (title "CLOUDER: the best DnB of the week", newest cover);
  `/3` uses the episode title and cover.

## What the owner does

### Once: page settings

New admin page `/admin/public-page` with: avatar, tagline RU/EN, four social URLs,
and three theme slots. A slot has a master playlist (picked from masters), a short
name for the sleeve, a colour, and a description RU/EN. An empty slot is not shown.

Starting content, approved by the owner:

| Slot | Colour | RU | EN |
|---|---|---|---|
| Red Shift | `#ff4527` | Нейрофанк, jump up и dancefloor. Дропы, после которых перематываешь трек назад. | Neurofunk, jump up and dancefloor. Drops that make me rewind the track. |
| Cloud Drift | `#7fd0ff` | Тёплый liquid с соулом, джазом и лёгкой грустью. С него я бы начал сет на закате. | Warm liquid with soul, jazz and a little melancholy. Where my sunset set would start. |
| Deep Mist | `#8fb8a2` | Тёмный минимал и гипнотичные роллеры. Для ночной дороги и наушников. | Dark minimal and hypnotic rollers. For late-night drives and headphones. |

Tagline: "Лучший DnB недели" / "The best DnB of the week".

The owner changes the avatar on this page (owner, 2026-12-30). The browser crops
and shrinks the picked image to a 192 px JPEG and it is stored in the settings
**(call)**, so there is no separate upload. Until one is picked the page shows the
portrait from the approved mockup, which ships with the page template. (The
committed mockup shows a plain circle instead.)

### Every week: an episode

On a playlist's page, visible to admins only:

```
[x] This is an episode     Number [ 4 ]   Date [ 2027-01-02 ]
Title RU     [ В поисках дропа, выпуск 04 ]
Title EN     [ In Search of the Drop 04   ]
Picked from  [ 480 ] tracks
YouTube      [ link ]
[Save]   [Preview]   [Update page]
```

- Number defaults to the highest plus one, date to today, titles to the pattern
  above with a two-digit number. "Picked from" is optional; without it the line
  reads "20 tracks, December 26".
- The cover comes from the YouTube video. No separate upload.
- "Preview" opens the real page at a private temporary address. "Update page"
  publishes it. Both also exist on `/admin/public-page`, with the last update time
  and a note when something was saved after it.
- A master can't be an episode, and an episode can't be made a master.
- Unmarking an episode, or deleting its playlist, removes it from the page at the
  next update. The UI says so before it happens.

### Checks before publishing

Publishing stops, changes nothing and lists every problem when:

- there is no episode;
- an episode has no YouTube link or no tracks;
- an episode or a filled theme slot is not published to at least one service;
- a linked playlist of a theme or of the newest episode is gone: the service's
  open oEmbed address, which needs no login, answers 404 **(call)**. A timeout or
  any other error is a warning, so an outage at Spotify doesn't block an update.

`playlists.is_public` is not checked: CLOUDER publishes every playlist as public
and has no control for the flag, so old rows may hold a meaningless `false`.
Checked 2026-12-30: oEmbed gives 200 for the owner's playlists and 404 for a
made-up id on both services. What it gives for a private playlist is unverified.

It warns but continues when a playlist has unpublished changes
(`needs_republish`, `ytmusic_needs_republish`) or when tracks lack a Spotify or
YouTube match, naming them. The preview shows the same messages.

## How it is built

### Data (one migration)

- `public_pages`: `user_id` primary key and FK to `users`, `settings` JSONB,
  `updated_at`, `last_published_at`.
- `playlist_episodes`: `playlist_id` primary key and FK to `playlists` (cascade),
  `user_id` FK to `users`, `number`, `episode_date`, `title_ru`, `title_en`,
  `picked_from` (nullable), `youtube_video_id` (nullable until filled),
  `created_at`, `updated_at`. Unique `(user_id, number)`, `number > 0`.
  Deleting a playlist in CLOUDER only sets `deleted_at`, so `soft_delete` must also
  delete the episode row; otherwise its number stays taken.

Every foreign key is single-column: `user_deletion.py` and `user_export.py` walk
the catalog and refuse anything else. With `user_id` on both tables they need no
code change.

### API

In the curation Lambda, admin only (403 `admin_required`, as elsewhere):

| Route | Does |
|---|---|
| `GET /admin/public-page` | Settings, episodes, next number, page URL, last update, "changed since" flag, problems and warnings |
| `PUT /admin/public-page` | Saves settings |
| `POST /admin/public-page/preview` | Builds to a temporary address, returns its URL |
| `POST /admin/public-page/publish` | Checks, builds, publishes, returns the URL |
| `PUT /playlists/{id}/episode` | Marks or edits an episode |
| `DELETE /playlists/{id}/episode` | Unmarks it |

The playlist page finds its episode in that list, so `GET /playlists/{id}` doesn't
change. Each route needs the usual three places: `_ROUTE_TABLE`, `scripts/generate_openapi.py`, and a route list in
`infra/`.

### Building the page

- A module in `src/collector/curation/` with two parts: one collects the page data
  from the repositories, the other is a pure function from that data to files. The
  second is where most tests go.
- Templates, CSS, JS, fonts and the avatar live in the package and ship in the
  Lambda zip. No frontend framework: the page is plain HTML with one small script
  **(call)**. Fonts are self-hosted (Geist, Fira Sans Extra Condensed; both OFL).
- Track order is the playlist order. A title includes the mix name unless it is
  "Original Mix". Ids come from `clouder_tracks.spotify_id` and the matched
  `ytmusic` row of `vendor_track_map` (`fetch_ytmusic_status`).
- Every name from the catalogue is HTML-escaped, and JSON inside a script is
  escaped too.
- The search data for all episodes is a separate file, loaded when the search field
  gets focus, so the page doesn't grow with every episode.
- Covers are copied from YouTube at every publish (largest available size, falling
  back to smaller ones), so a cover replaced on YouTube reaches the page. If a cover
  can't be fetched, publishing stops with a clear message.
- After the page's code changes in a deploy, the site changes only when the owner
  presses "Update page". `docs/ops/deploy.md` says so.

### Publishing safely

CSS, JS, search data and covers have content-based names and are written first,
then the episode pages, then `/` last. A failure at any point leaves the old `/`
working. Pages of removed episodes are deleted after that, then CloudFront is
invalidated. Old assets stay; they are small. Two presses at once are harmless: the
last one wins.

The build must fit in the curation Lambda's 30 s and API Gateway's ~29 s. Tracks
for all episodes are read in one query, not one per episode.

Previews go under a random prefix in the same bucket, are marked `noindex`, and are
removed by an S3 lifecycle rule after a day.

### Hosting

- A separate private bucket and a separate CloudFront distribution. The app's
  distribution rewrites unknown paths to the SPA and routes many prefixes to the
  API, so sharing it would tangle both.
- A small CloudFront function maps `/3` to its file and `www` to the bare domain.
- Security headers with an enforced CSP: own files only, plus YouTube frames.
  `Referrer-Policy: strict-origin-when-cross-origin`; without a referrer YouTube
  refuses to play.
- The curation role gets read/write on this bucket and invalidation on this
  distribution only.
- The domain is a Terraform variable, empty by default. While it is empty the page
  works on the `*.cloudfront.net` address, so everything can be finished before the
  purchase. With a value, Terraform adds the certificate (us-east-1, where the
  stack already is), DNS records and TLS 1.2 minimum.
- The deploy role has no `acm:*` or `route53:*` today and can't change its own
  policy. `infra/bootstrap/deploy-role-policy.json` gains the certificate and
  record actions, not domain registration, and the owner applies it once by hand
  (`infra/bootstrap/README.md`). `tests/unit/test_deploy_role_policy.py` guards the
  match.

### Domain

`cloudermusic.com` (owner, 2026-12-30): $16 a year in Route 53, available on that
date. The owner buys it before launch, because the address goes into profiles and
videos. Buying in Route 53 creates the DNS zone. `clouder.fm` is reserved in the
owner's plans for the main platform and is not used here.

## Launch

1. Deploy with an empty domain, fill in the settings, mark "Top Drops 2026 :: Week
   50" as episode 03, publish, check on real phones.
2. The owner buys the domain and applies the updated deploy policy; set the
   variable; deploy.
3. Put the address into the YouTube, Instagram, TikTok and Telegram profiles.

Only episode 03 has its own playlist in CLOUDER today. Episodes 01 and 02 appear
only if the owner builds and publishes a playlist for each; episode 01 was also not
found among the channel's videos. The page can launch with episode 03 alone.

Needed from the owner before step 3: Instagram, TikTok and Telegram profile URLs.

## Testing

- Unit: data to files (escaping, missing ids, one episode, many episodes, both
  languages, no "picked from"), publish checks, write order, a failure in the
  middle leaves `/` untouched, removed episodes, YouTube link formats, admin gate, second admin refused.
- Integration on real PostgreSQL: migration, unique number, cascade, playlist
  deletion frees the number, user deletion and export with the new tables.
- Real browser (Playwright): phone and desktop layout, letters over the record,
  search, player, language switch, page without JavaScript, no third-party request
  before a tap.
- By hand before launch: iPhone Safari and Android Chrome, opened from inside the
  Instagram and TikTok apps, whose built-in browsers behave differently; link
  preview in Telegram.
- The post-deploy smoke test doesn't check the public page: it doesn't exist until
  the first publish.

## Left to the builder

Template mechanism, file names and module split, exact breakpoints, form layout
within existing admin patterns, how the "changed since last update" note is
computed, cache times. Docs to update: `docs/architecture.md`,
`docs/ops/deploy.md`, `docs/privacy.md` (what the public page loads and stores), and
an ADR for the static page.
