"""Fetch the raw material for tests/fixtures/tiny from CC-NEWS.

Step 1 (network):  uv run --group fixture python scripts/make_tiny_fixture.py fetch
Step 2 (offline):  uv run --group fixture python scripts/make_tiny_fixture.py build

`fetch` downloads only the first few MB of each WARC file listed in sources.txt and writes
the English articles it finds to .cache/tiny_fixture/articles.jsonl. `build` joins the chosen
articles (selection.json) with the hand-written pages (handwritten.jsonl) into pages.jsonl.
`fetch --files <WARC path> ... --out <file>` fetches other files, such as the seed headlines
of `percolate generate-monitors`.
Only the title, URL and first words of each article go into the repo.
"""

import argparse
import io
import json
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).parent.parent
FIXTURE = ROOT / "tests/fixtures/tiny"
ARTICLES = ROOT / ".cache/tiny_fixture/articles.jsonl"
BASE_URL = "https://data.commoncrawl.org/"
USER_AGENT = "percolate-fixture-builder/0.1"
BYTES_PER_FILE = 5_000_000
DOWNLOADS_AT_ONCE = 5
MAX_WORDS = 60
MIN_WORDS = 80
ENGLISH = {"the", "and", "of", "to", "in", "a", "is", "for", "on", "that", "with", "was"}


def looks_english(text: str) -> bool:
    words = re.findall(r"[^\W\d_]+", text.lower())
    return len(words) >= MIN_WORDS and sum(w in ENGLISH for w in words) / len(words) > 0.18


def download(path: str) -> bytes:
    headers = {"User-Agent": USER_AGENT, "Range": f"bytes=0-{BYTES_PER_FILE}"}
    request = urllib.request.Request(BASE_URL + path, headers=headers)
    with urllib.request.urlopen(request, timeout=120) as response:
        return response.read()


def fetch(paths: list[str], articles: Path) -> None:
    import trafilatura
    from warcio.archiveiterator import ArchiveIterator

    articles.parent.mkdir(parents=True, exist_ok=True)
    seen: set[str] = set()
    with articles.open("w", encoding="utf-8") as out, ThreadPoolExecutor(DOWNLOADS_AT_ONCE) as pool:
        for path, body in zip(paths, pool.map(download, paths), strict=True):
            kept = 0
            records = ArchiveIterator(io.BytesIO(body))
            while True:
                try:
                    record = next(records)
                    if record.rec_type != "response":
                        continue
                    html = record.content_stream().read()
                except StopIteration:
                    break
                except Exception:  # the last record is cut off by the range request
                    break
                url = record.rec_headers.get_header("WARC-Target-URI")
                page = trafilatura.bare_extraction(html, url=url, with_metadata=True)
                if page is None or not page.title or url in seen or not looks_english(page.text):
                    continue
                seen.add(url)
                kept += 1
                row = {
                    "url": url,
                    "time_seen": record.rec_headers.get_header("WARC-Date"),
                    "title": page.title,
                    "text": page.text,
                }
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
            print(f"{path.rsplit('/', 1)[1]}: {kept} English articles", flush=True)


def build() -> None:
    articles = {}
    for line in ARTICLES.open(encoding="utf-8"):
        row = json.loads(line)
        articles[row["url"]] = row
    pages = []
    for key, url in json.loads((FIXTURE / "selection.json").read_text(encoding="utf-8")).items():
        row = articles[url]
        text = " ".join(row["text"].split()[:MAX_WORDS])
        page = {"key": key, "url": url, "source": "ccnews", "time_seen": row["time_seen"]}
        pages.append({**page, "published": None, "title": row["title"], "text": text})
    for line in (FIXTURE / "handwritten.jsonl").open(encoding="utf-8"):
        pages.append(json.loads(line))
    pages.sort(key=lambda p: (p["time_seen"], p["key"]))
    lines = [json.dumps(p, ensure_ascii=False) for p in pages]
    (FIXTURE / "pages.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(pages)} page versions")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("step", choices=["fetch", "build"])
    parser.add_argument("--files", nargs="+", help="WARC paths. Default: sources.txt.")
    parser.add_argument("--out", type=Path, default=ARTICLES)
    args = parser.parse_args()
    if args.step == "build":
        build()
    else:
        listed = (FIXTURE / "sources.txt").read_text(encoding="utf-8").split()
        fetch(args.files or listed, args.out)
