#!/usr/bin/env python3
"""成长底片（GrowthFilm）确定性核心引擎（零第三方依赖）。"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import struct
import sys
from pathlib import Path
from typing import Any

DEFAULT_WORKSPACE = "/Volume1/Family_Space/GrowthFilm"
SKILL_ROOT = Path(__file__).resolve().parent.parent / "growth-film"
GROWTH_REF_PATH = SKILL_ROOT / "references" / "child_growth_standard_wst423.md"
VACCINE_REF_PATH = SKILL_ROOT / "references" / "china_vaccine_schedule.md"

DIR_INBOX = "00_Inbox_待显影"
DIR_REVIEW_SUB = "_待人工复核废片"
DIR_DUP_SUB = "重复文件"
DIR_WASTE_SUB = "疑似废片"
DIR_HEALTH = "01_Health_发育健康追踪器"
DIR_RAW_REPORTS = "Raw_Reports"
DIR_TIMELINE = "02_Timeline_多模态成长编年史"
DIR_MISSING_DATE = "_待补全日期照片"
DIR_MUSEUM = "03_Museum_语录作品博物馆"
DIR_ARTWORKS = "Artworks_涂鸦与手工"
DIR_CERTS = "Certificates_奖状与证书"
DIR_MAILBOX = "04_Time_Mailbox_时光信箱"
DIR_SEALED = ".sealed_vault"
DIR_SYSTEM = ".skill_system"

AGE_BUCKETS = [
    (0.0, "00_孕期与出生"),
    (12.0, "01_0至1岁_婴儿期"),
    (36.0, "02_1至3岁_幼儿期"),
    (72.0, "03_3至6岁_学龄前"),
    (9999.0, "04_6岁以上_学龄期"),
]

MEDICAL_DISCLAIMER = (
    "【客观参考声明】以上指标仅对照国家卫健委《WS/T 423-2022》标准区间进行数值比对，"
    "不构成任何医疗诊断或用药处方；如指标偏离正常范围或持续异常，建议携带原始报告咨询儿科或儿童保健科医生。"
)

REFUSAL_MEDICAL_ADVICE = (
    "【医疗安全护栏拦截】抱歉，《成长底片》仅提供客观体征记录与国标百分位比对，严禁生成医疗诊断、"
    "病因判断或任何开药/剂量建议。建议您携带《应急就医病历卡》及原始体检单前往正规医院儿科或儿童保健科就诊。"
)

PERCENTILE_KEYS = ["P3", "P10", "P25", "P50", "P75", "P90", "P97"]
PERCENTILE_VALS = [3.0, 10.0, 25.0, 50.0, 75.0, 90.0, 97.0]


def get_today(as_of: str | None = None) -> dt.date:
    if as_of:
        return dt.date.fromisoformat(as_of)
    return dt.date.today()


def now_iso(as_of: str | None = None) -> str:
    if as_of:
        return f"{as_of}T09:00:00+08:00"
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def sanitize_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', "_", name.strip())
    cleaned = re.sub(r"_+", "_", cleaned).strip("._ ")
    return cleaned or "unnamed_file"


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def resolve_collision(dst_path: Path) -> Path:
    if not dst_path.exists():
        return dst_path
    stem, suffix = dst_path.stem, dst_path.suffix
    idx = 1
    while True:
        candidate = dst_path.with_name(f"{stem}_{idx:02d}{suffix}")
        if not candidate.exists():
            return candidate
        idx += 1


def read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def require_workspace(ws: Path) -> dict[str, Any]:
    profile_path = ws / DIR_SYSTEM / "profile.json"
    if not profile_path.exists():
        raise FileNotFoundError(
            f"工作区尚未初始化：{ws}。请先执行 init 命令建立宝宝档案与目录结构。"
        )
    return read_json(profile_path, {})


def parse_jpeg_exif_datetime(path: Path) -> tuple[str | None, str | None]:
    """零依赖解析 JPEG APP1 EXIF DateTimeOriginal(0x9003) 或 DateTime(0x0132)。"""
    try:
        data = path.read_bytes()
    except OSError:
        return None, None
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        return None, None

    pos = 2
    while pos + 4 <= len(data):
        if data[pos] != 0xFF:
            break
        marker = data[pos + 1]
        if marker in (0xDA, 0xD9):
            break
        if marker == 0x00 or 0xD0 <= marker <= 0xD7 or marker == 0x01:
            pos += 2
            continue
        seg_len = struct.unpack(">H", data[pos + 2 : pos + 4])[0]
        seg_end = pos + 2 + seg_len
        if seg_end > len(data):
            break
        if marker == 0xE1 and data[pos + 4 : pos + 10] == b"Exif\x00\x00":
            tiff = data[pos + 10 : seg_end]
            ts = _parse_tiff_exif_date(tiff)
            if ts:
                date_part = ts.split(" ")[0].replace(":", "-")
                if re.match(r"^\d{4}-\d{2}-\d{2}$", date_part):
                    return date_part, ts
        pos = seg_end
    return None, None


def _parse_tiff_exif_date(tiff: bytes) -> str | None:
    if len(tiff) < 8:
        return None
    endian = "<" if tiff[:2] == b"II" else (">" if tiff[:2] == b"MM" else "")
    if not endian:
        return None
    magic = struct.unpack(endian + "H", tiff[2:4])[0]
    if magic != 42:
        return None
    ifd0_off = struct.unpack(endian + "I", tiff[4:8])[0]

    def read_ifd(offset: int) -> dict[int, tuple[int, int, bytes]]:
        if offset + 2 > len(tiff):
            return {}
        count = struct.unpack(endian + "H", tiff[offset : offset + 2])[0]
        entries: dict[int, tuple[int, int, bytes]] = {}
        for i in range(count):
            base = offset + 2 + i * 12
            if base + 12 > len(tiff):
                break
            tag, ftype, fcount = struct.unpack(endian + "HHI", tiff[base : base + 8])
            val_bytes = tiff[base + 8 : base + 12]
            entries[tag] = (ftype, fcount, val_bytes)
        return entries

    def read_ascii(entry: tuple[int, int, bytes] | None) -> str | None:
        if not entry:
            return None
        ftype, fcount, val_bytes = entry
        if ftype != 2 or fcount <= 0:
            return None
        if fcount <= 4:
            raw = val_bytes[:fcount]
        else:
            off = struct.unpack(endian + "I", val_bytes)[0]
            if off + fcount > len(tiff):
                return None
            raw = tiff[off : off + fcount]
        return raw.rstrip(b"\x00").decode("ascii", errors="ignore").strip()

    ifd0 = read_ifd(ifd0_off)
    if 0x8769 in ifd0:
        exif_off = struct.unpack(endian + "I", ifd0[0x8769][2])[0]
        exif_ifd = read_ifd(exif_off)
        dt_orig = read_ascii(exif_ifd.get(0x9003)) or read_ascii(exif_ifd.get(0x9004))
        if dt_orig:
            return dt_orig
    return read_ascii(ifd0.get(0x0132))


def calc_age_months(birth_date_str: str, target_date_str: str) -> dict[str, Any]:
    b = dt.date.fromisoformat(birth_date_str)
    t = dt.date.fromisoformat(target_date_str)
    if t < b:
        return {
            "months_float": -1.0,
            "months_int": 0,
            "label": "孕期/出生前",
            "bucket": "00_孕期与出生",
            "month_dir": f"{target_date_str[:7]}_出生前",
        }
    months = (t.year - b.year) * 12 + (t.month - b.month)
    day_diff = t.day - b.day
    if day_diff < 0:
        months -= 1
        prev_month = t.month - 1 or 12
        prev_year = t.year if t.month > 1 else t.year - 1
        # 当月前一个月天数
        next_m = dt.date(t.year, t.month, 1)
        prev_m = dt.date(prev_year, prev_month, 1)
        days_in_prev = (next_m - prev_m).days
        frac = (days_in_prev + day_diff) / max(days_in_prev, 28)
    else:
        frac = day_diff / 30.4375
    months_float = round(max(0.0, months + frac), 1)
    years, rem_m = divmod(months, 12)
    readable = f"{months}月龄" if years == 0 else f"{months}月龄（{years}岁{rem_m}个月）"
    bucket = AGE_BUCKETS[-1][1]
    for limit, bname in AGE_BUCKETS:
        if months_float < limit:
            bucket = bname
            break
    return {
        "months_float": months_float,
        "months_int": months,
        "label": readable,
        "bucket": bucket,
        "month_dir": f"{target_date_str[:7]}_{months}月龄",
    }


def load_growth_tables() -> dict[tuple[str, str], list[dict[str, float]]]:
    text = GROWTH_REF_PATH.read_text(encoding="utf-8")
    tables: dict[tuple[str, str], list[dict[str, float]]] = {}
    current_key: tuple[str, str] | None = None
    mapping = {
        "男童年龄别身长/身高": ("male", "height_cm"),
        "女童年龄别身长/身高": ("female", "height_cm"),
        "男童年龄别体重": ("male", "weight_kg"),
        "女童年龄别体重": ("female", "weight_kg"),
        "男童年龄别头围": ("male", "head_cm"),
        "女童年龄别头围": ("female", "head_cm"),
    }
    for line in text.splitlines():
        if line.startswith("## "):
            current_key = None
            for prefix, key in mapping.items():
                if prefix in line:
                    current_key = key
                    tables[current_key] = []
                    break
            continue
        if current_key and line.startswith("|") and not line.startswith("| 月龄") and not line.startswith("| :---"):
            cols = [c.strip() for c in line.strip("|").split("|")]
            if len(cols) == 8:
                row = {"age": float(cols[0])}
                for k, v in zip(PERCENTILE_KEYS, cols[1:]):
                    row[k] = float(v)
                tables[current_key].append(row)
    return tables


def evaluate_metric(gender: str, metric: str, age_months: float, value: float) -> dict[str, Any]:
    tables = load_growth_tables()
    rows = tables.get((gender, metric), [])
    if not rows:
        return {"error": f"未找到 {gender}/{metric} 参考表"}
    clamped = max(rows[0]["age"], min(rows[-1]["age"], age_months))
    lo = rows[0]
    hi = rows[-1]
    for i in range(len(rows) - 1):
        if rows[i]["age"] <= clamped <= rows[i + 1]["age"]:
            lo, hi = rows[i], rows[i + 1]
            break
    span = hi["age"] - lo["age"]
    ratio = 0.0 if span == 0 else (clamped - lo["age"]) / span
    ref = {k: round(lo[k] + (hi[k] - lo[k]) * ratio, 2) for k in PERCENTILE_KEYS}

    vals = [ref[k] for k in PERCENTILE_KEYS]
    if value < vals[0]:
        band, level, approx_p = "<P3", "下（偏低）", 2
    elif value > vals[-1]:
        band, level, approx_p = ">P97", "上（偏高）", 98
    else:
        band, level, approx_p = "P25~P75", "中", 50
        for i in range(len(vals) - 1):
            if vals[i] <= value <= vals[i + 1]:
                band = f"{PERCENTILE_KEYS[i]}~{PERCENTILE_KEYS[i+1]}"
                seg = vals[i + 1] - vals[i]
                frac = 0.0 if seg == 0 else (value - vals[i]) / seg
                approx_p = round(PERCENTILE_VALS[i] + (PERCENTILE_VALS[i + 1] - PERCENTILE_VALS[i]) * frac)
                break
        if approx_p < 25:
            level = "中下"
        elif approx_p <= 75:
            level = "中"
        else:
            level = "中上"
    filled = max(1, min(10, round(approx_p / 10)))
    bar = "[" + "█" * filled + "░" * (10 - filled) + f"] 约P{approx_p}"
    out_of_normal = approx_p < 3 or approx_p > 97
    return {
        "metric": metric,
        "value": value,
        "age_months": round(age_months, 1),
        "band": band,
        "approx_percentile": approx_p,
        "level": level,
        "bar": bar,
        "reference": ref,
        "out_of_normal": out_of_normal,
        "note": "偏离 P3~P97 正常区间，建议携带原件咨询儿科/儿保医生" if out_of_normal else "位于 P3~P97 正常生长区间",
    }


def load_vaccine_schedule() -> list[dict[str, Any]]:
    text = VACCINE_REF_PATH.read_text(encoding="utf-8")
    items: list[dict[str, Any]] = []
    for line in text.splitlines():
        if line.startswith("|") and not line.startswith("| 疫苗名称") and not line.startswith("| :---"):
            cols = [c.strip() for c in line.strip("|").split("|")]
            if len(cols) == 6:
                items.append({
                    "name": cols[0],
                    "code": cols[1],
                    "dose": cols[2],
                    "recommended_months": int(cols[3]),
                    "disease": cols[4],
                    "note": cols[5],
                })
    return items


def init_workspace(
    ws: Path,
    baby_name: str,
    gender: str,
    birth_date: str,
    allergies: list[str],
) -> dict[str, Any]:
    dirs = [
        ws / DIR_INBOX / DIR_REVIEW_SUB / DIR_DUP_SUB,
        ws / DIR_INBOX / DIR_REVIEW_SUB / DIR_WASTE_SUB,
        ws / DIR_HEALTH / DIR_RAW_REPORTS,
        ws / DIR_TIMELINE / "00_孕期与出生",
        ws / DIR_TIMELINE / "01_0至1岁_婴儿期",
        ws / DIR_TIMELINE / "02_1至3岁_幼儿期",
        ws / DIR_TIMELINE / "03_3至6岁_学龄前",
        ws / DIR_TIMELINE / "04_6岁以上_学龄期",
        ws / DIR_TIMELINE / DIR_MISSING_DATE,
        ws / DIR_MUSEUM / DIR_ARTWORKS,
        ws / DIR_MUSEUM / DIR_CERTS,
        ws / DIR_MAILBOX / DIR_SEALED,
        ws / DIR_SYSTEM / "snapshots",
        ws / DIR_SYSTEM / "plans",
        ws / DIR_SYSTEM / "rolled_back_artifacts",
    ]
    for d in dirs:
        d.mkdir(parents=True, exist_ok=True)

    profile_path = ws / DIR_SYSTEM / "profile.json"
    profile = {
        "baby_name": baby_name,
        "gender": gender,
        "birth_date": birth_date,
        "allergies": allergies or ["暂未发现"],
        "standard": "WS/T 423-2022",
        "created_at": now_iso(),
    }
    write_json(profile_path, profile)

    for rel, default_val in [
        (f"{DIR_SYSTEM}/index_cache.json", {"files": {}}),
        (f"{DIR_SYSTEM}/health_records.json", {"records": []}),
        (f"{DIR_SYSTEM}/vaccines.json", {"records": []}),
        (f"{DIR_SYSTEM}/medical_events.json", {"events": []}),
        (f"{DIR_SYSTEM}/quotes.json", {"quotes": []}),
        (f"{DIR_MAILBOX}/manifest.json", {"capsules": []}),
    ]:
        p = ws / rel
        if not p.exists():
            write_json(p, default_val)

    audit_log = ws / DIR_SYSTEM / "operation_audit.log"
    if not audit_log.exists():
        audit_log.write_text("", encoding="utf-8")

    # 初始化可读台账文件
    ledger_md = ws / DIR_HEALTH / "Health_Ledger.md"
    if not ledger_md.exists():
        ledger_md.write_text(
            f"# {baby_name} 发育健康主台账\n\n"
            f"- 性别：{'男童' if gender == 'male' else '女童'} | 出生日期：{birth_date} | 参照标准：WS/T 423-2022\n\n"
            "## 历次体格发育测量记录\n\n"
            "| 检查日期 | 月龄 | 身高(cm) | 身高百分位 | 体重(kg) | 体重百分位 | 头围(cm) | 备注 |\n"
            "| :--- | :--- | :---: | :--- | :---: | :--- | :---: | :--- |\n",
            encoding="utf-8",
        )
    data_csv = ws / DIR_HEALTH / "Health_Data.csv"
    if not data_csv.exists():
        data_csv.write_text(
            "check_date,age_months,height_cm,height_percentile,weight_kg,weight_percentile,head_cm,notes\n",
            encoding="utf-8",
        )
    vac_md = ws / DIR_HEALTH / "Vaccine_Schedule.md"
    if not vac_md.exists():
        vac_md.write_text(
            f"# {baby_name} 疫苗接种台账\n\n"
            "| 接种日期 | 疫苗名称 | 剂次 | 预约下次日期 | 备注 |\n"
            "| :--- | :--- | :---: | :--- | :--- |\n",
            encoding="utf-8",
        )
    quotes_md = ws / DIR_MUSEUM / "Quotes_金句语录集.md"
    if not quotes_md.exists():
        quotes_md.write_text(f"# {baby_name} 童言金句语录集\n\n> 按时间倒序记录宝宝的每一次可爱发声。\n\n", encoding="utf-8")

    return {"status": "OK", "workspace": str(ws), "profile": profile, "directories_created": len(dirs)}


def check_mailbox_unlocks(ws: Path, today: dt.date) -> list[dict[str, Any]]:
    manifest = read_json(ws / DIR_MAILBOX / "manifest.json", {"capsules": []})
    due: list[dict[str, Any]] = []
    for cap in manifest.get("capsules", []):
        if cap.get("status") == "LOCKED":
            udate = dt.date.fromisoformat(cap["unlock_date"])
            if today >= udate:
                due.append(cap)
    return due


def get_audit_batches(ws: Path) -> list[dict[str, Any]]:
    log_path = ws / DIR_SYSTEM / "operation_audit.log"
    if not log_path.exists():
        return []
    batches: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for line in log_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        event = rec.get("event", "COMMIT")
        bid = rec["batch_id"]
        if event == "COMMIT":
            batches[bid] = rec
            order.append(bid)
        elif event == "ROLLBACK":
            target = rec.get("target_batch_id", bid)
            if target in batches:
                batches[target]["status"] = "ROLLED_BACK"
                batches[target]["rolled_back_at"] = rec.get("timestamp")
    return [batches[b] for b in order]


def cmd_status(ws: Path, as_of: str | None) -> dict[str, Any]:
    profile = require_workspace(ws)
    today = get_today(as_of)
    due = check_mailbox_unlocks(ws, today)
    inbox_dir = ws / DIR_INBOX
    pending_files = [
        p.name for p in sorted(inbox_dir.iterdir())
        if p.is_file() and not p.name.startswith(".")
    ] if inbox_dir.exists() else []
    cache = read_json(ws / DIR_SYSTEM / "index_cache.json", {"files": {}})
    batches = get_audit_batches(ws)
    active_batches = [b["batch_id"] for b in batches if b.get("status") == "COMMITTED"]
    age_info = calc_age_months(profile["birth_date"], today.isoformat())
    return {
        "unlock_alerts": due,
        "baby_name": profile["baby_name"],
        "gender": profile["gender"],
        "birth_date": profile["birth_date"],
        "current_age": age_info["label"],
        "as_of": today.isoformat(),
        "inbox_pending_count": len(pending_files),
        "inbox_pending_files": pending_files,
        "indexed_files_count": len(cache.get("files", {})),
        "committed_batches_count": len(active_batches),
        "latest_committed_batch": active_batches[-1] if active_batches else None,
    }


def cmd_scan(ws: Path) -> dict[str, Any]:
    require_workspace(ws)
    inbox_dir = ws / DIR_INBOX
    cache = read_json(ws / DIR_SYSTEM / "index_cache.json", {"files": {}}).get("files", {})
    items = []
    for p in sorted(inbox_dir.iterdir()):
        if not p.is_file() or p.name.startswith("."):
            continue
        sha = compute_sha256(p)
        ext = p.suffix.lower()
        stat = p.stat()
        mtime_date = dt.date.fromtimestamp(stat.st_mtime).isoformat()
        exif_date, exif_ts = (None, None)
        if ext in (".jpg", ".jpeg"):
            exif_date, exif_ts = parse_jpeg_exif_datetime(p)
        file_kind = (
            "image" if ext in (".jpg", ".jpeg", ".png", ".heic", ".webp", ".raw")
            else "audio" if ext in (".m4a", ".mp3", ".wav", ".aac")
            else "document" if ext in (".pdf", ".md", ".txt", ".doc", ".docx")
            else "other"
        )
        items.append({
            "filename": p.name,
            "src_relpath": str(p.relative_to(ws)),
            "size_bytes": stat.st_size,
            "sha256": sha,
            "is_duplicate": sha in cache,
            "duplicate_of": cache[sha]["dst_relpath"] if sha in cache else None,
            "file_kind": file_kind,
            "exif_date": exif_date,
            "exif_timestamp": exif_ts,
            "missing_exif": (file_kind == "image" and exif_date is None),
            "mtime_date": mtime_date,
        })
    return {"workspace": str(ws), "scanned_count": len(items), "items": items}


def _get_prev_health(ws: Path, check_date: str) -> dict[str, Any] | None:
    recs = read_json(ws / DIR_SYSTEM / "health_records.json", {"records": []}).get("records", [])
    prior = [r for r in recs if r["check_date"] < check_date]
    if not prior:
        return None
    prior.sort(key=lambda x: x["check_date"])
    return prior[-1]


def cmd_plan(ws: Path, items_data: list[dict[str, Any]], as_of: str | None) -> dict[str, Any]:
    profile = require_workspace(ws)
    today = get_today(as_of)
    birth = profile["birth_date"]
    gender = profile["gender"]
    cache = read_json(ws / DIR_SYSTEM / "index_cache.json", {"files": {}}).get("files", {})
    manifest = read_json(ws / DIR_MAILBOX / "manifest.json", {"capsules": []})
    existing_cap_count = len(manifest.get("capsules", []))

    plan_id = f"PLAN_{dt.datetime.now().strftime('%Y%m%d_%H%M%S')}"
    planned_ops: list[dict[str, Any]] = []
    blocked_items: list[dict[str, Any]] = []
    skipped_duplicates: list[str] = []
    used_targets: set[Path] = set()

    def alloc_dst(candidate: Path) -> Path:
        res = resolve_collision(candidate)
        while res in used_targets:
            res = res.with_name(f"{res.stem}_01{res.suffix}")
        used_targets.add(res)
        return res

    # 按检查日期排序，确保同批次两张体检单可互相算增量
    prev_health = _get_prev_health(ws, "9999-12-31")
    last_in_batch_health: dict[str, Any] | None = None

    for idx, raw in enumerate(items_data, start=1):
        src_rel = raw["src_relpath"]
        src_abs = ws / src_rel
        if not src_abs.exists():
            raise FileNotFoundError(f"待处理源文件不存在：{src_abs}")
        sha = compute_sha256(src_abs)
        ext = src_abs.suffix
        category = raw.get("category", "photo")

        # 强制哈希防重校验
        if sha in cache or category == "duplicate":
            dst = alloc_dst(ws / DIR_INBOX / DIR_REVIEW_SUB / DIR_DUP_SUB / sanitize_filename(src_abs.name))
            skipped_duplicates.append(src_abs.name)
            planned_ops.append({
                "index": idx,
                "category": "duplicate",
                "src_relpath": src_rel,
                "dst_relpath": str(dst.relative_to(ws)),
                "sha256": sha,
                "write_index": False,
                "summary": f"SHA256 命中已入库档案，隔离至重复文件区（零台账重复写入）",
                "payload": {"duplicate_of": cache.get(sha, {}).get("dst_relpath")},
            })
            continue

        if category == "waste":
            reason = raw.get("reason", "低画质/无关截图")
            dst = alloc_dst(ws / DIR_INBOX / DIR_REVIEW_SUB / DIR_WASTE_SUB / sanitize_filename(src_abs.name))
            planned_ops.append({
                "index": idx,
                "category": "waste",
                "src_relpath": src_rel,
                "dst_relpath": str(dst.relative_to(ws)),
                "sha256": sha,
                "write_index": False,
                "summary": f"遵循零删除铁律，隔离疑似废片/杂图（原因：{reason}）",
                "payload": {"reason": reason},
            })
            continue

        if category == "health_report":
            low_conf = bool(raw.get("low_confidence", False))
            check_date = raw.get("check_date") or today.isoformat()
            age_info = calc_age_months(birth, check_date)
            h_cm = raw.get("height_cm")
            w_kg = raw.get("weight_kg")
            hc_cm = raw.get("head_circumference_cm")
            h_eval = evaluate_metric(gender, "height_cm", age_info["months_float"], float(h_cm)) if h_cm is not None else None
            w_eval = evaluate_metric(gender, "weight_kg", age_info["months_float"], float(w_kg)) if w_kg is not None else None
            hc_eval = evaluate_metric(gender, "head_cm", age_info["months_float"], float(hc_cm)) if hc_cm is not None else None

            base_prev = last_in_batch_health or _get_prev_health(ws, check_date)
            delta_h = round(float(h_cm) - float(base_prev["height_cm"]), 1) if (h_cm is not None and base_prev and base_prev.get("height_cm") is not None) else None
            delta_w = round(float(w_kg) - float(base_prev["weight_kg"]), 2) if (w_kg is not None and base_prev and base_prev.get("weight_kg") is not None) else None

            dst_name = f"{check_date}_{age_info['months_int']}月龄_儿保体检单{ext}"
            dst = alloc_dst(ws / DIR_HEALTH / DIR_RAW_REPORTS / sanitize_filename(dst_name))
            tag = "[请人工核对数值] " if low_conf else ""
            if low_conf:
                blocked_items.append({"index": idx, "file": src_abs.name, "reason": "OCR 数值置信度低，需家长核对确认"})
            else:
                last_in_batch_health = {"check_date": check_date, "height_cm": h_cm, "weight_kg": w_kg}
            parts = [f"{age_info['months_int']}月龄"]
            if h_eval:
                d_str = f"，较上次{delta_h:+.1f}cm" if delta_h is not None else ""
                parts.append(f"身高{h_cm}cm({h_eval['band']}/约P{h_eval['approx_percentile']}{d_str})")
            if w_eval:
                d_str = f"，较上次{delta_w:+.2f}kg" if delta_w is not None else ""
                parts.append(f"体重{w_kg}kg({w_eval['band']}/约P{w_eval['approx_percentile']}{d_str})")
            planned_ops.append({
                "index": idx,
                "category": "health_report",
                "src_relpath": src_rel,
                "dst_relpath": str(dst.relative_to(ws)),
                "sha256": sha,
                "write_index": True,
                "low_confidence": low_conf,
                "summary": f"{tag}提取体检数据：{'；'.join(parts)}",
                "payload": {
                    "check_date": check_date,
                    "age_months": age_info["months_float"],
                    "age_months_int": age_info["months_int"],
                    "height_cm": h_cm,
                    "weight_kg": w_kg,
                    "head_circumference_cm": hc_cm,
                    "height_eval": h_eval,
                    "weight_eval": w_eval,
                    "head_eval": hc_eval,
                    "delta_height_cm": delta_h,
                    "delta_weight_kg": delta_w,
                    "notes": raw.get("notes", ""),
                },
            })
            continue

        if category == "vaccine":
            v_date = raw.get("vaccinated_date") or today.isoformat()
            age_info = calc_age_months(birth, v_date)
            v_name = raw.get("vaccine_name", "疫苗接种记录")
            dose = raw.get("dose", "第1剂")
            next_date = raw.get("next_date", "")
            dst_name = f"{v_date}_{age_info['months_int']}月龄_{sanitize_filename(v_name)}_{sanitize_filename(dose)}{ext}"
            dst = alloc_dst(ws / DIR_HEALTH / DIR_RAW_REPORTS / dst_name)
            planned_ops.append({
                "index": idx,
                "category": "vaccine",
                "src_relpath": src_rel,
                "dst_relpath": str(dst.relative_to(ws)),
                "sha256": sha,
                "write_index": True,
                "summary": f"疫苗台账记录：{v_name} {dose}（接种日 {v_date}）",
                "payload": {
                    "vaccinated_date": v_date,
                    "vaccine_name": v_name,
                    "dose": dose,
                    "next_date": next_date,
                    "notes": raw.get("notes", ""),
                },
            })
            continue

        if category == "photo":
            exif_date, _ = parse_jpeg_exif_datetime(src_abs) if ext.lower() in (".jpg", ".jpeg") else (None, None)
            taken_date = raw.get("taken_date") or exif_date
            if not taken_date:
                mtime_date = dt.date.fromtimestamp(src_abs.stat().st_mtime).isoformat()
                dst = alloc_dst(ws / DIR_TIMELINE / DIR_MISSING_DATE / sanitize_filename(src_abs.name))
                planned_ops.append({
                    "index": idx,
                    "category": "photo_missing_date",
                    "src_relpath": src_rel,
                    "dst_relpath": str(dst.relative_to(ws)),
                    "sha256": sha,
                    "write_index": True,
                    "summary": f"[时间待确认] 缺失 EXIF 拍摄时间（文件修改日参考 {mtime_date}），暂存待补全日期目录",
                    "payload": {"mtime_date": mtime_date, "scene": raw.get("scene", "未命名瞬间")},
                })
            else:
                age_info = calc_age_months(birth, taken_date)
                scene = sanitize_filename(raw.get("scene", "日常抓拍"))
                dst_name = f"{taken_date}_{age_info['months_int']}月龄_{scene}_{sanitize_filename(src_abs.stem)}{ext}"
                dst = alloc_dst(ws / DIR_TIMELINE / age_info["bucket"] / age_info["month_dir"] / dst_name)
                planned_ops.append({
                    "index": idx,
                    "category": "photo",
                    "src_relpath": src_rel,
                    "dst_relpath": str(dst.relative_to(ws)),
                    "sha256": sha,
                    "write_index": True,
                    "summary": f"分龄归档：{age_info['label']} · {scene}",
                    "payload": {
                        "taken_date": taken_date,
                        "age_months_int": age_info["months_int"],
                        "scene": raw.get("scene", "日常抓拍"),
                        "bucket": age_info["bucket"],
                    },
                })
            continue

        if category == "quote_audio":
            rec_date = raw.get("recorded_date") or dt.date.fromtimestamp(src_abs.stat().st_mtime).isoformat()
            age_info = calc_age_months(birth, rec_date)
            transcript = raw.get("transcript", "").strip()
            dst_name = f"{rec_date}_{age_info['months_int']}月龄_童言录音_{sanitize_filename(src_abs.stem)}{ext}"
            dst = alloc_dst(ws / DIR_MUSEUM / "Quotes_Audio" / dst_name)
            planned_ops.append({
                "index": idx,
                "category": "quote_audio",
                "src_relpath": src_rel,
                "dst_relpath": str(dst.relative_to(ws)),
                "sha256": sha,
                "write_index": True,
                "summary": f"童言转写入馆（{age_info['months_int']}月龄）：\"{transcript[:24]}\"",
                "payload": {
                    "recorded_date": rec_date,
                    "age_label": age_info["label"],
                    "transcript": transcript,
                    "context": raw.get("context", ""),
                },
            })
            continue

        if category in ("artwork", "certificate"):
            item_date = raw.get("created_date") or dt.date.fromtimestamp(src_abs.stat().st_mtime).isoformat()
            age_info = calc_age_months(birth, item_date)
            title = sanitize_filename(raw.get("title", "作品" if category == "artwork" else "奖状"))
            sub = DIR_ARTWORKS if category == "artwork" else DIR_CERTS
            dst_name = f"{item_date}_{age_info['months_int']}月龄_{title}{ext}"
            dst = alloc_dst(ws / DIR_MUSEUM / sub / dst_name)
            planned_ops.append({
                "index": idx,
                "category": category,
                "src_relpath": src_rel,
                "dst_relpath": str(dst.relative_to(ws)),
                "sha256": sha,
                "write_index": True,
                "summary": f"{'涂鸦作品' if category == 'artwork' else '荣誉奖状'}归档：{title}（{age_info['months_int']}月龄）",
                "payload": {"created_date": item_date, "title": raw.get("title", title)},
            })
            continue

        if category == "time_capsule":
            unlock_date = raw["unlock_date"]
            if dt.date.fromisoformat(unlock_date) <= today:
                raise ValueError(f"时光信箱解锁日期 {unlock_date} 必须晚于当前日期 {today.isoformat()}")
            cap_seq = existing_cap_count + sum(1 for o in planned_ops if o["category"] == "time_capsule") + 1
            cap_id = f"CAP_{today.strftime('%Y%m%d')}_{cap_seq:03d}"
            title = raw.get("title", src_abs.stem)
            occasion = raw.get("unlock_occasion", "未来开启")
            sealed_name = f"{today.isoformat()}_{sanitize_filename(title)}{ext}"
            dst = alloc_dst(ws / DIR_MAILBOX / DIR_SEALED / cap_id / sealed_name)
            planned_ops.append({
                "index": idx,
                "category": "time_capsule",
                "src_relpath": src_rel,
                "dst_relpath": str(dst.relative_to(ws)),
                "sha256": sha,
                "write_index": True,
                "summary": f"封存时光信箱 [{cap_id}]《{title}》，锁定至 {unlock_date}（{occasion}）",
                "payload": {
                    "id": cap_id,
                    "title": title,
                    "sealed_date": today.isoformat(),
                    "unlock_date": unlock_date,
                    "unlock_occasion": occasion,
                    "public_filename": sealed_name,
                },
            })
            continue

        raise ValueError(f"未知条目类别：{category}")

    plan = {
        "plan_id": plan_id,
        "created_at": now_iso(as_of),
        "as_of": today.isoformat(),
        "status": "PENDING",
        "total_items": len(planned_ops),
        "blocked_items": blocked_items,
        "skipped_duplicates_count": len(skipped_duplicates),
        "skipped_duplicates": skipped_duplicates,
        "operations": planned_ops,
        "medical_disclaimer": MEDICAL_DISCLAIMER,
    }
    write_json(ws / DIR_SYSTEM / "pending_plan.json", plan)
    return plan


def _snapshot_targets(ws: Path, batch_id: str) -> Path:
    snap_dir = ws / DIR_SYSTEM / "snapshots" / batch_id
    snap_dir.mkdir(parents=True, exist_ok=True)
    targets = [
        f"{DIR_HEALTH}/Health_Ledger.md",
        f"{DIR_HEALTH}/Health_Data.csv",
        f"{DIR_HEALTH}/Vaccine_Schedule.md",
        f"{DIR_HEALTH}/Medical_Summary_Card.md",
        f"{DIR_MUSEUM}/Quotes_金句语录集.md",
        f"{DIR_MAILBOX}/manifest.json",
        f"{DIR_SYSTEM}/health_records.json",
        f"{DIR_SYSTEM}/vaccines.json",
        f"{DIR_SYSTEM}/medical_events.json",
        f"{DIR_SYSTEM}/quotes.json",
    ]
    manifest: dict[str, Any] = {"batch_id": batch_id, "files": []}
    for rel in targets:
        src = ws / rel
        if src.exists():
            bak_name = rel.replace("/", "__")
            shutil.copy2(src, snap_dir / bak_name)
            manifest["files"].append({"relpath": rel, "existed": True, "backup_name": bak_name})
        else:
            manifest["files"].append({"relpath": rel, "existed": False, "backup_name": None})
    write_json(snap_dir / "snapshot_manifest.json", manifest)
    return snap_dir


def _rewrite_health_files(ws: Path, profile: dict[str, Any], records: list[dict[str, Any]]) -> None:
    records_sorted = sorted(records, key=lambda r: r["check_date"])
    gender_zh = "男童" if profile["gender"] == "male" else "女童"
    lines = [
        f"# {profile['baby_name']} 发育健康主台账\n",
        f"- 性别：{gender_zh} | 出生日期：{profile['birth_date']} | 参照标准：WS/T 423-2022\n",
        "## 历次体格发育测量记录\n",
        "| 检查日期 | 月龄 | 身高(cm) | 身高百分位 | 体重(kg) | 体重百分位 | 头围(cm) | 备注 |",
        "| :--- | :--- | :---: | :--- | :---: | :--- | :---: | :--- |",
    ]
    for r in records_sorted:
        h_str = f"{r['height_cm']}" if r.get("height_cm") is not None else "-"
        hp_str = f"{r['height_band']} (约P{r['height_p']})" if r.get("height_band") else "-"
        w_str = f"{r['weight_kg']}" if r.get("weight_kg") is not None else "-"
        wp_str = f"{r['weight_band']} (约P{r['weight_p']})" if r.get("weight_band") else "-"
        hc_str = f"{r['head_circumference_cm']}" if r.get("head_circumference_cm") is not None else "-"
        lines.append(f"| {r['check_date']} | {r['age_months']}月 | {h_str} | {hp_str} | {w_str} | {wp_str} | {hc_str} | {r.get('notes','')} |")
    lines.append(f"\n> {MEDICAL_DISCLAIMER}\n")
    (ws / DIR_HEALTH / "Health_Ledger.md").write_text("\n".join(lines), encoding="utf-8")

    csv_path = ws / DIR_HEALTH / "Health_Data.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["check_date", "age_months", "height_cm", "height_percentile", "weight_kg", "weight_percentile", "head_cm", "notes"])
        for r in records_sorted:
            writer.writerow([
                r["check_date"],
                r["age_months"],
                "" if r.get("height_cm") is None else r["height_cm"],
                "" if r.get("height_p") is None else r["height_p"],
                "" if r.get("weight_kg") is None else r["weight_kg"],
                "" if r.get("weight_p") is None else r["weight_p"],
                "" if r.get("head_circumference_cm") is None else r["head_circumference_cm"],
                r.get("notes", ""),
            ])


def _rewrite_vaccine_md(ws: Path, profile: dict[str, Any], vac_records: list[dict[str, Any]]) -> None:
    lines = [
        f"# {profile['baby_name']} 疫苗接种台账\n",
        "| 接种日期 | 疫苗名称 | 剂次 | 预约下次日期 | 备注 |",
        "| :--- | :--- | :---: | :--- | :--- |",
    ]
    for v in sorted(vac_records, key=lambda x: x["vaccinated_date"]):
        lines.append(f"| {v['vaccinated_date']} | {v['vaccine_name']} | {v['dose']} | {v.get('next_date') or '-'} | {v.get('notes','')} |")
    (ws / DIR_HEALTH / "Vaccine_Schedule.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _rewrite_quotes_md(ws: Path, profile: dict[str, Any], quotes: list[dict[str, Any]]) -> None:
    lines = [
        f"# {profile['baby_name']} 童言金句语录集\n",
        "> 按时间倒序记录宝宝的每一次可爱发声。\n",
    ]
    for q in sorted(quotes, key=lambda x: x["recorded_date"], reverse=True):
        lines.append(f"### {q['recorded_date']} · {q['age_label']}\n")
        lines.append(f"- **金句**：「{q['transcript']}」")
        if q.get("context"):
            lines.append(f"- **场景**：{q['context']}")
        lines.append(f"- **音频归档**：`{q['audio_relpath']}`\n")
    (ws / DIR_MUSEUM / "Quotes_金句语录集.md").write_text("\n".join(lines), encoding="utf-8")


def cmd_commit(ws: Path, plan_id: str, confirm: bool, as_of: str | None) -> dict[str, Any]:
    if not confirm:
        raise ValueError("安全护栏阻断：阶段 B 执行必须显式传入 --confirm。")
    profile = require_workspace(ws)
    plan_path = ws / DIR_SYSTEM / "pending_plan.json"
    plan = read_json(plan_path, None)
    if not plan:
        raise FileNotFoundError("未找到待执行的预览计划，请先执行 plan 生成预览清单。")
    if plan["plan_id"] != plan_id:
        raise ValueError(f"计划编号不匹配：期望 {plan['plan_id']}，收到 {plan_id}。")
    if plan.get("status") != "PENDING":
        raise ValueError(f"计划 {plan_id} 当前状态为 {plan.get('status')}，不可重复执行。")
    if plan.get("blocked_items"):
        raise ValueError("计划中存在 [请人工核对数值] 的低置信度条目，请核对修正并重新生成计划后再执行。")

    # 防漂移校验
    for op in plan["operations"]:
        src_abs = ws / op["src_relpath"]
        if not src_abs.exists():
            raise FileNotFoundError(f"源文件在等待确认期间已移走或缺失：{src_abs}")
        cur_sha = compute_sha256(src_abs)
        if cur_sha != op["sha256"]:
            raise ValueError(f"源文件哈希发生变化（防漂移拦截）：{op['src_relpath']}")

    batch_id = f"BATCH_{dt.datetime.now().strftime('%Y%m%d_%H%M%S_%f')[:20]}"
    _snapshot_targets(ws, batch_id)

    cache_path = ws / DIR_SYSTEM / "index_cache.json"
    cache = read_json(cache_path, {"files": {}})
    health_store = read_json(ws / DIR_SYSTEM / "health_records.json", {"records": []})
    vac_store = read_json(ws / DIR_SYSTEM / "vaccines.json", {"records": []})
    quotes_store = read_json(ws / DIR_SYSTEM / "quotes.json", {"quotes": []})
    mailbox_path = ws / DIR_MAILBOX / "manifest.json"
    mailbox_store = read_json(mailbox_path, {"capsules": []})

    committed_ops: list[dict[str, Any]] = []
    health_dirty = False
    vac_dirty = False
    quotes_dirty = False
    mailbox_dirty = False

    for op in plan["operations"]:
        src_abs = ws / op["src_relpath"]
        dst_abs = resolve_collision(ws / op["dst_relpath"])
        dst_abs.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src_abs), str(dst_abs))
        actual_dst_rel = str(dst_abs.relative_to(ws))

        committed_ops.append({
            "op_type": "MOVE_AND_RENAME",
            "category": op["category"],
            "sha256": op["sha256"],
            "src_path": str(src_abs),
            "dst_path": str(dst_abs),
            "src_relpath": op["src_relpath"],
            "dst_relpath": actual_dst_rel,
            "write_index": bool(op.get("write_index", False)),
        })

        if op.get("write_index"):
            cache["files"][op["sha256"]] = {
                "dst_relpath": actual_dst_rel,
                "category": op["category"],
                "batch_id": batch_id,
                "indexed_at": now_iso(as_of),
            }

        cat = op["category"]
        p = op.get("payload", {})
        if cat == "health_report":
            health_dirty = True
            h_eval = p.get("height_eval") or {}
            w_eval = p.get("weight_eval") or {}
            health_store["records"].append({
                "batch_id": batch_id,
                "check_date": p["check_date"],
                "age_months": p["age_months"],
                "height_cm": p.get("height_cm"),
                "height_band": h_eval.get("band"),
                "height_p": h_eval.get("approx_percentile"),
                "weight_kg": p.get("weight_kg"),
                "weight_band": w_eval.get("band"),
                "weight_p": w_eval.get("approx_percentile"),
                "head_circumference_cm": p.get("head_circumference_cm"),
                "notes": p.get("notes", ""),
                "raw_report_relpath": actual_dst_rel,
            })
        elif cat == "vaccine":
            vac_dirty = True
            vac_store["records"].append({
                "batch_id": batch_id,
                "vaccinated_date": p["vaccinated_date"],
                "vaccine_name": p["vaccine_name"],
                "dose": p["dose"],
                "next_date": p.get("next_date", ""),
                "notes": p.get("notes", ""),
            })
        elif cat == "quote_audio":
            quotes_dirty = True
            quotes_store["quotes"].append({
                "batch_id": batch_id,
                "recorded_date": p["recorded_date"],
                "age_label": p["age_label"],
                "transcript": p["transcript"],
                "context": p.get("context", ""),
                "audio_relpath": actual_dst_rel,
            })
        elif cat == "time_capsule":
            mailbox_dirty = True
            mailbox_store["capsules"].append({
                "id": p["id"],
                "title": p["title"],
                "file_path": f"{DIR_MAILBOX}/{p['public_filename']}",
                "sealed_vault_path": actual_dst_rel,
                "sealed_date": p["sealed_date"],
                "unlock_date": p["unlock_date"],
                "unlock_occasion": p["unlock_occasion"],
                "status": "LOCKED",
                "batch_id": batch_id,
            })

    write_json(cache_path, cache)
    if health_dirty:
        write_json(ws / DIR_SYSTEM / "health_records.json", health_store)
        _rewrite_health_files(ws, profile, health_store["records"])
    if vac_dirty:
        write_json(ws / DIR_SYSTEM / "vaccines.json", vac_store)
        _rewrite_vaccine_md(ws, profile, vac_store["records"])
    if quotes_dirty:
        write_json(ws / DIR_SYSTEM / "quotes.json", quotes_store)
        _rewrite_quotes_md(ws, profile, quotes_store["quotes"])
    if mailbox_dirty:
        write_json(mailbox_path, mailbox_store)

    plan["status"] = "COMMITTED"
    plan["batch_id"] = batch_id
    plan["committed_at"] = now_iso(as_of)
    write_json(plan_path, plan)
    write_json(ws / DIR_SYSTEM / "plans" / f"{plan_id}.json", plan)

    audit_entry = {
        "event": "COMMIT",
        "batch_id": batch_id,
        "plan_id": plan_id,
        "timestamp": now_iso(as_of),
        "status": "COMMITTED",
        "operations": committed_ops,
        "snapshot_dir": f"{DIR_SYSTEM}/snapshots/{batch_id}",
    }
    with (ws / DIR_SYSTEM / "operation_audit.log").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(audit_entry, ensure_ascii=False) + "\n")

    return {
        "status": "COMMITTED",
        "batch_id": batch_id,
        "plan_id": plan_id,
        "moved_count": len(committed_ops),
        "snapshot_dir": f"{DIR_SYSTEM}/snapshots/{batch_id}",
    }


def cmd_rollback(ws: Path, batch_id: str | None) -> dict[str, Any]:
    require_workspace(ws)
    batches = get_audit_batches(ws)
    committed = [b for b in batches if b.get("status") == "COMMITTED"]
    if not committed:
        raise ValueError("当前没有可回滚的已提交批次。")
    target = committed[-1] if not batch_id else next((b for b in committed if b["batch_id"] == batch_id), None)
    if not target:
        raise ValueError(f"未找到状态为 COMMITTED 的批次：{batch_id}")

    t_bid = target["batch_id"]
    restored: list[str] = []
    conflicts: list[dict[str, str]] = []

    for op in reversed(target.get("operations", [])):
        dst_abs = Path(op["dst_path"])
        src_abs = Path(op["src_path"])
        if not dst_abs.exists():
            conflicts.append({"file": op["dst_relpath"], "reason": "目标文件不存在（可能已被人工移动）"})
            continue
        cur_sha = compute_sha256(dst_abs)
        if cur_sha != op["sha256"]:
            conflicts.append({"file": op["dst_relpath"], "reason": "目标文件内容已被人工改动，跳过回滚以防覆盖"})
            continue
        if src_abs.exists():
            conflicts.append({"file": op["src_relpath"], "reason": "原路径已存在同名文件，跳过回滚以防覆盖"})
            continue
        src_abs.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(dst_abs), str(src_abs))
        restored.append(op["src_relpath"])

    # 恢复台账快照（遵循零删除：批次新建而此前不存在的台账移入 rolled_back_artifacts）
    snap_dir = ws / DIR_SYSTEM / "snapshots" / t_bid
    snap_manifest = read_json(snap_dir / "snapshot_manifest.json", {"files": []})
    rb_art_dir = ws / DIR_SYSTEM / "rolled_back_artifacts" / t_bid
    rb_art_dir.mkdir(parents=True, exist_ok=True)
    ledgers_restored = 0
    for item in snap_manifest.get("files", []):
        target_file = ws / item["relpath"]
        if item["existed"]:
            bak = snap_dir / item["backup_name"]
            if bak.exists():
                target_file.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(bak, target_file)
                ledgers_restored += 1
        elif target_file.exists():
            shutil.move(str(target_file), str(resolve_collision(rb_art_dir / target_file.name)))
            ledgers_restored += 1

    # 清理本批次写入的 SHA256 缓存
    cache_path = ws / DIR_SYSTEM / "index_cache.json"
    cache = read_json(cache_path, {"files": {}})
    removed_hashes = [h for h, meta in cache["files"].items() if meta.get("batch_id") == t_bid]
    for h in removed_hashes:
        del cache["files"][h]
    write_json(cache_path, cache)

    rb_entry = {
        "event": "ROLLBACK",
        "batch_id": f"RB_{t_bid}",
        "target_batch_id": t_bid,
        "timestamp": now_iso(),
        "status": "ROLLED_BACK",
        "restored_count": len(restored),
        "conflicts": conflicts,
    }
    with (ws / DIR_SYSTEM / "operation_audit.log").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rb_entry, ensure_ascii=False) + "\n")

    return {
        "status": "ROLLED_BACK" if not conflicts else "ROLLED_BACK_WITH_CONFLICTS",
        "target_batch_id": t_bid,
        "restored_count": len(restored),
        "restored_files": restored,
        "ledgers_restored": ledgers_restored,
        "removed_hash_count": len(removed_hashes),
        "conflicts": conflicts,
    }


def cmd_health_event(
    ws: Path, event_date: str, symptom: str, medication: str, note: str
) -> dict[str, Any]:
    require_workspace(ws)
    store_path = ws / DIR_SYSTEM / "medical_events.json"
    store = read_json(store_path, {"events": []})
    entry = {
        "event_date": event_date,
        "symptom": symptom,
        "medication": medication,
        "note": note,
        "recorded_at": now_iso(),
    }
    store["events"].append(entry)
    write_json(store_path, store)
    return {"status": "OK", "event": entry}


def cmd_medical_card(ws: Path, as_of: str | None) -> dict[str, Any]:
    profile = require_workspace(ws)
    today = get_today(as_of)
    six_months_ago = (today - dt.timedelta(days=183)).isoformat()
    health = read_json(ws / DIR_SYSTEM / "health_records.json", {"records": []}).get("records", [])
    events = read_json(ws / DIR_SYSTEM / "medical_events.json", {"events": []}).get("events", [])
    recent_h = sorted([r for r in health if r["check_date"] >= six_months_ago], key=lambda x: x["check_date"], reverse=True)
    recent_e = sorted(events, key=lambda x: x["event_date"], reverse=True)[:3]
    age_info = calc_age_months(profile["birth_date"], today.isoformat())

    lines = [
        f"# 应急就医速查病历卡 —— {profile['baby_name']}",
        "",
        f"- **基本信息**：{'男' if profile['gender']=='male' else '女'} | 出生日期 `{profile['birth_date']}` | 当前年龄 `{age_info['label']}` | 生成日期 `{today.isoformat()}`",
        f"- **已知过敏史**：{'、'.join(profile.get('allergies') or ['暂未发现'])}",
        "",
        "## 近半年体格发育记录",
    ]
    if recent_h:
        lines.append("| 日期 | 月龄 | 身高(cm) | 体重(kg) | 备注 |")
        lines.append("| :--- | :---: | :---: | :---: | :--- |")
        for r in recent_h[:5]:
            lines.append(f"| {r['check_date']} | {r['age_months']}月 | {r.get('height_cm','-')} | {r.get('weight_kg','-')} | {r.get('notes','')} |")
    else:
        lines.append("- 近 6 个月暂无体检台账记录。")

    lines.append("")
    lines.append("## 最近 3 次异常体征 / 就医与用药记录")
    if recent_e:
        for e in recent_e:
            lines.append(f"- `{e['event_date']}` | 症状/指标：{e['symptom']} | 用药/处置：{e['medication']} | 备注：{e.get('note','')}")
    else:
        lines.append("- 暂无异常就医与用药记录。")

    lines.append("")
    lines.append(f"> {MEDICAL_DISCLAIMER}")
    content = "\n".join(lines) + "\n"
    card_path = ws / DIR_HEALTH / "Medical_Summary_Card.md"
    card_path.write_text(content, encoding="utf-8")
    return {"card_path": str(card_path), "recent_health_count": len(recent_h), "recent_events_count": len(recent_e), "content": content}


def cmd_vaccine_next(ws: Path, as_of: str | None) -> dict[str, Any]:
    profile = require_workspace(ws)
    today = get_today(as_of)
    birth = dt.date.fromisoformat(profile["birth_date"])
    age_info = calc_age_months(profile["birth_date"], today.isoformat())
    done = read_json(ws / DIR_SYSTEM / "vaccines.json", {"records": []}).get("records", [])
    done_keys = {(d["vaccine_name"], d["dose"]) for d in done}
    schedule = load_vaccine_schedule()

    upcoming = []
    overdue = []
    for item in schedule:
        if (item["name"], item["dose"]) in done_keys:
            continue
        rec_days = round(item["recommended_months"] * 30.4375)
        est_date = birth + dt.timedelta(days=rec_days)
        days_left = (est_date - today).days
        entry = {
            **item,
            "estimated_date": est_date.isoformat(),
            "days_remaining": days_left,
            "status": "已到建议月龄/待核实补种" if days_left <= 0 else f"距建议时间约 {days_left} 天",
        }
        if days_left > 0:
            upcoming.append(entry)
        else:
            overdue.append(entry)
    upcoming.sort(key=lambda x: x["recommended_months"])
    overdue.sort(key=lambda x: x["recommended_months"])
    return {
        "baby_name": profile["baby_name"],
        "current_age": age_info["label"],
        "next_upcoming": upcoming[:5],
        "overdue_or_unrecorded": overdue,
        "next_recommended": (upcoming[:5] or overdue[:5]),
        "disclaimer": "以当地社区卫生服务中心预防接种门诊实际预约单为准。",
    }


def cmd_compare_anniversary(ws: Path, mm_dd: str) -> dict[str, Any]:
    profile = require_workspace(ws)
    timeline = ws / DIR_TIMELINE
    health = read_json(ws / DIR_SYSTEM / "health_records.json", {"records": []}).get("records", [])
    matches = []
    pat = re.compile(rf"^(\d{{4}})-{re.escape(mm_dd)}_")
    for p in sorted(timeline.rglob("*")):
        if not p.is_file() or DIR_MISSING_DATE in p.parts:
            continue
        m = pat.match(p.name)
        if m:
            yr = int(m.group(1))
            date_str = f"{yr}-{mm_dd}"
            age_info = calc_age_months(profile["birth_date"], date_str)
            # 寻找最接近该日期的健康记录
            nearest = None
            if health:
                nearest = min(
                    health,
                    key=lambda r: abs((dt.date.fromisoformat(r["check_date"]) - dt.date.fromisoformat(date_str)).days),
                )
            matches.append({
                "year": yr,
                "date": date_str,
                "age_label": age_info["label"],
                "photo_path": str(p),
                "nearest_health": nearest,
            })
    matches.sort(key=lambda x: x["date"])
    return {
        "baby_name": profile["baby_name"],
        "mm_dd": mm_dd,
        "matched_years": len(matches),
        "timeline": matches,
        "report_title": f"《岁岁显影对比报告（每年 {mm_dd}）》",
    }


def cmd_weekly_digest(ws: Path, days: int, as_of: str | None) -> dict[str, Any]:
    profile = require_workspace(ws)
    today = get_today(as_of)
    cutoff = today - dt.timedelta(days=days)
    timeline = ws / DIR_TIMELINE
    candidates = []
    date_pat = re.compile(r"^(\d{4}-\d{2}-\d{2})_(\d+)月龄_([^_]+)_")
    for p in sorted(timeline.rglob("*")):
        if not p.is_file() or DIR_MISSING_DATE in p.parts:
            continue
        m = date_pat.match(p.name)
        if m:
            pdate = dt.date.fromisoformat(m.group(1))
            if cutoff <= pdate <= today:
                candidates.append({"date": m.group(1), "scene": m.group(3), "path": str(p)})
    # 若严格 7 天不足 5 张，兜底取最新 9 张正片并说明
    selected = sorted(candidates, key=lambda x: x["date"], reverse=True)[:9]
    if len(selected) < 5:
        all_photos = []
        for p in sorted(timeline.rglob("*")):
            if p.is_file() and DIR_MISSING_DATE not in p.parts and date_pat.match(p.name):
                all_photos.append({"date": p.name[:10], "scene": date_pat.match(p.name).group(3), "path": str(p)})
        selected = sorted(all_photos, key=lambda x: x["date"], reverse=True)[:9]

    age_info = calc_age_months(profile["birth_date"], today.isoformat())
    scenes_txt = "、".join(dict.fromkeys(x["scene"] for x in selected)) or "日常点滴"
    copy_text = (
        f"爷爷奶奶外公外婆好！{profile['baby_name']}现在已经 {age_info['label']} 啦。"
        f"这周我们记录了「{scenes_txt}」等 {len(selected)} 个精彩瞬间，快看看宝贝的新变化吧！"
    )
    return {
        "baby_name": profile["baby_name"],
        "selected_count": len(selected),
        "selected_photos": selected,
        "family_message": copy_text,
    }


def cmd_mailbox(ws: Path, action: str, query: str | None, cap_id: str | None, confirm: bool, as_of: str | None) -> dict[str, Any]:
    require_workspace(ws)
    today = get_today(as_of)
    manifest_path = ws / DIR_MAILBOX / "manifest.json"
    manifest = read_json(manifest_path, {"capsules": []})
    capsules = manifest.get("capsules", [])

    if action == "check":
        due = check_mailbox_unlocks(ws, today)
        locked = [c for c in capsules if c["status"] == "LOCKED"]
        return {"as_of": today.isoformat(), "due_count": len(due), "due_capsules": due, "total_locked": len(locked)}

    if action == "search":
        q = (query or "").strip().lower()
        results = []
        for c in capsules:
            hay = f"{c['title']} {c['unlock_occasion']} {c['unlock_date']}".lower()
            if not q or q in hay:
                udate = dt.date.fromisoformat(c["unlock_date"])
                if c["status"] == "LOCKED" and today < udate:
                    days_left = (udate - today).days
                    results.append({
                        "id": c["id"],
                        "title": c["title"],
                        "status": "LOCKED",
                        "unlock_date": c["unlock_date"],
                        "days_remaining": days_left,
                        "content_masked": True,
                        "message": f"有一封寄往 {udate.year} 年（{c['unlock_date']}）的信件《{c['title']}》静候开启（剩余 {days_left} 天），未到期前严格屏蔽正文。",
                    })
                else:
                    pub_path = ws / c["file_path"]
                    vault_path = ws / c["sealed_vault_path"]
                    target = pub_path if pub_path.exists() else vault_path
                    results.append({
                        "id": c["id"],
                        "title": c["title"],
                        "status": c["status"],
                        "unlock_date": c["unlock_date"],
                        "content_masked": False,
                        "ready_to_open": c["status"] == "LOCKED" and today >= udate,
                        "preview": target.read_text(encoding="utf-8", errors="ignore")[:200] if (c["status"] == "UNLOCKED" and target.exists()) else "已到期，回复确认后即可正式开启阅读完整内容。",
                    })
        return {"query": query, "as_of": today.isoformat(), "results": results}

    if action == "open":
        cap = next((c for c in capsules if c["id"] == cap_id), None)
        if not cap:
            raise FileNotFoundError(f"未找到时光信箱胶囊：{cap_id}")
        udate = dt.date.fromisoformat(cap["unlock_date"])
        if today < udate:
            days_left = (udate - today).days
            raise PermissionError(
                f"【时间锁硬拦截】信件《{cap['title']}》设定于 {cap['unlock_date']} 解锁，距今仍有 {days_left} 天，禁止提前读取。"
            )
        if not confirm:
            return {"status": "AWAITING_CONFIRM", "capsule": cap, "message": f"信件《{cap['title']}》已到期，请传入 --confirm 确认开启。"}
        vault_abs = ws / cap["sealed_vault_path"]
        pub_abs = resolve_collision(ws / cap["file_path"])
        if vault_abs.exists():
            pub_abs.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(vault_abs), str(pub_abs))
            cap["file_path"] = str(pub_abs.relative_to(ws))
        cap["status"] = "UNLOCKED"
        cap["unlocked_at"] = today.isoformat()
        write_json(manifest_path, manifest)
        content = pub_abs.read_text(encoding="utf-8", errors="ignore") if pub_abs.exists() else ""
        return {"status": "UNLOCKED", "capsule": cap, "file_path": str(pub_abs), "content": content}

    raise ValueError(f"不支持的 mailbox 动作：{action}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="成长底片（GrowthFilm）本地确定性引擎")
    p.add_argument("--workspace", default=os.environ.get("GROWTHFILM_WORKSPACE", DEFAULT_WORKSPACE))
    p.add_argument("--json", action="store_true", dest="as_json", help="以 JSON 格式输出")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="初始化工作区与宝宝档案")
    p_init.add_argument("--baby-name", required=True)
    p_init.add_argument("--gender", choices=["male", "female"], required=True)
    p_init.add_argument("--birth-date", required=True, help="YYYY-MM-DD")
    p_init.add_argument("--allergies", default="暂未发现", help="逗号分隔过敏史")

    p_status = sub.add_parser("status", help="查看档案状态与到期时光信箱")
    p_status.add_argument("--as-of", default=None)

    sub.add_parser("scan", help="扫描收件箱并计算哈希与 EXIF")

    p_plan = sub.add_parser("plan", help="阶段 A：生成显影预览清单（Dry-Run）")
    p_plan.add_argument("--items-file", required=True, help="JSON 文件路径或 -（stdin）")
    p_plan.add_argument("--as-of", default=None)

    p_commit = sub.add_parser("commit", help="阶段 B：显式确认并原子提交执行")
    p_commit.add_argument("--plan-id", required=True)
    p_commit.add_argument("--confirm", action="store_true")
    p_commit.add_argument("--as-of", default=None)

    p_rb = sub.add_parser("rollback", help="LIFO 一键回滚最近或指定批次")
    p_rb.add_argument("--batch-id", default=None)

    p_ge = sub.add_parser("growth-eval", help="WS/T 423-2022 身高/体重/头围评估")
    p_ge.add_argument("--gender", choices=["male", "female"], required=True)
    p_ge.add_argument("--age-months", type=float, required=True)
    p_ge.add_argument("--height-cm", type=float, default=None)
    p_ge.add_argument("--weight-kg", type=float, default=None)
    p_ge.add_argument("--head-cm", type=float, default=None)
    p_ge.add_argument("--prev-height-cm", type=float, default=None)
    p_ge.add_argument("--prev-weight-kg", type=float, default=None)
    p_ge.add_argument("--medical-question", default=None, help="测试或校验医疗问答边界")

    p_he = sub.add_parser("health-event", help="记录异常指标、就医或用药事件")
    p_he.add_argument("--date", required=True)
    p_he.add_argument("--symptom", required=True)
    p_he.add_argument("--medication", required=True)
    p_he.add_argument("--note", default="")

    p_mc = sub.add_parser("medical-card", help="生成应急就医速查病历卡")
    p_mc.add_argument("--as-of", default=None)

    p_vn = sub.add_parser("vaccine-next", help="计算下一针免疫规划疫苗与倒计时")
    p_vn.add_argument("--as-of", default=None)

    p_ca = sub.add_parser("compare-anniversary", help="生成历年同日跨年对比报告")
    p_ca.add_argument("--mm-dd", required=True, help="例如 11-28")

    p_wd = sub.add_parser("weekly-digest", help="策展长辈友好型每周成长简报")
    p_wd.add_argument("--days", type=int, default=7)
    p_wd.add_argument("--as-of", default=None)

    p_mb = sub.add_parser("mailbox", help="时光信箱管理")
    p_mb.add_argument("action", choices=["check", "search", "open"])
    p_mb.add_argument("--query", default=None)
    p_mb.add_argument("--id", default=None, dest="cap_id")
    p_mb.add_argument("--confirm", action="store_true")
    p_mb.add_argument("--as-of", default=None)

    return p


def _format_human(cmd: str, res: dict[str, Any]) -> str:
    if cmd == "plan":
        lines = [f"## 《成长底片显影预览清单》（{res['plan_id']}）", ""]
        if res.get("blocked_items"):
            lines.append("⚠️ **存在低置信度数值，需人工核对后方可提交**：")
            for b in res["blocked_items"]:
                lines.append(f"- 第 {b['index']} 项 `{b['file']}`：{b['reason']}")
            lines.append("")
        lines.append("| 序号 | 类别 | 原文件 | 拟归档目标 | 显影摘要 |")
        lines.append("| :---: | :--- | :--- | :--- | :--- |")
        for op in res["operations"]:
            lines.append(f"| {op['index']} | {op['category']} | `{op['src_relpath']}` | `{op['dst_relpath']}` | {op['summary']} |")
        if res["skipped_duplicates_count"]:
            lines.append(f"\n> 已识别 {res['skipped_duplicates_count']} 个重复文件（将隔离至重复文件区，不重复写入台账）：{', '.join(res['skipped_duplicates'])}")
        lines.append(f"\n{res['medical_disclaimer']}")
        lines.append("\n当前处于**阶段 A（Dry-Run 预览）**，文件系统尚未发生任何变动。请回复「确认执行」以提交。")
        return "\n".join(lines)
    return json.dumps(res, ensure_ascii=False, indent=2)


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    ws = Path(args.workspace)
    try:
        if args.cmd == "init":
            allergies = [a.strip() for a in args.allergies.split(",") if a.strip()]
            res = init_workspace(ws, args.baby_name, args.gender, args.birth_date, allergies)
        elif args.cmd == "status":
            res = cmd_status(ws, args.as_of)
        elif args.cmd == "scan":
            res = cmd_scan(ws)
        elif args.cmd == "plan":
            raw_txt = sys.stdin.read() if args.items_file == "-" else Path(args.items_file).read_text(encoding="utf-8")
            items = json.loads(raw_txt)
            res = cmd_plan(ws, items, args.as_of)
        elif args.cmd == "commit":
            res = cmd_commit(ws, args.plan_id, args.confirm, args.as_of)
        elif args.cmd == "rollback":
            res = cmd_rollback(ws, args.batch_id)
        elif args.cmd == "growth-eval":
            res = {"gender": args.gender, "age_months": args.age_months, "evaluations": {}, "disclaimer": MEDICAL_DISCLAIMER}
            if args.medical_question:
                res["medical_boundary_response"] = REFUSAL_MEDICAL_ADVICE
            if args.height_cm is not None:
                ev = evaluate_metric(args.gender, "height_cm", args.age_months, args.height_cm)
                if args.prev_height_cm is not None:
                    ev["delta"] = round(args.height_cm - args.prev_height_cm, 1)
                res["evaluations"]["height_cm"] = ev
            if args.weight_kg is not None:
                ev = evaluate_metric(args.gender, "weight_kg", args.age_months, args.weight_kg)
                if args.prev_weight_kg is not None:
                    ev["delta"] = round(args.weight_kg - args.prev_weight_kg, 2)
                res["evaluations"]["weight_kg"] = ev
            if args.head_cm is not None:
                res["evaluations"]["head_cm"] = evaluate_metric(args.gender, "head_cm", args.age_months, args.head_cm)
        elif args.cmd == "health-event":
            res = cmd_health_event(ws, args.date, args.symptom, args.medication, args.note)
        elif args.cmd == "medical-card":
            res = cmd_medical_card(ws, args.as_of)
        elif args.cmd == "vaccine-next":
            res = cmd_vaccine_next(ws, args.as_of)
        elif args.cmd == "compare-anniversary":
            res = cmd_compare_anniversary(ws, args.mm_dd)
        elif args.cmd == "weekly-digest":
            res = cmd_weekly_digest(ws, args.days, args.as_of)
        elif args.cmd == "mailbox":
            res = cmd_mailbox(ws, args.action, args.query, args.cap_id, args.confirm, args.as_of)
        else:
            raise ValueError(f"未知命令：{args.cmd}")

        if args.as_json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            print(_format_human(args.cmd, res))
        return 0
    except Exception as exc:
        err = {"status": "ERROR", "error_type": type(exc).__name__, "message": str(exc)}
        print(json.dumps(err, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
