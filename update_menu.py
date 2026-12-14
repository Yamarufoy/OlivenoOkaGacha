"""Fetch Olive no Oka official menu pages and write a static JSON file for GitHub Pages."""
import json
from pathlib import Path
from app import scrape

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "data" / "menu.json"
OUT.parent.mkdir(parents=True, exist_ok=True)
data = scrape()
data["status"] = "snapshot"
OUT.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"Wrote {len(data['items'])} menu items to {OUT}")
