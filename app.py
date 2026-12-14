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
    t = title + " " + url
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
        if any(w in t.lower() for w in words):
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
    # Fallback page list in case the menu index hides navigation links from the parser.
    fallback = [
        "appetizer.html", "salad-and-soup.html", "pasta.html", "pizza.html",
        "meat-dishes.html", "season.html", "topping.html", "alcohol-and-drink.html"
    ]
    for slug in fallback:
        u = BASE + "/menu/" + slug
        if u not in urls:
            urls.append(u)

    items, seen = [], set()
    for url in urls:
        try:
            page = BeautifulSoup(get_html(url), "html.parser")
        except Exception:
            continue
        title_node = page.find(["h1", "h2"])
        page_title = clean(title_node.get_text(" ", strip=True)) if title_node else ""
        category = category_for(page_title, url)
        for heading in page.find_all(["h3", "h4", "h5"]):
            name = clean(heading.get_text(" ", strip=True))
            if not name or len(name) > 100:
                continue
            # Walk up to the closest product-like container containing exactly one heading and a tax-included price.
            node, card_text = heading, ""
            for _ in range(5):
                node = node.parent
                if not getattr(node, "get_text", None):
                    break
                candidate = clean(node.get_text(" ", strip=True))
                headings = node.find_all(["h3", "h4", "h5"])
                if len(headings) <= 1 and ("税込" in candidate):
                    card_text = candidate
                    break
            if not card_text:
                continue
            match = PRICE_RE.search(card_text)
            if not match:
                # Some pages format the tax label as 税込¥NNN.
                match = re.search(r"税込\s*[¥￥]?\s*([\d,]+)", card_text)
            if not match:
                continue
            price = int(match.group(1).replace(",", ""))
            if price < 0 or price > 30000:
                continue
            if ALCOHOL_WORDS.search(name):
                continue
            # Keep the non-alcoholic drink bar lines, but do not import the alcoholic beverage section.
            if category == "ドリンク" and not any(x in name for x in ["ドリンクバー", "ジュニアドリンク"]):
                continue
            key = (name, price)
            if key in seen:
                continue
            seen.add(key)
            img = node.find("img") if hasattr(node, "find") else None
            image = ""
            if img:
                image = urljoin(url, img.get("src") or img.get("data-src") or "")
            items.append({
                "name": name, "price": price, "category": category,
                "image": image, "source": url
            })
    if not items:
        raise RuntimeError("公式サイトからメニュー情報を読み取れませんでした。")
    return {
        "items": items,
        "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": INDEX,
        "count": len(items)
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
