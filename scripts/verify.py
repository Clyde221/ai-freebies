"""校验 data/benefits.json 中每条福利的来源链接与截止时间，更新状态。

用法：python scripts/verify.py
状态规则：
- HTTP 404 / 410        -> 已结束
- 截止日期已过          -> 已过期
- 截止日期 7 天内       -> 即将过期
- 链接可访问            -> 可领
- 网络异常              -> 状态不变，不刷新 last_verified_at
"""

import json
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT / "data" / "benefits.json"
TIMEOUT = 20
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
EXPIRING_DAYS = 7


def probe(url: str):
    """返回 HTTP 状态码；网络异常返回 None。"""
    req = urllib.request.Request(url, headers={"User-Agent": UA}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return resp.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except Exception:
        return None


def parse_date(value):
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def next_status(item, http_code, today):
    if item.get("value") == "待核实":
        return "待验证"
    if http_code in (404, 410):
        return "已结束"
    deadline = parse_date(item.get("deadline"))
    if deadline:
        if deadline < today:
            return "已过期"
        if (deadline - today).days <= EXPIRING_DAYS:
            return "即将过期"
    if http_code and 200 <= http_code < 400:
        return "可领"
    return item.get("status", "待验证")


def main():
    if not DATA_FILE.exists():
        sys.exit(f"找不到数据文件：{DATA_FILE}")

    payload = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    items = payload.get("items", [])
    today = date.today()
    now = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    changed = 0
    unreachable = []

    for item in items:
        url = item.get("source_url")
        code = probe(url) if url else None
        old = item.get("status")
        new = next_status(item, code, today)
        item["status"] = new
        if code and 200 <= code < 400:
            item["last_verified_at"] = now
        elif code is None:
            unreachable.append(item.get("id"))
        if new != old:
            changed += 1
            print(f"[状态变更] {item.get('id')}: {old} -> {new}")

    payload["updated_at"] = now
    DATA_FILE.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"校验完成：{len(items)} 条，状态变更 {changed} 条")
    if unreachable:
        print("网络异常未校验：" + ", ".join(filter(None, unreachable)))


if __name__ == "__main__":
    main()
