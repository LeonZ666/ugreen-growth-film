#!/usr/bin/env python3
"""《成长底片（GrowthFilm）》分步按回车暂停实录脚本（专为左屏终端 + 右屏访达录屏设计）。"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "local_simulator" / "growthfilm_cli.py"
SANDBOX_WS = Path(__file__).resolve().parent / "sandbox_workspace"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from generate_demo_data import build_jpeg_with_exif, populate_sandbox

CYAN = "\033[96m"
GREEN = "\033[92m"
YELLOW = "\033[93m"
BOLD = "\033[1m"
RESET = "\033[0m"


def pause(tip: str, auto: bool) -> None:
    print(f"\n{YELLOW}👉 [录屏提示] {tip}{RESET}")
    if not auto:
        input(f"{BOLD}按回车键（Enter）继续下一步...{RESET}")


def run_cli(args: list[str], expect_json: bool = True) -> dict | str:
    cmd = [sys.executable, "-B", str(CLI), "--workspace", str(SANDBOX_WS)]
    if expect_json:
        cmd.append("--json")
    cmd.extend(args)
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return json.loads(proc.stdout) if expect_json else proc.stdout


def header(title: str) -> None:
    print(f"\n{CYAN}{BOLD}{'=' * 64}\n  {title}\n{'=' * 64}{RESET}")


def main() -> None:
    parser = argparse.ArgumentParser(description="分步按回车暂停的本地沙箱实录脚本")
    parser.add_argument("--auto", action="store_true", help="非交互模式自动跑完（用于冒烟测试）")
    args = parser.parse_args()

    if SANDBOX_WS.exists():
        shutil.rmtree(SANDBOX_WS)

    print(f"{GREEN}{BOLD}【开发期本地离线仿真验证 · 真实文件树与合规测试】{RESET}")
    print("说明：当前为初赛无 NAS 真机阶段，使用包外 Python 零依赖仿真器模拟本地执行效果；")
    print(f"右屏请打开 macOS 访达目录：{SANDBOX_WS}")

    pause("准备开始第 1 步：运行 14 项自动化验收测试（含 v2.0 影像深潜用例）", args.auto)
    header("第 1 步：全量自动化验收与官方合规审计（tests/test_growthfilm.py）")
    subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", str(ROOT / "tests"), "-v"], check=True)

    pause("第 2 步：初始化宝宝档案并往收件箱投放 17 个混合素材 + 2 条 4K 视频", args.auto)
    header("第 2 步：初始化目录树并投递混合照片/视频/体检/录音素材至 00_Inbox_待显影/")
    init_res = run_cli(["init", "--baby-name", "小满", "--gender", "male", "--birth-date", "2024-11-28", "--allergies", "暂未发现"])
    items_path = populate_sandbox(SANDBOX_WS)
    inbox_dir = SANDBOX_WS / "00_Inbox_待显影"
    (inbox_dir / "park_bike_4k.mp4").write_bytes(b"DEMO_4K_VIDEO_48S")
    (inbox_dir / "bday_party_4k.mp4").write_bytes(b"DEMO_4K_BDAY_150S")
    raw_items = json.loads(items_path.read_text(encoding="utf-8"))
    raw_items.extend([
        {
            "src_relpath": "00_Inbox_待显影/park_bike_4k.mp4",
            "category": "video",
            "shot_date": "2026-11-20",
            "scene": "公园平衡车4K",
            "duration_sec": 48,
            "resolution": "3840x2160",
            "camera_model": "Sony A7M4",
            "companions": ["爸爸", "小满"],
            "tags": ["4K珍藏原片", "人生首次"],
        },
        {
            "src_relpath": "00_Inbox_待显影/bday_party_4k.mp4",
            "category": "video",
            "shot_date": "2026-11-28",
            "scene": "两岁生日蜡烛纪录",
            "duration_sec": 150,
            "resolution": "3840x2160",
            "camera_model": "iPhone 15 Pro",
            "companions": ["爸爸", "妈妈", "爷爷", "奶奶"],
            "tags": ["年度精选", "4K珍藏原片"],
        },
    ])
    items_path.write_text(json.dumps(raw_items, ensure_ascii=False, indent=2), encoding="utf-8")
    scan_res = run_cli(["scan"])
    print(f"宝宝档案已建档：{init_res['profile']['baby_name']}（出生日期 {init_res['profile']['birth_date']}）")
    print(f"收件箱扫描完成：共发现 {scan_res['scanned_count']} 个待处理文件（含 4K 成长视频）。")

    pause("可在右屏访达展示 00_Inbox_待显影/ 里杂乱的 17 个文件，随后按回车执行阶段 A 预览", args.auto)
    header("第 3 步：阶段 A（Dry-Run）输出《成长底片显影预览清单》—— 文件系统零变动")
    print(run_cli(["plan", "--items-file", str(items_path)], expect_json=False))

    pause("右屏文件此时仍保持原位零变动！按回车执行阶段 B 确认提交", args.auto)
    header("第 4 步：阶段 B 显式确认提交（commit --confirm），17 个文件瞬间归位")
    plan_obj = json.loads((SANDBOX_WS / ".skill_system" / "pending_plan.json").read_text(encoding="utf-8"))
    commit_res = run_cli(["commit", "--plan-id", plan_obj["plan_id"], "--confirm", "--as-of", "2026-12-03"])
    print(f"{GREEN}提交成功：Batch_ID = {commit_res['batch_id']} | 已归档并隔离 {commit_res['moved_count']} 个文件{RESET}")

    pause("可在右屏访达展开 01_Health / 02_Timeline / 03_Museum / 04_Time_Mailbox 查看成果，按回车继续", args.auto)
    header("第 5 步：跨年对比 · 宝宝安心健康小卡 · 长辈周报 · 疫苗预告 · 时光信箱")
    ann = run_cli(["compare-anniversary", "--mm-dd", "11-28"])
    print(f"1) {ann['report_title']} 匹配 {ann['matched_years']} 个年份：")
    for row in ann["timeline"]:
        h = row["nearest_health"] or {}
        print(f"   - {row['date']} ({row['age_label']}) | 身高 {h.get('height_cm','-')}cm | {Path(row['photo_path']).name}")

    run_cli(["health-event", "--date", "2026-11-30", "--symptom", "低烧 38.2℃", "--medication", "温水物理降温，多饮水", "--note", "次日恢复正常"])
    card = run_cli(["medical-card", "--as-of", "2026-12-03"])
    print(f"2) 已生成 1 页以内宝宝安心健康小卡：{Path(card['card_path']).name}")

    digest = run_cli(["weekly-digest", "--days", "7", "--as-of", "2026-12-03"])
    print(f"3) 长辈成长周报（精选 {digest['selected_count']} 张）：{digest['family_message']}")

    vac = run_cli(["vaccine-next", "--as-of", "2026-12-03"])
    nv = vac["next_upcoming"][0]
    print(f"4) 免疫规划下一针参考：{nv['name']} {nv['dose']}（预计 {nv['estimated_date']}，{nv['status']}）")

    mb_masked = run_cli(["mailbox", "search", "--query", "成人礼", "--as-of", "2026-12-03"])
    print(f"5) 未到期检索时光信箱：{mb_masked['results'][0]['message']}")
    st_2042 = run_cli(["status", "--as-of", "2042-11-28"])
    opened = run_cli(["mailbox", "open", "--id", st_2042["unlock_alerts"][0]["id"], "--confirm", "--as-of", "2042-11-28"])
    print(f"6) 模拟到达约定开启日：{Path(opened['file_path']).name} | {opened['next_action_suggestion']}")

    va = run_cli(["video-audit", "--as-of", "2026-12-03"])
    print(f"7) 视频深潜与剪映分镜：{va['video_count']} 条视频（总计 {va['total_duration_sec']}s），已生成 {Path(va['ledger_md']).name}")
    mc = run_cli(["memory-checkup", "--year", "2026"])
    print(f"8) 时光晴雨表与陪伴图鉴：留白月份 {len(mc['gap_months'])} 个，待寻日期照片 {mc['undated_count']} 份，同框榜 {mc['companions_ranking']}")
    t_res = run_cli(["tag", "filter", "--tag", "4K珍藏原片"])
    print(f"9) 彩色标签跨目录筛选 [4K珍藏原片]：命中 {t_res['count']} 个原片素材")

    pause("第 6 步：演示新批次归档后立即执行 Batch_ID 一键回滚（0 冲突还原）", args.auto)
    header("第 6 步：新批次归档与 Batch_ID 逆序一键回滚")
    inbox = SANDBOX_WS / "00_Inbox_待显影"
    (inbox / "extra_photo_rb.jpg").write_bytes(build_jpeg_with_exif("2026:12:02 10:00:00", b"EXTRA_RB"))
    rb_items_file = SANDBOX_WS / "rb_items.json"
    rb_items_file.write_text(json.dumps([{"src_relpath": "00_Inbox_待显影/extra_photo_rb.jpg", "category": "photo", "scene": "冬日晒太阳"}], ensure_ascii=False), encoding="utf-8")
    run_cli(["plan", "--items-file", str(rb_items_file)], expect_json=False)
    rb_plan_obj = json.loads((SANDBOX_WS / ".skill_system" / "pending_plan.json").read_text(encoding="utf-8"))
    rb_commit = run_cli(["commit", "--plan-id", rb_plan_obj["plan_id"], "--confirm", "--as-of", "2026-12-03"])
    print(f"提交演示批次：{rb_commit['batch_id']}（文件已移入 02_Timeline_多模态成长编年史）")
    rb_res = run_cli(["rollback"])
    print(f"{GREEN}回滚结果：{rb_res['status']} | 还原 {rb_res['restored_count']} 个文件回 00_Inbox_待显影/ | 恢复台账 {rb_res['ledgers_restored']} 份 | 冲突 {len(rb_res['conflicts'])} 个{RESET}")
    print("\n✅ 全部六步实录演示完毕！")


if __name__ == "__main__":
    main()
