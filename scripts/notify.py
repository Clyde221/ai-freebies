"""把福利日报与到期提醒推送到飞书群机器人。

推送策略：
1. 每天首次运行推一次「日报」：可领统计 + 7 天内到期 + 今日新增
2. 当天日报发出后，若新出现 ≤1 天到期的条目，再补推一条紧急提醒

用法：
    python scripts/notify.py            # 正常推送（需配置 FEISHU_WEBHOOK）
    python scripts/notify.py --dry-run  # 只打印卡片 JSON，不发请求

环境变量：
    FEISHU_WEBHOOK        机器人 Webhook 地址
    FEISHU_SECRET         开启「签名校验」时填写（可选）
    NOTIFY_WINDOW_DAYS    提前提醒天数，默认 7
    GITHUB_ACTIONS        GitHub 会注入为 true；此时缺少 FEISHU_WEBHOOK 会直接失败并提示配置方法，
                          避免出现"步骤通过但实际没推送"的误判。本地运行时仅跳过推送。

去重：data/notified.json 中 __daily__ 记录日报推送日期，其余键记录单条福利的推送日期。
"""

import base64
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT / "data" / "benefits.json"
STATE_FILE = ROOT / "data" / "notified.json"
WINDOW_DAYS = int(os.environ.get("NOTIFY_WINDOW_DAYS", "7"))
MAX_ITEMS = 10
PUSH_STATUS = {"可领", "即将过期"}
DIFFICULTY = {1: "★", 2: "★★", 3: "★★★"}


def load_state() -> dict:
    if STATE_FILE.exists():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def save_state(state: dict) -> None:
    STATE_FILE.write_text(
        json.dumps(state, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def collect_due(items, today):
    due = []
    for item in items:
        deadline = item.get("deadline")
        if not deadline or item.get("status") not in PUSH_STATUS:
            continue
        try:
            days_left = (date.fromisoformat(deadline) - today).days
        except ValueError:
            continue
        if 0 <= days_left <= WINDOW_DAYS:
            due.append((days_left, item))
    due.sort(key=lambda pair: pair[0])
    return due


def build_card(due, today) -> dict:
    elements = []
    for days_left, item in due[:MAX_ITEMS]:
        when = "今天截止" if days_left == 0 else f"剩 {days_left} 天"
        elements.append(
            {
                "tag": "div",
                "text": {
                    "tag": "lark_md",
                    "content": (
                        f"**{item['name']}**\n"
                        f"截止 {item.get('deadline')}（{when}）　{item.get('category')}　"
                        f"{DIFFICULTY.get(item.get('difficulty'), '')}　{item.get('status')}\n"
                        f"{item.get('value')}\n"
                        f"[官方来源]({item.get('source_url')})"
                    ),
                },
            }
        )
        elements.append({"tag": "hr"})
    if len(due) > MAX_ITEMS:
        elements.append(
            {"tag": "div", "text": {"tag": "lark_md", "content": f"另有 {len(due) - MAX_ITEMS} 条未展示，见仓库看板。"}}
        )
    elements.append(
        {
            "tag": "note",
            "elements": [
                {"tag": "plain_text", "content": f"AI Freebies 自动提醒 · {today.isoformat()} · 状态以官方页面为准"}
            ],
        }
    )
    return {
        "msg_type": "interactive",
        "card": {
            "config": {"wide_screen_mode": True},
            "header": {
                "template": "orange",
                "title": {"tag": "plain_text", "content": f"AI 福利到期提醒（{len(due)} 条）"},
            },
            "elements": elements,
        },
    }


def build_daily(items, due, new_items, today) -> dict:
    claimable = [i for i in items if i.get("status") == "可领"]
    elements = [
        {
            "tag": "div",
            "text": {
                "tag": "lark_md",
                "content": (
                    f"**可领 {len(claimable)} 条**　｜　7 天内到期 {len(due)} 条　｜　今日新增 {len(new_items)} 条"
                ),
            },
        },
        {"tag": "hr"},
    ]

    elements.append({"tag": "div", "text": {"tag": "lark_md", "content": "**即将到期**"}})
    if due:
        for days_left, item in due[:MAX_ITEMS]:
            when = "今天截止" if days_left == 0 else f"剩 {days_left} 天"
            elements.append(
                {
                    "tag": "div",
                    "text": {
                        "tag": "lark_md",
                        "content": (
                            f"{item['name']}　{item.get('category')}　截止 {item.get('deadline')}（{when}）\n"
                            f"[官方来源]({item.get('source_url')})"
                        ),
                    },
                }
            )
    else:
        elements.append({"tag": "div", "text": {"tag": "lark_md", "content": "暂无 7 天内到期的条目"}})

    if new_items:
        elements.append({"tag": "hr"})
        elements.append({"tag": "div", "text": {"tag": "lark_md", "content": "**今日新增**"}})
        for item in new_items[:MAX_ITEMS]:
            elements.append(
                {
                    "tag": "div",
                    "text": {
                        "tag": "lark_md",
                        "content": f"{item['name']}　{item.get('category')}　{item.get('status')}\n[官方来源]({item.get('source_url')})",
                    },
                }
            )

    elements.append(
        {
            "tag": "note",
            "elements": [
                {"tag": "plain_text", "content": f"AI Freebies 日报 · {today.isoformat()} · 状态以官方页面为准"}
            ],
        }
    )
    return {
        "msg_type": "interactive",
        "card": {
            "config": {"wide_screen_mode": True},
            "header": {
                "template": "blue",
                "title": {"tag": "plain_text", "content": f"AI 福利日报 · {today.isoformat()}"},
            },
            "elements": elements,
        },
    }


def sign(secret: str, timestamp: str) -> str:
    """飞书自定义机器人签名：以 "timestamp\\nsecret" 为 key 做 HMAC-SHA256 再 base64。"""
    string_to_sign = f"{timestamp}\n{secret}"
    digest = hmac.new(string_to_sign.encode("utf-8"), digestmod=hashlib.sha256).digest()
    return base64.b64encode(digest).decode("utf-8")


def send(webhook: str, payload: dict, secret: str = "") -> dict:
    body = dict(payload)
    if secret:
        ts = str(int(time.time()))
        body["timestamp"] = ts
        body["sign"] = sign(secret, ts)
    request = urllib.request.Request(
        webhook,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


DAILY_KEY = "__daily__"
URGENT_DAYS = 1


def main():
    dry_run = "--dry-run" in sys.argv
    today = date.today()
    today_str = today.isoformat()
    payload_data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    items = payload_data.get("items", [])

    due = collect_due(items, today)
    state = load_state()
    webhook = os.environ.get("FEISHU_WEBHOOK", "").strip()
    secret = os.environ.get("FEISHU_SECRET", "").strip()

    # CI 环境下缺少 webhook 直接失败，避免"推送步骤通过但没有推送"的误判
    if not webhook and not dry_run and os.environ.get("GITHUB_ACTIONS", "").lower() == "true":
        sys.exit(
            "FEISHU_WEBHOOK 未配置：请在仓库 Settings → Secrets and variables → Actions 中添加 "
            "Repository secret（名称 FEISHU_WEBHOOK，值为群机器人 Webhook 地址），然后重新运行。"
        )

    def dispatch(card, label, mark_ids=()):
        if dry_run:
            print(json.dumps(card, ensure_ascii=False, indent=2))
            return True
        if not webhook:
            print(f"未配置 FEISHU_WEBHOOK，跳过{label}推送（可加 --dry-run 预览卡片）")
            return False
        result = send(webhook, card, secret)
        code = result.get("code", result.get("StatusCode", 0))
        if code not in (0, None):
            sys.exit(f"飞书返回异常：{result}")
        print(f"飞书响应：{json.dumps(result, ensure_ascii=False)}")
        for item_id in mark_ids:
            state[item_id] = today_str
        print(f"已推送{label}：{len(mark_ids)} 条")
        return True

    # 1. 每日日报：每天只推一次，包含统计、到期与新增
    if state.get(DAILY_KEY) != today_str:
        new_items = [i for i in items if i.get("added_at") == today_str]
        card = build_daily(items, due, new_items, today)
        if dispatch(card, "日报", [item["id"] for _, item in due]):
            state[DAILY_KEY] = today_str
            save_state(state)
        return

    # 2. 日报已推，仅补推当天新出现的紧急到期（≤1 天）条目
    urgent = [
        (days, item)
        for days, item in due
        if days <= URGENT_DAYS and state.get(item["id"]) != today_str
    ]
    if not urgent:
        print(f"今日日报已推送，{WINDOW_DAYS} 天内到期 {len(due)} 条，无紧急补充")
        return

    card = build_card(urgent, today)
    if dispatch(card, "紧急到期提醒", [item["id"] for _, item in urgent]):
        save_state(state)


if __name__ == "__main__":
    main()
