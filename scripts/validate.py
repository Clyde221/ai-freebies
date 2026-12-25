"""按 schema.json 校验 data/benefits.json，并检查重复与状态一致性。

用法：python scripts/validate.py
退出码 1 表示存在错误（供 CI 拦截 PR）。
仅使用标准库，schema.json 是唯一字段约束来源。
"""

import json
import re
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT / "data" / "benefits.json"
SCHEMA_FILE = ROOT / "schema.json"

TYPE_MAP = {
    "object": dict,
    "array": list,
    "string": str,
    "integer": int,
    "number": (int, float),
    "boolean": bool,
    "null": type(None),
}


def check_type(value, expected):
    names = expected if isinstance(expected, list) else [expected]
    for name in names:
        py = TYPE_MAP.get(name)
        if py is None:
            continue
        if name == "integer" and isinstance(value, bool):
            continue
        if isinstance(value, py):
            return True
    return False


def check_format(value, fmt):
    try:
        if fmt == "date":
            date.fromisoformat(value)
        elif fmt == "date-time":
            datetime.fromisoformat(value.replace("Z", "+00:00"))
        elif fmt == "uri":
            return value.startswith(("http://", "https://"))
    except ValueError:
        return False
    return True


def validate(instance, schema, path, errors):
    if "type" in schema and not check_type(instance, schema["type"]):
        errors.append(f"{path}: 类型应为 {schema['type']}，实际 {type(instance).__name__}")
        return

    if "enum" in schema and instance not in schema["enum"]:
        errors.append(f"{path}: 取值 {instance!r} 不在允许范围 {schema['enum']}")

    if isinstance(instance, str):
        if "pattern" in schema and not re.search(schema["pattern"], instance):
            errors.append(f"{path}: 格式不匹配 {schema['pattern']}（当前 {instance!r}）")
        if "minLength" in schema and len(instance) < schema["minLength"]:
            errors.append(f"{path}: 长度不足 {schema['minLength']}")
        if "format" in schema and not check_format(instance, schema["format"]):
            errors.append(f"{path}: 不是合法的 {schema['format']}（当前 {instance!r}）")

    if isinstance(instance, int) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errors.append(f"{path}: 小于最小值 {schema['minimum']}")
        if "maximum" in schema and instance > schema["maximum"]:
            errors.append(f"{path}: 大于最大值 {schema['maximum']}")

    if isinstance(instance, dict):
        for key in schema.get("required", []):
            if key not in instance:
                errors.append(f"{path}: 缺少必填字段 {key}")
        props = schema.get("properties", {})
        for key, value in instance.items():
            if key in props:
                validate(value, props[key], f"{path}.{key}", errors)
            elif schema.get("additionalProperties") is False:
                errors.append(f"{path}: 出现未定义字段 {key}")

    if isinstance(instance, list) and "items" in schema:
        for index, value in enumerate(instance):
            validate(value, schema["items"], f"{path}[{index}]", errors)


def semantic_checks(items, errors, warnings):
    seen_ids = {}
    seen_urls = {}
    today = date.today()

    for index, item in enumerate(items):
        item_id = item.get("id")
        url = item.get("source_url")
        if item_id in seen_ids:
            errors.append(f"items[{index}]: id 重复（与 items[{seen_ids[item_id]}] 相同）：{item_id}")
        seen_ids.setdefault(item_id, index)

        if url in seen_urls:
            warnings.append(f"items[{index}]: source_url 与 items[{seen_urls[url]}] 重复：{url}")
        seen_urls.setdefault(url, index)

        deadline = item.get("deadline")
        if deadline and item.get("status") in ("可领", "即将过期"):
            try:
                if date.fromisoformat(deadline) < today:
                    warnings.append(
                        f"items[{index}]: 截止日期 {deadline} 已过，但状态仍是「{item.get('status')}」"
                    )
            except ValueError:
                pass


def main():
    if not DATA_FILE.exists():
        sys.exit(f"找不到数据文件：{DATA_FILE}")
    if not SCHEMA_FILE.exists():
        sys.exit(f"找不到 schema：{SCHEMA_FILE}")

    schema = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
    payload = json.loads(DATA_FILE.read_text(encoding="utf-8"))

    errors, warnings = [], []
    validate(payload, schema, "$", errors)
    items = payload.get("items", [])
    if isinstance(items, list):
        semantic_checks(items, errors, warnings)

    for line in warnings:
        print(f"[警告] {line}")
    for line in errors:
        print(f"[错误] {line}")

    print(f"校验完成：{len(items)} 条，错误 {len(errors)}，警告 {len(warnings)}")
    if errors:
        sys.exit(1)


if __name__ == "__main__":
    main()
