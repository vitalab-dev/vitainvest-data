import datetime
import json
import re
import sys
import time
import urllib.error
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

BASE_BONDS_URL = "https://smart-lab.ru/q/bonds/"
PAGE_URL_TEMPLATE = "https://smart-lab.ru/q/bonds/order_by_val_to_day/desc/page{page}/"
MAX_PAGES = 15
REQUEST_DELAY_SEC = 1.5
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


def parse_ratings(html: str) -> dict[str, dict[str, str]]:
    parser = SmartLabTableParser()
    parser.feed(html)
    found: dict[str, dict[str, str]] = {}

    rating_col: int | None = None
    for cells, _ in parser.rows:
        lowered = [c.lower() for c in cells]
        if any("рейтинг" in c for c in lowered):
            for idx, c in enumerate(lowered):
                if "рейтинг" in c:
                    rating_col = idx
                    break
            break

    for cells, hrefs in parser.rows:
        secid = None
        for href in hrefs:
            m = SECID_RE.search(href)
            if m:
                secid = m.group(1).upper()
                break
        if not secid:
            continue

        raw_rating = None
        norm = None
        if rating_col is not None and rating_col < len(cells):
            candidate = cells[rating_col].strip()
            norm = normalize_rating(candidate)
            if norm:
                raw_rating = candidate

        if not norm:
            for cell in cells:
                candidate = cell.strip()
                norm = normalize_rating(candidate)
                if norm:
                    raw_rating = candidate
                    break

        if norm and raw_rating:
            found[secid] = {"rating": norm, "raw": raw_rating}

    return found


def main() -> int:
    all_ratings: dict[str, dict[str, str]] = {}

    for page in range(1, MAX_PAGES + 1):
        url = BASE_BONDS_URL if page == 1 else PAGE_URL_TEMPLATE.format(page=page)
        try:
            html = fetch_html(url)
        except urllib.error.HTTPError as exc:
            print(f"HTTP {exc.code} on {url}", file=sys.stderr)
            if page == 1:
                break
            break
        except Exception as exc:
            print(f"Error fetching {url}: {exc}", file=sys.stderr)
            if page == 1:
                break
            continue

        page_ratings = parse_ratings(html)
        added = 0
        for secid, info in page_ratings.items():
            if secid not in all_ratings:
                all_ratings[secid] = info
                added += 1

        print(f"Page {page}: parsed {len(page_ratings)}, new {added}, total {len(all_ratings)}")
        if page > 1 and added == 0:
            break

        if page < MAX_PAGES:
            time.sleep(REQUEST_DELAY_SEC)

    if len(all_ratings) < 30:
        print(
            f"Refusing to overwrite {OUT_PATH}: only {len(all_ratings)} ratings parsed.",
            file=sys.stderr,
        )
        return 1

    payload = {
        "updated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "smart-lab.ru",
        "count": len(all_ratings),
        "ratings": dict(sorted(all_ratings.items())),
    }
    OUT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {OUT_PATH} with {len(all_ratings)} ratings.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
