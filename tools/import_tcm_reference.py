"""下載中藥參考資料並匯入 PostgreSQL 的 tcm_drug_reference。

來源：
    mohw   衛福部「中藥基準方 200 方」
    tpech  臺北市立聯合醫院「中藥電子處方集」（同名藥只取一筆）

用法：
    python3 tools/import_tcm_reference.py             匯入（有快取就不重新下載）
    python3 tools/import_tcm_reference.py --refresh   重新下載，約 25 分鐘
    python3 tools/import_tcm_reference.py --no-db     只下載與檢查

快取放在 datas/（不進版控）。下載或解析失敗就不寫入資料庫。匯入後要重啟 app.py。
"""
import argparse
import html
import json
import os
import re
import time
from pathlib import Path
from urllib.request import Request, urlopen

BASE_URL = "https://www.cmthp.mohw.gov.tw/Home"
CACHE_PATH = Path(__file__).resolve().parent.parent / "datas" / "tcm_formulas.json"
PG_DSN = os.getenv("PG_DSN", "dbname=postgres user=shushu")
EXPECTED = 200
FIELDS = {"名稱": "title", "出典": "origin", "處方": "composition", "效能": "effect", "適應症": "indication"}

TPECH_URL = "https://websrv01.tpech.gov.tw/CMWP"
TPECH_FIELDS = [
    "code", "prescription", "formulations", "pharmacological", "name_ch", "tropism_of_taste", "mortgaging",
    "active_ingredients", "effect", "indications", "reference_to_the_amount", "note",
]
TPECH_CACHE_PATH = CACHE_PATH.with_name("tcm_tpech.json")

CREATE_SQL = """
CREATE TABLE IF NOT EXISTS tcm_drug_reference (
    source TEXT NOT NULL,
    code TEXT NOT NULL,
    title TEXT NOT NULL,
    kind TEXT NOT NULL,
    form TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '',
    nature TEXT NOT NULL DEFAULT '',
    origin TEXT NOT NULL DEFAULT '',
    composition TEXT NOT NULL DEFAULT '',
    effect TEXT NOT NULL DEFAULT '',
    indication TEXT NOT NULL DEFAULT '',
    dosage TEXT NOT NULL DEFAULT '',
    caution TEXT NOT NULL DEFAULT '',
    interaction_count INTEGER NOT NULL DEFAULT 0,
    source_url TEXT NOT NULL,
    imported_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (source, code)
)
"""
COLUMNS = [
    "source", "code", "title", "kind", "form", "category", "nature", "origin", "composition",
    "effect", "indication", "dosage", "caution", "interaction_count", "source_url",
]


def fetch(url: str, payload: dict | None = None) -> str:
    headers = {"User-Agent": "Mozilla/5.0"}
    if payload is not None:
        headers["Content-Type"] = "application/json"
    body = None if payload is None else json.dumps(payload).encode()
    for attempt in range(3):
        try:
            with urlopen(Request(url, data=body, headers=headers), timeout=60) as response:
                return response.read().decode("utf-8-sig")
        except OSError:
            if attempt == 2:
                raise
            time.sleep(2)
    raise RuntimeError("unreachable")


def clean(fragment: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def fetch_codes() -> list[str]:
    codes: list[str] = []
    for page in range(1, 20):
        found = re.findall(r"prescriptionDetail\?textKeyword=(\d+)", fetch(f"{BASE_URL}/Prescription?pid={page}"))
        new = [code for code in found if code not in codes]
        if not new:
            break
        codes += new
    return codes


def fetch_formula(code: str) -> dict:
    url = f"{BASE_URL}/prescriptionDetail?textKeyword={code}"
    page = fetch(url)
    record: dict = {"code": code, "source_url": url}
    for header, body in re.findall(
        r'<div class="card-header[^>]*>(.*?)</div>\s*<div class="card-body[^>]*>(.*?)</div>', page, re.S
    ):
        if clean(header) in FIELDS:
            record[FIELDS[clean(header)]] = clean(body)
    missing = [label for label, key in FIELDS.items() if key in ("title", "effect", "indication") and not record.get(key)]
    if missing:
        raise ValueError(f"{url} 缺少欄位：{missing}")
    count = re.search(r"與西藥交互作用資料共.*?>\s*(\d+)\s*</a>", page, re.S)
    record["interaction_count"] = int(count.group(1)) if count else 0
    return record


def download() -> list[dict]:
    codes = fetch_codes()
    records = []
    for index, code in enumerate(codes, 1):
        records.append(fetch_formula(code))
        if index % 50 == 0:
            print(f"已下載 {index}/{len(codes)}")
        time.sleep(0.3)
    return records


def tpech_rows(action: str, payload: dict) -> list[dict]:
    result = json.loads(fetch(f"{TPECH_URL}/Home/{action}", payload))
    if result.get("status") != "success" or not result.get("rows"):
        raise ValueError(f"聯合醫院處方集 {action} 失敗：{payload}")
    return result["rows"]


def download_tpech() -> list[dict]:
    listing = tpech_rows("SearchList", {
        "page_index": 1, "page_size": 5000, "prescription": "", "formulations": "",
        "pharmacological": "", "code": "", "name_ch": "",
    })[0]
    if len(listing["rows"]) != listing["page_info"]["row_count"]:
        raise ValueError("聯合醫院處方集清單不完整")
    # 同名藥只取一筆，優先濃縮中藥；對方伺服器每筆約 2.5 秒
    picked: dict[str, dict] = {}
    for row in sorted(listing["rows"], key=lambda r: (r["formulations"] != "濃縮中藥", r["txt_id"])):
        picked.setdefault(row["name_ch"].strip(), row)

    # 逐筆寫入暫存檔，中斷後可以續傳
    partial = TPECH_CACHE_PATH.with_suffix(".partial.jsonl")
    done = {}
    if partial.exists():
        for line in partial.read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            done[record["txt_id"]] = record
    with partial.open("a", encoding="utf-8") as output:
        for index, row in enumerate(picked.values(), 1):
            if row["txt_id"] not in done:
                detail = tpech_rows("getDetail", {"txt_id": str(row["txt_id"])})[0]
                record = {key: str(detail.get(key) or "").strip() for key in TPECH_FIELDS}
                record["txt_id"] = row["txt_id"]
                done[row["txt_id"]] = record
                output.write(json.dumps(record, ensure_ascii=False) + "\n")
                output.flush()
                time.sleep(0.25)
            if index % 100 == 0:
                print(f"聯合醫院已下載 {index}/{len(picked)}", flush=True)
    partial.unlink()
    return [done[row["txt_id"]] for row in picked.values()]


def to_rows(mohw: list[dict], tpech: list[dict]) -> list[dict]:
    rows = [{**r, "source": "mohw", "kind": "複方", "form": "基準方"} for r in mohw]
    for r in tpech:
        rows.append({
            "source": "tpech", "code": r["code"], "title": r["name_ch"], "kind": r["prescription"],
            "form": r["formulations"], "category": r["pharmacological"], "nature": r["tropism_of_taste"],
            "origin": r["mortgaging"], "composition": r["active_ingredients"], "effect": r["effect"],
            "indication": r["indications"], "dosage": r["reference_to_the_amount"], "caution": r["note"],
            "source_url": TPECH_URL,
        })
    return [{c: row.get(c, 0 if c == "interaction_count" else "") for c in COLUMNS} for row in rows]


def save(rows: list[dict]) -> None:
    import psycopg

    # 同一個交易內整批換新，失敗會全部還原
    with psycopg.connect(PG_DSN) as conn, conn.cursor() as cur:
        cur.execute(CREATE_SQL)
        cur.execute("DELETE FROM tcm_drug_reference")
        cur.executemany(
            f"INSERT INTO tcm_drug_reference ({', '.join(COLUMNS)}) VALUES ({', '.join(['%s'] * len(COLUMNS))})",
            [[row[c] for c in COLUMNS] for row in rows],
        )


def load(path: Path, downloader, refresh: bool) -> list[dict]:
    if path.exists() and not refresh:
        return json.loads(path.read_text(encoding="utf-8"))
    path.parent.mkdir(exist_ok=True)
    records = downloader()
    path.write_text(json.dumps(records, ensure_ascii=False, indent=1), encoding="utf-8")
    return records


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--refresh", action="store_true")
    parser.add_argument("--no-db", action="store_true")
    args = parser.parse_args()

    mohw = load(CACHE_PATH, download, args.refresh)
    tpech = load(TPECH_CACHE_PATH, download_tpech, args.refresh)
    if len(mohw) != EXPECTED:
        raise SystemExit(f"基準方應有 {EXPECTED} 方，實際 {len(mohw)} 方，未匯入")
    if not args.no_db:
        save(to_rows(mohw, tpech))
    print(f"基準方 {len(mohw)} 筆、聯合醫院 {len(tpech)} 筆" + ("（未寫入資料庫）" if args.no_db else "，已匯入"))


if __name__ == "__main__":
    main()
