# Public page, "About the track": design

Date: 2026-12-31. Status: waiting for the owner's approval.
Extends `2026-12-30-public-page-design.md`. Items marked **(call)** are the
author's decisions; the owner can overturn any of them.

## Intent

The owner wants to show what CLOUDER can do without making the page longer: for
each track of an episode, who the artist is, what the label is, and five tracks
that sound similar. It is an extra for enthusiasts. A visitor who only wants
their track must not notice the page changed.

Data check, episode 3 (2026-12-31): label lines 20 of 20 tracks, artist lines
19 of 23 artists, similar tracks 20 of 20.

## Approaches

| | Trade-off |
|---|---|
| A. Under the track, as a list | everything visible at once; an open track fills a phone screen and moves the list |
| B. Under the track, as cards | half the height; the five need sideways scrolling |
| **C. In the player, behind "About the track"** | **the list never moves; fewer people find it** |

The owner chose C: "an extra for enthusiasts".

## What the visitor sees

- The player gets one text button, "О треке" / "About the track". It opens a
  panel above the player; the same button, Escape or closing the player closes it.
- The panel:

      Acid Lab · Dark drum & bass rollers from Germany.
      AGN7 Audio · Michigan: dystopian drumfunk and jungle.

      Sounds like Hammerhead
      CLOUDER compared the sound of 37,000 DnB tracks
      ▶ A.T.M          Jkw
      ▶ Soteria        Mayel
      ▶ ...three more

- A similar track plays in the same player, with its own Spotify and YT Music
  buttons. The panel stays open and stays about the episode's track, so all five
  can be tried in a row. **(call)**
- Similar tracks have no notes of their own and are not in the search. **(call)**
- It works for tracks found by the search, in every episode.
- An artist or label without a description has no line. With no lines and no
  similar tracks there is no button.
- The number of compared tracks is the real one, rounded down to a thousand.

## Similar tracks

- The ranking CLOUDER already uses on `/similar`: same style, nearest by sound,
  the owner's own keeps first, never an AI-flagged track.
- Only tracks with a video, because the others can't play. **(call)**
- Counted once per track and then kept, so the page doesn't change by itself.
  Counted again only when one of the five is flagged as AI. **(call)**

## Descriptions

- Source: the one-line descriptions (`tagline`) CLOUDER already has for artists
  and labels. They are English and written by AI from public sources.
- Russian is translated automatically, once per line, and stored next to the
  English source text. A changed description is translated again.
- `/admin/public-page` lists the lines used on the page. For each one the owner
  can correct the Russian text or hide the line. A corrected line is not
  translated over. **(call)**
- While a line has no translation, Russian visitors see the English one. **(call)**

## How it is prepared

Measured on production: similar tracks for 20 tracks take 7-8 s in one query
(35 s one by one), and publishing must fit in 30 s. So notes are prepared in the
background and publishing only reads them. **(call)**

- Saving an episode, or Preview when notes are missing, starts the job.
- Preview and Update page never wait for it and never fail because of it. They
  warn: "Notes for 3 tracks are being prepared. Preview again in a minute."
- The notes of an episode are a separate static file, loaded when a visitor first
  plays one of its tracks. The page itself stays the same size. Without the file
  the button doesn't appear and everything else works.

## Non-goals

- Pages for tracks, artists or labels; links to them; notes on similar tracks.
- Longer biographies, photos, BPM and key.
- Personal data: the page doesn't say which similar tracks the owner kept.

## Left to the builder

Table and job names, which worker runs the job and which already connected
language model translates, the panel's exact spacing.

## Done when

- On a phone, playing a track of episode 3 and opening "About the track" shows
  its lines and five tracks, and all five play one after another.
- Nothing sticks out at 320 px; the closed page looks the same as before.
- A hidden line is gone and a corrected line shows after the next Update page.
