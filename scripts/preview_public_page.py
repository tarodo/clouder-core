"""Build the public page from sample data, to look at it or to run its browser tests.

    PYTHONPATH=src .venv/bin/python scripts/preview_public_page.py OUT_DIR [--serve PORT]

`--serve` answers like production does: `/3` -> `/3/index.html`, the 404 page, the CSP.
Covers are the avatar unless OUT_DIR/../covers/<video id>.jpg exists.
"""

from __future__ import annotations

import argparse
from datetime import date
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from collector import public_page
from collector.public_page.model import Episode, Line, Notes, PageData, Text, Theme, Track
from collector.public_page.render import Cover, build_site

CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self';"
    " connect-src 'self'; frame-src https://www.youtube-nocookie.com; base-uri 'none';"
    " form-action 'none'; frame-ancestors 'none'"
)
_EPISODE_3 = """\
chCs36OYENQ|0zUOsjdtdiTIAo8QDBnOCk|Vostok|Lowbreaker
7exFnArtXHM|1S2gjE68tjjLB19lz5BcSB|Smack Dawn|Pruf
SCGMNHl_4tc|40k40TUI92FXOY3EQvaa5A|First Wave|Fortune & Chance
BoH6aj_TM4w|06aY2vr5m7szgqrLosDNa5|Hammerhead|Acid Lab
ig917DhoePY|1438GwR2f7Fh5MUFtowWbJ|Sahira|Nuvertal
D91CASKUGnI|28h9qsv2abKW7ziu1y3fxI|Backspin|Neonlight
WHgFqt0saXU|7cNNhZBL6DWPJcnWNFLNxW|Souvenirs from Earth|Tryst Temps
zkcbKQ-KdC8|40Qj1c3OvVcBCbCgGvcqEA|Zeta Ceti|Fortune & Chance
bzn8Glhl2mQ|20RCsIjjTdJKIepW5RtcWn|Numberwang|Mob Tactics
zza7sDD-oss|4XwPukRrTfVgwRmZnYIARL|Hawkeye VIP|Burr Oak
q-TgYy0Jpl4|10mZnXXcutkUhAOSrqjjFO|Blackout (Futurebound Remix)|Futurebound, Todd Terry
BWA-_0km_-s|5Rz0sLMjCByUHmN8dQeAlA|Clay Chamber|Gert
fFb7EKxmbow|3OrYSoL96PLl4aYBppHmTG|Paracosm|Mizo
Ba83Zy3z_rI|2DBiP6FJmoKAcELxBei2vp|Excalibur|Aksel
PRFLrGz3GUw|3w3ut569nGT3RX2LvgXEi5|Nobody Move|TESSERACTS
BPIV6ZhudXU|1VdVJF4nlODgYI9fqqa0M5|From The Ashes|Liv Sin, Neuroklast, Zardonic
8XymHq4SVgI|05JBqtaA2Tdb0NFLlJPmzV|Get Down.|Nkz
mz5fEjvSqhk|1vFtrKMVxcv7FW0DKkcinX|Rose Sands|dRamatic
j1iZdHBfIeY|3aOOnSbLjFv8ykY8iudWuk|Vortex Ring|Reviver
SdyPeAA1KdU|5l9UAQDrZ8b8y1XzwX616Y|The Second|SubMarine"""
_EPISODE_2 = """\
aaaaaaaaaaa|sample1|Saturday Vibes|T.R.A.C., Winslow
|sample2|Bushido|Ink, J.Robinson (WhoDemSound)
bbbbbbbbbbb|sample3|Señor </script> & "Friends"|Bløødphase"""


# Track number -> notes. The others have none.
_ACID_LAB = Notes(
    lines=(
        Line("Acid Lab", Text("Тёмные роллеры из Германии.", "Dark rollers from Germany.")),
        Line(
            "AGN7 Audio",
            Text(
                "Лейбл из Мичигана: антиутопический драмфанк и джангл.",
                "Michigan-based label championing dystopian drumfunk and jungle.",
            ),
        ),
    ),
    similar=(
        Track("A.T.M", "Jkw", "simsp1", "simvideo001", 210_000),
        Track("Soteria", "Mayel", "simsp2", "simvideo002", 210_000),
        Track("Nadir", "Phase", None, "simvideo003", 210_000),
        Track("Street Urchin", "Talisman, Xoneout", "simsp4", "simvideo004", 80_000),
        Track("Just A Noise", "Kvostax, Max Postal", "simsp5", "simvideo005", 210_000),
    ),
    compared=37_891,
)
_LONG = Notes(
    lines=tuple(
        Line(
            name,
            Text(
                "Венесуэльский DnB с индастриал-характером, который легко переходит в метал.",
                "Venezuelan drum & bass with industrial bite that slides into metal with ease.",
            ),
        )
        for name in ("Liv Sin", "Neuroklast", "Zardonic", "Phobos/MMC under exclusive license")
    ),
    similar=tuple(
        Track("The Hunger & The Wound (Rectangular Extended Remix)", "Ekwols, Rectangular", s, v, 1)
        for s, v in (("l1", "longvideo01"), ("l2", "longvideo02"), ("l3", "longvideo03"))
    ),
    compared=37_891,
)
_ONLY_LINES = Notes(
    (Line('</b> & "Friends"', Text("Строка </script>.", "Line </script>.")),), (), 0
)
_NOTES_3 = {4: _ACID_LAB, 16: _LONG, 20: _ACID_LAB}
_NOTES_2 = {1: _ONLY_LINES}


def _tracks(text: str, notes: dict[int, Notes]) -> tuple[Track, ...]:
    rows = (line.split("|") for line in text.splitlines())
    return tuple(
        Track(t, a, sp or None, v or None, 210_000, notes.get(i))
        for i, (v, sp, t, a) in enumerate(rows, start=1)
    )


def _episode(number: int, day: date, video: str | None, tracks: tuple[Track, ...]) -> Episode:
    return Episode(
        playlist_id=f"p{number}",
        playlist_name=f"Top Drops {number}",
        number=number,
        date=day,
        title=Text(f"В поисках дропа, выпуск {number:02}", f"In Search of the Drop {number:02}"),
        picked_from=500,
        youtube_video_id=video,
        spotify_playlist_id="1xyCFTLMEXzTbpsOpvZj36",
        ytmusic_playlist_id="PLUZOiVHSESHo",
        needs_republish=False,
        tracks=tracks,
    )


SAMPLE = PageData(
    tagline=Text("Лучший DnB недели", "The best DnB of the week"),
    socials={
        "youtube": "https://www.youtube.com/@cLoudER_Roman",
        "instagram": "https://www.instagram.com/example",
        "tiktok": "https://www.tiktok.com/@example",
        "telegram": "https://t.me/example",
    },
    themes=(
        Theme(
            "m1",
            "Red Shift",
            "#ff4527",
            Text(
                "Нейрофанк, jump up и dancefloor. Дропы, после которых перематываешь трек назад.",
                "Neurofunk, jump up and dancefloor. Drops that make me rewind the track.",
            ),
            "0wCzkYB3qZV7VECm29xs4N",
            "PLTFAZg6BtIYg",
        ),
        Theme(
            "m2",
            "Cloud Drift",
            "#7fd0ff",
            Text(
                "Тёплый liquid с соулом, джазом и лёгкой грустью. С него я бы начал сет на закате.",
                "Warm liquid with soul, jazz and a little melancholy."
                " Where my sunset set would start.",
            ),
            "0kJI0GzjsJOVpbsW1LynX1",
            "PLGNkWn_u1ZWM",
        ),
        Theme(
            "m3",
            "Deep Mist",
            "#8fb8a2",
            Text(
                "Тёмный минимал и гипнотичные роллеры. Для ночной дороги и наушников.",
                "Dark minimal and hypnotic rollers. For late-night drives and headphones.",
            ),
            "5LpxT9oDlCom2yupIIzY9z",
            "PLXy4AFrl-xkA",
        ),
    ),
    episodes=(
        _episode(3, date(2026, 12, 26), "Q4L8aXnnhno", _tracks(_EPISODE_3, _NOTES_3)),
        _episode(2, date(2026, 12, 19), "qikhI_9_AGk", _tracks(_EPISODE_2, _NOTES_2)),
        _episode(1, date(2025, 12, 13), None, _tracks(_EPISODE_2, {})[:1]),
    ),
)


def build(out: Path, site_url: str) -> None:
    avatar = (Path(public_page.__file__).parent / "assets" / "avatar.jpg").read_bytes()

    def cover(video: str) -> Cover:
        path = out.parent / "covers" / f"{video}.jpg"
        image = path.read_bytes() if path.exists() else avatar
        return Cover(image, image)

    covers = {
        e.youtube_video_id: cover(e.youtube_video_id) for e in SAMPLE.episodes if e.youtube_video_id
    }
    site = build_site(SAMPLE, covers, site_url)
    for file in (*site.assets, *site.pages, site.index):
        path = out / file.path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(file.body)


class Handler(SimpleHTTPRequestHandler):
    """The CloudFront function and headers of infra/public_page.tf, locally."""

    def send_head(self):  # type: ignore[no-untyped-def]
        path = self.path.split("?")[0]
        if "." not in path.rsplit("/", 1)[-1]:
            self.path = path.rstrip("/") + "/index.html"
        return super().send_head()

    def send_error(self, code: int, *_: object, **__: object) -> None:
        body = (Path(self.directory) / "404.html").read_bytes()
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def end_headers(self) -> None:
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        super().end_headers()

    def log_message(self, *_: object) -> None:
        pass


class Server(ThreadingHTTPServer):
    request_queue_size = 128  # the default of 5 resets connections when several pages load


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--serve", type=int, metavar="PORT")
    args = parser.parse_args()
    build(args.out, f"http://localhost:{args.serve or 80}")
    if args.serve:
        handler = partial(Handler, directory=str(args.out))
        print(f"http://localhost:{args.serve}", flush=True)
        Server(("127.0.0.1", args.serve), handler).serve_forever()


if __name__ == "__main__":
    main()
