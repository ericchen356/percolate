"""Build a thinned slice of CC-NEWS for experiments (not kept in git).

    uv run --group fixture python scripts/make_news_slice.py pages \
        --start 2026-12-16 --end 2026-12-18 --ranges 20 --out data/raw/news48
    uv run --group fixture python scripts/make_news_slice.py seeds \
        --start 2026-12-08 --end 2026-12-14 --ranges 2 --out .cache/seeds/news48.jsonl

A WARC file holds about 1 h 45 min of crawling in nearly the order of time. Small ranges spread
evenly over every file therefore give an even stream over the window. `pages` writes
pages.jsonl with the first words of each English article, and sampling.json with the share of
the news that was fetched, which `compare` needs for costs at the full rate (D-030).
"""

import argparse
import gzip
import io
import json
import random
import time
import urllib.error
import urllib.request
import zlib
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

from make_tiny_fixture import BASE_URL, MAX_WORDS, USER_AGENT, looks_english

RANGE_BYTES = 2_500_000
DOWNLOADS_AT_ONCE = 5
FILE_SPAN = timedelta(hours=3)  # longer than any file covers
ATTEMPTS = 5


def get(url: str, first: int | None = None, last: int | None = None) -> tuple[bytes, str]:
    headers = {"User-Agent": USER_AGENT}
    if first is not None:
        headers["Range"] = f"bytes={first}-{last}"
    for attempt in range(ATTEMPTS):
        try:
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=120) as response:
                return response.read(), response.headers.get("Content-Range", "")
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == ATTEMPTS - 1:
                raise
            time.sleep(2**attempt)
    raise AssertionError


def files_between(start: datetime, end: datetime) -> list[str]:
    """The WARC files that may hold pages from the window. A name holds the file's start."""
    found = []
    for year, month in sorted({(t.year, t.month) for t in (start - FILE_SPAN, start, end)}):
        listing, _ = get(f"{BASE_URL}crawl-data/CC-NEWS/{year}/{month:02}/warc.paths.gz")
        for path in gzip.decompress(listing).decode().split():
            stamp = datetime.strptime(path.split("CC-NEWS-")[-1][:14], "%Y%m%d%H%M%S")
            if start - FILE_SPAN <= stamp.replace(tzinfo=UTC) < end:
                found.append(path)
    return found


def size_of(path: str) -> int:
    return int(get(BASE_URL + path, 0, 0)[1].rsplit("/", 1)[1])


def articles(path: str, offset: int) -> list[dict[str, str]]:
    """The English articles in one range. Each record is its own gzip member, so reading can
    start at the first member that begins inside the range."""
    import trafilatura
    from warcio.archiveiterator import ArchiveIterator

    body, _ = get(BASE_URL + path, offset, offset + RANGE_BYTES - 1)
    start = body.find(b"\x1f\x8b\x08")
    while start >= 0:
        try:
            first = gzip.GzipFile(fileobj=io.BytesIO(body[start:])).read(5)
            if first == b"WARC/":
                break
        except (OSError, EOFError, zlib.error):  # those bytes can also occur by chance
            pass
        start = body.find(b"\x1f\x8b\x08", start + 1)
    if start < 0:
        return []
    found = []
    records = ArchiveIterator(io.BytesIO(body[start:]))
    while True:
        try:
            record = next(records)
            if record.rec_type != "response":
                continue
            html = record.content_stream().read()
        except Exception:  # the end, or a last record cut off by the range
            break
        url = record.rec_headers.get_header("WARC-Target-URI")
        try:
            page = trafilatura.bare_extraction(html, url=url, with_metadata=True)
        except Exception:  # one unreadable page must not lose the others
            continue
        if page is None or not page.title or not page.text or not looks_english(page.text):
            continue
        seen = record.rec_headers.get_header("WARC-Date")
        found.append({"url": url, "time_seen": seen, "title": page.title, "text": page.text})
    return found


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=["pages", "seeds"])
    parser.add_argument("--start", required=True, help="ISO date, UTC")
    parser.add_argument("--end", required=True, help="ISO date, UTC, not included")
    parser.add_argument("--ranges", type=int, required=True, help="Ranges per WARC file.")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    start, end = (datetime.fromisoformat(t).replace(tzinfo=UTC) for t in (args.start, args.end))

    paths = files_between(start, end)
    with ProcessPoolExecutor(DOWNLOADS_AT_ONCE) as pool:
        sizes = list(pool.map(size_of, paths))
        jobs = [
            (path, int((i + 0.5) * size / args.ranges - RANGE_BYTES / 2))
            for path, size in zip(paths, sizes, strict=True)
            for i in range(args.ranges)
        ]
        jobs = [(path, max(offset, 0)) for path, offset in jobs]
        batches = list(pool.map(articles, *zip(*jobs, strict=True), chunksize=1))

    rows, urls = [], set()
    for row in sorted((r for batch in batches for r in batch), key=lambda r: r["time_seen"]):
        when = datetime.fromisoformat(row["time_seen"])
        if start <= when < end and row["url"] not in urls:
            urls.add(row["url"])
            rows.append(row)
    fraction = len(jobs) * RANGE_BYTES / sum(sizes)
    print(f"{len(paths)} files, {len(jobs)} ranges, {fraction:.1%} of the bytes, {len(rows)} rows")

    def dump(records: list[dict], path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)
        path.write_text(text, encoding="utf-8", newline="\n")

    if args.what == "seeds":
        # The generator takes them in order, and may not need all: every day gets its share.
        random.Random(0).shuffle(rows)
        dump([{"title": r["title"], "time_seen": r["time_seen"]} for r in rows], args.out)
        return
    pages = [
        {
            "key": f"news-{number:05}",
            "url": row["url"],
            "source": "ccnews",
            "time_seen": row["time_seen"],
            "published": None,
            "title": row["title"],
            "text": " ".join(row["text"].split()[:MAX_WORDS]),
        }
        for number, row in enumerate(rows, start=1)
    ]
    dump(pages, args.out / "pages.jsonl")
    dump(
        [{"fraction": fraction, "files": len(paths), "ranges": len(jobs)}],
        args.out / "sampling.json",
    )


if __name__ == "__main__":
    main()
