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
import struct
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
    # The ids go in as freeform atoms after FFmpeg writes the file: see STAMPS.
    ("itunes.m4a", "aac.m4a", COMMON, [], {**COMMON_READ, **IDS_READ}),
    ("vorbis.flac", "plain.flac", COMMON + [("RPM_ID", RPM_ID), ("MUSICBRAINZ_ALBUMID", RELEASE_ID)],
     [], {**COMMON_READ, **IDS_READ}),
    ("vorbis.ogg", "vorbis.ogg", COMMON + [("RPM_ID", RPM_ID), ("MUSICBRAINZ_ALBUMID", RELEASE_ID)],
     [], {**COMMON_READ, **IDS_READ}),
    # The totals as separate tags, with no "/" in the numbers.
    ("totals.flac", "plain.flac",
     [("title", "Totals"), ("track", "3"), ("TRACKTOTAL", "12"), ("disc", "1"), ("DISCTOTAL", "2")],
     [], {"Title": "Totals", "TrackNumber": 3, "TrackCount": 12, "DiscNumber": 1, "DiscCount": 2}),
    # The id as the desktop app writes it: a UFID frame, added by STAMPS. FFmpeg does not read UFID.
    ("desktop.mp3", "cbr.mp3", [("title", "Desktop"), ("MusicBrainz Album Id", RELEASE_ID)],
     ["-id3v2_version", "3"], {"Title": "Desktop", **IDS_READ}),
    # Only the tags of these two matter, so the audio is cut short.
    ("desktop.wav", "s16.wav", [("title", "Desktop")], ["-t", "0.5"], {"Title": "Desktop", "RpmId": RPM_ID}),
    ("desktop.aif", "be.aif", [("title", "Desktop")], ["-t", "0.5"], {"Title": "Desktop", "RpmId": RPM_ID}),
    # An atom named "id" by another tool is not the rpm id, though FFmpeg gives both as "id".
    ("other.m4a", "aac.m4a", [("title", "Other")], ["-t", "0.5"], {"Title": "Other"}),
]

# The owner of the desktop app's UFID frame, and the "mean" of its MP4 freeform atom ----:com.rpm.id:id.
OWNER = b"com.rpm.id"
UFID_BODY = OWNER + b"\0" + RPM_ID.encode()


def syncsafe(n: int) -> bytes:
    return bytes([(n >> 21) & 0x7F, (n >> 14) & 0x7F, (n >> 7) & 0x7F, n & 0x7F])


def id3v23(frame_id: bytes, body: bytes) -> bytes:
    """An ID3v2.3 tag with one frame, as the desktop app's tag library writes it."""
    frame = frame_id + struct.pack(">I", len(body)) + b"\0\0" + body
    return b"ID3\3\0\0" + syncsafe(len(frame)) + frame


def with_id3_frame(data: bytes, frame_id: bytes, body: bytes) -> bytes:
    """Adds a frame to the ID3v2 tag at the start of an MP3."""
    assert data[:3] == b"ID3" and data[3] in (3, 4) and data[5] == 0, "not a plain ID3v2.3 or 2.4 tag"
    size = (data[6] << 21) | (data[7] << 14) | (data[8] << 7) | data[9]
    frame = frame_id + (syncsafe(len(body)) if data[3] == 4 else struct.pack(">I", len(body))) + b"\0\0" + body
    return data[:6] + syncsafe(size + len(frame)) + frame + data[10:]


def with_chunk(data: bytes, chunk_id: bytes, payload: bytes) -> bytes:
    """Adds a chunk at the end of a WAV (RIFF, little-endian sizes) or AIFF (FORM, big-endian sizes) file."""
    order = {b"RIFF": "<", b"FORM": ">"}[data[:4]]
    chunk = chunk_id + struct.pack(order + "I", len(payload)) + payload + b"\0" * (len(payload) % 2)
    out = data + chunk
    return out[:4] + struct.pack(order + "I", len(out) - 8) + out[8:]


def boxes(data: bytes, start: int, end: int):
    at = start
    while at < end:
        size, kind = struct.unpack(">I4s", data[at:at + 8])
        assert size >= 8, "a 64-bit or open-ended box"
        yield at, size, kind
        at += size


def only(data: bytes, start: int, end: int, kind: bytes):
    found = [(at, size) for at, size, k in boxes(data, start, end) if k == kind]
    assert len(found) == 1, (kind, found)
    return found[0]


def with_freeform(data: bytes, mean: bytes, name: bytes, value: str) -> bytes:
    """Adds an MP4 freeform atom ----:mean:name to moov/udta/meta/ilst. FFmpeg puts moov after the audio, so
    no chunk offset moves; the assert stops the script if that changes."""
    top = {kind: (at, size) for at, size, kind in boxes(data, 0, len(data))}
    assert top[b"mdat"][0] < top[b"moov"][0], "moov is before mdat: the chunk offsets would move"
    moov = top[b"moov"]
    udta = only(data, moov[0] + 8, sum(moov), b"udta")
    meta = only(data, udta[0] + 8, sum(udta), b"meta")
    ilst = only(data, meta[0] + 12, sum(meta), b"ilst")

    def box(kind: bytes, payload: bytes) -> bytes:
        return struct.pack(">I4s", 8 + len(payload), kind) + payload

    # A data box holds its type (1 is UTF-8) and a locale (0) before the value.
    atom = box(b"----", box(b"mean", b"\0" * 4 + mean) + box(b"name", b"\0" * 4 + name)
               + box(b"data", struct.pack(">II", 1, 0) + value.encode()))
    out = bytearray(data)
    out[sum(ilst):sum(ilst)] = atom
    for at, size in (moov, udta, meta, ilst):
        struct.pack_into(">I", out, at, size + len(atom))
    return bytes(out)


# Tags FFmpeg cannot write, added to the bytes FFmpeg wrote.
STAMPS = {
    "itunes.m4a": lambda data: with_freeform(with_freeform(data, OWNER, b"id", RPM_ID),
                                             b"com.apple.iTunes", b"MusicBrainz Album Id", RELEASE_ID),
    "desktop.mp3": lambda data: with_id3_frame(data, b"UFID", UFID_BODY),
    "desktop.wav": lambda data: with_chunk(data, b"id3 ", id3v23(b"UFID", UFID_BODY)),
    "desktop.aif": lambda data: with_chunk(data, b"ID3 ", id3v23(b"UFID", UFID_BODY)),
    "other.m4a": lambda data: with_freeform(data, b"com.apple.iTunes", b"id", RPM_ID),
}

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
        if name in STAMPS:
            path = os.path.join(OUT, name)
            with open(path, "rb") as f:
                data = STAMPS[name](f.read())
            with open(path, "wb") as f:
                f.write(data)
        files[name] = read

    with open(os.path.join(OUT, "expected.json"), "w", encoding="utf-8") as f:
        json.dump({"generated_by": "rpm/scripts/make_tag_fixtures.py", "files": files}, f, indent=2,
                  sort_keys=True, ensure_ascii=False)
        f.write("\n")
    total = sum(os.path.getsize(os.path.join(OUT, n)) for n in os.listdir(OUT))
    print(f"make_tag_fixtures: wrote {len(os.listdir(OUT))} files ({total // 1024} KB) into {OUT}")


if __name__ == "__main__":
    main()
