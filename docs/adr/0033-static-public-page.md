# ADR-0033: The public page is static files built by a button
Status: Accepted
Date: 2026-12-30

## Context

The owner publishes theme playlists and a weekly episode (a YouTube video and the playlist of its tracks), and needs one public address to share instead of a list of links. The content changes about once a week; visitors come from social apps on phones, in bursts after an episode.

Everything else CLOUDER serves is behind a login. A public page must not add load to the one small database, nor a public API route.

## Decision

The page is plain files in its own S3 bucket behind its own CloudFront distribution (`infra/public_page.tf`). Nothing runs when somebody opens it.

- **Building.** The admin presses "Update page". The curation Lambda reads the settings, the masters and the episodes, checks them, renders HTML with the standard library and writes the files (`src/collector/public_page/`). "Preview" writes the same page under a random `_preview/…` address that expires after a day.
- **Safe order.** Assets first (their names carry a content hash), then episode pages, then `index.html`, then the pages of removed episodes go. A failure before `index.html` leaves the old front page whole.
- **No surprise changes.** A playlist edit or a deploy never touches the page. The admin screens compare a digest of the content with the published one and say "Changes aren't on the page yet".
- **Third parties.** The page loads only its own files: covers are copied to the bucket, fonts are bundled, and the CSP is enforced. YouTube's player (`youtube-nocookie.com`) loads when a visitor plays a track; the episode itself opens on YouTube, where it can be liked and the channel followed. No analytics, no cookies.
- **About the track.** The player can show one line about the artist and the label and five similar-sounding tracks. All three are prepared ahead, in the background (`public_page/notes_job.py`), and stored: `public_page_similar`, `public_page_lines`. Publishing only reads them, so it stays within the Lambda's 30 seconds, and a page published before they are ready simply lacks them. The job is a message to the label-enrichment worker's queue: that worker already has the time, the database and the DeepSeek key it needs. Episode save, Preview and Update page send it; it does only what is missing.
- **Whose words.** The lines are the summaries AI wrote in label and artist research, translated to Russian by AI; the page doesn't mark them as such. The owner can correct or hide each line; a corrected one is never translated over.
- **One page.** `public_pages` holds one row for the whole installation (a unique constraint). More pages need addresses per user first.

## Alternatives

- **A page rendered from the database on request.** Always fresh, but it needs a public route, a cache to survive a burst, and the database up for every visit.
- **A route in the SPA.** Its distribution rewrites unknown paths to the app and forwards API prefixes, its CSP is report-only for the Spotify SDK, and a visitor would download the whole app to see a list. Link previews in messengers need server-rendered tags.
- **A ready-made link-in-bio service.** No player over the episode's tracks, and the list would be maintained by hand.

## Consequences

- The page is only as fresh as the last press of the button. A release that changes the page's look reaches visitors after the next press, too.
- A release of similar-track or description logic doesn't refresh what is already stored for an episode; a similar track is replaced only when it gets an AI flag or leaves the catalogue.
- The curation Lambda can write to one more bucket and invalidate one distribution, nothing else.
- Losing the bucket costs one press of the button, so it is neither versioned nor backed up.
- The bucket outlives the rows it was built from: deleting the owner's account needs the bucket emptied by hand ([privacy.md](../privacy.md)).

Design: `docs/superpowers/specs/2026-12-30-public-page-design.md`, `docs/superpowers/specs/2026-12-31-public-page-track-notes-design.md`.
