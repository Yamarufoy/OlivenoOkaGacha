from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse
from pathlib import Path
from datetime import datetime
from urllib.request import Request, urlopen
from urllib.parse import urljoin
import json, re, threading

try:
    from bs4 import BeautifulSoup
except ImportError:
    raise SystemExit("依存ライブラリがありません。先に install.bat を実行してください。")

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / "menu_cache.json"
BASE = "https://www.olivenooka.jp"
INDEX = BASE + "/menu/index.html"
ALCOHOL_WORDS = re.compile(r"ビール|ワイン|サワー|ハイボール|スパークリング|ブリュット|アルコール|リキュール|カクテル|ウイスキー|焼酎|日本酒", re.I)
PRICE_RE = re.compile(r"税込\s*￥?\s*¥?\s*([\d,]+)")
YEN_RE = re.compile(r"[¥￥]\s*([\d,]+)\s*（?\s*税込")

def get_html(url):
    req = Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; OliveMenuGacha/1.0)"})
    with urlopen(req, timeout=18) as res:
        return res.read()

def clean(s):
    return re.sub(r"\s+", " ", s or "").strip()

def category_for(title, url):
    # Prefer the page slug: some official pages use a generic H1 such as "メニュー".
    slug = url.rsplit("/", 1)[-1].lower()
    slug_rules = [
        ("前菜", ("appetizer",)),
        ("サラダ・スープ", ("salad-and-soup", "soup")),
        ("パスタ", ("pasta",)),
        ("ピッツァ", ("pizza",)),
        ("肉料理", ("meat-dishes",)),
        ("ごはん・ドリア", ("rice", "doria")),
        ("デザート", ("dessert", "dolce")),
        ("ドリンク", ("alcohol-and-drink", "drink")),
        ("トッピング", ("topping",)),
        ("期間限定", ("season",)),
    ]
    for category, slugs in slug_rules:
        if any(slug.startswith(x) for x in slugs):
            return category

    t = (title + " " + url).lower()
    rules = [
        ("前菜", ["前菜", "appetizer"]),
        ("サラダ・スープ", ["サラダ", "スープ", "salad"]),
        ("パスタ", ["パスタ", "pasta"]),
        ("ピッツァ", ["ピッツァ", "ピザ", "pizza"]),
        ("肉料理", ["肉料理", "meat"]),
        ("ごはん・ドリア", ["ドリア", "ごはん", "rice"]),
        ("デザート", ["デザート", "ドルチェ", "dessert", "dolce"]),
        ("ドリンク", ["ドリンク", "drink"]),
        ("トッピング", ["トッピング", "topping"]),
        ("期間限定", ["期間限定", "season"]),
    ]
    for cat, words in rules:
        if any(w in t for w in words):
            return cat
    return title or "その他"


def scrape():
    html = get_html(INDEX)
    soup = BeautifulSoup(html, "html.parser")
    urls = []
    for a in soup.select("a[href]"):
        href = urljoin(INDEX, a.get("href", ""))
        if re.match(r"https://www\.olivenooka\.jp/menu/[^?#]+\.html", href) and href not in urls:
            urls.append(href)

    # Known official menu pages are also checked explicitly. This prevents a page
    # from being skipped when its navigation link is rendered by JavaScript.
    fallback = [
        "appetizer.html", "salad-and-soup.html", "soup.html", "pasta.html",
        "pizza.html", "meat-dishes.html", "season.html", "topping.html",
        "alcohol-and-drink.html",
    ]
    for slug in fallback:
        u = BASE + "/menu/" + slug
        if u not in urls:
            urls.append(u)

    items, seen, failed_pages, page_counts = [], set(), [], {}
    for url in urls:
        try:
            page = BeautifulSoup(get_html(url), "html.parser")
        except Exception as exc:
            failed_pages.append(f"{url}: {type(exc).__name__}")
            continue

        title_node = page.find(["h1", "h2"])
        page_title = clean(title_node.get_text(" ", strip=True)) if title_node else ""
        category = category_for(page_title, url)
        headings = page.find_all(["h3", "h4", "h5"])
        before_count = len(items)

        for heading in headings:
            name = clean(heading.get_text(" ", strip=True))
            if not name or len(name) > 120:
                continue

            # Official pages do not use exactly the same product-card nesting.
            # Read text after each product heading until the next product heading
            # and extract the tax-included price from that segment.
            following_text = []
            for element in heading.next_elements:
                if getattr(element, "name", None) in ("h3", "h4", "h5"):
                    break
                if isinstance(element, str):
                    value = clean(str(element))
                    if value:
                        following_text.append(value)
            segment = " ".join(following_text)
            match = re.search(r"税込\s*[¥￥]?\s*([\d,]+)", segment)
            if not match:
                continue

            price = int(match.group(1).replace(",", ""))
            if not 0 < price <= 30000:
                continue
            if ALCOHOL_WORDS.search(name):
                continue
            # Do not include alcoholic drinks; keep non-alcoholic drink-bar items.
            if category == "ドリンク" and not any(x in name for x in ["ドリンクバー", "ジュニアドリンク"]):
                continue

            key = (name, price)
            if key in seen:
                continue
            seen.add(key)

            image = ""
            for parent in heading.parents:
                if getattr(parent, "name", None) in ("article", "li"):
                    img = parent.find("img")
                    if img:
                        image = urljoin(url, img.get("src") or img.get("data-src") or "")
                    break
            items.append({
                "name": name, "price": price, "category": category,
                "image": image, "source": url
            })
        page_counts[url] = len(items) - before_count

    if not items:
        details = "; ".join(failed_pages[:3])
        raise RuntimeError("公式サイトからメニューを読み取れませんでした。" + (" 取得失敗: " + details if details else ""))

    found_categories = sorted({x["category"] for x in items})
    return {
        "items": items,
        "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": INDEX,
        "count": len(items),
        "categories": found_categories,
        "failed_pages": failed_pages,
        "page_counts": page_counts,
    }

def load_cache():
    if CACHE.exists():
        try:
            return json.loads(CACHE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return None

def refresh():
    data = scrape()
    CACHE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data

class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def do_GET(self):
        if urlparse(self.path).path == "/api/menu":
            try:
                data = refresh()
                data["status"] = "live"
                self.send_json(200, data)
            except Exception as e:
                cached = load_cache()
                if cached:
                    cached["status"] = "cached"
                    cached["warning"] = "公式サイトからの更新に失敗したため、保存済みデータを表示しています。"
                    self.send_json(200, cached)
                else:
                    self.send_json(502, {"status": "error", "message": str(e)})
            return
        return super().do_GET()

    def send_json(self, status, data):
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

if __name__ == "__main__":
    print("オリーブの丘ガチャを起動しています: http://127.0.0.1:8765")
    print("終了するにはこのウィンドウで Ctrl+C を押してください。")
    ThreadingHTTPServer(("127.0.0.1", 8765), Handler).serve_forever()
