#!/usr/bin/env python3
import argparse
import csv
import json
from pathlib import Path

OUTPUT_FIELDS = ["date", "kdt", "kcstmr", "input", "instruction", "output"]
JSON_FIELDS = ["date", "kdt", "kcstmr", "cc", "dxname", "drug"]
DRUG_FIELDS = ["ddesc", "ptqty", "pfqname", "unit"]


def build_input_text(item: dict) -> str:
    age_parts = []
    age = item.get("age")
    age_range = item.get("age_range")

    if age not in (None, ""):
        age_parts.append(f"年齡：{age}歲")
    if age_range:
        age_parts.append(f"年齡區間：{age_range}")

    if not age_parts:
        return item["cc"]

    return " ".join(age_parts) + "\n" + item["cc"]


def convert_grouped_json_to_csv(input_json: Path, output_csv: Path) -> int:
    with input_json.open("r", encoding="utf-8") as f:
        data = json.load(f)

    if not isinstance(data, list):
        raise ValueError("JSON 根節點必須是陣列")

    rows = []
    for index, item in enumerate(data, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"第 {index} 筆資料不是物件")

        missing = [field for field in JSON_FIELDS if field not in item]
        if missing:
            raise ValueError(f"第 {index} 筆資料缺少欄位: {', '.join(missing)}")

        drug_list = item["drug"]
        if not isinstance(drug_list, list):
            raise ValueError(f"第 {index} 筆資料的 drug 必須是陣列")

        drug_output = []
        for drug_index, drug in enumerate(drug_list, start=1):
            if not isinstance(drug, dict):
                raise ValueError(f"第 {index} 筆資料的第 {drug_index} 個 drug 不是物件")

            drug_output.append([str(drug.get(field, "")) for field in DRUG_FIELDS])

        rows.append(
            {
                "date": item["date"],
                "kdt": item["kdt"],
                "kcstmr": item["kcstmr"],
                "input": build_input_text(item),
                "instruction": item["dxname"],
                "output": json.dumps(drug_output, ensure_ascii=False),
            }
        )

    output_csv.parent.mkdir(parents=True, exist_ok=True)
    # 不寫 BOM，否則 n8n 會讀不到第一欄 date
    with output_csv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=OUTPUT_FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    return len(rows)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="將群組後的 JSON 檔案轉為 CSV 檔案"
    )
    parser.add_argument("input", help="輸入 JSON 路徑")
    parser.add_argument("-o", "--output", help="輸出 CSV 路徑（預設同名 .csv）")
    args = parser.parse_args()

    input_json = Path(args.input)
    if not input_json.exists():
        raise FileNotFoundError(f"找不到輸入檔案: {input_json}")

    output_csv = Path(args.output) if args.output else input_json.with_suffix(".csv")
    count = convert_grouped_json_to_csv(input_json, output_csv)
    print(f"轉換完成: {output_csv}（共 {count} 筆資料）")


if __name__ == "__main__":
    main()

# python json_group_to_csv.py datas/<來源檔名>.json -o datas/<來源檔名>_v.csv
