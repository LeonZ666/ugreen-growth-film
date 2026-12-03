# 《成长底片（GrowthFilm）》开发规范与架构手册

**核心 Slogan**：让成长看得见  
**文档编号**：GF-DEV-2026-001  
**适用范围**：绿联 AI NAS（UGOS Pro / Uliya Skills 生态）  
**文档版本**：v2.1.0（2026-12-03）

## 一、官方合规 Skill 包结构与仓库分层

依据绿联官方 `uliya-skill-kit`（`checkFormatVersion 2.0.0`）规范，上传至 SkillHub 与参赛评审的 Skill 根目录**仅允许包含 `SKILL.md` 与 `references/*.md`**，严禁包含脚本、二进制文件或未在 `SKILL.md` 直接导航的资源。工程仓库采用**提交包与包外仿真工具严格分离**架构：

```text
绿联黑客松比赛/
├── growth-film/                                  # 【官方提交包：5 个 Markdown 文件，static-pass】
│   ├── SKILL.md                                  # 标准双行 Frontmatter + 9 分支交互路由 + 6 专家 × 9 CLI 编排
│   └── references/
│       ├── workflows-and-safety.md               # 目录规范、现实周期信箱、双轨上手与安全安心细则
│       ├── media-deep-records.md                 # 8 大照片视频深度记录、家用抓拍与放映厅细则
│       ├── child_growth_standard_wst423.md       # 国标 WS/T 423-2022 身高/体重/头围百分位表
│       └── china_vaccine_schedule.md             # 国家免疫规划疫苗程序表（含 2025 百白破调整）
├── dist/
│   ├── growth-film.zip                           # 官方上传合规压缩包
│   ├── cover_16x9.png                            # 16:9 宣传封面图（经视觉核验简体中文无畸变）
│   ├── README.md                                 # 温柔走心版投稿说明书
│   └── 提交材料全套文案与提示词.md                 # 站内简介、社媒文案、Flow 视频与剪映时间轴
├── README.md                                     # 【包外】GitHub 仓库温柔版总览与离线仿真指引
├── local_simulator/                              # 【包外】零依赖 Python 标准库本地仿真引擎
│   └── growthfilm_cli.py
├── demo_sandbox/                                 # 【包外】6 页离线宣讲幻灯片、分步实录脚本与测试集
├── tests/                                        # 【包外】14 项全自动验收与合规审计套件
└── docs/                                         # 【包外】PRD/SRS/DEV/QA 及初赛规划填报稿
```

## 二、核心 `SKILL.md` Frontmatter 与专家能力依据规范

### 2.1 严格双行 Frontmatter

```yaml
---
name: growth-film
description: 面向成年家长的家庭照片视频深度分析与成长档案整理助手，提供零搬家快速上手、6维暖光拾光手记、视频资产体检与声音年轮、永动机自生长活相册、时光晴雨表与陪伴图鉴、待寻日期照片归位、家用镜头暖心抓拍、6色底片标签、多维体格发育与宝宝安心健康小卡、双语成长回忆录、1至5年贴心周期时光信箱及客厅成长放映厅。当用户询问成长底片怎么用、刚安装怎么开始、需要整理分析宝宝照片与视频、配置自动纪念相册、查看陪伴统计与时光晴雨表、提取自家镜头暖心瞬间、记录童言涂鸦或体检随记、生成长辈周报与回忆录、或使用时光信箱并播放家庭成长影音时使用。
---
```

- 严格仅保留 `name` 与 `description` 两个单行字段；`description` 前半段以陈述性名词短语开篇，不包含执行细节、保存位置或否定规则，并包含清晰用户触发表达。

### 2.2 生成期能力依据（6 专家 × 9 项 CLI 唯一归属映射）

所有委托均严格匹配 `uliya-skill-kit` `data/capability-catalog.json`（`v2.2.0`）：

- `ug-photo` → `photo-agent`
- `ug-filesystem` → `file-agent`
- `ug-filemgr` → `file-agent`
- `file-workflow` → `file-agent`
- `ug-knowledge` → `knowledge-agent`
- `ug-document` → `document-agent`
- `ug-surveillance` → `security-monitor-agent`
- `ug-video` → `media-agent`
- `ug-music` → `media-agent`

### 2.3 `delegate` 编排与静态检查避坑规则

- 全部真实 NAS 业务通过 `delegate --target <agent-id> --instruction '<单引号自包含任务>'` 发起，共覆盖 9 个按意图路由分支（含分支 0 纯问答新手引导）。
- 正文严禁出现绝对 NAS 路径（`/Volume1`、`/nas`、`/home/xxx`）、跨步骤代词（`该路径`、`上一步的`、`刚才的`）、中英文占位符（包括中文“待定”——因此统一使用“未带拍摄日期”或“待寻拍摄日期”）、脚本围栏或 `绕过/跳过/关闭` 与 `审批/权限/审计` 同行误触发。
- `SKILL.md` 直接 Markdown 导航全部 4 份 `references/*.md` 文档，禁止在 `references/` 内部文件之间写嵌套相对链接。

## 三、命名规范与审计快照协议

### 3.1 命名合法化与碰撞防护

1. 过滤 `\ / : * ? " < > |` 为 `_` 并压缩连续下划线，保障跨平台兼容。
2. 标准化命名模板：
   - 体检报告：`YYYY-MM-DD_{月龄}月龄_儿保体检单.{ext}`
   - 成长照片：`YYYY-MM-DD_{月龄}月龄_{场景标签}[_{地点}]_{原文件名}.{ext}`
   - 成长视频：`YYYY-MM-DD_{月龄}月龄_{场景标签}[_{地点}]_{原文件名}.{ext}`
   - 涂鸦/奖状：`YYYY-MM-DD_{月龄}月龄_{作品或奖项主题}.{ext}`
   - 家用镜头暖心抓拍：`YYYY-MM-DD_{镜头位置}_{已登记对象}_{原文件名}.{ext}`
3. 同名文件碰撞时自动追加递增序号 `_01`、`_02`，严禁静默覆盖。

### 3.2 审计日志、完整台账快照与 LIFO 回滚协议

批量整理提交前，备份受影响台账（含 `Health_Ledger.md`、`Health_Data.csv`、`Vaccine_Schedule.md`、`Medical_Summary_Card.md`、`Quotes_金句语录集.md`、`Visual_Diary_拾光手记.md`、`Video_Assets_视频资产台账.md`、`Memory_Health_时光晴雨表.md` 及全部 JSON 状态文件）至 `.skill_system/snapshots/<batch_id>/`；收到撤销请求时逆序核验 SHA-256 并还原原路径与快照台账，遇人工改动项跳过并写入 `conflicts` 告警。

## 四、包外本地仿真引擎（`local_simulator/growthfilm_cli.py`）

为在无真实 NAS 硬件前完成核心算法与边界逻辑验证，包外零依赖 Python 标准库仿真引擎共实现 **20 项确定性子命令**：
- **基础档案与两阶段事务**：`init`（返回精确天数 `age_exact_days` 与零搬家欢迎语）、`status`、`scan`、`plan`（支持照片/视频/体检/疫苗/录音/涂鸦/奖状/三锁信箱与 5 年以上 `long_term_hardware_tip`）、`commit`、`rollback`；
- **体格健康与博物馆对比**：`growth-eval`、`health-event`（支持 `--dosage` 与 `--allergy-reaction`）、`medical-card`（生成《宝宝安心健康小卡》）、`vaccine-next`、`compare-anniversary`（支持 `--mm-dd` 与 `--location`）、`quote-add`、`art-exhibition`、`weekly-digest`、`mailbox`（`check`/`list`/`search`/`open`，支持拆信返回岁岁写新信引导）；
- **v2.1.0 影像深潜扩展**：`visual-diary`（6 维拾光手记与 OCR 线索）、`video-audit`（4K/时长分层与剪映分镜清单）、`memory-checkup`（12 月晴雨表、陪伴图鉴与镜头后的人）、`tag`（6 色标签绑定与跨目录筛选）、`fix-timestamp`（待寻日期照片时间戳修正归位）、`monitor-pickup`（家长授权家用镜头抓拍留念）。

## 五、官方静态检查与 SHA-256 校验记录

- **官方 `uliya-skill-kit`（`checkFormatVersion 2.0.0`、`catalogVersion 2.2.0`）检查结果**：**`static-pass`**（`errors: 0`, `warnings: 0`, `info: 0`，退出码 `0`）。
- **5 个合规文件 SHA-256 摘要**：
  - `SKILL.md`: `f3ed0030b4cadcf1f6292dc78270dd44b4cc3d8c847c0b8d4bfaae6f3dec1940`
  - `references/workflows-and-safety.md`: `8ff7717f20d73173fc42b4bbcaf2fe74ce7963009f6ea5446e72ea55188d5a60`
  - `references/media-deep-records.md`: `0bfc262b4d81a1eaa071899a3a37ec612631b82209a0a7b462f8bf33665e0eac`
  - `references/child_growth_standard_wst423.md`: `8f58cb8ab908ff7a38939114be1274d9578f94b095fdff70ffac2482ab3a7de4`
  - `references/china_vaccine_schedule.md`: `3235d9d5db170e22bcc0cdfbfc536a07efa5b981756fe574c4b2329254cecfa1`
