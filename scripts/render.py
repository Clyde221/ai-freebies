"""把 data/benefits.json 渲染为 README 看板表格与 Pages 数据文件。

用法：python scripts/render.py
README 中需要预留标记：
<!-- BENEFITS:START -->
<!-- BENEFITS:END -->
"""

import json
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT / "data" / "benefits.json"
README = ROOT / "README.md"
DOCS_DATA = ROOT / "docs" / "data.json"

START = "<!-- BENEFITS:START -->"
END = "<!-- BENEFITS:END -->"
STATUS_ORDER = {"可领": 0, "即将过期": 1, "待验证": 2, "已过期": 3, "已结束": 4}
DIFFICULTY_STARS = {1: "★", 2: "★★", 3: "★★★"}


def sort_key(item):
    return (
        STATUS_ORDER.get(item.get("status"), 9),
        item.get("deadline") or "9999-12-31",
        item.get("name", ""),
    )


def link_cell(item):
    """来源列：官方链接 + 可选的领取入口；含推荐参数的入口显式标注。"""
    cell = "[链接]({})".format(item.get("source_url", ""))
    claim = item.get("claim_url")
    if claim:
        label = "领取" if not item.get("referral") else "领取（含推荐）"
        cell += " · [{}]({})".format(label, claim)
    return cell


def build_table(items):
    rows = [
        "| 福利 | 分类 | 额度 / 时长 | 截止 | 难度 | 状态 | 来源 / 领取 | 校验 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for item in items:
        deadline = item.get("deadline") or "长期"
        verified = item.get("last_verified_at")
        verified = verified[:10] if verified else "未校验"
        rows.append(
            "| {name} | {cat} | {value} | {deadline} | {diff} | {status} | {link} | {verified} |".format(
                name=item.get("name", ""),
                cat=item.get("category", ""),
                value=item.get("value", "").replace("|", "\\|"),
                deadline=deadline,
                diff=DIFFICULTY_STARS.get(item.get("difficulty"), ""),
                status=item.get("status", ""),
                link=link_cell(item),
                verified=verified,
            )
        )
    rows.append("")
    rows.append(f"> 最近更新：{date.today().isoformat()}　｜　共 {len(items)} 条")
    return "\n".join(rows)


def main():
    payload = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    items = sorted(payload.get("items", []), key=sort_key)
    table = build_table(items)

    if README.exists():
        text = README.read_text(encoding="utf-8")
        if START in text and END in text:
            head, rest = text.split(START, 1)
            _, tail = rest.split(END, 1)
            README.write_text(
                f"{head}{START}\n\n{table}\n\n{END}{tail}", encoding="utf-8"
            )
            print("README 看板已更新")
        else:
            print("README 缺少 BENEFITS 标记，跳过写入")

    DOCS_DATA.parent.mkdir(parents=True, exist_ok=True)
    DOCS_DATA.write_text(
        json.dumps({"items": items}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Pages 数据已写入：{DOCS_DATA.relative_to(ROOT)}，{len(items)} 条")


if __name__ == "__main__":
    main()
