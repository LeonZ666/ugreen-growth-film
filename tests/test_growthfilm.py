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
            "00_Inbox_待显影/_待人工复核废片/重复文件",
            "00_Inbox_待显影/_待人工复核废片/疑似废片",
            "01_Health_发育健康追踪器/Raw_Reports",
            "02_Timeline_多模态成长编年史/02_1至3岁_幼儿期",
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
        """TC-03：应急就医病历卡含近半年体征、最近 3 次异常/用药及过敏史。"""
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
        """TC-07：时光信箱隐藏隔离仓硬屏蔽未到期正文，到期唤醒并移回明面目录。"""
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

        # 模拟到达 2042-11-28 到期唤醒与确认开启
        st_2042 = self.cli("status", "--as-of", "2042-11-28")
        self.assertEqual(len(st_2042["unlock_alerts"]), 1)
        opened = self.cli("mailbox", "open", "--id", cap_id, "--confirm", "--as-of", "2042-11-28")
        self.assertEqual(opened["status"], "UNLOCKED")
        self.assertIn("第一声叫妈妈", opened["content"])
        self.assertTrue(Path(opened["file_path"]).exists())

    def test_tc08_zero_deletion_waste_quarantine(self) -> None:
        """TC-08：零删除铁律——全黑模糊废片与外卖截图只移入隔离区，绝不物理删除。"""
        self._init_default()
        items_path = populate_sandbox(self.ws)
        plan = self.cli("plan", "--items-file", str(items_path), "--as-of", "2026-12-03")
        self.cli("commit", "--plan-id", plan["plan_id"], "--confirm", "--as-of", "2026-12-03")

        waste_dir = self.ws / "00_Inbox_待显影" / "_待人工复核废片" / "疑似废片"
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
        self.assertTrue((inbox / "_待人工复核废片" / "重复文件" / "report_copy.jpg").exists())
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


if __name__ == "__main__":
    unittest.main()
