
"""Olive no Oka official menu CSV scraper."""
import csv
import io
import json
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE_URL = "https://www.olivenooka.jp"
MENU_BASE = BASE_URL + "/menu/"
CSV_BASE = MENU_BASE + "data/"
IMAGE_BASE = MENU_BASE + "images/menu/"

# 公式サイトのCSVとカテゴリ名
MENU_CATEGORIES = [
    ("季節限定", "menu_season.csv"),
    ("前菜", "menu_appetizer.csv"),
    ("スープ", "menu_soup.csv"),
    ("サラダ", "menu_salad.csv"),
    ("米料理", "menu_rice.csv"),
    ("ピッツァ", "menu_pizza.csv"),
    ("パスタ", "menu_pasta.csv"),
    ("肉料理", "menu_meat.csv"),
    ("デザート", "menu_desert.csv"),
    ("お子様", "menu_kids.csv"),
]

USER_AGENT = (
    "Mozilla/5.0 (compatible; OliveNoOkaMenuUpdater/1.0)"
)


def fetch_text(url):
    """公式サイトからテキストを取得する。"""
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/csv,text/plain,*/*",
        },
    )

    with urllib.request.urlopen(request, timeout=30) as response:
        raw = response.read()

    # UTF-8 BOM付きCSVにも対応
    return raw.decode("utf-8-sig")


def normalize_image(image_name):
    """画像ファイル名から絶対URLを作る。"""
    if not image_name:
        return ""

    image_name = image_name.strip()

    if image_name.startswith(("http://", "https://")):
        return image_name

    return IMAGE_BASE + image_name.lstrip("/")


def parse_csv(csv_text, category, csv_url):
    """CSVを読み込んで既存ガチャ用の商品形式に変換する。"""
    reader = csv.DictReader(io.StringIO(csv_text))
    items = []

    for row in reader:
        name = (row.get("name") or "").strip()

        if not name:
            continue

        # 税込価格を優先
        taxin = (row.get("taxin") or "").strip()
        price = (row.get("price") or "").strip()

        if taxin:
            price_value = taxin
        else:
            price_value = price

        try:
            price_value = int(
                price_value.replace(",", "").replace("円", "")
            )
        except (ValueError, AttributeError):
            price_value = None

        image_name = (row.get("img") or "").strip()

        items.append({
            "name": name,
            "price": price_value,
            "category": category,
            "image": normalize_image(image_name),
            "source": csv_url,
        })

    return items


def scrape():
    """全対象カテゴリのCSVを取得してメニュー情報を返す。"""
    all_items = []
    failed_pages = []
    page_counts = {}

    for category, csv_name in MENU_CATEGORIES:
        csv_url = CSV_BASE + csv_name

        try:
            csv_text = fetch_text(csv_url)
            items = parse_csv(csv_text, category, csv_url)

            all_items.extend(items)
            page_counts[category] = len(items)

            print(f"[OK] {category}: {len(items)}件")

        except Exception as error:
            page_counts[category] = 0
            failed_pages.append({
                "category": category,
                "url": csv_url,
                "error": str(error),
            })

            print(f"[ERROR] {category}: {error}")

    categories = list(dict.fromkeys(
        item["category"] for item in all_items
    ))

    return {
        "items": all_items,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "source": BASE_URL,
        "count": len(all_items),
        "categories": categories,
        "failed_pages": failed_pages,
        "page_counts": page_counts,
    }


if __name__ == "__main__":
    data = scrape()
    print(json.dumps(data, ensure_ascii=False, indent=2))
