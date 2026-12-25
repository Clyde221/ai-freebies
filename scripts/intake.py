"""从 Issue 正文解析一条福利线索并入库（供 GitHub Actions 调用）。

依赖环境变量 ISSUE_BODY。正文格式为「字段: 值」逐行书写：
名称: xxx
分类: Token
来源链接: https://...
额度: 100 万 Token/月
截止: 2027-01-31
备注: 需要海外网络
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


def parse_body(body: str) -> dict:
    result = {}
    for line in body.splitlines():
        line = line.strip().lstrip("-*").strip()
        for label, key in FIELDS.items():
            if line.startswith(label):
                value = re.sub(r"^%s[:：]\s*" % label, "", line).strip()
                if value:
                    result[key] = value
    return result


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
    if data.get("category") not in CATEGORIES:
        data["category"] = "其他"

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
