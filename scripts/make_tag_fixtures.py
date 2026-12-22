#!/usr/bin/env python3
"""Writes audio files with known tags, and the tags the web app reads from each one.

The web app reads tags with music-metadata. The phone apps read them with FFmpeg, through rpm's media
module, and map FFmpeg's keys to the same fields. These files are how the phones check that a track they
upload has the tags a browser would have given it:

    media/tag-fixtures/*.mp3, *.m4a, ...   the files: audio from media/fixtures with new tags
    media/tag-fixtures/expected.json       the fields the web's readTags gives for each file

expected.json is this script's own data, checked once against music-metadata. The stream facts
(DurationSeconds, Channels, SampleRate, BitsPerSample, BitrateKbps, CodecDescription) are not in it: the
phones take them from FFmpeg, and the media module's tests already check those.

scripts/sync_media.py copies both into the iPhone repo. Run make_media_fixtures.py first. Running this
twice writes the same bytes.
"""
import json
import os
import shutil
import subprocess

import workspace
from make_media_fixtures import FFMPEG

SOURCE = os.path.join(workspace.ROOT, "media", "fixtures")
OUT = os.path.join(workspace.ROOT, "media", "tag-fixtures")

RPM_ID = "0f8fad5b-d9cb-469f-a165-70867728950e"
RELEASE_ID = "1b7d1a4c-1f5e-4c3a-9d3c-5f2a1e0b9c11"

# U+1F174, the explicit mark some download tools put at the end of a title.
COMMON = [
    ("title", "J\u00f3ga \U0001F174"), ("artist", "Bj\u00f6rk"), ("album_artist", "Various Artists"),
    ("album", "Corpus (Disc 2)"), ("date", "2019-05-01"), ("track", "3/12"), ("disc", "2/2"),
    ("genre", "Electronic"), ("composer", "Satie"),
]
COMMON_READ = {
    "Title": "J\u00f3ga", "Advisory": 1, "Artist": "Bj\u00f6rk", "AlbumArtist": "Various Artists",
    "Album": "Corpus (Disc 2)", "Year": 2019, "TrackNumber": 3, "TrackCount": 12, "DiscNumber": 2,
    "DiscCount": 2, "Genre": "Electronic", "Composers": "Satie",
}
IDS_READ = {"RpmId": RPM_ID, "MusicBrainzReleaseId": RELEASE_ID}

# name, the file its audio comes from, the tags to write, extra output options, and what the web reads.
CASES = [
    ("id3v24.mp3", "cbr.mp3", COMMON + [("RPM_ID", RPM_ID), ("MusicBrainz Album Id", RELEASE_ID)],
     ["-id3v2_version", "4"], {**COMMON_READ, **IDS_READ}),
    ("id3v23.mp3", "cbr.mp3", COMMON + [("RPM_ID", RPM_ID), ("MusicBrainz Album Id", RELEASE_ID)],
     ["-id3v2_version", "3"], {**COMMON_READ, **IDS_READ}),
    # MP4 has no place for a free key that FFmpeg reads back, so the ids are left out.
    ("itunes.m4a", "aac.m4a", COMMON, [], dict(COMMON_READ)),
    ("vorbis.flac", "plain.flac", COMMON + [("RPM_ID", RPM_ID), ("MUSICBRAINZ_ALBUMID", RELEASE_ID)],
     [], {**COMMON_READ, **IDS_READ}),
    ("vorbis.ogg", "vorbis.ogg", COMMON + [("RPM_ID", RPM_ID), ("MUSICBRAINZ_ALBUMID", RELEASE_ID)],
     [], {**COMMON_READ, **IDS_READ}),
    # The totals as separate tags, with no "/" in the numbers.
    ("totals.flac", "plain.flac",
     [("title", "Totals"), ("track", "3"), ("TRACKTOTAL", "12"), ("disc", "1"), ("DISCTOTAL", "2")],
     [], {"Title": "Totals", "TrackNumber": 3, "TrackCount": 12, "DiscNumber": 1, "DiscCount": 2}),
]

EXACT = ["-fflags", "+bitexact", "-flags:a", "+bitexact"]


def main() -> None:
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)

    files = {}
    for name, source, tags, options, read in CASES:
        metadata = [arg for key, value in tags for arg in ("-metadata", f"{key}={value}")]
        subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-i", os.path.join(SOURCE, source),
                        "-map", "0:a", "-c", "copy", "-map_metadata", "-1", *metadata, *options, *EXACT,
                        os.path.join(OUT, name)], check=True)
        files[name] = read

    with open(os.path.join(OUT, "expected.json"), "w", encoding="utf-8") as f:
        json.dump({"generated_by": "rpm/scripts/make_tag_fixtures.py", "files": files}, f, indent=2,
                  sort_keys=True, ensure_ascii=False)
        f.write("\n")
    total = sum(os.path.getsize(os.path.join(OUT, n)) for n in os.listdir(OUT))
    print(f"make_tag_fixtures: wrote {len(os.listdir(OUT))} files ({total // 1024} KB) into {OUT}")


if __name__ == "__main__":
    main()
