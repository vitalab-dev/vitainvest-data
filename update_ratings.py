import datetime
import json
import re
import sys
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

URLS = [
    "https://smart-lab.ru/q/bonds/",
    "https://smart-lab.ru/q/ofz/",
]
OUT_PATH = Path("ratings.json")
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; VitaInvestRatingsBot/1.0)",
    "Accept": "text/html,application/xhtml+xml",
}

SECID_RE = re.compile(r"/q/bonds/([A-Za-z0-9]+)/?$")
RATING_RE = re.compile(
    r"^(?:ru|e)?(AAA|AA|A|BBB|BB|B|CCC|CC|C|RD|D)([+-])?(?:\(RU\)|\.ru)?$",
    re.IGNORECASE,
)


def normalize_rating(text: str) -> str | None:
    cleaned = text.strip().replace("−", "-").replace(" ", "")
    m = RATING_RE.match(cleaned)
    if not m:
        return None
    base = m.group(1).upper()
    sign = m.group(2) or ""
    return f"{base}{sign}"


class SmartLabTableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.in_row = False
        self.in_cell = False
        self.current_row: list[str] = []
        self.current_hrefs: list[str] = []
        self.current_text: list[str] = []
        self.rows: list[tuple[list[str], list[str]]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            self.in_row = True
            self.current_row = []
            self.current_hrefs = []
        elif tag in ("td", "th") and self.in_row:
            self.in_cell = True
            self.current_text = []
        elif tag == "a" and self.in_row:
            for k, v in attrs:
                if k == "href" and v:
                    self.current_hrefs.append(v)

    def handle_data(self, data: str) -> None:
        if self.in_cell:
            self.current_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in ("td", "th") and self.in_cell:
            self.current_row.append("".join(self.current_text).strip())
            self.in_cell = False
        elif tag == "tr" and self.in_row:
            if self.current_row:
                self.rows.append((self.current_row, self.current_hrefs))
            self.in_row = False


def fetch_html(url: str) -> str:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def extract_ratings(html: str) -> dict[str, dict[str, str]]:
    parser = SmartLabTableParser()
    parser.feed(html)
    found: dict[str, dict[str, str]] = {}

    for cells, hrefs in parser.rows:
        secid = None
        for href in hrefs:
            m = SECID_RE.search(href)
            if m:
                secid = m.group(1).upper()
                break
        if not secid:
            continue

        for cell in cells:
            norm = normalize_rating(cell)
            if norm:
                found[secid] = {"rating": norm, "raw": cell.strip()}
                break
    return found


def main() -> int:
    merged: dict[str, dict[str, str]] = {}
    for url in URLS:
        try:
            html = fetch_html(url)
            part = extract_ratings(html)
            print(f"{url}: parsed {len(part)} ratings")
            merged.update(part)
        except Exception as exc:
            print(f"WARN: failed to fetch {url}: {exc}", file=sys.stderr)

    if len(merged) < 30:
        print(
            f"ERROR: too few ratings parsed ({len(merged)}). Keeping previous ratings.json.",
            file=sys.stderr,
        )
        return 1

    payload = {
        "updated_at": datetime.datetime.now(datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        ),
        "source": "smart-lab.ru",
        "count": len(merged),
        "ratings": dict(sorted(merged.items())),
    }
    OUT_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"Saved {len(merged)} ratings to {OUT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
