import json
import math
import mimetypes
import os
import re
import threading
import time
from collections import Counter
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen
from uuid import uuid4

import psycopg


BASE_DIR = Path(__file__).resolve().parent
APP_CONFIG_PATH = BASE_DIR / "app-config.json"
HOST = os.getenv("APP_HOST", "127.0.0.1")
PORT = int(os.getenv("APP_PORT", "8000"))
PG_DSN = os.getenv("PG_DSN", "dbname=postgres user=shushu")


def load_app_config() -> dict[str, Any]:
    if not APP_CONFIG_PATH.exists():
        return {}

    try:
        return json.loads(APP_CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


APP_CONFIG = load_app_config()
N8N_CONFIG = APP_CONFIG.get("n8n", {}) if isinstance(APP_CONFIG.get("n8n", {}), dict) else {}
N8N_TCM_WEBHOOK_URL = str(
    N8N_CONFIG.get(
        "tcmConsultWebhookUrl",
        "http://localhost:5678/webhook-test/07d6d928-54fe-49d8-bec5-df537fff43c2",
    )
).strip()
N8N_TCM_TRAINING_START_WEBHOOK_URL = str(N8N_CONFIG.get("tcmTrainingStartWebhookUrl", "")).strip()
N8N_TCM_TRAINING_SUBMIT_WEBHOOK_URL = str(N8N_CONFIG.get("tcmTrainingSubmitWebhookUrl", "")).strip()

OLLAMA_CONFIG = APP_CONFIG.get("ollama", {}) if isinstance(APP_CONFIG.get("ollama", {}), dict) else {}
OLLAMA_BASE_URL = str(OLLAMA_CONFIG.get("baseUrl", "http://127.0.0.1:11434")).rstrip("/")
OLLAMA_MODEL = str(OLLAMA_CONFIG.get("model", "qwen3.5:4b")).strip()


def get_db_connection() -> psycopg.Connection:
    return psycopg.connect(PG_DSN, autocommit=True)


def init_db() -> None:
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS tcm_consult_logs (
                    id BIGSERIAL PRIMARY KEY,
                    doctor_name TEXT NOT NULL,
                    question TEXT NOT NULL,
                    reply TEXT NOT NULL,
                    execution_seconds NUMERIC(10, 3) NOT NULL,
                    asked_at TIMESTAMPTZ NOT NULL,
                    session_id TEXT,
                    n8n_success BOOLEAN NOT NULL DEFAULT TRUE,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
            cur.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tcm_consult_logs_doctor_asked_at
                ON tcm_consult_logs (doctor_name, asked_at DESC);
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS tcm_training_exam_sessions (
                    exam_id UUID PRIMARY KEY,
                    doctor_name TEXT NOT NULL,
                    session_id TEXT,
                    case_text TEXT NOT NULL,
                    question_set JSONB NOT NULL DEFAULT '[]'::jsonb,
                    reference_assessment TEXT NOT NULL DEFAULT '',
                    reference_medication TEXT NOT NULL DEFAULT '',
                    reference_care TEXT NOT NULL DEFAULT '',
                    reference_source_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
                    n8n_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
            cur.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tcm_training_exam_sessions_doctor_created_at
                ON tcm_training_exam_sessions (doctor_name, created_at DESC);
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS tcm_training_attempts (
                    id BIGSERIAL PRIMARY KEY,
                    exam_id UUID NOT NULL REFERENCES tcm_training_exam_sessions (exam_id) ON DELETE CASCADE,
                    doctor_name TEXT NOT NULL,
                    assessment_answer TEXT NOT NULL,
                    medication_answer TEXT NOT NULL,
                    care_answer TEXT NOT NULL,
                    assessment_score NUMERIC(5, 2) NOT NULL DEFAULT 0,
                    medication_score NUMERIC(5, 2) NOT NULL DEFAULT 0,
                    care_score NUMERIC(5, 2) NOT NULL DEFAULT 0,
                    total_score NUMERIC(5, 2) NOT NULL DEFAULT 0,
                    feedback_json JSONB NOT NULL DEFAULT '{}'::jsonb,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
            cur.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_tcm_training_attempts_doctor_created_at
                ON tcm_training_attempts (doctor_name, created_at DESC);
                """
            )


def json_response(handler: SimpleHTTPRequestHandler, status: int, payload: dict[str, Any]) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


def read_json_body(handler: SimpleHTTPRequestHandler) -> dict[str, Any]:
    content_length = int(handler.headers.get("Content-Length", "0"))
    raw_body = handler.rfile.read(content_length) if content_length else b"{}"
    return json.loads(raw_body.decode("utf-8") or "{}")


def normalize_asked_at(sent_at: str | None) -> datetime:
    if sent_at:
        try:
            return datetime.fromisoformat(sent_at.replace("Z", "+00:00"))
        except ValueError:
            pass
    return datetime.now(timezone.utc)


def call_n8n_webhook(webhook_url: str, payload: dict[str, Any]) -> tuple[bool, str, float, int | None]:
    if not webhook_url:
        return False, "尚未設定 webhook URL", 0.0, None

    request_body = json.dumps(payload).encode("utf-8")
    request = Request(
        webhook_url,
        data=request_body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    started_at = time.perf_counter()

    try:
        with urlopen(request, timeout=180) as response:
            response_text = response.read().decode("utf-8")
            duration_seconds = round(time.perf_counter() - started_at, 3)
            data = None

            try:
                data = json.loads(response_text) if response_text else None
            except json.JSONDecodeError:
                data = None

            if isinstance(data, dict) and "success" in data and "reply" in data:
                return bool(data.get("success")), str(data.get("reply") or ""), duration_seconds, response.status

            return True, response_text or "(Webhook 無回傳內容)", duration_seconds, response.status
    except HTTPError as error:
        response_text = error.read().decode("utf-8", errors="replace")
        duration_seconds = round(time.perf_counter() - started_at, 3)
        if error.code == HTTPStatus.NOT_FOUND:
            return False, "後端AI模型尚未啟動，請洽資訊部", duration_seconds, error.code
        return False, f"HTTP {error.code}: {response_text or 'Unknown error'}", duration_seconds, error.code
    except URLError as error:
        duration_seconds = round(time.perf_counter() - started_at, 3)
        return False, f"連線失敗：{error.reason}", duration_seconds, None
    except Exception as error:  # pragma: no cover - defensive fallback
        duration_seconds = round(time.perf_counter() - started_at, 3)
        return False, f"送出失敗：{error}", duration_seconds, None


def call_n8n(payload: dict[str, Any]) -> tuple[bool, str, float, int | None]:
    return call_n8n_webhook(N8N_TCM_WEBHOOK_URL, payload)


def save_consult_log(
    doctor_name: str,
    question: str,
    reply: str,
    execution_seconds: float,
    asked_at: datetime,
    session_id: str | None,
    n8n_success: bool,
) -> None:
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO tcm_consult_logs (
                    doctor_name,
                    question,
                    reply,
                    execution_seconds,
                    asked_at,
                    session_id,
                    n8n_success
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    doctor_name,
                    question,
                    reply,
                    execution_seconds,
                    asked_at,
                    session_id,
                    n8n_success,
                ),
            )


def fetch_recent_history(doctor_name: str, limit: int = 10) -> list[dict[str, Any]]:
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT doctor_name, question, reply, execution_seconds, asked_at
                FROM tcm_consult_logs
                WHERE doctor_name = %s
                ORDER BY asked_at DESC, id DESC
                LIMIT %s
                """,
                (doctor_name, limit),
            )
            rows = cur.fetchall()

    history = []
    for doctor_name, question, reply, execution_seconds, asked_at in rows:
        history.append(
            {
                "doctorName": doctor_name,
                "question": question,
                "reply": reply,
                "executionSeconds": float(execution_seconds),
                "askedAt": asked_at.isoformat(),
            }
        )
    return history


def fetch_source_document(source_id: str) -> dict[str, Any] | None:
    normalized_source_id = str(source_id).strip()
    if not normalized_source_id or not normalized_source_id.isdigit():
        return None

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, text
                FROM public.documents_tcm_sin_ollama
                WHERE id = %s
                LIMIT 1
                """,
                (int(normalized_source_id),),
            )
            row = cur.fetchone()

    if not row:
        return None

    document_id, text = row
    return {
        "id": str(document_id),
        "documentId": str(document_id),
        "text": str(text or ""),
    }


# 病歷用藥欄內的行政費用項目，不是藥品
NON_DRUG_PATTERN = re.compile(r"診察費|處方簽|視訊問診|代煎")
CASE_SUMMARY_CACHE: dict[tuple[str, str], dict[str, Any]] = {}
CASE_SUMMARY_CACHE_LIMIT = 200


def split_case_document(text: str) -> dict[str, Any]:
    """拆解病例全文；以最後一個「用藥：」為界，避免問診內文的小標題切斷段落。"""
    normalized = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    diagnosis = re.search(r"^\s*診斷：(.*)$", normalized, re.M)
    age = re.search(r"年齡：\s*(\d+歲)", normalized)
    med_marks = list(re.finditer(r"^\s*用藥：", normalized, re.M))
    med_start = med_marks[-1].start() if med_marks else len(normalized)
    med_text = normalized[med_marks[-1].end():] if med_marks else ""
    interview_mark = re.search(r"^\s*問診：", normalized[:med_start], re.M)
    interview = normalized[interview_mark.end():med_start] if interview_mark else ""
    interview = re.sub(r"\s+", " ", re.sub(r"#+", " ", interview)).strip()

    drugs: list[str] = []
    for line in med_text.split("\n"):
        item = re.sub(r"^\s*\d+\s*[.．、]\s*", "", line).strip()
        name = re.sub(r"\s+\d+(?:\.\d+)?\s*[^\s\d]{1,3}(?:\s+一天.*)?$", "", item).strip()
        if name and not NON_DRUG_PATTERN.search(name) and name not in drugs:
            drugs.append(name)

    tongue_pulse = [
        f"{m.group(1)}：{m.group(2).strip(' ,，')}"
        for m in re.finditer(
            r"(望診|舌診|左脈|右脈)：(.*?)(?=望診：|舌診：|聞診：|問診：|切診：|左脈：|右脈：|辨證：|治則：|醫囑：|備註：|$)",
            interview,
        )
        if m.group(2).strip(" ,，")
    ]
    return {
        "diagnosis": diagnosis.group(1).strip() if diagnosis else "",
        "age": age.group(1) if age else "",
        "interview": interview,
        "drugs": drugs,
        "tonguePulse": tongue_pulse,
    }


def build_case_summary(question: str, source_id: str) -> dict[str, Any] | None:
    cache_key = (question, source_id)
    if cache_key in CASE_SUMMARY_CACHE:
        return CASE_SUMMARY_CACHE[cache_key]

    document = fetch_source_document(source_id)
    if not document:
        return None

    case = split_case_document(document["text"])
    interview = case.pop("interview")
    drugs = case.pop("drugs")
    summary: dict[str, Any] = {"id": source_id, **case, "similar": [], "distinct": [], "drugs": []}
    if not interview:
        summary["drugs"] = [{"name": name, "evidence": "", "reason": ""} for name in drugs]
        return summary

    # 病歷的最新紀錄可能在開頭或結尾，過長時兩端都保留
    excerpt = interview if len(interview) <= 2000 else f"{interview[:1200]} {interview[-800:]}"
    # 切成編號短句，AI 只能選編號，畫面文字一律取自病歷原文
    pieces = re.split(r"[\s。；;,，、]+|\.(?!\d)|(?=望診：|舌診：|左脈：|右脈：|備註：|辨證：|醫囑：)", excerpt)
    phrases: list[str] = []
    for piece in pieces:
        phrase = (piece or "").strip(" .:：")
        is_tongue_pulse = re.match(r"望診：|舌診：|左脈：|右脈：|備註：|[寸關尺]$", phrase)
        # 否定症狀與醫囑不能當作開藥原因
        is_negative = re.search(r"^(?:無|幾無|建議|服前|服藥|一天)|無$|不痛$", phrase)
        if not is_tongue_pulse and not is_negative and len(re.findall(r"[㐀-鿿]", phrase)) >= 2 and phrase not in phrases:
            phrases.append(phrase)

    picks = {"type": "array", "items": {"type": "integer"}, "maxItems": 6}
    drug_schema = {
        "type": "object",
        "properties": {"effect": {"type": "string"}, "phrase": {"type": "integer"}},
        "required": ["effect", "phrase"],
    }
    drug_keys = {f"d{index}": name for index, name in enumerate(drugs, start=1)}
    distinct_picks = {**picks, "minItems": min(3, len(phrases))}
    properties: dict[str, Any] = {"similar": picks, "distinct": distinct_picks}
    properties.update({key: drug_schema for key in drug_keys})
    phrase_lines = "\n".join(f"{index}. {phrase}" for index, phrase in enumerate(phrases, start=1))
    drug_lines = "\n".join(f"{key}：{name}" for key, name in drug_keys.items()) or "無"
    prompt = f"""你是中醫師的病歷整理助理。請比對「本次問診」與「參考病歷」，輸出 JSON，使用繁體中文。

欄位規則：
- similar：參考病歷短句中，與本次問診症狀相同的編號，最多 6 個。
- distinct：參考病歷短句中，本次問診沒有、且最能解釋此病歷為何另外加藥的症狀或體質編號，最多 6 個。不可與 similar 重複。
- d1、d2…：每一項用藥各填一次。
  - effect：此藥的中醫功效與主治，20 字以內。
  - phrase：病歷短句中，最符合此藥主治的一個症狀編號。真的沒有相關症狀才填 0。寫「無」「緩」「可」「佳」代表症狀不存在或已改善，盡量不選。

【本次問診】
{question[:1500]}

【參考病歷短句】
{phrase_lines}

【參考病歷用藥】
{drug_lines}
"""
    request = Request(
        f"{OLLAMA_BASE_URL}/api/generate",
        data=json.dumps(
            {
                "model": OLLAMA_MODEL,
                "prompt": prompt,
                "think": False,
                "stream": False,
                "keep_alive": "30m",
                "format": {"type": "object", "properties": properties, "required": list(properties)},
                "options": {"temperature": 0, "num_predict": 1800, "num_ctx": 8192},
            }
        ).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(request, timeout=180) as response:
        result = json.loads(json.loads(response.read().decode("utf-8")).get("response") or "{}")

    def phrase_at(index: Any) -> str:
        return phrases[index - 1] if isinstance(index, int) and 1 <= index <= len(phrases) else ""

    for key in ("similar", "distinct"):
        summary[key] = [text for text in dict.fromkeys(map(phrase_at, result.get(key, []))) if text]
    # 同一句不可同時算相符與差異
    summary["distinct"] = [text for text in summary["distinct"] if text not in summary["similar"]]

    for key, name in drug_keys.items():
        item = result.get(key, {})
        summary["drugs"].append(
            {
                "name": name,
                "evidence": phrase_at(item.get("phrase")),
                "reason": str(item.get("effect", "")).strip(),
            }
        )

    if len(CASE_SUMMARY_CACHE) >= CASE_SUMMARY_CACHE_LIMIT:
        CASE_SUMMARY_CACHE.clear()
    CASE_SUMMARY_CACHE[cache_key] = summary
    return summary


# 症狀名稱 → 病歷與問診中的寫法；要支援新的症狀在這裡增加
SYMPTOM_PATTERNS = {
    "鼻過敏": r"鼻過敏|過敏性鼻炎|鼻炎",
    "流鼻水": r"鼻水|鼻涕|涕",
    "打噴嚏": r"噴嚏|噴梯|嚏",
    "鼻塞": r"鼻塞",
    "鼻癢": r"鼻癢|鼻塞癢",
    "咳嗽": r"咳",
    "氣喘": r"氣喘|哮喘|喘",
    "喉嚨癢": r"[喉咽]嚨?癢",
    "喉嚨痛": r"[喉咽]嚨?痛",
    "痰白": r"痰色?(?:白|透明|清)",
    "痰黃": r"痰色?黃",
    "發燒": r"發燒|發熱",
    "頭痛": r"頭痛|偏頭痛",
    "頭暈": r"頭暈|目眩|眩暈",
    "耳鳴": r"耳鳴",
    "眼乾": r"[眼目]易?乾",
    "怕冷": r"怕冷|畏寒|惡寒|手[腳足]易?冰?冷",
    "潮熱": r"潮熱|烘熱",
    "盜汗": r"盜汗",
    "口乾": r"口乾|口渴|口干",
    "口苦": r"口苦|口乾苦",
    "疲倦": r"疲倦|倦怠|疲勞|易累",
    "失眠": r"失眠|難入睡|不易入睡|眠差|眠淺|淺眠|易醒|睡眠障礙",
    "多夢": r"多夢|夢多",
    "心悸": r"心悸",
    "心煩": r"心煩|煩躁|易怒",
    "胸悶": r"胸悶",
    "胃食道逆流": r"胃食道逆流|胃食道逆性|反酸|胃酸|火燒心|GERD",
    "胃痛": r"胃痛|胃脘痛",
    "胃脹": r"胃易?脹|脹氣|腹脹|消化不良",
    "噯氣": r"噯氣|嗝氣|打嗝",
    "噁心": r"噁心|反胃|嘔吐",
    "腹痛": r"腹痛",
    "腹瀉便軟": r"便偏?軟|便溏|腹瀉|便稀|軟稀",
    "便秘": r"便秘|便祕|便硬",
    "頻尿": r"頻尿|夜尿|尿頻",
    "腰痠背痛": r"腰[痠酸痛背]|背[痠酸痛]",
    "肩頸痛": r"[肩頸項][^，。\s]{0,2}[痛緊痠酸]",
    "關節痛": r"膝[^，。\s]{0,2}痛|關節[^，。\s]{0,2}痛",
    "水腫": r"水腫|浮腫",
    "皮膚癢疹": r"皮膚[^，。\s]{0,2}癢|[濕溼]疹|蕁麻疹|癢疹|皮膚炎",
    "痤瘡": r"痤瘡|青春痘|粉刺",
    "痛經": r"痛經|經痛|月經[^。]{0,12}(?:下腹|腹)[^，。]{0,2}痛",
    "月經量少": r"經量少|月經過少|月經量少",
    "經血血塊": r"血塊",
    "月經不規則": r"月經不規則|月經亂|經期不[定準]",
    "經前乳脹": r"乳脹|乳房脹|胸脹",
    "不孕": r"不孕|IVF|試管",
    "高血壓": r"血壓高|高血壓",
}
SYMPTOM_REGEX = {
    # 排除「無頭痛」「頭痛無」「鼻塞緩」這類沒有或已改善的寫法
    name: re.compile(rf"(?<![無不])(?:{pattern})(?!無|-|緩|減)", re.I)
    for name, pattern in SYMPTOM_PATTERNS.items()
}
# 病歷會累加歷次就診內容，只看前段，避免把很久以前的症狀算進來
SYMPTOM_SCAN_CHARS = 150
MIN_DRUG_LIFT = 2.0
MIN_DRUG_CASES = 10
MIN_DRUG_Z = 3.0
DRUG_STATS: dict[str, Any] = {}
DRUG_STATS_LOCK = threading.Lock()


def load_drug_stats() -> dict[str, Any]:
    """統計各症狀病歷的用藥次數；第一次約需數秒，之後存在記憶體，重新匯入病歷後要重啟。"""
    with DRUG_STATS_LOCK:
        if DRUG_STATS:
            return DRUG_STATS

        with get_db_connection() as conn:
            rows = conn.execute("SELECT text FROM public.documents_tcm_sin_ollama").fetchall()

        all_drugs: Counter[str] = Counter()
        symptoms = {name: {"cases": 0, "drugs": Counter()} for name in SYMPTOM_REGEX}
        for (text,) in rows:
            case = split_case_document(text)
            all_drugs.update(case["drugs"])
            scan_text = f"{case['diagnosis']} {case['interview'][:SYMPTOM_SCAN_CHARS]}"
            for name, regex in SYMPTOM_REGEX.items():
                if regex.search(scan_text):
                    symptoms[name]["cases"] += 1
                    symptoms[name]["drugs"].update(case["drugs"])

        DRUG_STATS.update({"total": len(rows), "drugs": all_drugs, "symptoms": symptoms})
        return DRUG_STATS


# ---- 中藥參考資料（tools/import_tcm_reference.py 匯入）----
REFERENCE_SOURCES = {"mohw": "衛福部基準方", "tpech": "臺北市立聯合醫院處方集"}
# 病歷藥名 → 參考資料名稱；只放確定是同一種藥的寫法
DRUG_ALIASES = {
    "香附子": "香附", "白芍藥": "白芍", "鉤籐": "鉤藤", "鈎藤散": "鉤藤散", "薄荷葉": "薄荷",
    "栝樓": "栝樓實", "栝樓仁": "栝蔞仁", "栝樓根": "天花粉", "縮砂仁": "砂仁", "炮附子": "附子",
    "枸杞": "枸杞子", "熟地黃": "熟地", "地黃": "生地", "白鮮皮": "白蘚皮", "山查": "山楂", "石菖浦": "石菖蒲",
    "白殭蠶": "殭蠶", "僵蠶": "殭蠶", "茴香": "小茴香", "苦參根": "苦參", "紫草根": "紫草", "海螵蛸": "烏賊骨",
    "炙甘草": "甘草(片/炙)", "龍膽": "龍膽草", "荊芥炭": "黑荆芥", "牛膝(懷)": "懷牛膝",
    "當歸條": "當歸", "生脈散": "生脈飲",
    # 基準方名稱省略劑型、用字不同或漏字
    "補中益氣湯": "補中益氣", "人參養榮湯": "人參養榮", "百合固金湯": "百合固金", "十全大補湯": "十全大補",
    "藿香正氣散": "藿香正氣", "龍膽瀉肝湯": "龍膽瀉肝", "附子理中湯": "附子理中", "附子理中丸": "附子理中",
    "蠲痺湯": "蠲痹湯", "三痺湯": "三痹湯", "麻黃附子細辛湯": "麻黃附子細湯", "復元活血湯": "復元活血湯去穿山甲",
    "葛根黃連黃芩湯": "葛根黃芩黃連湯", "托裡消毒飲": "托裏消毒飲",
}
# 參考資料的適應症多用文言，補上對應寫法
REFERENCE_PATTERNS = {
    "鼻過敏": r"鼻炎|鼻過敏", "咳嗽": r"咳|欬|嗽", "喉嚨痛": r"(?:咽|喉)[^，。、\s]{0,3}痛",
    "頭暈": r"眩|頭[暈昏]", "眼乾": r"眼睛澀|目澀|目乾", "怕冷": r"畏寒|畏冷|怕冷|肢冷|厥冷|厥逆",
    "口乾": r"口乾|口渴|煩渴|咽乾|口燥|大渴|嗌乾", "疲倦": r"倦|疲勞|神疲",
    "失眠": r"失眠|不眠|不寐|不得眠|睡臥不[安寧]", "心悸": r"悸|怔忡", "心煩": r"心煩|煩躁|虛煩|易怒",
    "胸悶": r"胸[^，。、\s]{0,2}[滿悶痞]", "胃食道逆流": r"吞酸|酸水|吐酸|反酸|胃酸|胃食道逆流",
    "胃痛": r"胃[^，。、\s]{0,2}痛|脘[^，。、\s]{0,3}痛", "胃脹": r"胃脹|腹脹|腹滿|脘腹脹|消化不良|飲食不化",
    "噯氣": r"噯氣|噫氣", "噁心": r"嘔|噁心|反胃", "腹痛": r"腹[^，。、\s]{0,2}痛",
    "腹瀉便軟": r"便溏|溏[泄瀉]|泄瀉|腹瀉|下利|吐瀉|大便稀", "便秘": r"(?<!小)便(?:秘|祕|閉|難)|便硬",
    "頻尿": r"頻尿|尿頻|夜尿|小便頻", "腰痠背痛": r"腰[^，。、\s]{0,3}[痠酸疼痛]",
    "肩頸痛": r"[肩頸項][^，。、\s]{0,2}[痛強急]", "關節痛": r"關節[^，。、]{0,3}[痛腫]|骨節[^，。、]{0,2}痛|肢節[^，。、]{0,2}[疼痛]|膝[^，。、]{0,2}痛",
    "水腫": r"水腫|浮腫|腫滿|四肢腫", "皮膚癢疹": r"搔癢|燥癢|[濕溼]疹|蕁麻疹|風疹|癮疹|皮膚[^，。、]{0,2}癢",
    "痛經": r"痛經|經痛|經行腹痛", "月經量少": r"經量[變過]?少|月經過少", "月經不規則": r"月經不調|經期不[順定準]|月經不順",
}
REFERENCE_REGEX = {
    name: re.compile(rf"(?<!無)(?:{REFERENCE_PATTERNS.get(name, pattern)})", re.I)
    for name, pattern in SYMPTOM_PATTERNS.items()
}
MAX_SUPPLEMENTS = 5
# 外感方常因個別症狀相同被選中，問診沒有外感時不比對
ACUTE_REGEX = re.compile(r"外感|外邪|惡寒發熱|發熱惡寒|惡寒無汗|頭痛發熱|發熱頭痛|傷寒頭痛")
ACUTE_QUESTION_REGEX = re.compile(r"感冒|外感|(?<!無)(?:發燒|發熱)|惡寒")
DRUG_REFERENCE: dict[str, dict[str, Any]] = {}
DRUG_REFERENCE_LOCK = threading.Lock()


def reference_names(title: str) -> list[str]:
    """參考資料名稱的各種寫法：去括號、開頭括號併入（(川)牛膝 → 川牛膝）、括號內別名。"""
    text = re.sub(r"《.*?》|\(丸\)", "", title.translate(str.maketrans("﹙﹚（）", "()()"))).strip()
    names = [text, re.sub(r"\s+", "", re.sub(r"\(.*?\)", "", text))]
    if re.match(r"\(", text):
        names.append(re.sub(r"[()]", "", text))
        # 川／懷牛膝、浙／川貝母不可互相代替
        if names[1] in ("牛膝", "貝母"):
            names.pop(1)
    names += [n for n in re.findall(r"\(([一-鿿]{3,})\)", text) if "只用於" not in n]
    return list(dict.fromkeys(names))


def normalize_drug_name(name: str) -> str:
    """去掉病歷藥名的廠牌與包裝註記；(A)(B) 等代號和幼科方可能是不同組成，保留不比對。"""
    text = name.translate(str.maketrans("﹙﹚（）", "()()")).strip()
    text = re.sub(r"\s+[a-z-]+$", "", text)
    text = re.sub(r"(?:-後下)?[*+]?$", "", text)
    text = re.sub(r"(?<=[一-鿿])R(?=\(|$)", "", text)
    if text in DRUG_ALIASES:
        return text
    return re.sub(r"\s*\((?![A-Z]\)|幼科).*?\)", "", text).strip()


def load_drug_reference() -> dict[str, dict[str, Any]]:
    """名稱 → 合併後的參考資料；尚未匯入時回傳空的。"""
    with DRUG_REFERENCE_LOCK:
        if DRUG_REFERENCE:
            return DRUG_REFERENCE
        try:
            with get_db_connection() as conn:
                rows = conn.execute(
                    """
                    SELECT source, title, kind, form, category, nature, effect, indication, caution,
                           interaction_count, source_url
                    FROM tcm_drug_reference
                    ORDER BY source, form <> '濃縮中藥', code
                    """
                ).fetchall()
        except psycopg.errors.UndefinedTable:
            return {}

        # 完整名稱優先，再用去括號等寫法補上
        index: dict[str, dict[str, Any]] = {}
        for exact in (True, False):
            for row in rows:
                names = reference_names(row[1])
                for name in names[:1] if exact else names[1:]:
                    index.setdefault(name, {}).setdefault(row[0], row)
        for alias, target in DRUG_ALIASES.items():
            for source, row in index.get(target, {}).items():
                index.setdefault(alias, {}).setdefault(source, row)

        for name, by_source in index.items():
            found = [by_source[source] for source in REFERENCE_SOURCES if source in by_source]
            indication = " ".join(row[7] for row in found)
            DRUG_REFERENCE[name] = {
                "title": reference_names(found[0][1])[0],
                "kind": found[0][2],
                "standard": any(row[3] in ("基準方", "濃縮中藥") for row in found),
                "category": next((row[4] for row in found if row[4]), ""),
                "nature": next((row[5] for row in found if row[5]), ""),
                # 衛福部排在前面，兩邊都有時以衛福部為準
                "effect": next((row[6] for row in found if row[6]), ""),
                "indication": found[0][7] if len(found) == 1 else "　".join(
                    f"【{REFERENCE_SOURCES[row[0]]}】{row[7]}" for row in found if row[7]
                ),
                "caution": next((row[8] for row in found if row[8]), ""),
                "interactions": max(row[9] for row in found),
                "sources": [{"label": REFERENCE_SOURCES[row[0]], "url": row[10]} for row in found],
                "symptoms": [s for s, regex in REFERENCE_REGEX.items() if regex.search(indication)],
            }
        return DRUG_REFERENCE


def find_drug_references(question: str, symptoms: list[str], drugs: list[str]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """各用藥的參考資料，以及案例未使用、但適應症符合兩項以上症狀的方劑。"""
    index = load_drug_reference()

    acute = bool(ACUTE_QUESTION_REGEX.search(question))

    def with_matches(item: dict[str, Any]) -> dict[str, Any]:
        if not acute and item["kind"] == "複方" and ACUTE_REGEX.search(item["indication"]):
            return {**item, "symptoms": []}
        return {**item, "symptoms": [s for s in symptoms if s in item["symptoms"]]}

    references = {}
    for drug in drugs:
        item = index.get(normalize_drug_name(drug))
        if item:
            references[drug] = with_matches(item)

    used = {normalize_drug_name(drug) for drug in drugs} | {item["title"] for item in references.values()}
    formulas = {
        item["title"]: item for name, item in index.items()
        if item["kind"] == "複方" and item["standard"] and name == item["title"]
    }
    # 越少方劑對應的症狀越有鑑別度
    frequency = Counter(s for item in formulas.values() for s in item["symptoms"])
    candidates = []
    for title, item in formulas.items():
        matched = with_matches(item)
        if title not in used and len(matched["symptoms"]) >= 2:
            score = sum(math.log(len(formulas) / frequency[s]) for s in matched["symptoms"])
            candidates.append((score, matched))
    candidates.sort(key=lambda pair: -pair[0])
    return references, [item for _, item in candidates[:MAX_SUPPLEMENTS]]


def analyze_drug_relevance(question: str, drugs: list[str]) -> dict[str, Any]:
    """找出本次症狀的病歷中，使用率明顯高於整體的藥。"""
    stats = load_drug_stats()
    total = stats["total"]
    found = [name for name, regex in SYMPTOM_REGEX.items() if regex.search(question)]
    result: dict[str, list[dict[str, Any]]] = {}
    for drug in drugs:
        rate = stats["drugs"][drug] / total if total else 0
        matches = []
        for name in found if rate else []:
            cases = stats["symptoms"][name]["cases"]
            used = stats["symptoms"][name]["drugs"][drug]
            if used < MIN_DRUG_CASES or cases >= total:
                continue
            lift = used / cases / rate
            # 超幾何分布的標準差，避免把巧合當成關聯
            spread = (cases * rate * (1 - rate) * (1 - cases / total)) ** 0.5
            if lift >= MIN_DRUG_LIFT and spread and (used - cases * rate) / spread >= MIN_DRUG_Z:
                matches.append({"symptom": name, "lift": round(lift, 1), "count": used})
        result[drug] = sorted(matches, key=lambda m: -m["lift"])
    references, supplements = find_drug_references(question, found, drugs)
    return {"symptoms": found, "drugs": result, "references": references, "supplements": supplements}


def parse_case_text_sections(case_text: str) -> dict[str, str]:
    text = str(case_text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    sections = {
        "diagnosis": "",
        "ageInfo": "",
        "question": "",
        "medication": "",
        "care": "建議補充作息、飲食、睡眠與回診追蹤規劃。"
    }

    current_key: str | None = None
    key_map = {
        "診斷：": "diagnosis",
        "年齡資訊：": "ageInfo",
        "問診：": "question",
        "用藥：": "medication",
    }

    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped:
            if current_key and sections[current_key]:
                sections[current_key] = f"{sections[current_key]}\n"
            continue

        matched_key = None
        for prefix, key in key_map.items():
            if stripped.startswith(prefix):
                matched_key = key
                value = stripped[len(prefix):].strip()
                sections[key] = f"{sections[key]}\n{value}".strip() if sections[key] else value
                current_key = key
                break

        if matched_key:
            continue

        if current_key:
            sections[current_key] = f"{sections[current_key]}\n{stripped}".strip()

    return {key: value.strip() for key, value in sections.items()}


def extract_source_ids_from_text(text: str) -> list[str]:
    import re

    source_ids = re.findall(r"\[(\d{1,10})\]", str(text or ""))
    unique_ids: list[str] = []
    for source_id in source_ids:
        if source_id not in unique_ids:
            unique_ids.append(source_id)
    return unique_ids


def fetch_random_training_case() -> dict[str, Any] | None:
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, text, metadata
                FROM public.documents_tcm_sin_ollama
                ORDER BY RANDOM()
                LIMIT 1
                """
            )
            row = cur.fetchone()

    if not row:
        return None

    document_id, text, metadata = row
    metadata = metadata or {}
    parsed_sections = parse_case_text_sections(str(text or ""))
    case_parts = []
    if parsed_sections["ageInfo"]:
        case_parts.append(f"年齡資訊：{parsed_sections['ageInfo']}")
    if parsed_sections["question"]:
        case_parts.append(f"問診：{parsed_sections['question']}")
    case_text = "\n\n".join(case_parts).strip() or str(text or "")

    return {
        "documentId": str(document_id),
        "caseText": case_text,
        "referenceAssessment": parsed_sections["diagnosis"],
        "referenceMedication": parsed_sections["medication"],
        "referenceCare": parsed_sections["care"],
        "referenceSourceIds": [str(document_id)],
        "metadata": metadata if isinstance(metadata, dict) else {},
    }


def build_training_start_fallback(
    doctor_name: str,
    session_id: str | None,
) -> dict[str, Any]:
    training_case = fetch_random_training_case()
    if not training_case:
        training_case = {
            "documentId": "",
            "caseText": "53歲女性，主訴月經失調、腹痛、淺眠，請依問診內容提出診斷、用藥與調養建議。",
            "referenceAssessment": "可先從婦科氣血失調與疼痛相關辨證方向切入，補充病史與舌脈資訊後再細化。",
            "referenceMedication": "可評估是否以活血化瘀、調經止痛方向組方，並依實際證型調整。",
            "referenceCare": "建議補充睡眠、飲食、壓力與經期追蹤建議。",
            "referenceSourceIds": [],
            "metadata": {},
        }

    exam_id = str(uuid4())
    question_set = [
        "請寫出你的診斷建議（Assessment／評估）。",
        "請寫出你的用藥方案建議（Plan／計畫）。",
        "請寫出你的調養方案建議（Plan／計畫）。",
    ]
    payload = {
        "examId": exam_id,
        "doctorName": doctor_name,
        "sessionId": session_id,
        "caseText": training_case["caseText"],
        "questions": question_set,
        "referenceAssessment": training_case["referenceAssessment"],
        "referenceMedication": training_case["referenceMedication"],
        "referenceCare": training_case["referenceCare"],
        "referenceSourceIds": training_case["referenceSourceIds"],
        "metadata": training_case["metadata"],
        "generatedBy": "local-fallback",
    }
    save_training_exam_session(
        exam_id=exam_id,
        doctor_name=doctor_name,
        session_id=session_id,
        case_text=training_case["caseText"],
        question_set=question_set,
        reference_assessment=training_case["referenceAssessment"],
        reference_medication=training_case["referenceMedication"],
        reference_care=training_case["referenceCare"],
        reference_source_ids=training_case["referenceSourceIds"],
        n8n_payload=payload,
    )
    return payload


def save_training_exam_session(
    exam_id: str,
    doctor_name: str,
    session_id: str | None,
    case_text: str,
    question_set: list[str],
    reference_assessment: str,
    reference_medication: str,
    reference_care: str,
    reference_source_ids: list[str],
    n8n_payload: dict[str, Any],
) -> None:
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO tcm_training_exam_sessions (
                    exam_id,
                    doctor_name,
                    session_id,
                    case_text,
                    question_set,
                    reference_assessment,
                    reference_medication,
                    reference_care,
                    reference_source_ids,
                    n8n_payload
                )
                VALUES (%s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s::jsonb, %s::jsonb)
                """,
                (
                    exam_id,
                    doctor_name,
                    session_id,
                    case_text,
                    json.dumps(question_set, ensure_ascii=False),
                    reference_assessment,
                    reference_medication,
                    reference_care,
                    json.dumps(reference_source_ids, ensure_ascii=False),
                    json.dumps(n8n_payload, ensure_ascii=False),
                ),
            )


def fetch_training_exam_session(exam_id: str) -> dict[str, Any] | None:
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT exam_id, doctor_name, session_id, case_text, question_set,
                       reference_assessment, reference_medication, reference_care,
                       reference_source_ids, created_at
                FROM tcm_training_exam_sessions
                WHERE exam_id = %s
                LIMIT 1
                """,
                (exam_id,),
            )
            row = cur.fetchone()

    if not row:
        return None

    (
        exam_id_value,
        doctor_name,
        session_id,
        case_text,
        question_set,
        reference_assessment,
        reference_medication,
        reference_care,
        reference_source_ids,
        created_at,
    ) = row

    return {
        "examId": str(exam_id_value),
        "doctorName": doctor_name,
        "sessionId": session_id,
        "caseText": case_text,
        "questions": question_set if isinstance(question_set, list) else [],
        "referenceAssessment": reference_assessment,
        "referenceMedication": reference_medication,
        "referenceCare": reference_care,
        "referenceSourceIds": reference_source_ids if isinstance(reference_source_ids, list) else [],
        "createdAt": created_at.isoformat(),
    }


def score_answer(answer: str, reference: str, max_score: float, fallback_keywords: list[str]) -> tuple[float, str]:
    import re

    normalized_answer = str(answer or "").strip()
    if not normalized_answer:
        return 0.0, "未作答。"

    normalized_reference = str(reference or "").strip()
    answer_terms = {term for term in re.findall(r"[\u4e00-\u9fffA-Za-z0-9]{2,}", normalized_answer)}
    reference_terms = {term for term in re.findall(r"[\u4e00-\u9fffA-Za-z0-9]{2,}", normalized_reference)}

    overlap_ratio = 0.0
    if reference_terms:
        overlap_ratio = len(answer_terms & reference_terms) / len(reference_terms)
    elif answer_terms:
        overlap_ratio = 0.4

    keyword_hits = sum(1 for keyword in fallback_keywords if keyword and keyword in normalized_answer)
    keyword_bonus = min(keyword_hits / max(len(fallback_keywords), 1), 1.0) * 0.35
    length_bonus = min(len(normalized_answer) / 120, 1.0) * 0.15
    score_ratio = min(overlap_ratio * 0.5 + keyword_bonus + length_bonus, 1.0)
    score = round(max_score * score_ratio, 2)

    if score_ratio >= 0.8:
        feedback = "內容完整，方向與參考答案接近。"
    elif score_ratio >= 0.5:
        feedback = "方向大致合理，可再補強辨證重點與具體建議。"
    else:
        feedback = "建議補充核心辨證、處方依據與生活調養細節。"

    return score, feedback


def build_training_submit_fallback(exam_session: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    assessment_answer = str(payload.get("assessmentAnswer", "")).strip()
    medication_answer = str(payload.get("medicationAnswer", "")).strip()
    care_answer = str(payload.get("careAnswer", "")).strip()

    assessment_score, assessment_feedback = score_answer(
        assessment_answer,
        exam_session.get("referenceAssessment", ""),
        40,
        ["診斷", "辨證", "氣血", "寒熱", "虛實", "瘀"],
    )
    medication_score, medication_feedback = score_answer(
        medication_answer,
        exam_session.get("referenceMedication", ""),
        40,
        ["方", "湯", "散", "丸", "克", "一天"],
    )
    care_score, care_feedback = score_answer(
        care_answer,
        exam_session.get("referenceCare", ""),
        20,
        ["飲食", "作息", "睡眠", "運動", "回診", "追蹤"],
    )
    total_score = round(assessment_score + medication_score + care_score, 2)

    feedback = {
        "assessment": assessment_feedback,
        "medication": medication_feedback,
        "care": care_feedback,
        "overall": "本次評分為本地骨架版結果，可在 n8n 評分 workflow 完成後改由 webhook 回傳正式評語。",
    }

    return {
        "success": True,
        "examId": exam_session["examId"],
        "score": {
            "assessment": assessment_score,
            "medication": medication_score,
            "care": care_score,
            "total": total_score,
        },
        "feedback": feedback,
        "modelAnswer": {
            "assessment": exam_session.get("referenceAssessment", ""),
            "medication": exam_session.get("referenceMedication", ""),
            "care": exam_session.get("referenceCare", ""),
        },
        "referenceSourceIds": exam_session.get("referenceSourceIds", []),
        "gradedBy": "local-fallback",
    }


def save_training_attempt(
    exam_id: str,
    doctor_name: str,
    assessment_answer: str,
    medication_answer: str,
    care_answer: str,
    score_payload: dict[str, Any],
    feedback_payload: dict[str, Any],
) -> None:
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO tcm_training_attempts (
                    exam_id,
                    doctor_name,
                    assessment_answer,
                    medication_answer,
                    care_answer,
                    assessment_score,
                    medication_score,
                    care_score,
                    total_score,
                    feedback_json
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                """,
                (
                    exam_id,
                    doctor_name,
                    assessment_answer,
                    medication_answer,
                    care_answer,
                    score_payload.get("assessment", 0),
                    score_payload.get("medication", 0),
                    score_payload.get("care", 0),
                    score_payload.get("total", 0),
                    json.dumps(feedback_payload, ensure_ascii=False),
                ),
            )


def fetch_training_history(doctor_name: str, limit: int = 10) -> list[dict[str, Any]]:
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT a.exam_id, s.case_text, a.total_score, a.feedback_json, a.created_at
                     , a.assessment_score, a.medication_score, a.care_score
                FROM tcm_training_attempts a
                JOIN tcm_training_exam_sessions s ON s.exam_id = a.exam_id
                WHERE a.doctor_name = %s
                ORDER BY a.created_at DESC, a.id DESC
                LIMIT %s
                """,
                (doctor_name, limit),
            )
            rows = cur.fetchall()

    history = []
    for exam_id, case_text, total_score, feedback_json, created_at, assessment_score, medication_score, care_score in rows:
        history.append(
            {
                "examId": str(exam_id),
                "caseText": str(case_text or ""),
                "totalScore": float(total_score),
                "assessmentScore": float(assessment_score),
                "medicationScore": float(medication_score),
                "careScore": float(care_score),
                "feedback": feedback_json if isinstance(feedback_json, dict) else {},
                "createdAt": created_at.isoformat(),
            }
        )
    return history


class AppHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, directory=str(BASE_DIR), **kwargs)

    def end_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        super().end_headers()

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/tcm-consult/history":
            doctor_name = parse_qs(parsed.query).get("doctorName", [""])[0].strip()
            if not doctor_name:
                json_response(self, HTTPStatus.OK, {"history": []})
                return

            try:
                history = fetch_recent_history(doctor_name)
            except Exception as error:
                json_response(self, HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"讀取紀錄失敗：{error}"})
                return

            json_response(self, HTTPStatus.OK, {"history": history})
            return

        if parsed.path == "/api/tcm-consult/source":
            source_id = parse_qs(parsed.query).get("sourceId", [""])[0].strip()
            if not source_id:
                json_response(self, HTTPStatus.BAD_REQUEST, {"error": "缺少 sourceId"})
                return

            try:
                source_document = fetch_source_document(source_id)
            except Exception as error:
                json_response(self, HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"讀取來源失敗：{error}"})
                return

            if not source_document:
                json_response(self, HTTPStatus.NOT_FOUND, {"error": f"查無編號 {source_id} 的來源資料"})
                return

            json_response(self, HTTPStatus.OK, {"source": source_document})
            return

        if parsed.path == "/api/tcm-training/history":
            doctor_name = parse_qs(parsed.query).get("doctorName", [""])[0].strip()
            if not doctor_name:
                json_response(self, HTTPStatus.OK, {"history": []})
                return

            try:
                history = fetch_training_history(doctor_name)
            except Exception as error:
                json_response(self, HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"讀取訓練紀錄失敗：{error}"})
                return

            json_response(self, HTTPStatus.OK, {"history": history})
            return

        super().do_GET()

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/tcm-consult":
            self.handle_tcm_consult_post()
            return

        if parsed.path == "/api/tcm-consult/case-summary":
            self.handle_case_summary_post()
            return

        if parsed.path == "/api/tcm-consult/drug-relevance":
            self.handle_drug_relevance_post()
            return

        if parsed.path == "/api/tcm-training/start":
            self.handle_tcm_training_start_post()
            return

        if parsed.path == "/api/tcm-training/submit":
            self.handle_tcm_training_submit_post()
            return

        json_response(self, HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def handle_tcm_consult_post(self) -> None:
        try:
            payload = read_json_body(self)
        except json.JSONDecodeError:
            json_response(self, HTTPStatus.BAD_REQUEST, {"error": "JSON 格式錯誤"})
            return

        doctor_name = str(payload.get("doctorName", "")).strip()
        question = str(payload.get("question", "")).strip()
        session_id = str(payload.get("sessionId", "")).strip() or None
        asked_at = normalize_asked_at(payload.get("sentAt"))

        if not doctor_name:
            json_response(self, HTTPStatus.BAD_REQUEST, {"error": "請先輸入醫師姓名"})
            return

        if not question:
            json_response(self, HTTPStatus.BAD_REQUEST, {"error": "請先輸入問診資訊"})
            return

        success, reply, duration_seconds, status_code = call_n8n(
            {
                "doctorName": doctor_name,
                "question": question,
                "sessionId": session_id,
                "sentAt": asked_at.isoformat(),
            }
        )

        if status_code == HTTPStatus.NOT_FOUND:
            json_response(
                self,
                HTTPStatus.OK,
                {
                    "success": False,
                    "reply": "後端AI模型尚未啟動，請洽資訊部",
                    "durationSeconds": duration_seconds,
                    "askedAt": asked_at.isoformat(),
                    "history": fetch_recent_history(doctor_name),
                },
            )
            return

        try:
            save_consult_log(
                doctor_name=doctor_name,
                question=question,
                reply=reply,
                execution_seconds=duration_seconds,
                asked_at=asked_at,
                session_id=session_id,
                n8n_success=success,
            )
            history = fetch_recent_history(doctor_name)
        except Exception as error:
            json_response(
                self,
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {
                    "success": False,
                    "reply": reply,
                    "durationSeconds": duration_seconds,
                    "error": f"資料庫寫入失敗：{error}",
                },
            )
            return

        json_response(
            self,
            HTTPStatus.OK,
            {
                "success": success,
                "reply": reply,
                "durationSeconds": duration_seconds,
                "askedAt": asked_at.isoformat(),
                "history": history,
            },
        )

    def handle_case_summary_post(self) -> None:
        try:
            payload = read_json_body(self)
        except json.JSONDecodeError:
            json_response(self, HTTPStatus.BAD_REQUEST, {"error": "JSON 格式錯誤"})
            return

        question = str(payload.get("question", "")).strip()
        source_id = str(payload.get("sourceId", "")).strip()
        if not question or not source_id:
            json_response(self, HTTPStatus.BAD_REQUEST, {"error": "缺少 question 或 sourceId"})
            return

        try:
            summary = build_case_summary(question, source_id)
        except json.JSONDecodeError:
            json_response(self, HTTPStatus.BAD_GATEWAY, {"error": "AI 回覆不完整，請重試"})
            return
        except URLError as error:
            json_response(self, HTTPStatus.BAD_GATEWAY, {"error": f"AI 模型連線失敗：{error.reason}"})
            return
        except Exception as error:
            json_response(self, HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"產生案例摘要失敗：{error}"})
            return

        if not summary:
            json_response(self, HTTPStatus.NOT_FOUND, {"error": f"查無編號 {source_id} 的來源資料"})
            return

        json_response(self, HTTPStatus.OK, {"summary": summary})

    def handle_drug_relevance_post(self) -> None:
        try:
            payload = read_json_body(self)
        except json.JSONDecodeError:
            json_response(self, HTTPStatus.BAD_REQUEST, {"error": "JSON 格式錯誤"})
            return

        question = str(payload.get("question", "")).strip()
        drugs = payload.get("drugs")
        if not question or not isinstance(drugs, list):
            json_response(self, HTTPStatus.BAD_REQUEST, {"error": "缺少 question 或 drugs"})
            return

        try:
            result = analyze_drug_relevance(question, [str(drug) for drug in drugs[:200]])
        except Exception as error:
            json_response(self, HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"用藥統計失敗：{error}"})
            return

        json_response(self, HTTPStatus.OK, result)

    def handle_tcm_training_start_post(self) -> None:
        try:
            payload = read_json_body(self)
        except json.JSONDecodeError:
            json_response(self, HTTPStatus.BAD_REQUEST, {"error": "JSON 格式錯誤"})
            return

        doctor_name = str(payload.get("doctorName", "")).strip()
        session_id = str(payload.get("sessionId", "")).strip() or None

        if not doctor_name:
            json_response(self, HTTPStatus.BAD_REQUEST, {"error": "請先輸入醫師姓名"})
            return

        if not N8N_TCM_TRAINING_START_WEBHOOK_URL:
            json_response(self, HTTPStatus.SERVICE_UNAVAILABLE, {"error": "訓練出題 workflow 尚未設定"})
            return

        success, reply, duration_seconds, status_code = call_n8n_webhook(
            N8N_TCM_TRAINING_START_WEBHOOK_URL,
            {
                "doctorName": doctor_name,
                "sessionId": session_id,
                "sentAt": datetime.now(timezone.utc).isoformat(),
            },
        )
        if not success:
            error_message = reply or "訓練出題 workflow 執行失敗"
            if status_code == HTTPStatus.NOT_FOUND:
                error_message = "訓練出題 workflow 尚未啟動"
            json_response(
                self,
                HTTPStatus.SERVICE_UNAVAILABLE if status_code in (None, HTTPStatus.NOT_FOUND) else HTTPStatus.BAD_GATEWAY,
                {"error": error_message, "durationSeconds": duration_seconds},
            )
            return

        try:
            data = json.loads(reply) if reply else {}
        except json.JSONDecodeError:
            json_response(self, HTTPStatus.BAD_GATEWAY, {"error": "訓練出題 workflow 回傳格式不是合法 JSON", "durationSeconds": duration_seconds})
            return

        if not (isinstance(data, dict) and data.get("examId") and data.get("caseText")):
            json_response(self, HTTPStatus.BAD_GATEWAY, {"error": "訓練出題 workflow 回傳缺少 examId 或 caseText", "durationSeconds": duration_seconds})
            return

        try:
            save_training_exam_session(
                exam_id=str(data["examId"]),
                doctor_name=doctor_name,
                session_id=session_id,
                case_text=str(data.get("caseText", "")),
                question_set=data.get("questions", []),
                reference_assessment=str(data.get("referenceAssessment", "")),
                reference_medication=str(data.get("referenceMedication", "")),
                reference_care=str(data.get("referenceCare", "")),
                reference_source_ids=data.get("referenceSourceIds", []),
                n8n_payload=data,
            )
        except Exception as error:
            json_response(self, HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"儲存訓練題目失敗：{error}"})
            return

        json_response(
            self,
            HTTPStatus.OK,
            {
                "success": True,
                "durationSeconds": duration_seconds,
                **data,
            },
        )

    def handle_tcm_training_submit_post(self) -> None:
        try:
            payload = read_json_body(self)
        except json.JSONDecodeError:
            json_response(self, HTTPStatus.BAD_REQUEST, {"error": "JSON 格式錯誤"})
            return

        exam_id = str(payload.get("examId", "")).strip()
        doctor_name = str(payload.get("doctorName", "")).strip()
        assessment_answer = str(payload.get("assessmentAnswer", "")).strip()
        medication_answer = str(payload.get("medicationAnswer", "")).strip()
        care_answer = str(payload.get("careAnswer", "")).strip()

        if not exam_id:
            json_response(self, HTTPStatus.BAD_REQUEST, {"error": "缺少 examId"})
            return
        if not doctor_name:
            json_response(self, HTTPStatus.BAD_REQUEST, {"error": "請先輸入醫師姓名"})
            return

        try:
            exam_session = fetch_training_exam_session(exam_id)
        except Exception as error:
            json_response(self, HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"讀取訓練題目失敗：{error}"})
            return

        if not exam_session:
            json_response(self, HTTPStatus.NOT_FOUND, {"error": f"查無 examId {exam_id} 的題目"})
            return

        if not N8N_TCM_TRAINING_SUBMIT_WEBHOOK_URL:
            json_response(self, HTTPStatus.SERVICE_UNAVAILABLE, {"error": "訓練評分 workflow 尚未設定"})
            return

        success, reply, duration_seconds, status_code = call_n8n_webhook(
            N8N_TCM_TRAINING_SUBMIT_WEBHOOK_URL,
            {
                **payload,
                "caseText": exam_session["caseText"],
                "referenceAssessment": exam_session["referenceAssessment"],
                "referenceMedication": exam_session["referenceMedication"],
                "referenceCare": exam_session["referenceCare"],
                "referenceSourceIds": exam_session["referenceSourceIds"],
            },
        )
        if not success:
            error_message = reply or "訓練評分 workflow 執行失敗"
            if status_code == HTTPStatus.NOT_FOUND:
                error_message = "訓練評分 workflow 尚未啟動"
            json_response(
                self,
                HTTPStatus.SERVICE_UNAVAILABLE if status_code in (None, HTTPStatus.NOT_FOUND) else HTTPStatus.BAD_GATEWAY,
                {"error": error_message, "durationSeconds": duration_seconds},
            )
            return

        try:
            data = json.loads(reply) if reply else {}
        except json.JSONDecodeError:
            json_response(self, HTTPStatus.BAD_GATEWAY, {"error": "訓練評分 workflow 回傳格式不是合法 JSON", "durationSeconds": duration_seconds})
            return

        if not (isinstance(data, dict) and "score" in data):
            json_response(self, HTTPStatus.BAD_GATEWAY, {"error": "訓練評分 workflow 回傳缺少 score", "durationSeconds": duration_seconds})
            return

        result_payload: dict[str, Any] = {"success": True, **data}

        try:
            save_training_attempt(
                exam_id=exam_id,
                doctor_name=doctor_name,
                assessment_answer=assessment_answer,
                medication_answer=medication_answer,
                care_answer=care_answer,
                score_payload=result_payload.get("score", {}),
                feedback_payload=result_payload.get("feedback", {}),
            )
            history = fetch_training_history(doctor_name)
        except Exception as error:
            json_response(self, HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"儲存評分結果失敗：{error}"})
            return

        json_response(
            self,
            HTTPStatus.OK,
            {
                **result_payload,
                "durationSeconds": duration_seconds,
                "history": history,
            },
        )

    def guess_type(self, path: str) -> str:
        if path.endswith(".js"):
            return "application/javascript; charset=utf-8"
        return mimetypes.guess_type(path)[0] or "application/octet-stream"


def main() -> None:
    init_db()
    server = ThreadingHTTPServer((HOST, PORT), AppHandler)
    print(f"Serving on http://{HOST}:{PORT}")
    server.serve_forever()


if __name__ == "__main__":
    main()
