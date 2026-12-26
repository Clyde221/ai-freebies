"""从 sources.json 配置的 RSS 源抓取候选福利线索，去重后以「待验证」入库。

用法：python scripts/fetch.py
只做候选收集，不判断活动真伪；真伪由 verify.py 与人工复核负责。
"""

import json
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT / "data" / "benefits.json"
SOURCES_FILE = ROOT / "sources.json"
TIMEOUT = 20
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

KEYWORDS = [
    "free tier", "free plan", "free credits", "free trial", "for free", "free access",
    "no cost", "giveaway", "promo code",
    "免费", "免费额度", "领取", "赠送", "试用", "限时", "内测",
]
# 英文关键词按整词匹配，避免 Freedom 这类词被 free 误命中
KEYWORD_PATTERNS = [
    re.compile(r"\b%s\b" % re.escape(k), re.IGNORECASE) if k.isascii() else re.compile(re.escape(k))
    for k in KEYWORDS
]
# 次级规则：free 与 AI 资源语境词同时出现才算命中
FREE_WORD = re.compile(r"\bfree\b", re.IGNORECASE)
FREE_CONTEXT = re.compile(
    r"\b(tier|credits?|trial|access|plan|api|gpu|tokens?|usage|quota)\b", re.IGNORECASE
)
# 惯用语 / 无关词排除，避免 credit facility、distortion-free 这类噪声
EXCLUDE_PATTERNS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"credit facility", r"credit union", r"free[- ]form", r"free lunch",
        r"distortion-free", r"text-free", r"smoke-free", r"beta update",
        r"model-free", r"free-floating", r"免费下载",
    )
]


def is_candidate(title: str) -> bool:
    if any(p.search(title) for p in EXCLUDE_PATTERNS):
        return False
    if any(p.search(title) for p in KEYWORD_PATTERNS):
        return True
    return bool(FREE_WORD.search(title) and FREE_CONTEXT.search(title))
MAX_PER_SOURCE = 15


def fetch_rss(url: str) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.read()


def parse_entries(raw: bytes):
    """兼容 RSS 2.0 与 Atom。"""
    root = ET.fromstring(raw)
    ns = {"atom": "http://www.w3.org/2005/Atom"}
    entries = []
    for node in root.iter():
        tag = node.tag.split("}")[-1]
        if tag not in ("item", "entry"):
            continue
        title, link = "", ""
        for child in node:
            ctag = child.tag.split("}")[-1]
            if ctag == "title" and child.text:
                title = child.text.strip()
            elif ctag == "link":
                link = (child.get("href") or child.text or "").strip()
        if title and link:
            entries.append((title, link))
    return entries


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (slug or "item")[:50]


def main():
    if not SOURCES_FILE.exists():
        sys.exit(f"找不到源配置：{SOURCES_FILE}")

    sources = json.loads(SOURCES_FILE.read_text(encoding="utf-8"))
    payload = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    items = payload.get("items", [])
    known_urls = {item.get("source_url") for item in items}
    known_ids = {item.get("id") for item in items}
    today = date.today().isoformat()
    added = 0

    for source in sources:
        try:
            entries = parse_entries(fetch_rss(source["url"]))
        except Exception as exc:
            print(f"[抓取失败] {source.get('name')}: {exc}")
            continue

        hits = 0
        for title, link in entries:
            if hits >= MAX_PER_SOURCE:
                break
            if not is_candidate(title):
                continue
            if link in known_urls:
                continue
            base = slugify(title)
            slug = base
            n = 2
            while slug in known_ids:
                slug = f"{base}-{n}"
                n += 1
            items.append(
                {
                    "id": slug,
                    "name": title,
                    "category": source.get("category", "其他"),
                    "source_url": link,
                    "value": "待核实",
                    "deadline": None,
                    "difficulty": 2,
                    "status": "待验证",
                    "note": f"自动抓取自 {source.get('name')}，需人工确认是否为真实可领福利",
                    "added_at": today,
                    "last_verified_at": None,
                }
            )
            known_urls.add(link)
            known_ids.add(slug)
            added += 1
            hits += 1
            print(f"[新增候选] {title} -> {link}")

    payload["items"] = items
    DATA_FILE.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"抓取完成：新增候选 {added} 条，当前共 {len(items)} 条")


if __name__ == "__main__":
    main()
