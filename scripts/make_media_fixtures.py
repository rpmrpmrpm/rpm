#!/usr/bin/env python3
"""Writes the small audio files the phone apps test their media module with, and what the desktop app's
own tools make of each one.

The phones' canonical copy must give the same bytes as the desktop's, because the hash of those bytes is
the key of the blob in rpm cloud. Their fingerprints must equal fpcalc's, because the rpm database matches
on them. So each file here comes with the desktop's answers, made with the ffmpeg and fpcalc that the
desktop app ships (rpm-desktop/RPM.Desktop/NativeLibs/tools/<rid>/):

    media/fixtures/*.mp3, *.m4a, ...   the files
    media/fixtures/expected.json       the desktop's answers

scripts/sync_media.py copies both into the iPhone and Android repos. Run this script again only when the
FFmpeg or Chromaprint version changes, and then run sync_media.py.

Set RPM_FFMPEG and RPM_FPCALC to use other tools. Running it twice writes the same bytes.
"""
import base64
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys

import workspace

OUT = os.path.join(workspace.ROOT, "media", "fixtures")

RATE = 44100
TAGS = ["-metadata", "title=Parity", "-metadata", "artist=rpm", "-metadata", "album=Corpus", "-metadata", "track=3"]
TAG_KEYS = ["title", "artist", "album", "track"]
# The same arguments as the desktop's CanonicalAudio.
MP4_FAMILY = {".m4a", ".mp4", ".m4b"}
# The desktop's CanonicalAudio.RefusedTheCodec.
REFUSED = ("could not find tag for codec", "could not write header")
# Output options: no encoder string, no creation time, a fixed Ogg serial, so a second run writes the same
# bytes. They go after the inputs; before them they would apply to the input.
EXACT = ["-fflags", "+bitexact", "-flags:a", "+bitexact"]


def tool(name: str, variable: str) -> str:
    if os.environ.get(variable):
        return os.environ[variable]
    system = {"Darwin": "osx", "Linux": "linux", "Windows": "win"}[platform.system()]
    machine = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x64", "AMD64": "x64"}[platform.machine()]
    exe = ".exe" if system == "win" else ""
    found = workspace.path("RPM.Desktop", "NativeLibs", "tools", f"{system}-{machine}", name + exe)
    if not os.path.isfile(found):
        sys.exit(f"make_media_fixtures: no {name} at {found}; set {variable}")
    return found


FFMPEG = tool("ffmpeg", "RPM_FFMPEG")
FPCALC = tool("fpcalc", "RPM_FPCALC")
FFPROBE = os.path.join(os.path.dirname(FFMPEG), "ffprobe") if os.path.isfile(os.path.join(os.path.dirname(FFMPEG), "ffprobe")) else shutil.which("ffprobe")


def ffmpeg(*args: str) -> None:
    subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


def tone(seconds: float) -> list:
    """A note every half second, a fifth above it on the right, so the fingerprint has something to follow.
    A steady tone gives the same sub-fingerprint on every frame, which proves nothing."""
    note = "220*pow(2,mod(floor(t*2)*5,12)/12)"
    left = f"0.25*sin(2*PI*{note}*t)+0.08*sin(4*PI*{note}*t)"
    right = f"0.25*sin(3*PI*{note}*t)+0.08*sin(2*PI*{note}*t)"
    return ["-f", "lavfi", "-i", f"aevalsrc='{left}|{right}':d={seconds}:s={RATE}"]


def art() -> list:
    return ["-i", os.path.join(OUT, "cover.png")]


WITH_ART = ["-map", "0:a", "-map", "1:v", "-c:v", "copy", "-disposition:v", "attached_pic"]

# name, then the arguments that make it. Cases follow rpm-web/test/parity/corpus.mjs, shorter, so the
# files are small enough to keep in three repos.
CASES = [
    ("cbr.mp3", [*tone(6), *art(), *WITH_ART, "-c:a", "libmp3lame", "-b:a", "192k", "-id3v2_version", "3", *TAGS]),
    ("vbr.mp3", [*tone(6), "-c:a", "libmp3lame", "-q:a", "4", *TAGS]),
    ("aac.m4a", [*tone(6), *art(), *WITH_ART, "-c:a", "aac", "-b:a", "192k", *TAGS]),
    ("alac.m4a", [*tone(3), "-c:a", "alac", *TAGS]),
    ("eac3.m4a", [*tone(6), "-c:a", "eac3", "-b:a", "192k", "-f", "mp4"]),
    ("plain.flac", [*tone(6), "-c:a", "flac", *TAGS]),
    ("art.flac", [*tone(3), *art(), *WITH_ART, "-c:a", "flac", *TAGS]),
    ("vorbis.ogg", [*tone(6), "-c:a", "vorbis", "-strict", "-2", *TAGS]),
    ("s16.wav", [*tone(3), "-c:a", "pcm_s16le", *TAGS]),
    ("be.aif", [*tone(3), "-c:a", "pcm_s16be", "-f", "aiff"]),
]

# The length each case was made with. A decoder that removes the encoder's padding, as the media module
# does, returns exactly this many frames. ffmpeg's command line is no reference for this: it keeps the end
# padding of AAC, which the media module removes.
# FFmpeg does not trim the end padding of these, on any platform: the desktop's ffmpeg decodes them to more
# frames than they were made with, and so does the media module. Their expected count is ffmpeg's.
UNTRIMMED = {"eac3.m4a", "vorbis.ogg"}
SECONDS = {name: next(float(a.split(":d=")[1].split(":")[0]) for a in make if ":d=" in str(a)) for name, make in CASES}

# Peak amplitude 10^(dB/20), the same on both channels (pan copies the channel; a conversion to stereo by
# aformat would mix it in at 1/sqrt(2), 3 dB lower). The sine source's own amplitude is 1/8. By
# ITU-R BS.1770 such a 1 kHz sine measures dB LUFS.
LOUDNESS = {"sine-23.flac": -23.0, "sine-33.flac": -33.0}

# A 1x1 lossless WebP, for a cover that is neither JPEG nor PNG.
WEBP_COVER = base64.b64decode("UklGRhoAAABXRUJQVlA4TA0AAAAvAAAAEAcQERGIiP4HAA==")
# The type of the picture inside each file that has one. cut.mp3 is the start of cbr.mp3, so it keeps its
# ID3 tag and the picture in it.
PICTURES = {"cbr.mp3": "image/png", "aac.m4a": "image/png", "art.flac": "image/png", "cut.mp3": "image/png",
            "webp.mp3": "image/webp"}


def sha256(path: str) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def canonical(source: str, target: str) -> "str | None":
    """The desktop's canonical copy; None when ffmpeg refuses the file."""
    def once(force_mp4: bool) -> subprocess.CompletedProcess:
        args = [FFMPEG, "-loglevel", "error", "-y", "-i", source, "-map", "0:a", "-c", "copy",
                "-map_metadata", "-1", "-map_chapters", "-1", "-bitexact"]
        if os.path.splitext(target)[1] in MP4_FAMILY:
            args += ["-movflags", "+faststart"]
        if force_mp4:
            args += ["-f", "mp4"]
        return subprocess.run(args + [target], capture_output=True, text=True)

    done = once(False)
    if done.returncode != 0 and os.path.splitext(target)[1] in MP4_FAMILY and any(r in done.stderr.lower() for r in REFUSED):
        done = once(True)
    return None if done.returncode != 0 else target


def fingerprint(path: str) -> "dict | None":
    """fpcalc's answer, with the arguments of the desktop's FpcalcRunner."""
    def run(*flags: str) -> "dict | None":
        done = subprocess.run([FPCALC, "-json", *flags, "-length", "0", path], capture_output=True, text=True)
        try:
            return json.loads(done.stdout)
        except json.JSONDecodeError:
            return None

    text, raw = run(), run("-raw", "-signed")
    if not text or not raw:
        return None
    return {"text": text["fingerprint"], "raw": raw["fingerprint"], "seconds": raw["duration"]}


def tags(path: str) -> dict:
    """The tags this script set, as FFmpeg reads them back."""
    done = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "format_tags:stream_tags", "-of", "json", path],
                          capture_output=True, text=True, check=True)
    found = json.loads(done.stdout)
    read = {}
    for holder in [found.get("format", {})] + found.get("streams", []):
        for key, value in holder.get("tags", {}).items():
            if key.lower() in TAG_KEYS and key.lower() not in read:
                read[key.lower()] = value
    return read


def stream(path: str) -> "dict | None":
    """The first audio stream as FFmpeg describes it, with the same rules as rm_tags in the media module: the
    bits are bits_per_raw_sample, else a PCM codec's sample size; the bit rate is the stream's, else the
    file's."""
    done = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "a:0", "-show_entries",
                           "stream=codec_name,codec_long_name,channels,sample_rate,bits_per_raw_sample,bits_per_sample,bit_rate"
                           ":format=bit_rate", "-of", "json", path], capture_output=True, text=True)
    if done.returncode != 0:
        return None
    found = json.loads(done.stdout)
    if not found.get("streams"):
        return None
    audio = found["streams"][0]

    def number(value) -> int:
        try:
            return int(value)
        except (TypeError, ValueError):
            return 0

    bits = number(audio.get("bits_per_raw_sample"))
    if bits <= 0 and audio.get("codec_name", "").startswith("pcm_"):
        bits = number(audio.get("bits_per_sample"))
    rate = number(audio.get("bit_rate")) or number(found.get("format", {}).get("bit_rate"))
    return {"codec": audio.get("codec_long_name") or audio.get("codec_name", ""),
            "channels": number(audio.get("channels")), "sample_rate": number(audio.get("sample_rate")),
            "bits_per_sample": max(bits, 0), "bit_rate": rate}


def decoded_frames(path: str) -> int:
    """How many stereo frames the desktop's ffmpeg decodes path to at 44.1 kHz."""
    done = subprocess.run([FFMPEG, "-loglevel", "error", "-i", path, "-map", "0:a", "-f", "f32le", "-ac", "2",
                           "-ar", str(RATE), "-"], capture_output=True, check=True)
    return len(done.stdout) // 8


def lame_header_at(data: bytes) -> int:
    """Where the Xing or Info tag of an MP3's first frame is, as an offset into data."""
    start = 0
    if data[:3] == b"ID3":
        start = 10 + (data[6] << 21 | data[7] << 14 | data[8] << 7 | data[9])
    at = max(data.find(b"Xing", start, start + 200), data.find(b"Info", start, start + 200))
    if at < 0:
        sys.exit("make_media_fixtures: no Xing or Info header")
    return at


def crc16_a001(data: bytes) -> int:
    """The checksum of a LAME header (CRC-16, polynomial 0xA001, start 0), as libavformat/mp3dec.c checks it."""
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def lame_trims(path: str) -> "tuple[int, int]":
    """The delay and padding in an MP3's LAME header, as libavformat/mp3dec.c reads them."""
    data = open(path, "rb").read()
    at = lame_header_at(data)
    value = int.from_bytes(data[at + 141:at + 144], "big")
    return value >> 12, value & 0xFFF


def raw_frames(source: str, target: str) -> None:
    """The frames of an MP3 without its LAME header, as an iPhone's music library gives them."""
    ffmpeg("-i", source, "-map", "0:a", "-c", "copy", "-map_metadata", "-1", "-write_xing", "0",
           "-id3v2_version", "0", "-f", "mp3", target)


def with_padding(source: str, target: str, padding: int) -> None:
    """A copy of an MP3 whose LAME header says padding instead of its own value. libmp3lame never writes
    padding under 529, other encoders do, and libavformat/mp3dec.c then trims nothing at the end."""
    data = bytearray(open(source, "rb").read())
    at = lame_header_at(data)
    delay = int.from_bytes(data[at + 141:at + 144], "big") >> 12
    data[at + 141:at + 144] = (delay << 12 | padding).to_bytes(3, "big")
    frame = at - 36  # the tag follows the 4-byte frame header and 32 bytes of side information (MPEG-1 stereo)
    data[at + 154:at + 156] = crc16_a001(bytes(data[frame:at + 154])).to_bytes(2, "big")
    open(target, "wb").write(bytes(data))


def main() -> None:
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)
    ffmpeg("-f", "lavfi", "-i", "color=c=0x204060:s=300x300", "-frames:v", "1", *EXACT, os.path.join(OUT, "cover.png"))

    for name, make in CASES:
        ffmpeg(*make, *EXACT, os.path.join(OUT, name))
    with_padding(os.path.join(OUT, "vbr.mp3"), os.path.join(OUT, "shortpad.mp3"), 300)
    with open(os.path.join(OUT, "cover.webp"), "wb") as f:
        f.write(WEBP_COVER)
    ffmpeg("-i", os.path.join(OUT, "cbr.mp3"), "-i", os.path.join(OUT, "cover.webp"), "-map", "0:a", "-map", "1:v",
           "-c", "copy", "-disposition:v", "attached_pic", "-id3v2_version", "3", *EXACT, os.path.join(OUT, "webp.mp3"))

    with open(os.path.join(OUT, "cbr.mp3"), "rb") as f:
        whole = f.read()
    with open(os.path.join(OUT, "cut.mp3"), "wb") as f:
        f.write(whole[:int(len(whole) * 0.6)])
    open(os.path.join(OUT, "empty.mp3"), "wb").close()
    with open(os.path.join(OUT, "notaudio.mp3"), "w") as f:
        f.write("This file has the name of an audio file and holds text.\n")

    for name, level in LOUDNESS.items():
        ffmpeg("-f", "lavfi", "-i", "sine=f=1000:d=2:r=48000", "-af",
               f"volume={10 ** (level / 20) / 0.125:.12f},pan=stereo|c0=c0|c1=c0,aformat=sample_fmts=s32", "-c:a", "flac",
               *EXACT, os.path.join(OUT, name))

    for original in ["cbr.mp3", "vbr.mp3", "shortpad.mp3"]:
        raw_frames(os.path.join(OUT, original), os.path.join(OUT, original.replace(".mp3", ".raw.mp3")))

    work = os.path.join(OUT, ".canonical")
    os.makedirs(work)
    files = {}
    for name in sorted(os.listdir(OUT)):
        path = os.path.join(OUT, name)
        if name in ("cover.png", "cover.webp", "expected.json") or not os.path.isfile(path):
            continue
        entry = {}
        if name.endswith(".raw.mp3"):
            original = name.replace(".raw.mp3", ".mp3")
            start, end = lame_trims(os.path.join(OUT, original))
            entry = {"from": original, "start_trim": start, "end_trim": end}
        made = canonical(path, os.path.join(work, name))
        entry["canonical_sha256"] = sha256(made) if made else None
        entry["canonical_size"] = os.path.getsize(made) if made else None
        if made:
            entry["stream"] = stream(path)
        if made and name not in LOUDNESS:
            if name in UNTRIMMED:
                entry["frames_44100"] = decoded_frames(path)
            elif name in SECONDS:
                entry["frames_44100"] = round(SECONDS[name] * RATE)
            entry["fingerprint"] = fingerprint(path)
            entry["tags"] = tags(path)
            entry["picture_mime"] = PICTURES.get(name)
        files[name] = entry
    shutil.rmtree(work)

    expected = {
        "generated_by": "rpm/scripts/make_media_fixtures.py",
        "tools": {"ffmpeg": subprocess.run([FFMPEG, "-version"], capture_output=True, text=True).stdout.split("\n")[0],
                  "fpcalc": subprocess.run([FPCALC, "-version"], capture_output=True, text=True).stdout.strip()},
        "files": files,
        "loudness": {name: {"lufs": level, "true_peak": round(10 ** (level / 20), 6)} for name, level in LOUDNESS.items()},
    }
    with open(os.path.join(OUT, "expected.json"), "w") as f:
        json.dump(expected, f, indent=2, sort_keys=True)
        f.write("\n")
    total = sum(os.path.getsize(os.path.join(OUT, n)) for n in os.listdir(OUT))
    print(f"make_media_fixtures: wrote {len(os.listdir(OUT))} files ({total // 1024} KB) into {OUT}")


if __name__ == "__main__":
    main()
