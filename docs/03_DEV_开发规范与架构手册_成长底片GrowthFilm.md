# 《成长底片（GrowthFilm）》开发规范与架构手册

**核心 Slogan**：让成长看得见  
**文档编号**：GF-DEV-2026-001  
**适用范围**：绿联 AI NAS（UGOS Pro / Uliya Skills 生态）  
**文档版本**：v1.2.0（2026-12-03）

## 一、官方合规 Skill 包结构与仓库分层

依据绿联官方 `uliya-skill-kit`（`checkFormatVersion 2.0.0`）规范，上传至 SkillHub 与参赛评审的 Skill 根目录**仅允许包含 `SKILL.md` 与 `references/*.md`**，严禁包含脚本、二进制文件或未在 `SKILL.md` 直接导航的资源。因此工程仓库采用**提交包与包外仿真工具严格分离**结构：

```text
绿联黑客松比赛/
├── growth-film/                                  # 【官方提交包：4 个 Markdown 文件，总计 25,476 字节】
│   ├── SKILL.md                                  # 标准双行 Frontmatter + 4 专家 6 CLI 委托编排
│   └── references/
│       ├── workflows-and-safety.md               # 目录规范、四大模块工作流、安全护栏与协议合规声明
│       ├── child_growth_standard_wst423.md       # 国标 WS/T 423-2022 身高/体重/头围百分位表
│       └── china_vaccine_schedule.md             # 国家免疫规划疫苗程序表（含 2025 百白破调整）
├── dist/
│   └── growth-film.zip                           # 官方上传预测试压缩包（约 12 KB）
├── README.md                                     # 【包外】仓库总览、MIT 许可与离线仿真说明
├── local_simulator/                              # 【包外】零依赖 Python 标准库本地仿真引擎
│   └── growthfilm_cli.py
├── demo_sandbox/                                 # 【包外】仿真数据集、示范对话集与四幕演练脚本
├── tests/                                        # 【包外】TC-01~TC-10 全自动验收与合规审计
└── docs/                                         # 【包外】PRD/SRS/DEV/QA 及初赛规划填报稿
```

## 二、核心 `SKILL.md` Frontmatter 与专家能力依据规范

### 2.1 严格双行 Frontmatter

```yaml
---
name: growth-film
description: 面向成年家长的家庭成长档案与体格发育记录整理助手，提供显影预览清单、体格发育对照台账、历年同日成长对比报告、长辈成长简报、童言金句集与时光信箱管理。当用户需要整理家庭宝宝照片、梳理儿保体检单与疫苗进度、转写童言录音、查看历年成长对比、制作家庭就医速查摘要或封存家庭时光信件时使用。
---
```

- 仅包含 `name` 与 `description` 两个单行字段；
- `name` 与目录名 `growth-film` 完全一致；
- `description` 以陈述性名词短语说明产出与触发场景，不夹带执行顺序、保存路径或否定句约束。

### 2.2 生成期能力依据（唯一归属映射）

所有委托均严格匹配 `uliya-skill-kit` `data/capability-catalog.json`（`v2.2.0`）：

- `ug-filesystem` → `file-agent`
- `ug-filemgr` → `file-agent`
- `file-workflow` → `file-agent`
- `ug-photo` → `photo-agent`
- `ug-document` → `document-agent`
- `ug-knowledge` → `knowledge-agent`

### 2.3 `delegate` 编排与状态机约束

- 全部真实 NAS 业务通过 `delegate --target <agent-id> --instruction '<单引号自包含任务>'` 发起，父层不直接执行底层命令、不猜测个人绝对路径、不在指令中残留跨步骤代词或未解析占位符。
- 正文完整覆盖 5 种委托状态处理（`completed`、`failed`、`cancelled`、`waiting_user`、`waiting_approval`），明确空结果即停与“自然语言同意不等于平台审批完成”。
- `SKILL.md` 直接链接全部 3 个 `references/*.md` 文档并说明读取时机。

## 三、命名规范与审计快照协议

### 3.1 命名合法化与碰撞防护

1. 过滤 `\ / : * ? " < > |` 为 `_` 并压缩连续下划线，保障跨平台兼容。
2. 标准化命名模板：
   - 体检报告：`YYYY-MM-DD_{月龄}月龄_儿保体检单.{ext}`
   - 成长照片：`YYYY-MM-DD_{月龄}月龄_{场景标签}_{原文件名}.{ext}`
   - 涂鸦/奖状：`YYYY-MM-DD_{月龄}月龄_{作品或奖项主题}.{ext}`
3. 同名文件碰撞时自动追加递增序号 `_01`、`_02`，严禁静默覆盖。

### 3.2 审计日志、完整台账快照与 LIFO 回滚协议

批量整理提交前，备份受影响台账至 `.skill_system/snapshots/<batch_id>/` 并记录 `snapshot_manifest.json`；随后向 `.skill_system/operation_audit.log` 追加一行 JSONL（包含 `batch_id`、`operations` 中每项 `sha256`/`src_path`/`dst_path` 及 `snapshot_dir`）。

收到撤销请求时：
1. 定位最新尚未回滚的 `COMMIT` 批次，逆序核验每个 `dst_path` 哈希未被修改且 `src_path` 未被占用后还原；遇冲突则跳过并记录 `conflicts` 告警。
2. 依据 `snapshot_manifest.json` 恢复原台账；批次新建产物移入 `.skill_system/rolled_back_artifacts/<batch_id>/`（不物理删除）。
3. 从 `index_cache.json` 剔除本批次写入的 SHA-256，并向审计日志追加 `ROLLBACK` 记录。

## 四、包外本地仿真引擎（`local_simulator/growthfilm_cli.py`）

为在无真实 NAS 硬件前完成核心算法与边界逻辑验证，项目在提交包外提供零依赖 Python 标准库仿真引擎，实现 `init`、`status`、`scan`、`plan`、`commit`、`rollback`、`growth-eval`、`health-event`、`medical-card`、`vaccine-next`、`compare-anniversary`、`weekly-digest`、`mailbox` 共 13 项确定性子命令（直接读取 `growth-film/references/` 下的两张国标表进行线性插值与免疫程序计算）。

## 五、官方静态检查与协议合规审计记录

- **官方 `uliya-skill-kit`（`checkFormatVersion 2.0.0`）检查结果**：**`static-pass`**（`errors: 0`, `warnings: 0`, `info: 0`，退出码 `0`）。
- **协议合规自检**：明确面向年满 18 周岁成年父母使用；明示非医疗器械与非生物识别边界；全文移除极限违禁词；披露 MIT License 与零第三方代码依赖；无绝对路径、无敏感凭据、无脚本代码块与占位符。
