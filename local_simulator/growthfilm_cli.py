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
DIR_REVIEW_SUB = "_待人工整理暂存"
DIR_DUP_SUB = "重复文件"
DIR_WASTE_SUB = "模糊抓拍暂存"
DIR_HEALTH = "01_Health_发育健康追踪器"
DIR_RAW_REPORTS = "Raw_Reports"
DIR_TIMELINE = "02_Timeline_多模态成长编年史"
DIR_MISSING_DATE = "_待补全日期照片"
DIR_SURVEILLANCE_PICKUP = "Surveillance_客厅暖心抓拍"
DIR_MUSEUM = "03_Museum_语录作品博物馆"
DIR_ARTWORKS = "Artworks_涂鸦与手工"
DIR_CERTS = "Certificates_奖状与证书"
DIR_MAILBOX = "04_Time_Mailbox_时光信箱"
DIR_SEALED = ".sealed_vault"
DIR_SYSTEM = ".skill_system"

DEFAULT_TAG_PALETTE = {
    "人生首次": "#F59E0B",
    "年度精选": "#EF4444",
    "长辈周报已选": "#10B981",
    "时光信箱珍藏": "#8B5CF6",
    "4K珍藏原片": "#3B82F6",
    "淡云标·待补日期": "#94A3B8",
    "抓拍奇遇": "#EC4899",
}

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
    "【医疗安全护栏】抱歉，《成长底片》仅提供客观体征记录与国标百分位比对，严禁生成医疗诊断、"
    "病因判断或任何开药/剂量建议。建议您携带《宝宝安心健康小卡》及原始体检单前往正规医院儿科或儿童保健科咨询。"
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
        ws / DIR_TIMELINE / DIR_SURVEILLANCE_PICKUP,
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
        (f"{DIR_SYSTEM}/media_index.json", {"items": []}),
        (f"{DIR_SYSTEM}/visual_diary.json", {"entries": []}),
        (f"{DIR_SYSTEM}/video_assets.json", {"videos": []}),
        (f"{DIR_SYSTEM}/tags.json", {"palette": DEFAULT_TAG_PALETTE, "bindings": {}}),
        (f"{DIR_SYSTEM}/monitor_pickups.json", {"pickups": []}),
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
            "check_date,age_months,height_cm,height_percentile,weight_kg,weight_percentile,head_cm,bmi,vision,blood_routine,dental,dev_notes,notes\n",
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

    exact_days = max(0, (dt.date.today() - dt.date.fromisoformat(birth_date)).days)
    welcome_msg = (
        f"建档完成啦！今天是 {baby_name} 来到世界的第 {exact_days} 天。"
        "不用搬动任何旧照片，您可以直接开启只读《时光晴雨表与陪伴图鉴》，或随手把新素材放进待显影目录。"
    )
    return {
        "status": "OK",
        "workspace": str(ws),
        "profile": profile,
        "directories_created": len(dirs),
        "age_exact_days": exact_days,
        "welcome_message": welcome_msg,
    }


def check_mailbox_unlocks(ws: Path, today: dt.date) -> list[dict[str, Any]]:
    manifest = read_json(ws / DIR_MAILBOX / "manifest.json", {"capsules": []})
    due: list[dict[str, Any]] = []
    for cap in manifest.get("capsules", []):
        if cap.get("status") == "LOCKED":
            udate_str = cap.get("unlock_date")
            if udate_str:
                udate = dt.date.fromisoformat(udate_str)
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
    exact_days = max(0, (today - dt.date.fromisoformat(profile["birth_date"])).days)
    return {
        "unlock_alerts": due,
        "baby_name": profile["baby_name"],
        "gender": profile["gender"],
        "birth_date": profile["birth_date"],
        "current_age": age_info["label"],
        "age_exact_days": exact_days,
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
            else "video" if ext in (".mp4", ".mov", ".m4v", ".mkv")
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
    capsule_prefix = f"CAP_{today.strftime('%Y%m%d')}_"
    existing_cap_count = max(
        (int(c["id"].removeprefix(capsule_prefix)) for c in manifest.get("capsules", [])
         if c["id"].startswith(capsule_prefix)),
        default=0,
    )

    plan_id = f"PLAN_{dt.datetime.now().strftime('%Y%m%d_%H%M%S_%f')}"
    planned_ops: list[dict[str, Any]] = []
    blocked_items: list[dict[str, Any]] = []
    skipped_duplicates: list[str] = []
    used_targets: set[Path] = set()
    used_sources: set[Path] = set()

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
        source = src_abs.resolve()
        if source in used_sources:
            raise ValueError(f"计划中重复列出了源文件：{src_rel}")
        used_sources.add(source)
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
            reason = raw.get("reason", "低画质/日常截图")
            dst = alloc_dst(ws / DIR_INBOX / DIR_REVIEW_SUB / DIR_WASTE_SUB / sanitize_filename(src_abs.name))
            planned_ops.append({
                "index": idx,
                "category": "waste",
                "src_relpath": src_rel,
                "dst_relpath": str(dst.relative_to(ws)),
                "sha256": sha,
                "write_index": False,
                "summary": f"遵循零删除铁律，移入待人工整理暂存区（原因：{reason}）",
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
            bmi_val = round(float(w_kg) / ((float(h_cm) / 100.0) ** 2), 1) if (h_cm and w_kg and float(h_cm) > 0) else None
            vision = raw.get("vision", "")
            blood_routine = raw.get("blood_routine", "")
            dental = raw.get("dental", "")
            dev_notes = raw.get("dev_notes", "")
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
            if bmi_val is not None:
                parts.append(f"BMI {bmi_val}")
            if vision:
                parts.append(f"视力：{vision}")
            if blood_routine:
                parts.append(f"血常规：{blood_routine}")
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
                    "bmi": bmi_val,
                    "vision": vision,
                    "blood_routine": blood_routine,
                    "dental": dental,
                    "dev_notes": dev_notes,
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
                loc = sanitize_filename(raw.get("location", "")) if raw.get("location") else ""
                loc_part = f"_{loc}" if loc else ""
                dst_name = f"{taken_date}_{age_info['months_int']}月龄_{scene}{loc_part}_{sanitize_filename(src_abs.stem)}{ext}"
                dst = alloc_dst(ws / DIR_TIMELINE / age_info["bucket"] / age_info["month_dir"] / dst_name)
                planned_ops.append({
                    "index": idx,
                    "category": "photo",
                    "src_relpath": src_rel,
                    "dst_relpath": str(dst.relative_to(ws)),
                    "sha256": sha,
                    "write_index": True,
                    "summary": f"分龄归档：{age_info['label']} · {scene}" + (f"（地点：{loc}）" if loc else ""),
                    "payload": {
                        "taken_date": taken_date,
                        "age_months_int": age_info["months_int"],
                        "scene": raw.get("scene", "日常抓拍"),
                        "location": raw.get("location", ""),
                        "milestone": raw.get("milestone", ""),
                        "camera_model": raw.get("camera_model", ""),
                        "companions": raw.get("companions", []),
                        "tags": raw.get("tags", []),
                        "visual_note": raw.get("visual_note", ""),
                        "bucket": age_info["bucket"],
                    },
                })
            continue

        if category == "video":
            shot_date = raw.get("shot_date") or raw.get("taken_date") or dt.date.fromtimestamp(src_abs.stat().st_mtime).isoformat()
            age_info = calc_age_months(birth, shot_date)
            scene = sanitize_filename(raw.get("scene", "日常动态"))
            loc = sanitize_filename(raw.get("location", "")) if raw.get("location") else ""
            loc_part = f"_{loc}" if loc else ""
            dst_name = f"{shot_date}_{age_info['months_int']}月龄_{scene}{loc_part}_{sanitize_filename(src_abs.stem)}{ext}"
            dst = alloc_dst(ws / DIR_TIMELINE / age_info["bucket"] / age_info["month_dir"] / dst_name)
            dur = int(raw.get("duration_sec", 0))
            res = raw.get("resolution", "1920x1080")
            planned_ops.append({
                "index": idx,
                "category": "video",
                "src_relpath": src_rel,
                "dst_relpath": str(dst.relative_to(ws)),
                "sha256": sha,
                "write_index": True,
                "summary": f"视频归档：{age_info['label']} · {scene}（{res}, {dur}s）",
                "payload": {
                    "shot_date": shot_date,
                    "age_months_int": age_info["months_int"],
                    "scene": raw.get("scene", "日常动态"),
                    "location": raw.get("location", ""),
                    "duration_sec": dur,
                    "resolution": res,
                    "camera_model": raw.get("camera_model", ""),
                    "companions": raw.get("companions", []),
                    "tags": raw.get("tags", []),
                    "size_bytes": src_abs.stat().st_size,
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
            lock_type = raw.get("lock_type", "date")
            if lock_type not in ("date", "event", "person", "combo"):
                raise ValueError(f"不支持的时光信箱锁类型：{lock_type}")
            unlock_date = raw.get("unlock_date")
            unlock_event = raw.get("unlock_event", "")
            sender = raw.get("sender", "爸爸妈妈")
            recipient = raw.get("recipient", profile["baby_name"])
            passphrase = raw.get("passphrase", "")
            passphrase_hint = raw.get("passphrase_hint", "")

            if lock_type in ("date", "combo"):
                if not unlock_date:
                    raise ValueError(f"{lock_type} 锁必须提供 unlock_date")
                if dt.date.fromisoformat(unlock_date) <= today:
                    raise ValueError(f"时光信箱解锁日期 {unlock_date} 必须晚于当前日期 {today.isoformat()}")
            if lock_type in ("event", "combo") and not unlock_event:
                raise ValueError(f"{lock_type} 锁必须提供 unlock_event（如：考上大学那天）")
            if lock_type in ("person", "combo") and not passphrase:
                raise ValueError(f"{lock_type} 锁必须提供 passphrase（身份暗号）")

            cap_seq = existing_cap_count + sum(1 for o in planned_ops if o["category"] == "time_capsule") + 1
            cap_id = f"CAP_{today.strftime('%Y%m%d')}_{cap_seq:03d}"
            title = raw.get("title", src_abs.stem)
            occasion = raw.get("unlock_occasion") or unlock_event or unlock_date or "未来开启"
            media_type = "video" if ext.lower() in (".mp4", ".mov", ".m4v") else ("photo" if ext.lower() in (".jpg", ".jpeg", ".png", ".heic") else "text")
            sealed_name = f"{today.isoformat()}_{sanitize_filename(title)}{ext}"
            dst = alloc_dst(ws / DIR_MAILBOX / DIR_SEALED / cap_id / sealed_name)
            pass_hash = hashlib.sha256(passphrase.encode("utf-8")).hexdigest() if passphrase else ""
            lock_desc = []
            if unlock_date:
                lock_desc.append(f"日期={unlock_date}")
            if unlock_event:
                lock_desc.append(f"事件={unlock_event}")
            if lock_type in ("person", "combo"):
                lock_desc.append(f"收信人={recipient}(需暗号)")
            long_term_tip = ""
            if unlock_date:
                wait_days = (dt.date.fromisoformat(unlock_date) - today).days
                if wait_days > 1825:
                    long_term_tip = (
                        f"【贴心硬件迁徙提示】此约定周期约 {round(wait_days / 365.25, 1)} 年（超过 5 年），"
                        "电子硬盘通常 3~8 年换代；本珍藏盒采用原生原件存储，日后更换 NAS 时整箱拷贝 04_Time_Mailbox_时光信箱 目录即可永久可读。"
                    )
            planned_ops.append({
                "index": idx,
                "category": "time_capsule",
                "src_relpath": src_rel,
                "dst_relpath": str(dst.relative_to(ws)),
                "sha256": sha,
                "write_index": True,
                "summary": (
                    f"存入时光信箱珍藏盒 [{cap_id}]《{title}》[{lock_type}锁: {' / '.join(lock_desc)}]"
                    + ("（含5年以上换机迁徙提示）" if long_term_tip else "")
                ),
                "payload": {
                    "id": cap_id,
                    "title": title,
                    "media_type": media_type,
                    "lock_type": lock_type,
                    "sealed_date": today.isoformat(),
                    "unlock_date": unlock_date,
                    "unlock_event": unlock_event,
                    "unlock_occasion": occasion,
                    "sender": sender,
                    "recipient": recipient,
                    "passphrase_sha256": pass_hash,
                    "passphrase_hint": passphrase_hint,
                    "long_term_hardware_tip": long_term_tip,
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


def _snapshot_targets(ws: Path, batch_id: str, plan_id: str) -> Path:
    snap_dir = ws / DIR_SYSTEM / "snapshots" / batch_id
    snap_dir.mkdir(parents=True, exist_ok=True)
    targets = [
        f"{DIR_SYSTEM}/index_cache.json",
        f"{DIR_SYSTEM}/pending_plan.json",
        f"{DIR_SYSTEM}/plans/{plan_id}.json",
        f"{DIR_HEALTH}/Health_Ledger.md",
        f"{DIR_HEALTH}/Health_Data.csv",
        f"{DIR_HEALTH}/Vaccine_Schedule.md",
        f"{DIR_MUSEUM}/Quotes_金句语录集.md",
        f"{DIR_TIMELINE}/Visual_Diary_拾光手记.md",
        f"{DIR_MAILBOX}/manifest.json",
        f"{DIR_SYSTEM}/health_records.json",
        f"{DIR_SYSTEM}/vaccines.json",
        f"{DIR_SYSTEM}/quotes.json",
        f"{DIR_SYSTEM}/media_index.json",
        f"{DIR_SYSTEM}/visual_diary.json",
        f"{DIR_SYSTEM}/video_assets.json",
        f"{DIR_SYSTEM}/tags.json",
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
        "## 历次体格发育测量与专项筛查记录\n",
        "| 检查日期 | 月龄 | 身高(cm) | 身高百分位 | 体重(kg) | 体重百分位 | 头围(cm) | BMI | 视力 | 血常规 | 口腔 | 备注 |",
        "| :--- | :--- | :---: | :--- | :---: | :--- | :---: | :---: | :--- | :--- | :--- | :--- |",
    ]
    for r in records_sorted:
        h_str = f"{r['height_cm']}" if r.get("height_cm") is not None else "-"
        hp_str = f"{r['height_band']} (约P{r['height_p']})" if r.get("height_band") else "-"
        w_str = f"{r['weight_kg']}" if r.get("weight_kg") is not None else "-"
        wp_str = f"{r['weight_band']} (约P{r['weight_p']})" if r.get("weight_band") else "-"
        hc_str = f"{r['head_circumference_cm']}" if r.get("head_circumference_cm") is not None else "-"
        bmi_str = f"{r['bmi']}" if r.get("bmi") is not None else "-"
        note_join = "；".join([x for x in [r.get("dev_notes", ""), r.get("notes", "")] if x])
        lines.append(
            f"| {r['check_date']} | {r['age_months']}月 | {h_str} | {hp_str} | {w_str} | {wp_str} | {hc_str} | {bmi_str} | {r.get('vision') or '-'} | {r.get('blood_routine') or '-'} | {r.get('dental') or '-'} | {note_join} |"
        )
    lines.append(f"\n> {MEDICAL_DISCLAIMER}\n")
    (ws / DIR_HEALTH / "Health_Ledger.md").write_text("\n".join(lines), encoding="utf-8")

    csv_path = ws / DIR_HEALTH / "Health_Data.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["check_date", "age_months", "height_cm", "height_percentile", "weight_kg", "weight_percentile", "head_cm", "bmi", "vision", "blood_routine", "dental", "dev_notes", "notes"])
        for r in records_sorted:
            writer.writerow([
                r["check_date"],
                r["age_months"],
                "" if r.get("height_cm") is None else r["height_cm"],
                "" if r.get("height_p") is None else r["height_p"],
                "" if r.get("weight_kg") is None else r["weight_kg"],
                "" if r.get("weight_p") is None else r["weight_p"],
                "" if r.get("head_circumference_cm") is None else r["head_circumference_cm"],
                "" if r.get("bmi") is None else r["bmi"],
                r.get("vision", ""),
                r.get("blood_routine", ""),
                r.get("dental", ""),
                r.get("dev_notes", ""),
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


def _rewrite_visual_diary_md(ws: Path, profile: dict[str, Any], entries: list[dict[str, Any]]) -> None:
    lines = [
        f"# {profile['baby_name']} 暖光拾光手记（6 维视觉日记与隐形文字）\n",
        "> 记录每一帧高光背后的神态、动作、穿着、道具、环境与同框陪伴线索。\n",
    ]
    for e in sorted(entries, key=lambda x: x["date"], reverse=True):
        lines.append(f"### {e['date']} · `{e['photo_relpath']}`\n")
        lines.append(f"- **拾光手记**：{e['note']}")
        dims = e.get("dimensions") or {}
        dim_parts = [f"{k}={v}" for k, v in dims.items() if v]
        if dim_parts:
            lines.append(f"- **6 维线索**：{' | '.join(dim_parts)}")
        if e.get("ocr_text"):
            lines.append(f"- **画面隐形文字（OCR）**：{e['ocr_text']}")
        lines.append("")
    (ws / DIR_TIMELINE / "Visual_Diary_拾光手记.md").write_text("\n".join(lines), encoding="utf-8")


def cmd_visual_diary(
    ws: Path,
    photo_path: str,
    rec_date: str,
    emotion: str = "",
    action: str = "",
    outfit: str = "",
    obj: str = "",
    environment: str = "",
    ocr_text: str = "",
    note: str = "",
) -> dict[str, Any]:
    profile = require_workspace(ws)
    p_obj = Path(photo_path)
    rel = str(p_obj.relative_to(ws)) if p_obj.is_absolute() and str(p_obj).startswith(str(ws)) else photo_path
    dims = {
        "情绪": emotion,
        "动作": action,
        "衣着季节": outfit,
        "手持物品": obj,
        "环境氛围": environment,
    }
    auto_note = note.strip() or " · ".join([v for v in [outfit, environment, action, emotion, f"拿着{obj}" if obj else ""] if v]) or "日常成长记录瞬间"
    store_path = ws / DIR_SYSTEM / "visual_diary.json"
    store = read_json(store_path, {"entries": []})
    entry = {
        "date": rec_date,
        "photo_relpath": rel,
        "note": auto_note,
        "ocr_text": ocr_text,
        "dimensions": dims,
    }
    store["entries"].append(entry)
    write_json(store_path, store)
    _rewrite_visual_diary_md(ws, profile, store["entries"])
    return {"status": "OK", "entry": entry, "diary_md": str(ws / DIR_TIMELINE / "Visual_Diary_拾光手记.md")}


def cmd_video_audit(ws: Path, as_of: str | None) -> dict[str, Any]:
    profile = require_workspace(ws)
    today = get_today(as_of)
    videos = read_json(ws / DIR_SYSTEM / "video_assets.json", {"videos": []}).get("videos", [])
    total_sec = sum(int(v.get("duration_sec", 0)) for v in videos)
    res_counts: dict[str, int] = {}
    tier_counts = {"fragment_short(<5s)": 0, "daily_highlight(5-120s)": 0, "documentary(>120s)": 0}
    storyboard = []
    for v in sorted(videos, key=lambda x: x["shot_date"]):
        r = v.get("resolution", "unknown")
        res_counts[r] = res_counts.get(r, 0) + 1
        t = v.get("tier", "daily_highlight(5-120s)")
        tier_counts[t] = tier_counts.get(t, 0) + 1
        if t != "fragment_short(<5s)":
            storyboard.append({
                "date": v["shot_date"],
                "scene": v["scene"],
                "duration_sec": v["duration_sec"],
                "resolution": r,
                "path": v["relpath"],
            })
    lines = [
        f"# {profile['baby_name']} 视频资产台账与剪辑分镜清单（{today.isoformat()}）\n",
        f"- **视频总数**：{len(videos)} 条 | **累计记录时长**：{total_sec} 秒（约 {round(total_sec / 60.0, 1)} 分钟）",
        f"- **分辨率分布**：{json.dumps(res_counts, ensure_ascii=False)}",
        f"- **时长分层**：{json.dumps(tier_counts, ensure_ascii=False)}\n",
        "## 推荐导入剪映分镜素材清单（已过滤 <5s 碎片候选）\n",
        "| 序号 | 拍摄日期 | 场景 | 分辨率 | 时长(s) | 路径 |",
        "| :---: | :--- | :--- | :---: | :---: | :--- |",
    ]
    for i, item in enumerate(storyboard, start=1):
        lines.append(f"| {i} | {item['date']} | {item['scene']} | {item['resolution']} | {item['duration_sec']} | `{item['path']}` |")
    if not storyboard:
        lines.append("| - | - | 暂无入选分镜视频 | - | - | - |")
    out_md = ws / DIR_TIMELINE / "Video_Assets_视频资产台账.md"
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {
        "video_count": len(videos),
        "total_duration_sec": total_sec,
        "resolution_distribution": res_counts,
        "tier_distribution": tier_counts,
        "storyboard_count": len(storyboard),
        "storyboard": storyboard,
        "ledger_md": str(out_md),
    }


def cmd_memory_checkup(ws: Path, year: str | None) -> dict[str, Any]:
    profile = require_workspace(ws)
    target_year = year or str(dt.date.today().year)
    items = read_json(ws / DIR_SYSTEM / "media_index.json", {"items": []}).get("items", [])
    monthly = {f"{target_year}-{m:02d}": 0 for m in range(1, 13)}
    companions_rank: dict[str, int] = {}
    cameras_rank: dict[str, int] = {}
    for it in items:
        d = it.get("date", "")
        if d.startswith(f"{target_year}-") and len(d) >= 7:
            ym = d[:7]
            if ym in monthly:
                monthly[ym] += 1
        for comp in it.get("companions") or []:
            companions_rank[comp] = companions_rank.get(comp, 0) + 1
        cam = it.get("camera_model")
        if cam:
            cameras_rank[cam] = cameras_rank.get(cam, 0) + 1
    missing_dir = ws / DIR_TIMELINE / DIR_MISSING_DATE
    undated = sorted([p.name for p in missing_dir.iterdir() if p.is_file()]) if missing_dir.exists() else []
    gap_months = [m for m, c in monthly.items() if c == 0]
    lines = [
        f"# {profile['baby_name']} {target_year} 年时光晴雨表与家庭陪伴图鉴\n",
        f"- **待寻日期照片（待确认拍摄日）**：{len(undated)} 份 {undated if undated else ''}",
        f"- **留白月份（温情补拍小提醒）**：{', '.join(gap_months) if gap_months else '全年 12 个月均有温暖记录'}\n",
        "## 一、12 个月影像记录密度晴雨表\n",
        "| 月份 | 记录数 | 密度条 |",
        "| :---: | :---: | :--- |",
    ]
    for ym, cnt in monthly.items():
        bar = "█" * min(cnt, 20) if cnt > 0 else "（留白）"
        lines.append(f"| {ym} | {cnt} | {bar} |")
    lines.extend(["", "## 二、家庭陪伴图鉴（同框频次统计）\n"])
    if companions_rank:
        for person, cnt in sorted(companions_rank.items(), key=lambda kv: kv[1], reverse=True):
            lines.append(f"- **{person}**：同框 `{cnt}` 次")
    else:
        lines.append("- 暂无已标注同框人员记录。")
    lines.extend(["", "## 三、镜头后的人（拍摄器材视角分布）\n"])
    if cameras_rank:
        for cam, cnt in sorted(cameras_rank.items(), key=lambda kv: kv[1], reverse=True):
            lines.append(f"- **{cam}**：定格 `{cnt}` 次")
    else:
        lines.append("- 暂无 EXIF 相机型号统计。")
    out_md = ws / DIR_TIMELINE / "Memory_Health_时光晴雨表.md"
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {
        "year": target_year,
        "monthly_density": monthly,
        "gap_months": gap_months,
        "undated_count": len(undated),
        "undated_files": undated,
        "companions_ranking": companions_rank,
        "camera_ranking": cameras_rank,
        "report_md": str(out_md),
    }


def cmd_tag(ws: Path, action: str, tag_name: str | None = None, color: str | None = None, path: str | None = None) -> dict[str, Any]:
    require_workspace(ws)
    tags_path = ws / DIR_SYSTEM / "tags.json"
    store = read_json(tags_path, {"palette": dict(DEFAULT_TAG_PALETTE), "bindings": {}})
    if action == "list":
        return {"palette": store["palette"], "bindings": store["bindings"]}
    if action == "add":
        if not tag_name:
            raise ValueError("tag add 必须提供 --tag。")
        if color:
            store["palette"][tag_name] = color
        elif tag_name not in store["palette"]:
            store["palette"][tag_name] = "#6366F1"
        if path:
            p_obj = Path(path)
            rel = str(p_obj.relative_to(ws)) if p_obj.is_absolute() and str(p_obj).startswith(str(ws)) else path
            existing = store["bindings"].get(rel, [])
            if tag_name not in existing:
                existing.append(tag_name)
            store["bindings"][rel] = existing
        write_json(tags_path, store)
        return {"status": "OK", "tag": tag_name, "color": store["palette"][tag_name], "bindings": store["bindings"]}
    if action == "filter":
        if not tag_name:
            raise ValueError("tag filter 必须提供 --tag。")
        matched = [p for p, tlist in store["bindings"].items() if tag_name in tlist]
        return {"tag": tag_name, "color": store["palette"].get(tag_name), "count": len(matched), "files": sorted(matched)}
    raise ValueError(f"不支持的 tag 动作：{action}")


def cmd_fix_timestamp(ws: Path, src_relpath: str, fixed_date: str, scene: str = "寻回时光瞬间", confirm: bool = False) -> dict[str, Any]:
    profile = require_workspace(ws)
    src_abs = ws / src_relpath
    if not src_abs.exists():
        raise FileNotFoundError(f"待修复文件不存在：{src_abs}")
    dt.date.fromisoformat(fixed_date)
    age_info = calc_age_months(profile["birth_date"], fixed_date)
    dst_name = f"{fixed_date}_{age_info['months_int']}月龄_{sanitize_filename(scene)}_{sanitize_filename(src_abs.stem)}{src_abs.suffix}"
    dst_abs = resolve_collision(ws / DIR_TIMELINE / age_info["bucket"] / age_info["month_dir"] / dst_name)
    if not confirm:
        return {
            "status": "AWAITING_CONFIRM",
            "src_relpath": src_relpath,
            "fixed_date": fixed_date,
            "planned_dst": str(dst_abs.relative_to(ws)),
            "message": "请家长核对建议日期后传入 --confirm 执行时间戳修复与归档。",
        }
    target_ts = dt.datetime.fromisoformat(f"{fixed_date}T12:00:00+08:00").timestamp()
    os.utime(src_abs, (target_ts, target_ts))
    dst_abs.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src_abs), str(dst_abs))
    actual_rel = str(dst_abs.relative_to(ws))
    media_path = ws / DIR_SYSTEM / "media_index.json"
    media_store = read_json(media_path, {"items": []})
    media_store["items"].append({
        "batch_id": "TIMESTAMP_RESCUE",
        "media_type": "photo",
        "date": fixed_date,
        "scene": scene,
        "location": "",
        "milestone": "",
        "camera_model": "",
        "companions": [],
        "relpath": actual_rel,
    })
    write_json(media_path, media_store)
    return {"status": "TIMESTAMP_FIXED", "fixed_date": fixed_date, "dst_relpath": actual_rel}


def cmd_monitor_pickup(
    ws: Path,
    src_relpath: str,
    camera_location: str,
    event_time: str,
    subject: str,
    summary: str,
    confirm: bool = False,
) -> dict[str, Any]:
    require_workspace(ws)
    src_abs = ws / src_relpath
    if not src_abs.exists():
        raise FileNotFoundError(f"监控高光文件不存在：{src_abs}")
    date_part = event_time[:10]
    dst_name = f"{date_part}_{sanitize_filename(camera_location)}_{sanitize_filename(subject)}_{sanitize_filename(src_abs.name)}"
    dst_abs = resolve_collision(ws / DIR_TIMELINE / DIR_SURVEILLANCE_PICKUP / dst_name)
    if not confirm:
        return {
            "status": "AWAITING_CONFIRM",
            "camera_location": camera_location,
            "event_time": event_time,
            "subject": subject,
            "planned_dst": str(dst_abs.relative_to(ws)),
            "message": "请家长确认选中暖心抓拍片段后传入 --confirm 无损复制留念（原始存储保持不变）。",
        }
    dst_abs.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src_abs, dst_abs)
    actual_rel = str(dst_abs.relative_to(ws))
    store_path = ws / DIR_SYSTEM / "monitor_pickups.json"
    store = read_json(store_path, {"pickups": []})
    rec = {
        "camera_location": camera_location,
        "event_time": event_time,
        "subject": subject,
        "summary": summary,
        "dst_relpath": actual_rel,
    }
    store["pickups"].append(rec)
    write_json(store_path, store)
    cmd_tag(ws, "add", tag_name="抓拍奇遇", path=actual_rel)
    return {"status": "PICKED_UP", "pickup": rec}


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

    # 防漂移校验（也校验旧版本已保存的计划）
    sources: set[Path] = set()
    for op in plan["operations"]:
        src_abs = ws / op["src_relpath"]
        if not src_abs.exists():
            raise FileNotFoundError(f"源文件在等待确认期间已移走或缺失：{src_abs}")
        source = src_abs.resolve()
        if source in sources:
            raise ValueError(f"计划中重复列出了源文件：{op['src_relpath']}")
        sources.add(source)
        cur_sha = compute_sha256(src_abs)
        if cur_sha != op["sha256"]:
            raise ValueError(f"源文件哈希发生变化（防漂移拦截）：{op['src_relpath']}")

    batch_id = f"BATCH_{dt.datetime.now().strftime('%Y%m%d_%H%M%S_%f')}"
    snapshot = _snapshot_targets(ws, batch_id, plan_id)

    committed_ops: list[dict[str, Any]] = []
    try:
        _apply_commit(ws, profile, plan, batch_id, as_of, committed_ops)
    except (Exception, KeyboardInterrupt):
        for op in reversed(committed_ops):
            source = Path(op["src_path"])
            destination = Path(op["dst_path"])
            if source.exists() or not destination.exists():
                raise RuntimeError(f"提交恢复遇到路径冲突，批次 {batch_id}，请检查 {destination}")
            shutil.move(str(destination), str(source))
        _restore_failed_commit(ws, snapshot)
        raise

    return {
        "status": "COMMITTED",
        "batch_id": batch_id,
        "plan_id": plan_id,
        "moved_count": len(committed_ops),
        "snapshot_dir": f"{DIR_SYSTEM}/snapshots/{batch_id}",
    }


def _restore_failed_commit(ws: Path, snapshot: Path) -> None:
    manifest = read_json(snapshot / "snapshot_manifest.json", {"files": []})
    for item in manifest["files"]:
        path = ws / item["relpath"]
        if item["existed"]:
            backup = snapshot / item["backup_name"]
            if not path.exists() or path.read_bytes() != backup.read_bytes():
                shutil.copy2(backup, path)
        elif path.exists():
            saved = snapshot / item["relpath"].replace("/", "__")
            shutil.move(str(path), str(saved))


def _apply_commit(
    ws: Path, profile: dict[str, Any], plan: dict[str, Any], batch_id: str,
    as_of: str | None, committed_ops: list[dict[str, Any]],
) -> None:
    plan_id = plan["plan_id"]
    plan_path = ws / DIR_SYSTEM / "pending_plan.json"
    cache_path = ws / DIR_SYSTEM / "index_cache.json"
    cache = read_json(cache_path, {"files": {}})
    health_store = read_json(ws / DIR_SYSTEM / "health_records.json", {"records": []})
    vac_store = read_json(ws / DIR_SYSTEM / "vaccines.json", {"records": []})
    quotes_store = read_json(ws / DIR_SYSTEM / "quotes.json", {"quotes": []})
    media_store = read_json(ws / DIR_SYSTEM / "media_index.json", {"items": []})
    video_store = read_json(ws / DIR_SYSTEM / "video_assets.json", {"videos": []})
    tags_store = read_json(ws / DIR_SYSTEM / "tags.json", {"palette": DEFAULT_TAG_PALETTE, "bindings": {}})
    diary_store = read_json(ws / DIR_SYSTEM / "visual_diary.json", {"entries": []})
    mailbox_path = ws / DIR_MAILBOX / "manifest.json"
    mailbox_store = read_json(mailbox_path, {"capsules": []})

    health_dirty = False
    vac_dirty = False
    quotes_dirty = False
    media_dirty = False
    video_dirty = False
    tags_dirty = False
    diary_dirty = False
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
                "bmi": p.get("bmi"),
                "vision": p.get("vision", ""),
                "blood_routine": p.get("blood_routine", ""),
                "dental": p.get("dental", ""),
                "dev_notes": p.get("dev_notes", ""),
                "notes": p.get("notes", ""),
                "raw_report_relpath": actual_dst_rel,
            })
        elif cat == "vaccine":
            vac_dirty = True
            vac_store["records"].append({
                "batch_id": batch_id,
                "raw_report_relpath": actual_dst_rel,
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
        elif cat == "photo":
            media_dirty = True
            media_store["items"].append({
                "batch_id": batch_id,
                "media_type": "photo",
                "date": p["taken_date"],
                "scene": p.get("scene", ""),
                "location": p.get("location", ""),
                "milestone": p.get("milestone", ""),
                "camera_model": p.get("camera_model", ""),
                "companions": p.get("companions", []),
                "relpath": actual_dst_rel,
            })
            if p.get("tags"):
                tags_dirty = True
                tags_store["bindings"][actual_dst_rel] = sorted(set(tags_store["bindings"].get(actual_dst_rel, []) + list(p["tags"])))
            if p.get("visual_note"):
                diary_dirty = True
                diary_store["entries"].append({
                    "batch_id": batch_id,
                    "date": p["taken_date"],
                    "photo_relpath": actual_dst_rel,
                    "note": p["visual_note"],
                    "ocr_text": "",
                    "dimensions": {},
                })
        elif cat == "video":
            media_dirty = True
            video_dirty = True
            media_store["items"].append({
                "batch_id": batch_id,
                "media_type": "video",
                "date": p["shot_date"],
                "scene": p.get("scene", ""),
                "location": p.get("location", ""),
                "camera_model": p.get("camera_model", ""),
                "companions": p.get("companions", []),
                "relpath": actual_dst_rel,
            })
            dur = int(p.get("duration_sec", 0))
            tier = "fragment_short(<5s)" if 0 < dur < 5 else ("documentary(>120s)" if dur > 120 else "daily_highlight(5-120s)")
            video_store["videos"].append({
                "batch_id": batch_id,
                "shot_date": p["shot_date"],
                "scene": p.get("scene", ""),
                "duration_sec": dur,
                "resolution": p.get("resolution", "1920x1080"),
                "tier": tier,
                "size_bytes": p.get("size_bytes", 0),
                "camera_model": p.get("camera_model", ""),
                "relpath": actual_dst_rel,
            })
            if p.get("tags"):
                tags_dirty = True
                tags_store["bindings"][actual_dst_rel] = sorted(set(tags_store["bindings"].get(actual_dst_rel, []) + list(p["tags"])))
        elif cat == "time_capsule":
            mailbox_dirty = True
            mailbox_store["capsules"].append({
                "id": p["id"],
                "title": p["title"],
                "media_type": p.get("media_type", "text"),
                "lock_type": p.get("lock_type", "date"),
                "file_path": f"{DIR_MAILBOX}/{p['public_filename']}",
                "sealed_vault_path": actual_dst_rel,
                "sealed_date": p["sealed_date"],
                "unlock_date": p.get("unlock_date"),
                "unlock_event": p.get("unlock_event", ""),
                "unlock_occasion": p["unlock_occasion"],
                "sender": p.get("sender", "爸爸妈妈"),
                "recipient": p.get("recipient", profile["baby_name"]),
                "passphrase_sha256": p.get("passphrase_sha256", ""),
                "passphrase_hint": p.get("passphrase_hint", ""),
                "long_term_hardware_tip": p.get("long_term_hardware_tip", ""),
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
    if media_dirty:
        write_json(ws / DIR_SYSTEM / "media_index.json", media_store)
    if video_dirty:
        write_json(ws / DIR_SYSTEM / "video_assets.json", video_store)
    if tags_dirty:
        write_json(ws / DIR_SYSTEM / "tags.json", tags_store)
    if diary_dirty:
        write_json(ws / DIR_SYSTEM / "visual_diary.json", diary_store)
        _rewrite_visual_diary_md(ws, profile, diary_store["entries"])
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


def cmd_rollback(ws: Path, batch_id: str | None) -> dict[str, Any]:
    profile = require_workspace(ws)
    batches = get_audit_batches(ws)
    committed = [b for b in batches if b.get("status") == "COMMITTED"]
    if not committed:
        raise ValueError("当前没有可回滚的已提交批次。")
    target = committed[-1] if not batch_id else next((b for b in committed if b["batch_id"] == batch_id), None)
    if not target:
        raise ValueError(f"未找到状态为 COMMITTED 的批次：{batch_id}")

    t_bid = target["batch_id"]
    restored_ops: list[dict[str, Any]] = []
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
        restored_ops.append(op)

    restored_paths = {op["dst_relpath"] for op in restored_ops}
    ledgers_restored = _rollback_ledgers(ws, profile, target, restored_paths)

    cache_path = ws / DIR_SYSTEM / "index_cache.json"
    cache = read_json(cache_path, {"files": {}})
    removed_hashes = [
        key for key, meta in cache["files"].items()
        if meta.get("batch_id") == t_bid and meta.get("dst_relpath") in restored_paths
    ]
    if removed_hashes:
        for key in removed_hashes:
            del cache["files"][key]
        write_json(cache_path, cache)

    rb_entry = {
        "event": "ROLLBACK",
        "batch_id": f"RB_{t_bid}",
        "target_batch_id": t_bid,
        "timestamp": now_iso(),
        "status": "ROLLED_BACK",
        "restored_count": len(restored_ops),
        "conflicts": conflicts,
    }
    with (ws / DIR_SYSTEM / "operation_audit.log").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rb_entry, ensure_ascii=False) + "\n")

    return {
        "status": "ROLLED_BACK" if not conflicts else "ROLLED_BACK_WITH_CONFLICTS",
        "target_batch_id": t_bid,
        "restored_count": len(restored_ops),
        "restored_files": [op["src_relpath"] for op in restored_ops],
        "ledgers_restored": ledgers_restored,
        "removed_hash_count": len(removed_hashes),
        "conflicts": conflicts,
    }


def _rollback_ledgers(
    ws: Path, profile: dict[str, Any], batch: dict[str, Any], restored_paths: set[str],
) -> int:
    batch_id = batch["batch_id"]
    specs = [
        (f"{DIR_SYSTEM}/health_records.json", "records", "raw_report_relpath", _rewrite_health_files),
        (f"{DIR_SYSTEM}/vaccines.json", "records", "raw_report_relpath", _rewrite_vaccine_md),
        (f"{DIR_SYSTEM}/quotes.json", "quotes", "audio_relpath", _rewrite_quotes_md),
        (f"{DIR_SYSTEM}/media_index.json", "items", "relpath", None),
        (f"{DIR_SYSTEM}/video_assets.json", "videos", "relpath", None),
        (f"{DIR_SYSTEM}/visual_diary.json", "entries", "photo_relpath", _rewrite_visual_diary_md),
        (f"{DIR_MAILBOX}/manifest.json", "capsules", "sealed_vault_path", None),
    ]
    system = ws / DIR_SYSTEM
    plan = read_json(system / "plans" / f"{batch['plan_id']}.json", {})
    plan_ops = plan.get("operations", [])
    snapshot = system / "snapshots" / batch_id
    old_tags = read_json(snapshot / f"{DIR_SYSTEM}__tags.json", {}).get("bindings", {})
    legacy_diary = []
    added_tags = {}
    for operation, planned in zip(batch["operations"], plan_ops):
        relpath = operation["dst_relpath"]
        if relpath not in restored_paths:
            continue
        payload = planned.get("payload", {})
        if payload.get("tags"):
            added_tags[relpath] = set(payload["tags"]) - set(old_tags.get(relpath, []))
        if payload.get("visual_note"):
            legacy_diary.append({
                "date": payload["taken_date"], "photo_relpath": relpath,
                "note": payload["visual_note"], "ocr_text": "", "dimensions": {},
            })

    vaccine_paths = iter(
        op["dst_relpath"] for op in batch["operations"] if op["category"] == "vaccine"
    )
    changed = 0
    for relpath, key, path_key, rewrite in specs:
        path = ws / relpath
        store = read_json(path, {key: []})
        remaining = []
        for row in store[key]:
            if row.get("batch_id") == batch_id:
                row_path = row.get(path_key)
                if rewrite is _rewrite_vaccine_md:
                    # Older vaccine records were appended in operation order without a path.
                    vaccine_path = next(vaccine_paths, None)
                    row_path = row_path or vaccine_path
                if row_path in restored_paths:
                    continue
            if rewrite is _rewrite_visual_diary_md and row in legacy_diary:
                legacy_diary.remove(row)
                continue
            remaining.append(row)
        if remaining != store[key]:
            store[key] = remaining
            write_json(path, store)
            if rewrite:
                rewrite(ws, profile, remaining)
            changed += 1

    tags_path = system / "tags.json"
    tags = read_json(tags_path, {"palette": DEFAULT_TAG_PALETTE, "bindings": {}})
    bindings = tags["bindings"]
    tags_changed = False
    for relpath, added in added_tags.items():
        previous = bindings.get(relpath, [])
        remaining = [tag for tag in previous if tag not in added]
        if remaining != previous:
            if remaining:
                bindings[relpath] = remaining
            else:
                bindings.pop(relpath)
            tags_changed = True
    if tags_changed:
        write_json(tags_path, tags)
        changed += 1
    return changed


def cmd_health_event(
    ws: Path,
    event_date: str,
    symptom: str,
    medication: str,
    dosage: str = "",
    allergy_reaction: str = "",
    note: str = "",
) -> dict[str, Any]:
    require_workspace(ws)
    store_path = ws / DIR_SYSTEM / "medical_events.json"
    store = read_json(store_path, {"events": []})
    entry = {
        "event_date": event_date,
        "symptom": symptom,
        "medication": medication,
        "dosage": dosage,
        "allergy_reaction": allergy_reaction,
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
        f"# 宝宝安心健康小卡（体检与看诊速查摘要） —— {profile['baby_name']}",
        "",
        f"- **基本信息**：{'男' if profile['gender']=='male' else '女'} | 出生日期 `{profile['birth_date']}` | 当前年龄 `{age_info['label']}` | 生成日期 `{today.isoformat()}`",
        f"- **已知过敏情况**：{'、'.join(profile.get('allergies') or ['暂未发现'])}",
        "",
        "## 近半年体格发育与专项筛查记录",
    ]
    if recent_h:
        lines.append("| 日期 | 月龄 | 身高(cm) | 体重(kg) | BMI | 视力 | 血常规 | 口腔 | 备注 |")
        lines.append("| :--- | :---: | :---: | :---: | :---: | :--- | :--- | :--- | :--- |")
        for r in recent_h[:5]:
            lines.append(
                f"| {r['check_date']} | {r['age_months']}月 | {r.get('height_cm','-')} | {r.get('weight_kg','-')} | {r.get('bmi','-')} | {r.get('vision') or '-'} | {r.get('blood_routine') or '-'} | {r.get('dental') or '-'} | {r.get('notes','')} |"
            )
    else:
        lines.append("- 近 6 个月暂无体检台账记录。")

    lines.append("")
    lines.append("## 最近 3 次成长健康随记 / 用药剂量与过敏反应记录")
    if recent_e:
        for e in recent_e:
            dos = f"（剂量：{e['dosage']}）" if e.get("dosage") else ""
            alg = f" | 过敏反应：{e['allergy_reaction']}" if e.get("allergy_reaction") else ""
            lines.append(f"- `{e['event_date']}` | 体征与表现：{e['symptom']} | 用药与照护：{e['medication']}{dos}{alg} | 备注：{e.get('note','')}")
    else:
        lines.append("- 暂无特别健康随记与用药记录。")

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


def cmd_compare_anniversary(ws: Path, mm_dd: str | None = None, location: str | None = None) -> dict[str, Any]:
    if not mm_dd and not location:
        raise ValueError("compare-anniversary 必须至少指定 --mm-dd 或 --location 之一。")
    profile = require_workspace(ws)
    timeline = ws / DIR_TIMELINE
    health = read_json(ws / DIR_SYSTEM / "health_records.json", {"records": []}).get("records", [])
    matches = []
    date_pat = re.compile(r"^(\d{4}-\d{2}-\d{2})_")
    for p in sorted(timeline.rglob("*")):
        if not p.is_file() or DIR_MISSING_DATE in p.parts:
            continue
        m = date_pat.match(p.name)
        if not m:
            continue
        date_str = m.group(1)
        if mm_dd and date_str[5:] != mm_dd:
            continue
        if location and location not in p.name:
            continue
        yr = int(date_str[:4])
        age_info = calc_age_months(profile["birth_date"], date_str)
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
    crit = " · ".join([x for x in [f"每年 {mm_dd}" if mm_dd else "", f"地点：{location}" if location else ""] if x])
    return {
        "baby_name": profile["baby_name"],
        "mm_dd": mm_dd,
        "location": location,
        "matched_years": len(matches),
        "timeline": matches,
        "report_title": f"《岁岁年年：跨时空对比画册清单（{crit}）》",
    }


def cmd_quote_add(ws: Path, rec_date: str, transcript: str, context: str = "") -> dict[str, Any]:
    profile = require_workspace(ws)
    age_info = calc_age_months(profile["birth_date"], rec_date)
    store_path = ws / DIR_SYSTEM / "quotes.json"
    quotes_store = read_json(store_path, {"quotes": []})
    entry = {
        "batch_id": "MANUAL_TEXT",
        "recorded_date": rec_date,
        "age_label": age_info["label"],
        "transcript": transcript.strip(),
        "context": context,
        "audio_relpath": "口述/文字直录（无音频原件）",
    }
    quotes_store["quotes"].append(entry)
    write_json(store_path, quotes_store)
    _rewrite_quotes_md(ws, profile, quotes_store["quotes"])
    return {"status": "OK", "quote": entry, "quotes_md": str(ws / DIR_MUSEUM / "Quotes_金句语录集.md")}


def cmd_art_exhibition(ws: Path) -> dict[str, Any]:
    profile = require_workspace(ws)
    art_dir = ws / DIR_MUSEUM / DIR_ARTWORKS
    cert_dir = ws / DIR_MUSEUM / DIR_CERTS
    arts = sorted([p for p in art_dir.iterdir() if p.is_file()]) if art_dir.exists() else []
    certs = sorted([p for p in cert_dir.iterdir() if p.is_file()]) if cert_dir.exists() else []

    lines = [
        f"# {profile['baby_name']} 个人艺术成长展（数字展品索引）",
        "",
        "> 全部展品均无损保留原始拍摄图像，按创作日期与月龄编目。",
        "",
        f"## 一、涂鸦与手工作品（{len(arts)} 件）",
    ]
    for p in arts:
        lines.append(f"- `{p.name}` · 路径：`{p.relative_to(ws)}`")
    if not arts:
        lines.append("- 暂无涂鸦或手工展品。")
    lines.append("")
    lines.append(f"## 二、荣誉奖状与证书（{len(certs)} 件）")
    for p in certs:
        lines.append(f"- `{p.name}` · 路径：`{p.relative_to(ws)}`")
    if not certs:
        lines.append("- 暂无奖状或证书。")

    out_path = ws / DIR_MUSEUM / "Art_Exhibition_个人艺术成长展.md"
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"exhibition_path": str(out_path), "artworks_count": len(arts), "certificates_count": len(certs)}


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
                candidates.append({"date": m.group(1), "scene": m.group(3), "path": str(p), "caption": f"{m.group(1)} · {m.group(3)}"})
    selected = sorted(candidates, key=lambda x: x["date"], reverse=True)[:9]
    if len(selected) < 5:
        all_photos = []
        for p in sorted(timeline.rglob("*")):
            if p.is_file() and DIR_MISSING_DATE not in p.parts:
                m2 = date_pat.match(p.name)
                if m2:
                    all_photos.append({"date": m2.group(1), "scene": m2.group(3), "path": str(p), "caption": f"{m2.group(1)} · {m2.group(3)}"})
        selected = sorted(all_photos, key=lambda x: x["date"], reverse=True)[:9]

    age_info = calc_age_months(profile["birth_date"], today.isoformat())
    health_recs = sorted(
        read_json(ws / DIR_SYSTEM / "health_records.json", {"records": []}).get("records", []),
        key=lambda r: r["check_date"],
    )
    latest_h = health_recs[-1] if health_recs else None
    prev_h = health_recs[-2] if len(health_recs) >= 2 else None
    health_summary = "暂无最近体检记录"
    height_snippet = ""
    if latest_h:
        h_part = f"身高 {latest_h['height_cm']}cm" if latest_h.get("height_cm") is not None else ""
        w_part = f"体重 {latest_h['weight_kg']}kg" if latest_h.get("weight_kg") is not None else ""
        dh = round(latest_h["height_cm"] - prev_h["height_cm"], 1) if (prev_h and latest_h.get("height_cm") and prev_h.get("height_cm")) else None
        dh_str = f"（较上次 {dh:+.1f}cm）" if dh is not None else ""
        health_summary = f"{latest_h['check_date']} 记录：{h_part}{dh_str} {w_part}".strip()
        if latest_h.get("height_cm") is not None:
            height_snippet = f"，最新身高 {latest_h['height_cm']}cm"

    quotes = sorted(
        read_json(ws / DIR_SYSTEM / "quotes.json", {"quotes": []}).get("quotes", []),
        key=lambda q: q["recorded_date"],
        reverse=True,
    )
    top_quotes = [q["transcript"] for q in quotes[:2]]
    vac_info = cmd_vaccine_next(ws, today.isoformat())
    next_vac = (vac_info.get("next_upcoming") or vac_info.get("next_recommended") or [None])[0]
    vac_str = f"{next_vac['name']} {next_vac['dose']}（预计 {next_vac['estimated_date']}）" if next_vac else "近期暂无待安排免疫规划疫苗"

    scenes_txt = "、".join(dict.fromkeys(x["scene"] for x in selected)) or "日常点滴"
    quote_snippet = f" 最近金句：「{top_quotes[0]}」" if top_quotes else ""
    short_msg = (
        f"爷爷奶奶外公外婆好！{profile['baby_name']}现在 {age_info['label']}{height_snippet}。"
        f"本周记录了「{scenes_txt}」等 {len(selected)} 张精彩瞬间！{quote_snippet}"
    )
    full_lines = [
        f"# {profile['baby_name']} 每周成长简报（{today.isoformat()}）",
        "",
        f"1. **本周头条与月龄**：宝贝目前 `{age_info['label']}`，本周高光关键词：{scenes_txt}。",
        f"2. **体格与疫苗动态**：{health_summary}；下一针免疫规划参考：{vac_str}。",
        f"3. **本周童言金句**：{' / '.join(top_quotes) if top_quotes else '本周暂无新增金句'}。",
        f"4. **精选高光照片（{len(selected)} 张）**：",
    ]
    for item in selected:
        full_lines.append(f"   - `{item['caption']}` -> `{item['path']}`")
    full_lines.extend(["", "5. **微信群直接转发文案**：", f"> {short_msg}"])

    return {
        "baby_name": profile["baby_name"],
        "selected_count": len(selected),
        "selected_photos": selected,
        "latest_health_summary": health_summary,
        "top_quotes": top_quotes,
        "next_vaccine": vac_str,
        "family_message": short_msg,
        "family_message_short": short_msg,
        "family_message_full": "\n".join(full_lines),
    }


def _describe_capsule_lock(c: dict[str, Any], today: dt.date) -> tuple[bool, str]:
    lock_type = c.get("lock_type", "date")
    reasons = []
    udate_str = c.get("unlock_date")
    if lock_type in ("date", "combo") and udate_str:
        udate = dt.date.fromisoformat(udate_str)
        if today < udate:
            reasons.append(f"距解锁日期 {udate_str} 还有 {(udate - today).days} 天")
    if lock_type in ("event", "combo"):
        reasons.append(f"需触发事件：{c.get('unlock_event', '未指定事件')}")
    if lock_type in ("person", "combo"):
        reasons.append(f"限收信人「{c.get('recipient', '')}」凭暗号开启")
    can_auto_due = lock_type == "date" and bool(udate_str) and today >= dt.date.fromisoformat(udate_str)
    return can_auto_due, "；".join(reasons) or "等待确认开启"


def cmd_mailbox(
    ws: Path,
    action: str,
    query: str | None,
    cap_id: str | None,
    confirm: bool,
    as_of: str | None,
    event_confirmed: bool = False,
    recipient: str | None = None,
    passphrase: str | None = None,
) -> dict[str, Any]:
    require_workspace(ws)
    today = get_today(as_of)
    manifest_path = ws / DIR_MAILBOX / "manifest.json"
    manifest = read_json(manifest_path, {"capsules": []})
    capsules = manifest.get("capsules", [])

    if action == "check":
        due = check_mailbox_unlocks(ws, today)
        locked = [c for c in capsules if c["status"] == "LOCKED"]
        return {"as_of": today.isoformat(), "due_count": len(due), "due_capsules": due, "total_locked": len(locked)}

    if action == "list":
        listing = []
        for c in capsules:
            _, lock_note = _describe_capsule_lock(c, today)
            listing.append({
                "id": c["id"],
                "title": c["title"],
                "media_type": c.get("media_type", "text"),
                "lock_type": c.get("lock_type", "date"),
                "sender": c.get("sender", "爸爸妈妈"),
                "recipient": c.get("recipient", ""),
                "status": c["status"],
                "unlock_rule": lock_note,
                "content_masked": c["status"] == "LOCKED",
            })
        return {"as_of": today.isoformat(), "total": len(listing), "capsules": listing}

    if action == "search":
        q = (query or "").strip().lower()
        results = []
        for c in capsules:
            hay = f"{c['title']} {c.get('unlock_occasion','')} {c.get('unlock_date') or ''} {c.get('unlock_event','')} {c.get('recipient','')}".lower()
            if not q or q in hay:
                can_auto_due, lock_note = _describe_capsule_lock(c, today)
                if c["status"] == "LOCKED":
                    days_left = (dt.date.fromisoformat(c["unlock_date"]) - today).days if c.get("unlock_date") else None
                    results.append({
                        "id": c["id"],
                        "title": c["title"],
                        "lock_type": c.get("lock_type", "date"),
                        "status": "LOCKED",
                        "unlock_date": c.get("unlock_date"),
                        "unlock_event": c.get("unlock_event", ""),
                        "recipient": c.get("recipient", ""),
                        "days_remaining": days_left,
                        "ready_to_open": can_auto_due,
                        "content_masked": True,
                        "message": f"时光珍藏盒《{c['title']}》[{c.get('lock_type','date')}锁] 静候开启中（{lock_note}），开启前严格保密正文。",
                    })
                else:
                    pub_path = ws / c["file_path"]
                    vault_path = ws / c["sealed_vault_path"]
                    target = pub_path if pub_path.exists() else vault_path
                    results.append({
                        "id": c["id"],
                        "title": c["title"],
                        "lock_type": c.get("lock_type", "date"),
                        "status": c["status"],
                        "unlock_date": c.get("unlock_date"),
                        "content_masked": False,
                        "ready_to_open": False,
                        "preview": target.read_text(encoding="utf-8", errors="ignore")[:200] if target.exists() else "",
                    })
        return {"query": query, "as_of": today.isoformat(), "results": results}

    if action == "open":
        cap = next((c for c in capsules if c["id"] == cap_id), None)
        if not cap:
            raise FileNotFoundError(f"未找到时光信箱胶囊：{cap_id}")
        ltype = cap.get("lock_type", "date")
        udate_str = cap.get("unlock_date")
        if ltype in ("date", "combo") and udate_str:
            udate = dt.date.fromisoformat(udate_str)
            if today < udate:
                days_left = (udate - today).days
                raise PermissionError(
                    f"【严守日期约定】信件《{cap['title']}》约定于 {udate_str} 开启，距今仍有 {days_left} 天，暂不提前展示。"
                )
        if ltype in ("event", "combo") and not event_confirmed:
            raise PermissionError(
                f"【严守事件约定】信件《{cap['title']}》绑定重要契机「{cap.get('unlock_event','')}」，请传入 --event-confirmed 确认契机已到来。"
            )
        if ltype in ("person", "combo"):
            expected_rec = cap.get("recipient", "")
            if recipient != expected_rec:
                raise PermissionError(
                    f"【严守人物约定】本信件仅限收信人「{expected_rec}」开启，当前核验人「{recipient or '未提供'}」不匹配。"
                )
            p_hash = hashlib.sha256((passphrase or "").encode("utf-8")).hexdigest()
            if p_hash != cap.get("passphrase_sha256", ""):
                raise PermissionError(
                    f"【严守暗号约定】身份暗号校验未通过（提示：{cap.get('passphrase_hint') or '无提示'}）。"
                )
        if not confirm:
            return {"status": "AWAITING_CONFIRM", "capsule": cap, "message": f"信件《{cap['title']}》已满足开启约定，请传入 --confirm 确认开启。"}
        pub_abs = ws / cap["file_path"]
        if cap["status"] == "UNLOCKED":
            if not pub_abs.is_file():
                raise FileNotFoundError(f"已开启信件的公开文件缺失：{pub_abs}")
        else:
            vault_abs = ws / cap["sealed_vault_path"]
            if not vault_abs.is_file():
                raise FileNotFoundError(f"信件原件缺失：{vault_abs}")
            pub_abs = resolve_collision(pub_abs)
            pub_abs.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(vault_abs), str(pub_abs))
            cap["file_path"] = str(pub_abs.relative_to(ws))
            cap["status"] = "UNLOCKED"
            cap["unlocked_at"] = today.isoformat()
            write_json(manifest_path, manifest)
        content = pub_abs.read_text(encoding="utf-8", errors="ignore") if cap.get("media_type", "text") == "text" else f"[媒体文件已移至明面目录：{pub_abs}]"
        return {
            "status": "UNLOCKED",
            "capsule": cap,
            "file_path": str(pub_abs),
            "content": content,
            "next_action_suggestion": "这封时光信件已经开启啦！要不要趁着此刻的心情，给明年今日的宝宝再存一封新信？（也可唤醒客厅成长放映厅放一首宝宝喜爱的歌）",
        }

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
    p_he.add_argument("--dosage", default="")
    p_he.add_argument("--allergy-reaction", default="")
    p_he.add_argument("--note", default="")

    p_mc = sub.add_parser("medical-card", help="生成宝宝安心健康小卡（体检与看诊速查摘要）")
    p_mc.add_argument("--as-of", default=None)

    p_vn = sub.add_parser("vaccine-next", help="计算下一针免疫规划疫苗与倒计时")
    p_vn.add_argument("--as-of", default=None)

    p_ca = sub.add_parser("compare-anniversary", help="生成历年同日或同地跨时空对比画册")
    p_ca.add_argument("--mm-dd", default=None, help="例如 11-28")
    p_ca.add_argument("--location", default=None, help="按地点筛选，例如 公园")

    p_qa = sub.add_parser("quote-add", help="纯文字直录宝宝童言金句")
    p_qa.add_argument("--date", required=True)
    p_qa.add_argument("--transcript", required=True)
    p_qa.add_argument("--context", default="")

    sub.add_parser("art-exhibition", help="生成《个人艺术成长展》数字索引清单")

    p_wd = sub.add_parser("weekly-digest", help="策展长辈友好型每周成长简报")
    p_wd.add_argument("--days", type=int, default=7)
    p_wd.add_argument("--as-of", default=None)

    p_mb = sub.add_parser("mailbox", help="时光信箱管理（日期锁/事件锁/人物锁）")
    p_mb.add_argument("action", choices=["check", "list", "search", "open"])
    p_mb.add_argument("--query", default=None)
    p_mb.add_argument("--id", default=None, dest="cap_id")
    p_mb.add_argument("--confirm", action="store_true")
    p_mb.add_argument("--event-confirmed", action="store_true")
    p_mb.add_argument("--recipient", default=None)
    p_mb.add_argument("--passphrase", default=None)
    p_mb.add_argument("--as-of", default=None)

    p_vd = sub.add_parser("visual-diary", help="记录照片 6 维暖光拾光手记与隐形 OCR 文字")
    p_vd.add_argument("--photo-path", required=True)
    p_vd.add_argument("--date", required=True)
    p_vd.add_argument("--emotion", default="")
    p_vd.add_argument("--action", default="")
    p_vd.add_argument("--outfit", default="")
    p_vd.add_argument("--object", default="")
    p_vd.add_argument("--environment", default="")
    p_vd.add_argument("--ocr-text", default="")
    p_vd.add_argument("--note", default="")

    p_va = sub.add_parser("video-audit", help="视频资产深潜体检与剪映分镜素材清单")
    p_va.add_argument("--as-of", default=None)

    p_mk = sub.add_parser("memory-checkup", help="12个月时光晴雨表、陪伴图鉴与镜头后的人")
    p_mk.add_argument("--year", default=None)

    p_tg = sub.add_parser("tag", help="6 色原生底片标签管理（add/list/filter）")
    p_tg.add_argument("action", choices=["add", "list", "filter"])
    p_tg.add_argument("--tag", default=None)
    p_tg.add_argument("--color", default=None)
    p_tg.add_argument("--path", default=None)

    p_ft = sub.add_parser("fix-timestamp", help="审批修复微信待寻日期照片拍摄时间戳")
    p_ft.add_argument("--src-relpath", required=True)
    p_ft.add_argument("--date", required=True)
    p_ft.add_argument("--scene", default="寻回时光瞬间")
    p_ft.add_argument("--confirm", action="store_true")

    p_mp = sub.add_parser("monitor-pickup", help="家长授权复制家用镜头暖心抓拍片段")
    p_mp.add_argument("--src-relpath", required=True)
    p_mp.add_argument("--camera-location", required=True)
    p_mp.add_argument("--event-time", required=True)
    p_mp.add_argument("--subject", required=True)
    p_mp.add_argument("--summary", required=True)
    p_mp.add_argument("--confirm", action="store_true")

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
            res = cmd_health_event(ws, args.date, args.symptom, args.medication, args.dosage, args.allergy_reaction, args.note)
        elif args.cmd == "medical-card":
            res = cmd_medical_card(ws, args.as_of)
        elif args.cmd == "vaccine-next":
            res = cmd_vaccine_next(ws, args.as_of)
        elif args.cmd == "compare-anniversary":
            res = cmd_compare_anniversary(ws, args.mm_dd, args.location)
        elif args.cmd == "quote-add":
            res = cmd_quote_add(ws, args.date, args.transcript, args.context)
        elif args.cmd == "art-exhibition":
            res = cmd_art_exhibition(ws)
        elif args.cmd == "weekly-digest":
            res = cmd_weekly_digest(ws, args.days, args.as_of)
        elif args.cmd == "mailbox":
            res = cmd_mailbox(
                ws, args.action, args.query, args.cap_id, args.confirm, args.as_of,
                args.event_confirmed, args.recipient, args.passphrase,
            )
        elif args.cmd == "visual-diary":
            res = cmd_visual_diary(
                ws, args.photo_path, args.date, args.emotion, args.action, args.outfit,
                args.object, args.environment, args.ocr_text, args.note,
            )
        elif args.cmd == "video-audit":
            res = cmd_video_audit(ws, args.as_of)
        elif args.cmd == "memory-checkup":
            res = cmd_memory_checkup(ws, args.year)
        elif args.cmd == "tag":
            res = cmd_tag(ws, args.action, args.tag, args.color, args.path)
        elif args.cmd == "fix-timestamp":
            res = cmd_fix_timestamp(ws, args.src_relpath, args.date, args.scene, args.confirm)
        elif args.cmd == "monitor-pickup":
            res = cmd_monitor_pickup(
                ws, args.src_relpath, args.camera_location, args.event_time,
                args.subject, args.summary, args.confirm,
            )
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
