"""Generate the "listen to this post" audio for content/blog.

  npm run audio                          generate every missing file
  npm run audio -- <slug> <slug>         only these posts
  npm run audio -- --list                what exists and what is missing
  npm run audio -- --text <slug>         print what would be read aloud

Audio goes to public/audio/, and .audio/manifest.json tells the Next.js build
which file belongs to which post. Neither is committed.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from html.parser import HTMLParser
from pathlib import Path

import yaml
from markdown_it import MarkdownIt

ROOT = Path(__file__).resolve().parent.parent
POSTS = ROOT / "content" / "blog"
AUDIO = ROOT / "public" / "audio"
WORK = ROOT / ".audio"
MANIFEST = WORK / "manifest.json"

REPO = "hexgrad/Kokoro-82M"
VOICE = "af_heart"
SAMPLE_RATE = 24000
BITRATE = 48000
# Bump when the same text and voice should produce new audio.
VERSION = "1"

SKIP = {"table", "pre", "script", "style", "iframe", "svg", "video", "audio", "template"}
INLINE = {
    "a", "abbr", "b", "cite", "code", "del", "em", "i", "ins", "kbd", "mark", "q",
    "s", "small", "span", "strong", "sub", "sup", "time", "u", "wbr", "img",
}
URL = re.compile(r"(?:https?://|www\.)\S+")
EMOJI = re.compile("[\U0001f000-\U000e007f\u2600-\u27bf\ufe0f\u200d]")
RUPEES = re.compile(r"₹\s?(\d[\d,.]*\d|\d)((?:\s?k\b|\s(?:lakh|crore)s?\b)?)", re.I)
SENTENCE_END = re.compile(r"[.!?…:;,][\"'”’)\]]*$")


class SpokenText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skipping = None
        self.depth = 0

    def handle_starttag(self, tag, attrs):
        if self.skipping:
            self.depth += tag == self.skipping
        elif tag in SKIP:
            self.skipping, self.depth = tag, 1
            self.parts.append("\n")
        elif tag not in INLINE:
            self.parts.append("\n")

    def handle_startendtag(self, tag, attrs):
        if tag not in SKIP:
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if self.skipping:
            self.depth -= tag == self.skipping
            if self.depth == 0:
                self.skipping = None
        elif tag not in INLINE:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skipping:
            self.parts.append(re.sub(r"\s+", " ", data))


def speakable(raw):
    """One block per line, which is also where the voice pauses."""
    lines = []
    for line in raw.split("\n"):
        line = EMOJI.sub("", URL.sub("", line))
        line = RUPEES.sub(r"\1\2 rupees", line)
        line = " ".join(line.split())
        if not re.search(r"\w", line):
            continue
        lines.append(line if SENTENCE_END.search(line) else line + ".")
    return "\n".join(lines)


def spoken_text(source):
    match = re.match(r"---\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n(.*))?$", source, re.S)
    if not match:
        raise ValueError("no frontmatter")
    title = yaml.safe_load(match[1])["title"]
    parser = SpokenText()
    parser.feed(MarkdownIt("commonmark").enable("table").render(match[2] or ""))
    parser.close()
    return speakable(f"{title}\n" + "".join(parser.parts))


def load_posts():
    """Newest first, so a run that stops early has covered the recent posts."""
    posts, failed = [], []
    for path in sorted(POSTS.glob("*.md"), key=lambda p: p.stem, reverse=True):
        try:
            source = path.read_bytes()
            text = spoken_text(source.decode("utf-8"))
            digest = hashlib.sha256(f"{VERSION}\n{VOICE}\n{text}".encode()).hexdigest()[:12]
            posts.append({
                "slug": path.stem,
                "text": text,
                "file": f"{path.stem}.{digest}.mp3",
                "source": hashlib.sha256(source).hexdigest(),
            })
        except Exception as error:
            failed.append(path.stem)
            warn(f"{path.stem}: could not read the post: {error!r}")
    return posts, failed


def warn(message):
    prefix = "::warning::" if os.environ.get("GITHUB_ACTIONS") else "warning: "
    print(prefix + message, file=sys.stderr, flush=True)


def has_audio(post):
    path = AUDIO / post["file"]
    return path.is_file() and path.stat().st_size > 0


def write_manifest(posts):
    manifest = {
        post["slug"]: {
            "file": post["file"],
            "source": post["source"],
            # Constant bitrate, so size gives the length.
            "duration": (AUDIO / post["file"]).stat().st_size * 8 // BITRATE,
        }
        for post in posts if has_audio(post)
    }
    WORK.mkdir(exist_ok=True)
    temporary = WORK / "manifest.tmp"
    temporary.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    os.replace(temporary, MANIFEST)


def synthesize(pipeline, post):
    import numpy as np

    chunks = [
        np.asarray(result.audio, dtype="<f4")
        for result in pipeline(post["text"], voice=VOICE, split_pattern=r"\n+")
        if result.audio is not None
    ]
    if not chunks:
        raise RuntimeError("the voice returned no audio")
    samples = np.concatenate(chunks)
    AUDIO.mkdir(parents=True, exist_ok=True)
    # Outside public/, so an interrupted run cannot publish a partial file.
    temporary = WORK / "current.mp3"
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y",
         "-f", "f32le", "-ar", str(SAMPLE_RATE), "-ac", "1", "-i", "-",
         "-ac", "1", "-c:a", "libmp3lame", "-b:a", str(BITRATE), "-f", "mp3", str(temporary)],
        input=samples.tobytes(), check=True,
    )
    os.replace(temporary, AUDIO / post["file"])
    return len(samples) / SAMPLE_RATE


def generate(posts, budget_minutes):
    """Returns the slugs that failed. Posts left over by the budget are not failures."""
    started = time.monotonic()
    todo = [post for post in posts if not has_audio(post)]
    print(f"{len(posts) - len(todo)} already done, {len(todo)} to generate", flush=True)
    if not todo:
        return []

    from kokoro import KPipeline

    WORK.mkdir(exist_ok=True)
    pipeline = KPipeline(lang_code="a", repo_id=REPO, device="cpu")
    failed = []
    characters = spent = audio_total = 0
    for post in todo:
        expected = len(post["text"]) * spent / characters if characters else 0
        if budget_minutes and time.monotonic() - started + expected > budget_minutes * 60:
            print(f"Time budget of {budget_minutes:g} minutes reached, the next run continues", flush=True)
            break
        begin = time.monotonic()
        try:
            seconds = synthesize(pipeline, post)
        except Exception as error:
            failed.append(post["slug"])
            warn(f"{post['slug']}: generation failed: {error!r}")
            continue
        took = time.monotonic() - begin
        spent += took
        characters += len(post["text"])
        audio_total += seconds
        print(f"{post['file']}: {seconds:.0f}s of audio in {took:.0f}s", flush=True)
    if spent:
        print(f"Generated {audio_total / 60:.1f} minutes of audio at {audio_total / spent:.1f}x real time")
    return failed


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("slugs", nargs="*", help="only these posts (default: all)")
    parser.add_argument("--budget-minutes", type=float, default=0, help="stop cleanly after this long")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--list", action="store_true", help="dry run: show the state of each post")
    mode.add_argument("--text", action="store_true", help="dry run: print the spoken text")
    mode.add_argument("--expected", action="store_true", help="print the file names the current posts need")
    mode.add_argument("--manifest-only", action="store_true", help="write the manifest, generate nothing")
    args = parser.parse_args()

    posts, failed = load_posts()
    unknown = set(args.slugs) - {post["slug"] for post in posts} - set(failed)
    if unknown:
        parser.error("no such post: " + ", ".join(sorted(unknown)))
    selected = [post for post in posts if not args.slugs or post["slug"] in args.slugs]

    if args.expected:
        print("\n".join(post["file"] for post in selected))
    elif args.text:
        print("\n\n".join(f"=== {post['slug']}\n{post['text']}" for post in selected))
    elif args.list:
        for post in selected:
            state = "ready  " if has_audio(post) else "missing"
            print(f"{state} {len(post['text'].split()):5} words  {post['file']}")
        words = sum(len(post["text"].split()) for post in selected)
        print(f"{len(selected)} posts, {sum(map(has_audio, selected))} ready, {words} words")
    else:
        try:
            if not args.manifest_only:
                failed += generate(selected, args.budget_minutes)
        finally:
            write_manifest(posts)
        without = failed + [p["slug"] for p in selected if not has_audio(p) and p["slug"] not in failed]
        print(f"Posts without audio: {len(without)}")
        for slug in without:
            print(f"  {slug}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
