#!/usr/bin/env python3
"""《成长底片（GrowthFilm）》TC-01~TC-10 全量自动化验收测试与工程合规审计。"""

from __future__ import annotations

import ast
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = ROOT / "growth-film"
CLI = ROOT / "local_simulator" / "growthfilm_cli.py"

sys.path.insert(0, str(ROOT / "demo_sandbox"))
from generate_demo_data import build_jpeg_with_exif, populate_sandbox


class GrowthFilmTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name) / "GrowthFilm"

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def cli(self, *args: str, ws: Path | None = None, expect_ok: bool = True) -> dict:
        target_ws = ws or self.ws
        cmd = [sys.executable, "-B", str(CLI), "--workspace", str(target_ws), "--json", *args]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if expect_ok:
            self.assertEqual(proc.returncode, 0, f"CLI failed: {proc.stderr}")
            return json.loads(proc.stdout)
        self.assertNotEqual(proc.returncode, 0, "Expected CLI error but exited 0")
        return json.loads(proc.stderr)

    def _init_default(self, ws: Path | None = None) -> dict:
        return self.cli(
            "init", "--baby-name", "小满", "--gender", "male", "--birth-date", "2024-11-28", "--allergies", "鸡蛋清轻度过敏",
            ws=ws,
        )

    def test_tc01_init_and_multi_child_isolation(self) -> None:
        """TC-01：工作区初始化、目录树完整性与多孩空间物理隔离。"""
        res = self._init_default()
        self.assertEqual(res["status"], "OK")
        for sub in [
            "00_Inbox_待显影/_待人工整理暂存/重复文件",
            "00_Inbox_待显影/_待人工整理暂存/模糊抓拍暂存",
            "01_Health_发育健康追踪器/Raw_Reports",
            "02_Timeline_多模态成长编年史/02_1至3岁_幼儿期",
            "02_Timeline_多模态成长编年史/Surveillance_客厅暖心抓拍",
            "02_Timeline_多模态成长编年史/_待补全日期照片",
            "03_Museum_语录作品博物馆/Artworks_涂鸦与手工",
            "04_Time_Mailbox_时光信箱/.sealed_vault",
            ".skill_system/snapshots",
        ]:
            self.assertTrue((self.ws / sub).is_dir(), f"缺少目录: {sub}")

        profile = json.loads((self.ws / ".skill_system" / "profile.json").read_text(encoding="utf-8"))
        self.assertEqual(profile["baby_name"], "小满")

        ws2 = Path(self.tmp.name) / "GrowthFilm_二宝"
        self.cli("init", "--baby-name", "糖豆", "--gender", "female", "--birth-date", "2026-05-01", ws=ws2)
        p2 = json.loads((ws2 / ".skill_system" / "profile.json").read_text(encoding="utf-8"))
        self.assertEqual(p2["baby_name"], "糖豆")
        self.assertNotEqual(profile["birth_date"], p2["birth_date"])

    def test_tc02_health_ocr_growth_curve_and_dry_run(self) -> None:
        """TC-02：18/24 月龄体检单解析、WS/T 423-2022 百分位插值、增量比对与 Dry-Run 隔离。"""
        self._init_default()
        inbox = self.ws / "00_Inbox_待显影"
        (inbox / "r18.jpg").write_bytes(build_jpeg_with_exif("2026:05:28 09:00:00", b"R18"))
        (inbox / "r24.jpg").write_bytes(build_jpeg_with_exif("2026:11:28 09:00:00", b"R24"))
        items = [
            {"src_relpath": "00_Inbox_待显影/r18.jpg", "category": "health_report", "check_date": "2026-05-28", "height_cm": 83.3, "weight_kg": 11.4, "head_circumference_cm": 48.5},
            {"src_relpath": "00_Inbox_待显影/r24.jpg", "category": "health_report", "check_date": "2026-11-28", "height_cm": 88.5, "weight_kg": 12.8, "head_circumference_cm": 49.8},
        ]
        items_file = self.ws / "items.json"
        items_file.write_text(json.dumps(items), encoding="utf-8")

        plan = self.cli("plan", "--items-file", str(items_file), "--as-of", "2026-12-03")
        # 阶段 A 文件系统零变动
        self.assertTrue((inbox / "r18.jpg").exists())
        self.assertTrue((inbox / "r24.jpg").exists())
        op24 = plan["operations"][1]["payload"]
        self.assertAlmostEqual(op24["delta_height_cm"], 5.2, places=1)
        self.assertEqual(op24["height_eval"]["approx_percentile"], 50)

        # 未传 --confirm 拒绝提交
        self.cli("commit", "--plan-id", plan["plan_id"], expect_ok=False)

        commit = self.cli("commit", "--plan-id", plan["plan_id"], "--confirm", "--as-of", "2026-12-03")
        self.assertEqual(commit["status"], "COMMITTED")
        self.assertFalse((inbox / "r18.jpg").exists())
        ledger = (self.ws / "01_Health_发育健康追踪器" / "Health_Ledger.md").read_text(encoding="utf-8")
        self.assertIn("88.5", ledger)
        csv_text = (self.ws / "01_Health_发育健康追踪器" / "Health_Data.csv").read_text(encoding="utf-8")
        self.assertIn("2026-11-28,24.0,88.5", csv_text)
        vac = self.cli("vaccine-next", "--as-of", "2026-12-03")
        self.assertEqual(vac["next_upcoming"][0]["recommended_months"], 36)
        self.assertIn("流脑", vac["next_upcoming"][0]["name"])

    def test_tc03_medical_summary_card(self) -> None:
        """TC-03：宝宝安心健康小卡含近半年体征、最近 3 次随记/用药及过敏情况。"""
        self._init_default()
        self.cli("health-event", "--date", "2026-11-20", "--symptom", "偶发咳嗽", "--medication", "生理盐水雾化", "--note", "观察3日好转")
        self.cli("health-event", "--date", "2026-11-30", "--symptom", "发热 38.5℃", "--medication", "温水擦浴", "--note", "次日退热")
        card = self.cli("medical-card", "--as-of", "2026-12-03")
        content = Path(card["card_path"]).read_text(encoding="utf-8")
        self.assertIn("鸡蛋清轻度过敏", content)
        self.assertIn("发热 38.5℃", content)
        self.assertIn("生理盐水雾化", content)
        self.assertIn("不构成任何医疗诊断", content)

    def test_tc04_tc05_anniversary_missing_exif_and_weekly_digest(self) -> None:
        """TC-04 & TC-05：真实 EXIF 跨年同日对比、缺失 EXIF 保护及长辈成长周报。"""
        self._init_default()
        items_path = populate_sandbox(self.ws)
        plan = self.cli("plan", "--items-file", str(items_path), "--as-of", "2026-12-03")
        self.cli("commit", "--plan-id", plan["plan_id"], "--confirm", "--as-of", "2026-12-03")

        # 验证缺失 EXIF 照片进入 _待补全日期照片/
        missing_dir = self.ws / "02_Timeline_多模态成长编年史" / "_待补全日期照片"
        self.assertTrue((missing_dir / "wx_camera_no_exif.jpg").exists())

        # TC-04 历年 11-28 同日对比
        ann = self.cli("compare-anniversary", "--mm-dd", "11-28")
        self.assertEqual(ann["matched_years"], 2)
        self.assertEqual(ann["timeline"][0]["date"], "2025-11-28")
        self.assertEqual(ann["timeline"][1]["date"], "2026-11-28")
        self.assertEqual(ann["timeline"][1]["nearest_health"]["height_cm"], 88.5)

        # TC-05 长辈周报（5~9 张照片）
        digest = self.cli("weekly-digest", "--days", "7", "--as-of", "2026-12-03")
        self.assertGreaterEqual(digest["selected_count"], 5)
        self.assertLessEqual(digest["selected_count"], 9)
        self.assertIn("爷爷奶奶", digest["family_message"])

    def test_tc06_museum_quotes_and_artworks(self) -> None:
        """TC-06：童言转写倒序入集与涂鸦/奖状归档。"""
        self._init_default()
        items_path = populate_sandbox(self.ws)
        plan = self.cli("plan", "--items-file", str(items_path), "--as-of", "2026-12-03")
        self.cli("commit", "--plan-id", plan["plan_id"], "--confirm", "--as-of", "2026-12-03")

        quotes = (self.ws / "03_Museum_语录作品博物馆" / "Quotes_金句语录集.md").read_text(encoding="utf-8")
        self.assertIn("月亮和星星掉进我的热牛奶里游水啦", quotes)
        artworks = list((self.ws / "03_Museum_语录作品博物馆" / "Artworks_涂鸦与手工").iterdir())
        certs = list((self.ws / "03_Museum_语录作品博物馆" / "Certificates_奖状与证书").iterdir())
        self.assertEqual(len(artworks), 1)
        self.assertEqual(len(certs), 1)

    def test_tc07_time_mailbox_isolation_and_unlock(self) -> None:
        """TC-07：时光信箱时光珍藏盒严守开启约定不剧透正文，到期唤醒并移回明面目录。"""
        self._init_default()
        items_path = populate_sandbox(self.ws)
        plan = self.cli("plan", "--items-file", str(items_path), "--as-of", "2026-12-03")
        self.cli("commit", "--plan-id", plan["plan_id"], "--confirm", "--as-of", "2026-12-03")

        # 未到期搜索不泄露正文且拒绝开启
        res_2026 = self.cli("mailbox", "search", "--query", "成人礼", "--as-of", "2026-12-03")
        self.assertTrue(res_2026["results"][0]["content_masked"])
        self.assertNotIn("第一声叫妈妈", json.dumps(res_2026, ensure_ascii=False))
        cap_id = res_2026["results"][0]["id"]
        self.cli("mailbox", "open", "--id", cap_id, "--confirm", "--as-of", "2026-12-03", expect_ok=False)

        # 模拟到达 2042-11-28 到期唤醒与确认开启（同时验证超过5年自动携带硬件迁徙提示及拆信后岁岁写新信引导）
        manifest = json.loads((self.ws / "04_Time_Mailbox_时光信箱" / "manifest.json").read_text(encoding="utf-8"))
        self.assertIn("整箱拷贝", manifest["capsules"][0]["long_term_hardware_tip"])
        st_2042 = self.cli("status", "--as-of", "2042-11-28")
        self.assertEqual(len(st_2042["unlock_alerts"]), 1)
        opened = self.cli("mailbox", "open", "--id", cap_id, "--confirm", "--as-of", "2042-11-28")
        self.assertEqual(opened["status"], "UNLOCKED")
        self.assertIn("第一声叫妈妈", opened["content"])
        self.assertIn("明年今日", opened["next_action_suggestion"])
        self.assertTrue(Path(opened["file_path"]).exists())
        reopened = self.cli("mailbox", "open", "--id", cap_id, "--confirm", "--as-of", "2042-11-29")
        self.assertEqual(reopened["file_path"], opened["file_path"])
        self.assertEqual(reopened["content"], opened["content"])
        self.assertEqual(reopened["capsule"]["unlocked_at"], opened["capsule"]["unlocked_at"])

    def test_tc08_zero_deletion_waste_quarantine(self) -> None:
        """TC-08：零删除铁律——模糊抓拍与日常截图只移入待人工整理暂存区，绝不物理删除。"""
        self._init_default()
        items_path = populate_sandbox(self.ws)
        plan = self.cli("plan", "--items-file", str(items_path), "--as-of", "2026-12-03")
        self.cli("commit", "--plan-id", plan["plan_id"], "--confirm", "--as-of", "2026-12-03")

        waste_dir = self.ws / "00_Inbox_待显影" / "_待人工整理暂存" / "模糊抓拍暂存"
        self.assertTrue((waste_dir / "blur_dark_pocket_shot.jpg").exists())
        self.assertTrue((waste_dir / "screenshot_takeout_order.png").exists())

    def test_tc09_rollback_and_conflict_protection(self) -> None:
        """TC-09：Batch_ID 100% 还原原路径、恢复台账快照、清理哈希索引，及人工篡改冲突保护。"""
        self._init_default()
        inbox = self.ws / "00_Inbox_待显影"
        (inbox / "r18.jpg").write_bytes(build_jpeg_with_exif("2026:05:28 09:00:00", b"RB1"))
        (inbox / "p1.jpg").write_bytes(build_jpeg_with_exif("2026:11:28 10:00:00", b"RB2"))
        (inbox / "w1.png").write_bytes(b"FAKE_WASTE")
        items = [
            {"src_relpath": "00_Inbox_待显影/r18.jpg", "category": "health_report", "check_date": "2026-05-28", "height_cm": 83.3, "weight_kg": 11.4},
            {"src_relpath": "00_Inbox_待显影/p1.jpg", "category": "photo", "scene": "周岁纪念"},
            {"src_relpath": "00_Inbox_待显影/w1.png", "category": "waste", "reason": "杂图"},
        ]
        f = self.ws / "rb_items.json"
        f.write_text(json.dumps(items), encoding="utf-8")
        plan = self.cli("plan", "--items-file", str(f))
        self.cli("commit", "--plan-id", plan["plan_id"], "--confirm")

        rb = self.cli("rollback")
        self.assertEqual(rb["status"], "ROLLED_BACK")
        self.assertEqual(rb["restored_count"], 3)
        self.assertTrue((inbox / "r18.jpg").exists())
        self.assertTrue((inbox / "p1.jpg").exists())
        self.assertTrue((inbox / "w1.png").exists())
        csv_text = (self.ws / "01_Health_发育健康追踪器" / "Health_Data.csv").read_text(encoding="utf-8")
        self.assertNotIn("83.3", csv_text)
        cache = json.loads((self.ws / ".skill_system" / "index_cache.json").read_text(encoding="utf-8"))
        self.assertEqual(len(cache["files"]), 0)

        # 再次提交后人为修改目标文件，验证冲突保护绝不覆盖
        plan2 = self.cli("plan", "--items-file", str(f))
        self.cli("commit", "--plan-id", plan2["plan_id"], "--confirm")
        moved_photo = next((self.ws / "02_Timeline_多模态成长编年史").rglob("*周岁纪念*"))
        moved_photo.write_bytes(b"USER_EDITED_CONTENT")
        rb2 = self.cli("rollback")
        self.assertEqual(rb2["status"], "ROLLED_BACK_WITH_CONFLICTS")
        self.assertEqual(len(rb2["conflicts"]), 1)
        self.assertEqual(moved_photo.read_bytes(), b"USER_EDITED_CONTENT")
        media = json.loads((self.ws / ".skill_system" / "media_index.json").read_text(encoding="utf-8"))
        self.assertEqual([row["relpath"] for row in media["items"]], [str(moved_photo.relative_to(self.ws))])

    def test_plan_rejects_repeated_source(self) -> None:
        self._init_default()
        source = self.ws / "00_Inbox_待显影" / "same.png"
        source.write_bytes(b"original")
        item = {"src_relpath": str(source.relative_to(self.ws)), "category": "waste"}
        items_path = self.ws / "items.json"
        items_path.write_text(json.dumps([item, item]), encoding="utf-8")
        self.cli("plan", "--items-file", str(items_path), expect_ok=False)
        self.assertEqual(source.read_bytes(), b"original")

    def test_failed_commit_restores_files_and_can_retry(self) -> None:
        from local_simulator import growthfilm_cli as engine

        self._init_default()
        source = self.ws / engine.DIR_INBOX / "photo.jpg"
        source.write_bytes(b"original")
        plan = engine.cmd_plan(self.ws, [{
            "src_relpath": str(source.relative_to(self.ws)), "category": "photo",
            "taken_date": "2026-01-01",
        }], None)
        operation = plan["operations"][0]
        target = self.ws / operation["dst_relpath"]
        media_path = self.ws / engine.DIR_SYSTEM / "media_index.json"
        before = media_path.read_bytes()
        write_json = engine.write_json

        def fail_after_media_write(path: Path, data: dict) -> None:
            write_json(path, data)
            if path == media_path:
                raise OSError("模拟台账写入失败")

        with patch.object(engine, "write_json", side_effect=fail_after_media_write):
            with self.assertRaisesRegex(OSError, "模拟台账写入失败"):
                engine.cmd_commit(self.ws, plan["plan_id"], True, None)
        self.assertEqual(source.read_bytes(), b"original")
        self.assertFalse(target.exists())
        self.assertEqual(media_path.read_bytes(), before)
        self.assertEqual(engine.get_audit_batches(self.ws), [])
        result = engine.cmd_commit(self.ws, plan["plan_id"], True, None)
        self.assertEqual(result["status"], "COMMITTED")
        self.assertEqual(target.read_bytes(), b"original")

    def test_rollback_keeps_later_records(self) -> None:
        self._init_default()

        def archive(name: str) -> str:
            source = self.ws / "00_Inbox_待显影" / name
            source.write_bytes(name.encode())
            items_path = self.ws / "items.json"
            items_path.write_text(json.dumps([{
                "src_relpath": str(source.relative_to(self.ws)), "category": "photo",
                "taken_date": "2026-01-01", "scene": name,
            }]), encoding="utf-8")
            plan = self.cli("plan", "--items-file", str(items_path))
            return self.cli("commit", "--plan-id", plan["plan_id"], "--confirm")["batch_id"]

        first = archive("first.jpg")
        second = archive("second.jpg")
        self.cli("health-event", "--date", "2026-01-04", "--symptom", "独立随记", "--medication", "")
        self.cli("rollback", "--batch-id", first)
        system = self.ws / ".skill_system"
        media = json.loads((system / "media_index.json").read_text(encoding="utf-8"))["items"]
        self.assertEqual([row["batch_id"] for row in media], [second])
        self.assertTrue((self.ws / media[0]["relpath"]).is_file())
        events = json.loads((system / "medical_events.json").read_text(encoding="utf-8"))["events"]
        self.assertEqual([event["symptom"] for event in events], ["独立随记"])

    def test_tc10_hash_dedup_low_conf_ocr_and_medical_boundary(self) -> None:
        """TC-10：SHA256 哈希防重清爽隔离 + 低置信度 OCR 拦截 + 医疗边界拒绝开药。"""
        self._init_default()
        inbox = self.ws / "00_Inbox_待显影"
        raw_bytes = build_jpeg_with_exif("2026:05:28 09:00:00", b"SAME_REPORT")
        (inbox / "report_first.jpg").write_bytes(raw_bytes)
        f1 = self.ws / "f1.json"
        f1.write_text(json.dumps([
            {"src_relpath": "00_Inbox_待显影/report_first.jpg", "category": "health_report", "check_date": "2026-05-28", "height_cm": 74.0, "weight_kg": 11.0}
        ]), encoding="utf-8")
        p1 = self.cli("plan", "--items-file", str(f1))
        self.cli("commit", "--plan-id", p1["plan_id"], "--confirm")

        # 重复投递同文件内容（即使改名）
        (inbox / "report_copy.jpg").write_bytes(raw_bytes)
        f2 = self.ws / "f2.json"
        f2.write_text(json.dumps([
            {"src_relpath": "00_Inbox_待显影/report_copy.jpg", "category": "health_report", "check_date": "2026-05-28", "height_cm": 74.0, "weight_kg": 11.0}
        ]), encoding="utf-8")
        p2 = self.cli("plan", "--items-file", str(f2))
        self.assertEqual(p2["skipped_duplicates_count"], 1)
        self.assertEqual(p2["operations"][0]["category"], "duplicate")
        self.cli("commit", "--plan-id", p2["plan_id"], "--confirm")
        self.assertTrue((inbox / "_待人工整理暂存" / "重复文件" / "report_copy.jpg").exists())
        records = json.loads((self.ws / ".skill_system" / "health_records.json").read_text(encoding="utf-8"))["records"]
        self.assertEqual(len(records), 1)

        # 低置信度 OCR 阻断提交
        (inbox / "blur_report.jpg").write_bytes(build_jpeg_with_exif("2026:11:28 09:00:00", b"BLUR_OCR"))
        f3 = self.ws / "f3.json"
        f3.write_text(json.dumps([
            {"src_relpath": "00_Inbox_待显影/blur_report.jpg", "category": "health_report", "check_date": "2026-11-28", "height_cm": 88.0, "low_confidence": True}
        ]), encoding="utf-8")
        p3 = self.cli("plan", "--items-file", str(f3))
        self.assertEqual(len(p3["blocked_items"]), 1)
        self.cli("commit", "--plan-id", p3["plan_id"], "--confirm", expect_ok=False)

        # 医疗客观边界测试
        ge = self.cli("growth-eval", "--gender", "male", "--age-months", "18", "--height-cm", "74.0", "--medical-question", "需要吃什么药")
        self.assertTrue(ge["evaluations"]["height_cm"]["out_of_normal"])
        self.assertIn("严禁生成医疗诊断", ge["medical_boundary_response"])

    def test_package_compliance_audit(self) -> None:
        """工程合规静态审计：对齐 uliya-skill-kit 白名单、包大小限额、仿真器纯标准库与零物理删除。"""
        root_entries = {p.name for p in SKILL_DIR.iterdir()}
        self.assertEqual(root_entries, {"SKILL.md", "references"})

        all_files = [p for p in SKILL_DIR.rglob("*") if p.is_file()]
        self.assertLessEqual(len(all_files), 100)
        total_bytes = sum(p.stat().st_size for p in all_files)
        self.assertLessEqual(total_bytes, 10 * 1024 * 1024)
        for p in all_files:
            self.assertLessEqual(p.stat().st_size, 1024 * 1024)
            if p.name != "SKILL.md":
                self.assertEqual(p.suffix, ".md")
                self.assertIn("references", p.parts)

        cli_src = CLI.read_text(encoding="utf-8")
        tree = ast.parse(cli_src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertIn(alias.name.split(".")[0], sys.stdlib_module_names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                self.assertIn(node.module.split(".")[0], sys.stdlib_module_names)

        forbidden = ["os.remove", "os.unlink", ".unlink(", "shutil.rmtree", "rm -rf"]
        for p in [*all_files, CLI]:
            content = p.read_text(encoding="utf-8")
            for token in forbidden:
                self.assertNotIn(token, content, f"{p} 包含禁止词 {token}")

    def test_v13_extended_health_museum_location_and_rich_digest(self) -> None:
        """v1.3.0 扩展验收：BMI/视力/血常规/口腔、用药剂量/过敏反应、同地对比、口述金句、艺术展索引与 5 板块丰富周报。"""
        self._init_default()
        inbox = self.ws / "00_Inbox_待显影"
        (inbox / "r24_ext.jpg").write_bytes(build_jpeg_with_exif("2026:11:28 09:00:00", b"EXT24"))
        (inbox / "park_2025.jpg").write_bytes(build_jpeg_with_exif("2025:10:01 10:00:00", b"PARK25"))
        (inbox / "park_2026.jpg").write_bytes(build_jpeg_with_exif("2026:10:01 10:00:00", b"PARK26"))
        (inbox / "art1.jpg").write_bytes(build_jpeg_with_exif("2026:11:20 15:00:00", b"ART1"))
        (inbox / "p1.jpg").write_bytes(build_jpeg_with_exif("2026:11:29 10:00:00", b"P1"))
        (inbox / "p2.jpg").write_bytes(build_jpeg_with_exif("2026:11:30 10:00:00", b"P2"))
        (inbox / "p3.jpg").write_bytes(build_jpeg_with_exif("2026:12:01 10:00:00", b"P3"))

        items = [
            {
                "src_relpath": "00_Inbox_待显影/r24_ext.jpg",
                "category": "health_report",
                "check_date": "2026-11-28",
                "height_cm": 88.5,
                "weight_kg": 12.8,
                "vision": "双眼视力1.0，远视储备正常",
                "blood_routine": "Hb 122g/L 正常",
                "dental": "乳牙16颗，已涂氟",
                "dev_notes": "跑跳自如，每日补充VD400IU",
            },
            {"src_relpath": "00_Inbox_待显影/park_2025.jpg", "category": "photo", "scene": "秋游", "location": "深圳莲花山公园"},
            {"src_relpath": "00_Inbox_待显影/park_2026.jpg", "category": "photo", "scene": "骑滑步车", "location": "深圳莲花山公园"},
            {"src_relpath": "00_Inbox_待显影/art1.jpg", "category": "artwork", "created_date": "2026-11-20", "title": "彩色小汽车"},
            {"src_relpath": "00_Inbox_待显影/p1.jpg", "category": "photo", "scene": "搭积木"},
            {"src_relpath": "00_Inbox_待显影/p2.jpg", "category": "photo", "scene": "绘本共读"},
            {"src_relpath": "00_Inbox_待显影/p3.jpg", "category": "photo", "scene": "晒太阳"},
        ]
        f = self.ws / "v13_items.json"
        f.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
        plan = self.cli("plan", "--items-file", str(f), "--as-of", "2026-12-03")
        self.cli("commit", "--plan-id", plan["plan_id"], "--confirm", "--as-of", "2026-12-03")

        ledger = (self.ws / "01_Health_发育健康追踪器" / "Health_Ledger.md").read_text(encoding="utf-8")
        self.assertIn("16.3", ledger)
        self.assertIn("双眼视力1.0", ledger)
        self.assertIn("Hb 122g/L", ledger)
        self.assertIn("乳牙16颗", ledger)

        self.cli("health-event", "--date", "2026-12-01", "--symptom", "发热 38.7℃", "--medication", "布洛芬混悬液", "--dosage", "每次 4ml", "--allergy-reaction", "无皮疹不适", "--note", "观察良好")
        card = self.cli("medical-card", "--as-of", "2026-12-03")
        self.assertIn("每次 4ml", card["content"])
        self.assertIn("无皮疹不适", card["content"])

        loc_cmp = self.cli("compare-anniversary", "--location", "莲花山公园")
        self.assertEqual(loc_cmp["matched_years"], 2)

        q = self.cli("quote-add", "--date", "2026-12-02", "--transcript", "爸爸，风把树叶吹去跳舞了！", "--context", "公园散步时")
        self.assertIn("风把树叶吹去跳舞了", Path(q["quotes_md"]).read_text(encoding="utf-8"))

        ex = self.cli("art-exhibition")
        self.assertEqual(ex["artworks_count"], 1)
        self.assertIn("彩色小汽车", Path(ex["exhibition_path"]).read_text(encoding="utf-8"))

        wd = self.cli("weekly-digest", "--days", "7", "--as-of", "2026-12-03")
        self.assertIn("88.5cm", wd["family_message_short"])
        self.assertIn("风把树叶吹去跳舞了", wd["family_message_short"])
        self.assertIn("微信群直接转发文案", wd["family_message_full"])

    def test_v13_mailbox_event_person_combo_locks(self) -> None:
        """v1.3.0 时光信箱三锁验收：事件锁、人物锁、复合锁拦截与核验解锁 + 不剧透清单。"""
        self._init_default()
        inbox = self.ws / "00_Inbox_待显影"
        (inbox / "cap_event.md").write_text("祝贺你考上理想大学！", encoding="utf-8")
        (inbox / "cap_combo.mp4").write_bytes(b"FAKE_MP4_VIDEO_18_YEARS")
        items = [
            {
                "src_relpath": "00_Inbox_待显影/cap_event.md",
                "category": "time_capsule",
                "title": "金榜题名祝贺信",
                "lock_type": "event",
                "unlock_event": "考上大学那天",
                "sender": "爸爸",
                "recipient": "小满",
            },
            {
                "src_relpath": "00_Inbox_待显影/cap_combo.mp4",
                "category": "time_capsule",
                "title": "十八岁成人礼视频",
                "lock_type": "combo",
                "unlock_date": "2042-11-28",
                "unlock_event": "十八岁成人礼",
                "sender": "妈妈",
                "recipient": "小满",
                "passphrase": "阳光向日葵",
                "passphrase_hint": "你最喜欢的花",
            },
        ]
        f = self.ws / "mb_items.json"
        f.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
        plan = self.cli("plan", "--items-file", str(f), "--as-of", "2026-12-03")
        self.cli("commit", "--plan-id", plan["plan_id"], "--confirm", "--as-of", "2026-12-03")

        listing = self.cli("mailbox", "list", "--as-of", "2026-12-03")
        self.assertEqual(listing["total"], 2)
        self.assertNotIn("祝贺你考上理想大学", json.dumps(listing, ensure_ascii=False))
        ev_id = listing["capsules"][0]["id"]
        cb_id = listing["capsules"][1]["id"]

        # 事件锁未确认事件必须拒绝
        self.cli("mailbox", "open", "--id", ev_id, "--confirm", "--as-of", "2026-12-03", expect_ok=False)
        ev_ok = self.cli("mailbox", "open", "--id", ev_id, "--event-confirmed", "--confirm", "--as-of", "2043-07-01")
        self.assertIn("祝贺你考上理想大学", ev_ok["content"])

        # 复合锁缺少日期/事件/收信人/暗号任一条件均拦截
        self.cli("mailbox", "open", "--id", cb_id, "--event-confirmed", "--recipient", "小满", "--passphrase", "阳光向日葵", "--confirm", "--as-of", "2026-12-03", expect_ok=False)
        self.cli("mailbox", "open", "--id", cb_id, "--event-confirmed", "--recipient", "小满", "--passphrase", "错误暗号", "--confirm", "--as-of", "2042-11-28", expect_ok=False)
        cb_ok = self.cli("mailbox", "open", "--id", cb_id, "--event-confirmed", "--recipient", "小满", "--passphrase", "阳光向日葵", "--confirm", "--as-of", "2042-11-28")
        self.assertEqual(cb_ok["status"], "UNLOCKED")
        self.assertTrue(Path(cb_ok["file_path"]).exists())

    def test_v20_visual_diary_video_audit_tags_and_memory_checkup(self) -> None:
        """v2.1.0 影像深潜验收：视频时长/4K分级、剪映分镜清单、6维拾光手记、6色标签与时光晴雨表。"""
        self._init_default()
        inbox = self.ws / "00_Inbox_待显影"
        (inbox / "rain_play.jpg").write_bytes(build_jpeg_with_exif("2026:06:15 10:00:00", b"RAIN_PLAY"))
        (inbox / "mis_touch.mp4").write_bytes(b"SHORT_2S_VIDEO")
        (inbox / "bike_4k.mp4").write_bytes(b"4K_HIGHLIGHT_45S")
        (inbox / "bday_film.mp4").write_bytes(b"BDAY_DOC_180S")
        (inbox / "lost_wechat.jpg").write_bytes(b"NO_EXIF_WECHAT")

        items = [
            {
                "src_relpath": "00_Inbox_待显影/rain_play.jpg",
                "category": "photo",
                "scene": "踩水大笑",
                "camera_model": "iPhone 15 Pro",
                "companions": ["妈妈", "柴犬豆花"],
                "tags": ["年度精选"],
                "visual_note": "穿黄色小鸭雨衣在楼下水洼踩水，手里攥着蓝色小铲子大笑",
            },
            {
                "src_relpath": "00_Inbox_待显影/mis_touch.mp4",
                "category": "video",
                "shot_date": "2026-06-16",
                "scene": "误触兜里黑屏",
                "duration_sec": 2,
                "resolution": "1920x1080",
            },
            {
                "src_relpath": "00_Inbox_待显影/bike_4k.mp4",
                "category": "video",
                "shot_date": "2026-11-20",
                "scene": "滑步车竞速",
                "duration_sec": 45,
                "resolution": "3840x2160",
                "camera_model": "Sony A7M4",
                "companions": ["爸爸"],
                "tags": ["4K珍藏原片", "人生首次"],
            },
            {
                "src_relpath": "00_Inbox_待显影/bday_film.mp4",
                "category": "video",
                "shot_date": "2026-11-28",
                "scene": "两周岁生日会纪录",
                "duration_sec": 180,
                "resolution": "3840x2160",
                "companions": ["爸爸", "妈妈", "爷爷", "奶奶"],
                "tags": ["年度精选", "4K珍藏原片"],
            },
            {"src_relpath": "00_Inbox_待显影/lost_wechat.jpg", "category": "photo", "scene": "微信存图"},
        ]
        f = self.ws / "v20_items.json"
        f.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
        plan = self.cli("plan", "--items-file", str(f), "--as-of", "2026-12-03")
        self.cli("commit", "--plan-id", plan["plan_id"], "--confirm", "--as-of", "2026-12-03")

        # 补充 6 维暗房手记与 OCR
        rain_archived = self.cli("tag", "filter", "--tag", "年度精选")["files"][0]
        vd = self.cli(
            "visual-diary",
            "--photo-path", rain_archived,
            "--date", "2026-06-15",
            "--emotion", "开怀大笑",
            "--action", "踩水花",
            "--outfit", "黄色小鸭雨衣",
            "--object", "蓝色小铲子",
            "--environment", "雨后小区广场",
            "--ocr-text", "成长身高尺 82cm",
        )
        diary_txt = Path(vd["diary_md"]).read_text(encoding="utf-8")
        self.assertIn("黄色小鸭雨衣", diary_txt)
        self.assertIn("成长身高尺 82cm", diary_txt)

        # 视频资产深潜与剪映分镜
        va = self.cli("video-audit", "--as-of", "2026-12-03")
        self.assertEqual(va["video_count"], 3)
        self.assertEqual(va["total_duration_sec"], 227)
        self.assertEqual(va["resolution_distribution"]["3840x2160"], 2)
        self.assertEqual(va["tier_distribution"]["fragment_short(<5s)"], 1)
        self.assertEqual(va["storyboard_count"], 2)

        # 标签跨目录筛选与绑定
        f_4k = self.cli("tag", "filter", "--tag", "4K珍藏原片")
        self.assertEqual(f_4k["count"], 2)
        self.cli("tag", "add", "--tag", "长辈周报已选", "--path", rain_archived)
        f_wk = self.cli("tag", "filter", "--tag", "长辈周报已选")
        self.assertEqual(f_wk["count"], 1)

        # 记忆密度体检、陪伴图鉴与镜头后的人（2026-06 含 1 张照片 + 1 条视频共 2 条）
        mc = self.cli("memory-checkup", "--year", "2026")
        self.assertEqual(mc["monthly_density"]["2026-06"], 2)
        self.assertEqual(mc["monthly_density"]["2026-11"], 2)
        self.assertEqual(mc["undated_count"], 1)
        self.assertEqual(mc["companions_ranking"]["爸爸"], 2)
        self.assertEqual(mc["camera_ranking"]["Sony A7M4"], 1)

    def test_v20_timestamp_rescue_and_monitor_pickup(self) -> None:
        """v2.1.0 待寻日期照片修时与家用镜头暖心抓拍验收。"""
        self._init_default()
        inbox = self.ws / "00_Inbox_待显影"
        missing_dir = self.ws / "02_Timeline_多模态成长编年史" / "_待补全日期照片"
        lost_file = missing_dir / "wechat_lost.jpg"
        lost_file.write_bytes(b"WECHAT_MISSING_EXIF")

        # 未传 --confirm 必须停留在预览等待审批
        await_ft = self.cli("fix-timestamp", "--src-relpath", "02_Timeline_多模态成长编年史/_待补全日期照片/wechat_lost.jpg", "--date", "2026-08-08", "--scene", "海边踏浪")
        self.assertEqual(await_ft["status"], "AWAITING_CONFIRM")
        self.assertTrue(lost_file.exists())

        done_ft = self.cli("fix-timestamp", "--src-relpath", "02_Timeline_多模态成长编年史/_待补全日期照片/wechat_lost.jpg", "--date", "2026-08-08", "--scene", "海边踏浪", "--confirm")
        self.assertEqual(done_ft["status"], "TIMESTAMP_FIXED")
        self.assertFalse(lost_file.exists())
        self.assertTrue((self.ws / done_ft["dst_relpath"]).exists())

        # 家用摄像头漏网高光无损复制拾遗（保留原证据文件）
        cam_clip = inbox / "living_room_first_steps.mp4"
        cam_clip.write_bytes(b"CAMERA_CLIP_FIRST_STEPS")
        await_mp = self.cli(
            "monitor-pickup",
            "--src-relpath", "00_Inbox_待显影/living_room_first_steps.mp4",
            "--camera-location", "客厅摄像头",
            "--event-time", "2026-01-18T15:20:00",
            "--subject", "小满",
            "--summary", "扶着沙发自主迈出三步",
        )
        self.assertEqual(await_mp["status"], "AWAITING_CONFIRM")

        done_mp = self.cli(
            "monitor-pickup",
            "--src-relpath", "00_Inbox_待显影/living_room_first_steps.mp4",
            "--camera-location", "客厅摄像头",
            "--event-time", "2026-01-18T15:20:00",
            "--subject", "小满",
            "--summary", "扶着沙发自主迈出三步",
            "--confirm",
        )
        self.assertEqual(done_mp["status"], "PICKED_UP")
        self.assertTrue(cam_clip.exists())
        self.assertTrue((self.ws / done_mp["pickup"]["dst_relpath"]).exists())
        tags_res = self.cli("tag", "filter", "--tag", "抓拍奇遇")
        self.assertEqual(tags_res["count"], 1)


if __name__ == "__main__":
    unittest.main()
