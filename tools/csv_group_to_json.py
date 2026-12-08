#!/usr/bin/env python3
import argparse
import csv
import json
from collections import OrderedDict
from datetime import datetime
from pathlib import Path
from typing import Iterator, Optional

GROUP_FIELDS = ["date", "kdt", "kcstmr", "ids", "vname", "cc", "dxname", "labdt"]
ARRAY_FIELDS = ["ddesc", "ptqty", "pfqname", "unit"]
# 選填欄位：CSV 沒有 mbirthdt（生日）時，age / age_range 留空
OPTIONAL_FIELDS = ["mbirthdt"]
DEDUP_FIELDS = ["kcstmr", "labdt", "mbirthdt"]

# 部分問診內容（cc）超過 csv 模組預設的 131072 字元上限
csv.field_size_limit(10 * 1024 * 1024)


def parse_datetime(value: str) -> Optional[datetime]:
    if not value:
        return None

    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def calculate_age(visit_date: str, birth_date: str) -> Optional[int]:
    visit_dt = parse_datetime(visit_date)
    birth_dt = parse_datetime(birth_date)
    if not visit_dt or not birth_dt:
        return None

    age = visit_dt.year - birth_dt.year
    if (visit_dt.month, visit_dt.day) < (birth_dt.month, birth_dt.day):
        age -= 1
    return age


def format_age_range(age: Optional[int]) -> str:
    if age is None or age < 0:
        return ""

    if age == 0:
        return "0~5歲"

    start = ((age - 1) // 5) * 5 + 1
    end = start + 4
    return f"{start}~{end}歲"


def sanitized_csv_lines(input_csv: Path) -> Iterator[str]:
    with input_csv.open("r", encoding="utf-8-sig", newline="") as f:
        for line_number, line in enumerate(f, start=1):
            if "\x00" in line:
                cleaned = line.replace("\x00", "")
                print(f"警告: 第 {line_number} 行含 NUL 字元，已自動清理")
                yield cleaned
                continue
            yield line


def select_latest_records(grouped: OrderedDict) -> list[dict]:
    latest_by_key: OrderedDict[tuple[str, ...], dict] = OrderedDict()

    for item in grouped.values():
        dedup_key = tuple(item[field] for field in DEDUP_FIELDS)
        current_date = parse_datetime(item["date"])
        existing = latest_by_key.get(dedup_key)

        if existing is None:
            latest_by_key[dedup_key] = item
            continue

        existing_date = parse_datetime(existing["date"])
        if current_date and (existing_date is None or current_date > existing_date):
            latest_by_key[dedup_key] = item

    return list(latest_by_key.values())


def convert_csv_to_grouped_json(
    input_csv: Path, output_json: Path, exclude_kdt: frozenset[str] = frozenset()
) -> int:
    grouped = OrderedDict()

    reader = csv.DictReader(sanitized_csv_lines(input_csv))
    missing = [
        c
        for c in GROUP_FIELDS + ARRAY_FIELDS
        if c not in (reader.fieldnames or [])
    ]
    if missing:
        raise ValueError(f"CSV 缺少必要欄位: {', '.join(missing)}")
    for field in OPTIONAL_FIELDS:
        if field not in (reader.fieldnames or []):
            print(f"警告: CSV 沒有 {field} 欄位，年齡資訊將留空")

    for row in reader:
        if row["kdt"] in exclude_kdt:
            continue
        key = tuple(row[field] for field in GROUP_FIELDS)
        if key not in grouped:
            grouped[key] = {field: row[field] for field in GROUP_FIELDS}
            grouped[key]["mbirthdt"] = row.get("mbirthdt") or ""
            age = calculate_age(row["date"], grouped[key]["mbirthdt"])
            grouped[key]["age"] = age
            grouped[key]["age_range"] = format_age_range(age)
            grouped[key]["drug"] = []

        grouped[key]["drug"].append({field: row[field] for field in ARRAY_FIELDS})

    result = select_latest_records(grouped)
    for item in result:
        item.pop("mbirthdt", None)

    output_json.parent.mkdir(parents=True, exist_ok=True)
    with output_json.open("w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    return len(result)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="依指定欄位分組 CSV，並將明細欄位聚合為陣列輸出 JSON"
    )
    parser.add_argument("input", help="輸入 CSV 路徑")
    parser.add_argument("-o", "--output", help="輸出 JSON 路徑（預設同名 .json）")
    parser.add_argument(
        "--exclude-kdt", nargs="+", default=[], help="要排除的 kdt（可多筆）"
    )
    args = parser.parse_args()

    input_csv = Path(args.input)
    if not input_csv.exists():
        raise FileNotFoundError(f"找不到輸入檔案: {input_csv}")

    output_json = Path(args.output) if args.output else input_csv.with_suffix(".json")
    count = convert_csv_to_grouped_json(
        input_csv, output_json, frozenset(args.exclude_kdt)
    )
    print(f"轉換完成: {output_json}（共 {count} 筆分組資料）")


if __name__ == "__main__":
    main()

# 將 SQL 查詢結果的 CSV 依照指定欄位分組，並將明細欄位聚合為陣列輸出 JSON
# python csv_group_to_json.py datas/<來源檔名>.csv -o datas/<來源檔名>.json
