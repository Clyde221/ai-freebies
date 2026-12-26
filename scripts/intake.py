"""从 Issue 正文解析一条福利线索并入库（供 GitHub Actions 调用）。

依赖环境变量 ISSUE_BODY。同时兼容两种正文：

1. GitHub Issue 表单（「新增福利线索」模板）生成的正文，按 `### 字段标题` 分节：
   ### 名称
   某某平台免费 API 额度
2. 手写的「字段: 值」逐行格式：
   名称: xxx
   分类: Token
   来源链接: https://...
"""

import hashlib
import json
import os
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT / "data" / "benefits.json"
CATEGORIES = {"Token", "会员", "云服务器", "GPU", "其他"}
FIELDS = {"名称": "name", "分类": "category", "来源链接": "source_url", "额度": "value", "截止": "deadline", "备注": "note"}
# Issue 表单的字段标题 -> 数据字段
SECTION_FIELDS = {
    "名称": "name",
    "分类": "category",
    "来源链接": "source_url",
    "额度 / 时长": "value",
    "额度/时长": "value",
    "截止日期": "deadline",
    "备注": "note",
}
DATE_RE = re.compile(r"(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})")


def strip_label(value: str) -> str:
    """去掉用户可能手写在前面的「字段: 」前缀。"""
    for label in FIELDS:
        value = re.sub(r"^%s[:：]\s*" % label, "", value)
    return value.strip()


def parse_body(body: str) -> dict:
    result = {}
    current = None
    buffer = []

    def flush():
        if not current or not buffer:
            return
        text = strip_label(" ".join(buffer))
        if text and text != "_No response_":
            result.setdefault(current, text)

    for raw in body.splitlines():
        line = raw.strip()
        if line.startswith("#"):
            flush()
            buffer = []
            current = SECTION_FIELDS.get(line.lstrip("#").strip())
            continue
        if not line:
            continue
        if current:
            buffer.append(line.lstrip("-*").strip())
            continue
        for label, key in FIELDS.items():
            if line.startswith(label):
                value = strip_label(line.lstrip("-*"))
                if value:
                    result[key] = value
    flush()
    return result


def normalize_deadline(value):
    """把 2027-01-31 / 2027/1/31 / 2027年1月31日 统一成 YYYY-MM-DD；无法识别返回 None。"""
    if not value:
        return None
    match = DATE_RE.search(value)
    if not match:
        return None
    year, month, day = (int(part) for part in match.groups())
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None



def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    if not slug:
        # 纯中文名称无法转 ASCII，用内容哈希保证稳定唯一
        slug = "benefit-" + hashlib.md5(text.encode("utf-8")).hexdigest()[:8]
    return slug[:50]


def main():
    body = os.environ.get("ISSUE_BODY", "")
    if not body.strip():
        sys.exit("缺少 ISSUE_BODY，跳过")
    data = parse_body(body)

    if not data.get("name") or not data.get("source_url"):
        sys.exit("缺少「名称」或「来源链接」，无法入库")
    if not data["source_url"].startswith(("http://", "https://")):
        sys.exit("「来源链接」不是合法网址，需以 http:// 或 https:// 开头")
    if data.get("category") not in CATEGORIES:
        data["category"] = "其他"
    raw_deadline = data.get("deadline")
    data["deadline"] = normalize_deadline(raw_deadline)
    if raw_deadline and not data["deadline"]:
        print(f"截止日期「{raw_deadline}」无法识别，按长期有效处理")

    payload = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    items = payload.get("items", [])
    if any(item.get("source_url") == data["source_url"] for item in items):
        print("该来源链接已存在，跳过")
        return

    base = slugify(data["name"])
    known = {item.get("id") for item in items}
    slug, n = base, 2
    while slug in known:
        slug = f"{base}-{n}"
        n += 1

    items.append(
        {
            "id": slug,
            "name": data["name"],
            "category": data.get("category", "其他"),
            "source_url": data["source_url"],
            "value": data.get("value", "待核实"),
            "deadline": data.get("deadline") or None,
            "difficulty": 2,
            "status": "待验证",
            "note": data.get("note", "来自 Issue 提交，待复核"),
            "added_at": date.today().isoformat(),
            "last_verified_at": None,
        }
    )
    payload["items"] = items
    DATA_FILE.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"已入库：{slug}")


if __name__ == "__main__":
    main()
