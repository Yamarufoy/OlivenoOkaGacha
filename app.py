
"""
Olive no Oka menu scraper and local web server.
Fetches official menu pages and writes/serves menu data.

GitHub Pages:
    update_menu.py imports scrape() from this file.

Local:
    python app.py
"""

from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse, urljoin
from pathlib import Path
from datetime import datetime
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

import json
import re
import threading
import time

try:
    from bs4 import BeautifulSoup
except ImportError:
    raise SystemExit(
        "BeautifulSoupがありません。"
        "先に pip install beautifulsoup4 を実行してください。"
    )


# --------------------------------------------------
# 基本設定
# --------------------------------------------------

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / "menu_cache.json"

BASE = "https://www.olivenooka.jp"
MENU_BASE = BASE + "/menu/"
INDEX = MENU_BASE + "index.html"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)

TIMEOUT = 25

# 公式サイトのメニューカテゴリ
CATEGORY_RULES = [
    ("期間限定", ("season",)),
    ("前菜", ("appetizer",)),
    ("サラダ・スープ", ("salad-and-soup", "soup")),
    ("ごはん・ドリア", ("rice", "doria")),
    ("ピッツァ", ("pizza",)),
    ("パスタ", ("pasta",)),
    ("肉料理", ("meat-dishes",)),
    ("デザート", ("dessert", "dolce")),
    ("キッズメニュー", ("kids", "child")),
    ("ドリンク", ("alcohol-and-drink", "drink")),
    ("トッピング", ("topping",)),
]

# アルコール類の除外ワード
ALCOHOL_WORDS = re.compile(
    r"ビール|ワイン|サワー|ハイボール|スパークリング|"
    r"ブリュット|アルコール|リキュール|カクテル|"
    r"ウイスキー|焼酎|日本酒|ノンアルコールビール",
    re.IGNORECASE
)

# 税込価格を優先して取得する
TAX_INCLUDED_PRICE_RE = re.compile(
    r"税込\s*[¥￥]?\s*([\d,]+)\s*円?"
)

# 税込表記がない場合の価格
NORMAL_PRICE_RE = re.compile(
    r"[¥￥]\s*([\d,]+)\s*円?"
)

# 商品名として扱わない見出し
IGNORE_NAMES = {
    "メニュー",
    "前菜",
    "サラダ＆スープ",
    "サラダ・スープ",
    "パスタ",
    "ピッツァ",
    "肉料理",
    "期間限定",
    "デザート",
    "トッピング",
    "アルコール＆ドリンク",
    "米料理",
    "キッズメニュー",
    "テイクアウト",
}


# --------------------------------------------------
# HTTP取得
# --------------------------------------------------

def get_html(url):
    req = Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept": (
                "text/html,application/xhtml+xml,"
                "application/xml;q=0.9,*/*;q=0.8"
            ),
            "Accept-Language": "ja-JP,ja;q=0.9",
        },
    )

    with urlopen(req, timeout=25) as res:
        raw = res.read()

    return raw

# --------------------------------------------------
# 文字列処理
# --------------------------------------------------

def clean(value):
    """空白や改行を整理する。"""

    if not value:
        return ""

    value = str(value)
    value = value.replace("\u3000", " ")
    value = re.sub(r"\s+", " ", value)

    return value.strip()


def normalize_url(url):
    """URLを正規化する。"""

    url = url.split("#", 1)[0]
    url = url.split("?", 1)[0]

    return url.rstrip("/")


def category_for(title, url):
    """URLやページタイトルからカテゴリを判定する。"""

    slug = urlparse(url).path.rsplit("/", 1)[-1].lower()

    for category, slugs in CATEGORY_RULES:
        if any(slug.startswith(item) for item in slugs):
            return category

    text = (title + " " + url).lower()

    keyword_rules = [
        ("期間限定", ["期間限定", "season"]),
        ("前菜", ["前菜", "appetizer"]),
        ("サラダ・スープ", ["サラダ", "スープ", "salad"]),
        ("ごはん・ドリア", ["米料理", "ごはん", "ドリア", "rice"]),
        ("ピッツァ", ["ピッツァ", "ピザ", "pizza"]),
        ("パスタ", ["パスタ", "pasta"]),
        ("肉料理", ["肉料理", "meat"]),
        ("デザート", ["デザート", "ドルチェ", "dessert"]),
        ("キッズメニュー", ["キッズ", "kids"]),
        ("ドリンク", ["ドリンク", "drink"]),
        ("トッピング", ["トッピング", "topping"]),
    ]

    for category, words in keyword_rules:
        if any(word in text for word in words):
            return category

    return title or "その他"


# --------------------------------------------------
# 価格取得
# --------------------------------------------------

def extract_price(text):
    """
    テキストから税込価格を取得する。

    例:
        ¥290（税込¥319） -> 319
        税込¥319         -> 319
        ¥319             -> 319
    """

    text = clean(text)

    # 税込価格を優先
    match = TAX_INCLUDED_PRICE_RE.search(text)

    if match:
        price = int(match.group(1).replace(",", ""))

        if 0 < price <= 30000:
            return price

    # 税込表記がない場合
    match = NORMAL_PRICE_RE.search(text)

    if match:
        price = int(match.group(1).replace(",", ""))

        if 0 < price <= 30000:
            return price

    return None


# --------------------------------------------------
# メニューURL収集
# --------------------------------------------------

def collect_menu_urls():
    """メニュー一覧ページからカテゴリページを収集する。"""

    urls = []

    # まずメニュー一覧ページを取得
    soup = BeautifulSoup(get_html(INDEX), "html.parser")

    for link in soup.select("a[href]"):
        href = link.get("href", "").strip()

        if not href:
            continue

        full_url = normalize_url(urljoin(INDEX, href))

        parsed = urlparse(full_url)

        if parsed.netloc != "www.olivenooka.jp":
            continue

        if not parsed.path.startswith("/menu/"):
            continue

        if not parsed.path.endswith(".html"):
            continue

        if full_url not in urls:
            urls.append(full_url)

    # 一覧ページにリンクがない場合の補完
    fallback_pages = [
        "appetizer.html",
        "salad-and-soup.html",
        "soup.html",
        "rice.html",
        "pasta.html",
        "pizza.html",
        "meat-dishes.html",
        "dessert.html",
        "kids.html",
        "season.html",
        "topping.html",
        "alcohol-and-drink.html",
    ]

    for slug in fallback_pages:
        url = normalize_url(MENU_BASE + slug)

        if url not in urls:
            urls.append(url)

    return urls


# --------------------------------------------------
# 商品情報抽出
# --------------------------------------------------

def extract_items_from_page(page, url, category):
    """
    ページ内の商品名・価格を抽出する。

    現在の公式サイトではページによってHTML構造が異なるため、
    見出しを起点に次の商品見出しまでを調べる。
    """

    items = []

    headings = page.find_all(
        ["h2", "h3", "h4", "h5", "h6"]
    )

    for heading in headings:
        name = clean(heading.get_text(" ", strip=True))

        if not name:
            continue

        if len(name) > 120:
            continue

        if name in IGNORE_NAMES:
            continue

        if name.startswith("Image:"):
            continue

        if ALCOHOL_WORDS.search(name):
            continue

        # 次の商品見出しまでのテキストを集める
        text_parts = []

        for element in heading.next_elements:

            if element is heading:
                continue

            # 次の見出しに到達したら終了
            if getattr(element, "name", None) in (
                "h2", "h3", "h4", "h5", "h6"
            ):
                break

            if isinstance(element, str):
                value = clean(element)

                if value:
                    text_parts.append(value)

        segment = " ".join(text_parts)

        price = extract_price(segment)

        if price is None:
            continue

        # アルコールを含むカテゴリでも、
        # アルコール類そのものは登録しない
        if category == "ドリンク":
            allowed_drink_words = [
                "ドリンクバー",
                "ジュニアドリンク",
            ]

            if not any(word in name for word in allowed_drink_words):
                continue

        # 商品画像を探す
        image_url = ""

        for parent in heading.parents:

            if getattr(parent, "name", None) in (
                "article", "li"
            ):
                img = parent.find("img")

                if img:
                    src = (
                        img.get("src")
                        or img.get("data-src")
                        or img.get("data-lazy-src")
                        or ""
                    )

                    if src:
                        image_url = urljoin(url, src)

                break

        items.append({
            "name": name,
            "price": price,
            "category": category,
            "image": image_url,
            "source": url,
        })

    return items


# --------------------------------------------------
# 画像情報の確認
# --------------------------------------------------

def get_image_information(page, url):
    """
    ページ内の画像情報を取得する。

    画像内に商品名や価格が描かれている場合、
    この情報だけでは商品データ化できないため、
    ログ確認用としてURLとaltを保存する。
    """

    images = []

    for img in page.select("img"):

        src = (
            img.get("src")
            or img.get("data-src")
            or img.get("data-lazy-src")
            or ""
        )

        alt = clean(img.get("alt", ""))

        if not src:
            continue

        image_url = urljoin(url, src)

        images.append({
            "url": image_url,
            "alt": alt,
        })

    return images


# --------------------------------------------------
# メインスクレイピング
# --------------------------------------------------

def scrape():
    """公式サイトからメニュー情報を取得する。"""

    print("====================================")
    print("オリーブの丘 公式メニュー取得開始")
    print("====================================")

    urls = collect_menu_urls()

    print(f"取得対象ページ数: {len(urls)}")

    items = []
    seen = set()

    failed_pages = []
    page_counts = {}
    page_images = {}

    for index, url in enumerate(urls, start=1):

        print()
        print(f"[{index}/{len(urls)}] {url}")

        try:
            html = get_html(url)
            page = BeautifulSoup(html, "html.parser")

            if url.endswith("appetizer.html"):
                print("HTML確認:")
                print(page.get_text(" ", strip=True)[:3000])

        except Exception as exc:
            message = (
                f"{url}: {type(exc).__name__}: {exc}"
            )

            print("ページ取得失敗:", message)
            failed_pages.append(message)
            continue

        # ページタイトル
        title_node = page.find("h1")

        if title_node is None:
            title_node = page.find("h2")

        page_title = (
            clean(title_node.get_text(" ", strip=True))
            if title_node
            else ""
        )

        category = category_for(page_title, url)

        before_count = len(items)

        # 商品情報取得
        page_items = extract_items_from_page(
            page,
            url,
            category
        )

        for item in page_items:

            key = (
                item["name"],
                item["price"]
            )

            if key in seen:
                continue

            seen.add(key)
            items.append(item)

        count = len(items) - before_count
        page_counts[url] = count

        # 画像情報も確認用に記録
        images = get_image_information(page, url)

        page_images[url] = images

        print(f"カテゴリ: {category}")
        print(f"取得商品数: {count}")
        print(f"画像数: {len(images)}")

        if count == 0:
            print(
                "注意: 商品情報をテキストから取得できませんでした。"
            )

            if images:
                print("ページ内画像:")

                for image in images[:10]:
                    print(
                        " - "
                        + image["url"]
                        + " (alt="
                        + image["alt"]
                        + ")"
                    )

        # サーバー負荷を抑える
        time.sleep(0.3)

    if not items:
        details = "; ".join(failed_pages[:3])

        raise RuntimeError(
            "公式サイトから商品情報を取得できませんでした。"
            + (
                " 取得失敗: " + details
                if details
                else ""
            )
        )

    found_categories = sorted({
        item["category"]
        for item in items
    })

    data = {
        "items": items,
        "updated_at": datetime.now().astimezone().isoformat(
            timespec="seconds"
        ),
        "source": INDEX,
        "count": len(items),
        "categories": found_categories,
        "failed_pages": failed_pages,
        "page_counts": page_counts,
        "page_images": page_images,
    }

    print()
    print("====================================")
    print("メニュー取得完了")
    print("====================================")
    print(f"合計商品数: {len(items)}")
    print("取得カテゴリ: " + ", ".join(found_categories))

    print()
    print("カテゴリ別取得件数:")

    for url, count in page_counts.items():
        print(f" - {url}: {count}")

    if failed_pages:
        print()
        print("取得失敗ページ:")

        for page in failed_pages:
            print(" - " + page)

    return data


# --------------------------------------------------
# キャッシュ
# --------------------------------------------------

def load_cache():
    """保存済みデータを読み込む。"""

    if not CACHE.exists():
        return None

    try:
        return json.loads(
            CACHE.read_text(encoding="utf-8")
        )

    except Exception:
        return None


def refresh():
    """公式サイトから取得してキャッシュを更新する。"""

    data = scrape()

    CACHE.write_text(
        json.dumps(
            data,
            ensure_ascii=False,
            indent=2
        ),
        encoding="utf-8"
    )

    return data


# --------------------------------------------------
# HTTPサーバー
# --------------------------------------------------

class Handler(SimpleHTTPRequestHandler):

    def __init__(self, *args, **kwargs):
        super().__init__(
            *args,
            directory=str(ROOT),
            **kwargs
        )

    def do_GET(self):

        path = urlparse(self.path).path

        if path == "/api/menu":

            try:
                data = refresh()
                data["status"] = "live"

                self.send_json(200, data)

            except Exception as exc:

                print("メニュー更新エラー:", exc)

                cached = load_cache()

                if cached:

                    cached["status"] = "cached"

                    cached["warning"] = (
                        "公式サイトからの更新に失敗したため、"
                        "保存済みデータを表示しています。"
                    )

                    self.send_json(200, cached)

                else:

                    self.send_json(
                        502,
                        {
                            "status": "error",
                            "message": str(exc),
                        }
                    )

            return

        return super().do_GET()

    def send_json(self, status, data):

        raw = json.dumps(
            data,
            ensure_ascii=False
        ).encode("utf-8")

        self.send_response(status)

        self.send_header(
            "Content-Type",
            "application/json; charset=utf-8"
        )

        self.send_header(
            "Content-Length",
            str(len(raw))
        )

        self.send_header(
            "Cache-Control",
            "no-store"
        )

        self.end_headers()
        self.wfile.write(raw)


# --------------------------------------------------
# 起動
# --------------------------------------------------

if __name__ == "__main__":

    print("====================================")
    print("オリーブの丘ガチャ")
    print("====================================")
    print(
        "起動URL: http://127.0.0.1:8765"
    )
    print(
        "終了するには Ctrl+C を押してください。"
    )

    server = ThreadingHTTPServer(
        ("127.0.0.1", 8765),
        Handler
    )

    try:
        server.serve_forever()

    except KeyboardInterrupt:
        print("\nサーバーを終了します。")

    finally:
        server.server_close()
