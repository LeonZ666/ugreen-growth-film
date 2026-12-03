#!/usr/bin/env python3
"""《成长底片（GrowthFilm）》四幕全流程演练脚本（对应决赛 3 分钟 Demo）。"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "local_simulator" / "growthfilm_cli.py"
SANDBOX_WS = Path(__file__).resolve().parent / "sandbox_workspace"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from generate_demo_data import populate_sandbox


def run_cli(args: list[str], expect_json: bool = True) -> dict | str:
    cmd = [sys.executable, "-B", str(CLI), "--workspace", str(SANDBOX_WS)]
    if expect_json:
        cmd.append("--json")
    cmd.extend(args)
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return json.loads(proc.stdout) if expect_json else proc.stdout


def main() -> None:
    if SANDBOX_WS.exists():
        shutil.rmtree(SANDBOX_WS)

    print("========== 第一幕：初始化宝宝档案与扫描收件箱 ==========")
    init_res = run_cli(["init", "--baby-name", "小满", "--gender", "male", "--birth-date", "2024-11-28", "--allergies", "暂未发现"])
    print(f"初始化完成：{init_res['workspace']} | 宝宝：{init_res['profile']['baby_name']}")
    items_path = populate_sandbox(SANDBOX_WS)
    scan_res = run_cli(["scan"])
    print(f"收件箱扫描完成：共发现 {scan_res['scanned_count']} 个原始文件。")

    print("\n========== 第二幕：Dry-Run 显影预览与确认执行 ==========")
    preview_txt = run_cli(["plan", "--items-file", str(items_path)], expect_json=False)
    print(preview_txt)
    plan_obj = json.loads((SANDBOX_WS / ".skill_system" / "pending_plan.json").read_text(encoding="utf-8"))
    commit_res = run_cli(["commit", "--plan-id", plan_obj["plan_id"], "--confirm", "--as-of", "2026-12-03"])
    print(f"阶段 B 提交成功：Batch_ID = {commit_res['batch_id']} | 移动归档 {commit_res['moved_count']} 个文件")

    print("\n========== 第三幕：跨年对比 · 安心健康小卡 · 长辈周报 · 时光信箱 ==========")
    ann = run_cli(["compare-anniversary", "--mm-dd", "11-28"])
    print(f"{ann['report_title']} 匹配 {ann['matched_years']} 个年份：")
    for row in ann["timeline"]:
        h = row["nearest_health"] or {}
        print(f"  - {row['date']} ({row['age_label']}) | 身高 {h.get('height_cm','-')}cm | 照片：{Path(row['photo_path']).name}")

    run_cli(["health-event", "--date", "2026-11-30", "--symptom", "低烧 38.2℃", "--medication", "温水物理降温，多饮水", "--note", "次日恢复正常"])
    card = run_cli(["medical-card", "--as-of", "2026-12-03"])
    print(f"已生成宝宝安心健康小卡：{card['card_path']}")

    digest = run_cli(["weekly-digest", "--days", "7", "--as-of", "2026-12-03"])
    print(f"长辈成长周报精选 {digest['selected_count']} 张照片：\n  文案：{digest['family_message']}")

    vac = run_cli(["vaccine-next", "--as-of", "2026-12-03"])
    next_v = vac["next_upcoming"][0]
    print(f"下一针免疫规划参考：{next_v['name']} {next_v['dose']}（预计 {next_v['estimated_date']}，{next_v['status']}）")

    mb_masked = run_cli(["mailbox", "search", "--query", "成人礼", "--as-of", "2026-12-03"])
    print(f"未到期检索时光信箱：{mb_masked['results'][0]['message']}")
    status_2042 = run_cli(["status", "--as-of", "2042-11-28"])
    print(f"模拟 2042-11-28 唤醒提醒：{len(status_2042['unlock_alerts'])} 封到期待开启！")
    opened = run_cli(["mailbox", "open", "--id", status_2042["unlock_alerts"][0]["id"], "--confirm", "--as-of", "2042-11-28"])
    print(f"仪式感开启成功：{opened['file_path']}")

    print("\n========== 第四幕：新批次整理与 Batch_ID 100% 一键回滚演示 ==========")
    from generate_demo_data import build_jpeg_with_exif
    inbox = SANDBOX_WS / "00_Inbox_待显影"
    (inbox / "extra_photo_rb.jpg").write_bytes(build_jpeg_with_exif("2026:12:02 10:00:00", b"EXTRA_RB"))
    rb_plan_items = [{"src_relpath": "00_Inbox_待显影/extra_photo_rb.jpg", "category": "photo", "scene": "冬日晒太阳"}]
    rb_items_file = SANDBOX_WS / "rb_items.json"
    rb_items_file.write_text(json.dumps(rb_plan_items, ensure_ascii=False), encoding="utf-8")
    run_cli(["plan", "--items-file", str(rb_items_file)], expect_json=False)
    rb_plan_obj = json.loads((SANDBOX_WS / ".skill_system" / "pending_plan.json").read_text(encoding="utf-8"))
    rb_commit = run_cli(["commit", "--plan-id", rb_plan_obj["plan_id"], "--confirm", "--as-of", "2026-12-03"])
    print(f"演示提交新批次：{rb_commit['batch_id']}（归档 {rb_commit['moved_count']} 个文件）")
    rb_res = run_cli(["rollback"])
    print(f"回滚结果：{rb_res['status']} | 还原 {rb_res['restored_count']} 个文件回收件箱 | 恢复台账 {rb_res['ledgers_restored']} 份 | 冲突 {len(rb_res['conflicts'])} 个")


if __name__ == "__main__":
    main()
