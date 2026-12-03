#!/usr/bin/env python3
"""生成《成长底片（GrowthFilm）》决赛仿真测试数据集（含真实 JPEG EXIF 字节流）。"""

from __future__ import annotations

import json
import struct
from pathlib import Path


def build_jpeg_with_exif(exif_datetime: str | None = None, seed: bytes = b"DEMO") -> bytes:
    """构造带或不带标准 TIFF ExifIFD DateTimeOriginal 的合法极简 JPEG 字节流。"""
    soi = b"\xff\xd8"
    eoi = b"\xff\xd9"
    # 极简量化表与帧头占位数据（带唯一 seed 保证 SHA256 不同）
    comment = b"\xff\xfe" + struct.pack(">H", len(seed) + 2) + seed
    if not exif_datetime:
        return soi + comment + eoi

    dt_bytes = exif_datetime.encode("ascii") + b"\x00"  # 20 bytes: "YYYY:MM:DD HH:MM:SS\0"
    # 使用小端 TIFF ('II', 42, ifd0_offset=8)
    # IFD0: 1 entry (tag 0x8769 ExifOffset, type=4 LONG, count=1, val=26) -> size = 2 + 12 + 4 = 18 -> 8+18=26
    ifd0 = struct.pack("<H", 1) + struct.pack("<HHII", 0x8769, 4, 1, 26) + struct.pack("<I", 0)
    # ExifIFD at offset 26: 1 entry (tag 0x9003 DateTimeOriginal, type=2 ASCII, count=20, val=26+18=44)
    exif_ifd = struct.pack("<H", 1) + struct.pack("<HHII", 0x9003, 2, len(dt_bytes), 44) + struct.pack("<I", 0)
    tiff = b"II" + struct.pack("<HI", 42, 8) + ifd0 + exif_ifd + dt_bytes
    app1_payload = b"Exif\x00\x00" + tiff
    app1 = b"\xff\xe1" + struct.pack(">H", len(app1_payload) + 2) + app1_payload
    return soi + app1 + comment + eoi


def populate_sandbox(ws: Path) -> Path:
    inbox = ws / "00_Inbox_待显影"
    inbox.mkdir(parents=True, exist_ok=True)

    # 1. 历年同日生日照（带真实 EXIF）
    (inbox / "IMG_20251128_周岁抓周.jpg").write_bytes(build_jpeg_with_exif("2025:11:28 11:30:00", b"BIRTHDAY_1Y"))
    (inbox / "IMG_20261128_两岁吹蜡烛.jpg").write_bytes(build_jpeg_with_exif("2026:11:28 18:45:00", b"BIRTHDAY_2Y"))

    # 2. 近 7 天高光日常照（5 张，用于长辈成长周报 TC-05）
    recent_dates = [
        ("IMG_20261126_公园滑步车.jpg", "2026:11:26 10:15:00", "公园第一次骑滑步车"),
        ("IMG_20261127_绘本共读.jpg", "2026:11:27 20:05:00", "睡前认读动物绘本"),
        ("IMG_20261129_堆高高积木.jpg", "2026:11:29 15:20:00", "搭出五层彩色积木塔"),
        ("IMG_20261130_自己用勺吃饭.jpg", "2026:11:30 12:10:00", "独立用勺吃光一碗面"),
        ("IMG_20261201_秋日银杏大道.jpg", "2026:12:01 16:00:00", "踩银杏落叶开心大笑"),
    ]
    for fname, exif_ts, tag in recent_dates:
        (inbox / fname).write_bytes(build_jpeg_with_exif(exif_ts, tag.encode("utf-8")))

    # 3. 缺失 EXIF 的微信转存照片（测试 [时间待确认]）
    (inbox / "wx_camera_no_exif.jpg").write_bytes(build_jpeg_with_exif(None, b"NO_EXIF_WX"))

    # 4. 模糊抓拍与日常截图暂存（测试零删除铁律 TC-08）
    (inbox / "blur_dark_pocket_shot.jpg").write_bytes(build_jpeg_with_exif(None, b"ALL_BLACK_BLURRY"))
    (inbox / "screenshot_takeout_order.png").write_bytes(b"\x89PNG\r\n\x1a\nFAKE_TAKEOUT_ORDER")

    # 5. 18 月龄与 24 月龄儿保体检单 + 疫苗本（测试 TC-02）
    (inbox / "体检单_18月龄_20260528.jpg").write_bytes(build_jpeg_with_exif("2026:05:28 09:20:00", b"CHECKUP_18M"))
    (inbox / "体检单_24月龄_20261128.jpg").write_bytes(build_jpeg_with_exif("2026:11:28 09:40:00", b"CHECKUP_24M"))
    (inbox / "疫苗接种单_18月龄.jpg").write_bytes(build_jpeg_with_exif("2026:05:28 10:15:00", b"VACCINE_18M"))

    # 6. 童言金句录音、手绘涂鸦与奖状（测试 TC-06）
    (inbox / "童言录音_星星掉进牛奶里.m4a").write_bytes(b"FAKE_M4A_AUDIO_STARS_IN_MILK")
    (inbox / "涂鸦_恐龙坐火车.jpg").write_bytes(build_jpeg_with_exif("2026:11:20 17:00:00", b"ARTWORK_DINO"))
    (inbox / "奖状_早教小画家.jpg").write_bytes(build_jpeg_with_exif("2026:11:25 14:30:00", b"CERT_PAINTER"))

    # 7. 时光信箱信件（测试 TC-07：含“明年三岁今日”现实周期与十八岁成人礼珍藏）
    (inbox / "写给十八岁小满的信.md").write_text(
        "# 亲爱的小满\n\n今天是你两岁生日，爸爸妈妈把你第一声叫妈妈和吹蜡烛的样子都存进了 NAS 暖光拾光屋。"
        "等你十八岁拆开这封信时，愿你永远好奇、健康、自由。\n",
        encoding="utf-8",
    )

    # 8. 输出配套模拟 Uliya 多模态识别结构化清单
    items = [
        {"src_relpath": "00_Inbox_待显影/体检单_18月龄_20260528.jpg", "category": "health_report", "check_date": "2026-05-28", "height_cm": 83.3, "weight_kg": 11.4, "head_circumference_cm": 48.5, "notes": "18月龄儿保发育良好"},
        {"src_relpath": "00_Inbox_待显影/体检单_24月龄_20261128.jpg", "category": "health_report", "check_date": "2026-11-28", "height_cm": 88.5, "weight_kg": 12.8, "head_circumference_cm": 49.8, "notes": "24月龄视力筛查正常"},
        {"src_relpath": "00_Inbox_待显影/疫苗接种单_18月龄.jpg", "category": "vaccine", "vaccinated_date": "2026-05-28", "vaccine_name": "百白破疫苗", "dose": "第4剂", "next_date": "2026-11-28", "notes": "左臂三角肌接种"},
        {"src_relpath": "00_Inbox_待显影/IMG_20251128_周岁抓周.jpg", "category": "photo", "scene": "周岁抓周"},
        {"src_relpath": "00_Inbox_待显影/IMG_20261128_两岁吹蜡烛.jpg", "category": "photo", "scene": "两岁吹蜡烛"},
        {"src_relpath": "00_Inbox_待显影/IMG_20261126_公园滑步车.jpg", "category": "photo", "scene": "公园骑滑步车"},
        {"src_relpath": "00_Inbox_待显影/IMG_20261127_绘本共读.jpg", "category": "photo", "scene": "睡前绘本共读"},
        {"src_relpath": "00_Inbox_待显影/IMG_20261129_堆高高积木.jpg", "category": "photo", "scene": "搭积木塔"},
        {"src_relpath": "00_Inbox_待显影/IMG_20261130_自己用勺吃饭.jpg", "category": "photo", "scene": "自主吃饭"},
        {"src_relpath": "00_Inbox_待显影/IMG_20261201_秋日银杏大道.jpg", "category": "photo", "scene": "银杏叶秋游"},
        {"src_relpath": "00_Inbox_待显影/wx_camera_no_exif.jpg", "category": "photo", "scene": "微信转存照"},
        {"src_relpath": "00_Inbox_待显影/blur_dark_pocket_shot.jpg", "category": "waste", "reason": "口袋误触模糊抓拍"},
        {"src_relpath": "00_Inbox_待显影/screenshot_takeout_order.png", "category": "waste", "reason": "外卖订单日常截图"},
        {"src_relpath": "00_Inbox_待显影/童言录音_星星掉进牛奶里.m4a", "category": "quote_audio", "recorded_date": "2026-11-22", "transcript": "爸爸你看，月亮和星星掉进我的热牛奶里游水啦！", "context": "晚间喝奶时望着窗外说"},
        {"src_relpath": "00_Inbox_待显影/涂鸦_恐龙坐火车.jpg", "category": "artwork", "created_date": "2026-11-20", "title": "绿色小恐龙坐火车"},
        {"src_relpath": "00_Inbox_待显影/奖状_早教小画家.jpg", "category": "certificate", "created_date": "2026-11-25", "title": "早教中心创意小画家奖状"},
        {"src_relpath": "00_Inbox_待显影/写给十八岁小满的信.md", "category": "time_capsule", "title": "写给十八岁小满的信", "unlock_date": "2042-11-28", "unlock_occasion": "十八岁成人礼"},
    ]
    items_path = ws / "demo_uliya_items.json"
    items_path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    return items_path


if __name__ == "__main__":
    root = Path(__file__).resolve().parent / "sandbox_workspace"
    items_file = populate_sandbox(root)
    print(f"已在 {root} 生成完整仿真数据集，识别清单：{items_file}")
