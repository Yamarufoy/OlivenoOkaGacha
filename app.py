
"""Olive no Oka official menu CSV scraper."""
import csv
import io
import json
import re
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from html import unescape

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
    ("ドリンク", "menu_drink.csv"),
]

USER_AGENT = (
    "Mozilla/5.0 (compatible; OliveNoOkaMenuUpdater/1.0)"
)

# 自動登録しない商品
EXCLUDED_ITEMS = {
    "ジュニアドリンクバー",
    "3歳以下のお子様ドリンクバー無料",
    "ドリンクバー単品",
}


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
    """CSVを読み込んで商品情報を抽出する。"""
    reader = csv.DictReader(io.StringIO(csv_text))
    items = []
    seen = set()

    for row in reader:
        name = (row.get("name") or "").strip()
        if not name:
            continue

        price = (row.get("price") or "").strip()
        taxin = (row.get("taxin") or "").strip()
        image_name = (row.get("img") or "").strip()

        # HTMLタグを処理する
        name = unescape(name)

        # <br> は商品名の区切りとして処理
        name = re.sub(r"<br\s*/?>", "", name, flags=re.I)

        # 画像URL
        image_url = normalize_image(image_name)

        # 商品名欄に複数商品が入っている場合
        # 価格情報を目印に分割する
        embedded_items = re.findall(
            r"([^￥¥]+?)\s*[￥¥]\s*([\d,]+)"
            r"\s*[（(]\s*税込\s*[￥¥]?\s*([\d,]+)\s*[）)]",
            name
        )

        if embedded_items:
            candidates = [
                (
                    item_name.strip(),
                    int(item_taxin.replace(",", ""))
                )
                for item_name, _, item_taxin in embedded_items
            ]
        else:
            try:
                if taxin:
                    item_price = int(
                        taxin.replace(",", "").replace("円", "")
                    )
                elif price:
                    item_price = int(
                        price.replace(",", "").replace("円", "")
                    )
                else:
                    item_price = None
            except ValueError:
                item_price = None

            candidates = [(name, item_price)]

        # 除外対象の商品を取り除く
        # candidates作成後に実行することで、
        # 複数商品が1つのname欄にある場合にも対応
        filtered_candidates = []

        for item_name, item_price in candidates:
            item_name = item_name.strip()

            if item_name in EXCLUDED_ITEMS:
                print(f"[SKIP] 除外商品: {item_name}")
                continue

            filtered_candidates.append((item_name, item_price))

        candidates = filtered_candidates

        for item_name, item_price in candidates:
            item_name = item_name.strip()

            if not item_name or item_price is None:
                print(
                    f"[WARNING] 価格を取得できません: "
                    f"{category} / {item_name}"
                )
                continue

            # 同じカテゴリー・商品名・価格・画像は重複登録しない
            key = (
                category,
                item_name,
                item_price,
                image_url
            )

            if key in seen:
                continue

            seen.add(key)

            items.append({
                "name": item_name,
                "price": item_price,
                "category": category,
                "image": image_url,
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
