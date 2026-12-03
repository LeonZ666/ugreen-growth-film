# 《成长底片（GrowthFilm）》需求规格说明书（SRS）

**核心 Slogan**：让成长看得见  
**文档编号**：GF-SRS-2026-001  
**关联文档**：01_PRD_产品需求文档_成长底片GrowthFilm  
**文档版本**：v1.2.0（2026-12-03）

## 一、系统上下文与运行环境规格

### 1.1 宿主环境与架构形态

- **硬件与平台**：绿联 AI NAS（UGOS Pro + 本地 AI 助手 Uliya，目标实机：UGREEN iDX6011 Pro，支持 `kimage-planb` full `main-agent` 委托编排）。
- **网络与隐私约束**：全功能在本地 NAS 私有云环境内完成，不连接外部网盘或公有云推理服务，不向第三方外传家庭数据。
- **合规提交包形态**：`growth-film/` 为官方纯声明式 Skill 目录（仅含 `SKILL.md` 与 `references/*.md`），通过 `delegate --target <agent-id>` 调度绿联已注册公共子专家；包外 `local_simulator/` 提供零依赖 Python 仿真运行器用于开发期离线逻辑回归与沙箱演练。

### 1.2 依赖的 Uliya 公开注册专家与 CLI 映射契约

| 公开专家 ID | 归属公共 CLI 能力 | 负责业务职责 |
| :--- | :--- | :--- |
| `file-agent` | `ug-filesystem`、`ug-filemgr`、`file-workflow` | 动态获取用户个人目录、文件浏览检索、SHA-256 校验、去重扫描、建目录、原子移动/重命名与回滚恢复 |
| `photo-agent` | `ug-photo` | 照片 EXIF 解析、清晰度评估、画面场景识别、图片 OCR，以及确认后的宝宝相册、纪念日相册与时间线建册 |
| `document-agent` | `ug-document` | 体检单与疫苗单多版面结构化字段抽取、文档元数据与问答汇总 |
| `knowledge-agent` | `ug-knowledge` | 童言音频本地中文转写、资料证据收集与台账/报告文本回读校验保存 |

### 1.3 五种委托状态处理契约

1. `completed`：确认结果包含下游必需真实业务值（真实目录、文件清单、SHA-256、数值、转写文本或相册 UUID）后再进入下一步。
2. `failed`：立即停止所有依赖步骤，如实报告失败阶段、负责专家与原因。
3. `cancelled`：如实报告未完成范围，不自动重试有文件写入或移动副作用的操作。
4. `waiting_user`：等待同一委托上用户补充信息、修正低置信度数值或消歧，不另起并行替代任务。
5. `waiting_approval`：等待平台网关审批或工作流审批恢复，不把自然语言同意当作平台审批完成。

## 二、标准数据存储与目录规格

### 2.1 工作区相对目录结构

工作区根路径由 `file-agent`（`file-workflow / get-user-dir`）在运行时动态获取用户真实个人目录并在其下建立 `GrowthFilm/`（禁止写死绝对路径）。多孩家庭可通过 `GrowthFilm_大宝/`、`GrowthFilm_二宝/` 实现物理隔离：

```text
<用户真实个人目录>/GrowthFilm/
├── 00_Inbox_待显影/                          # 原始文件投递缓冲区
│   └── _待人工复核废片/                      # 安全隔离区（禁止物理删除）
│       ├── 重复文件/                         # SHA-256 命中已入库档案的重复投递件
│       └── 疑似废片/                         # 全黑/模糊废片、外卖截图、表情包
├── 01_Health_发育健康追踪器/                  # 体检与接种记录资产库
│   ├── Health_Ledger.md                      # 历次体检指标主台账
│   ├── Health_Data.csv                       # 机器可读纯数值台账
│   ├── Vaccine_Schedule.md                   # 疫苗接种台账
│   ├── Medical_Summary_Card.md               # 就医速查病历卡（近 6 个月记录）
│   └── Raw_Reports/                          # 规范重命名后的原始体检单/疫苗单
├── 02_Timeline_多模态成长编年史/              # 分龄影像编年史主目录
│   ├── 00_孕期与出生/
│   ├── 01_0至1岁_婴儿期/
│   ├── 02_1至3岁_幼儿期/
│   ├── 03_3至6岁_学龄前/
│   ├── 04_6岁以上_学龄期/
│   └── _待补全日期照片/                      # 缺失拍摄时间的照片暂存区
├── 03_Museum_语录作品博物馆/                  # 童言金句与手迹作品库
│   ├── Quotes_金句语录集.md                   # 按时间倒序排列的童言转写档案
│   ├── Quotes_Audio/                         # 归档后的原始童言音频
│   ├── Artworks_涂鸦与手工/                   # 手绘作品数字化归档
│   └── Certificates_奖状与证书/               # 荣誉奖状扫描件归档
├── 04_Time_Mailbox_时光信箱/                  # 未来时间锁封存区
│   ├── .sealed_vault/                        # 未到期信件隐藏隔离仓（防常规误搜剧透）
│   └── manifest.json                         # 信件元数据与解锁时间锁状态表
└── .skill_system/                            # 系统状态、快照与审计目录
    ├── profile.json                          # 成员基础档案（昵称、性别、出生日期、过敏史）
    ├── index_cache.json                      # 已入库正片 SHA-256 哈希映射表（含 batch_id）
    ├── health_records.json                   # 结构化体检记录库
    ├── vaccines.json                         # 结构化疫苗接种记录库
    ├── medical_events.json                   # 异常体征、就医与用药事件记录库
    ├── quotes.json                           # 结构化童言金句库
    ├── pending_plan.json                     # 阶段 A 待确认计划锁定文件
    ├── plans/                                # 已提交计划归档目录
    ├── snapshots/                            # 按 batch_id 留存的完整台账快照
    ├── rolled_back_artifacts/                # 回滚时移出的批次新建产物（零删除）
    └── operation_audit.log                   # JSON Lines 批次操作与回滚审计日志
```

### 2.2 核心数据结构 Schema 定义

#### 1. 基础配置（`.skill_system/profile.json`）

```json
{
  "baby_name": "小满",
  "gender": "male",
  "birth_date": "2024-11-28",
  "allergies": ["暂未发现"],
  "standard": "WS/T 423-2022",
  "created_at": "2026-12-03T06:11:00+08:00"
}
```

#### 2. 时光信箱状态清单（`04_Time_Mailbox_时光信箱/manifest.json`）

```json
{
  "capsules": [
    {
      "id": "CAP_20261203_001",
      "title": "写给十八岁小满的信",
      "file_path": "04_Time_Mailbox_时光信箱/2026-12-03_写给十八岁小满的信.md",
      "sealed_vault_path": "04_Time_Mailbox_时光信箱/.sealed_vault/CAP_20261203_001/2026-12-03_写给十八岁小满的信.md",
      "sealed_date": "2026-12-03",
      "unlock_date": "2042-11-28",
      "unlock_occasion": "十八岁成人礼",
      "status": "LOCKED",
      "batch_id": "BATCH_20261203_061158_1520"
    }
  ]
}
```

## 三、功能模块详细需求规格（FR）

### FR-01：工作区初始化与多孩隔离

- **FR-01.1**：当 `.skill_system/profile.json` 不存在时，引导成年家长确认孩子昵称、性别（`male`/`female`）、出生日期（`YYYY-MM-DD`）与过敏史，通过 `file-agent` 在真实个人目录下创建标准目录树与初始状态文件。
- **FR-01.2**：多孩家庭按独立子目录（如 `GrowthFilm_大宝/`、`GrowthFilm_二宝/`）实现物理隔离。

### FR-02：发育健康追踪器（M1）

- **FR-02.1 体检单抽取与低置信度拦截**：提取 `check_date`、`height_cm`、`weight_kg`、`head_circumference_cm`、`notes`，结合 `birth_date` 计算精确月龄。若关键数值置信度低，预览标示 `[请人工核对数值]` 并暂停写入正式台账。
- **FR-02.2 国标曲线线性插值比对**：读取 `references/child_growth_standard_wst423.md`（WS/T 423-2022），对非节点月龄进行线性插值，输出 `P3~P97` 百分位区间、近似百分位及较上次增量；偏离 `P3~P97` 时附带“建议携带原件咨询儿科/儿保医生”提示，严禁生成诊断或用药建议。
- **FR-02.3 疫苗台账与免疫程序参考**：记录已接种剂次并更新 `Vaccine_Schedule.md`；对照 `references/china_vaccine_schedule.md`（含 2025 年新版百白破程序）输出即将到来的下一针参考及过往未录提醒。
- **FR-02.4 应急就医病历卡**：汇总最近 6 个月体征、最近 3 次异常/用药与过敏史，生成不超过 1 页 A4 的 `Medical_Summary_Card.md`。

### FR-03：多模态成长编年史（M2）

- **FR-03.1 精确月龄分拣与缺失拍摄时间保护**：优先读取 EXIF `DateTimeOriginal` 确定拍摄日期并归档至分龄及 `YYYY-MM_N月龄/` 子目录；若缺失拍摄时间且未经家长确认，标记 `[时间待确认]` 并在预览中附文件修改时间供参考，批准后暂存 `_待补全日期照片/`。
- **FR-03.2 跨年同日对比与原生相册联动**：检索历年同月同日正片，按年份升序关联最接近日期的身高体重数据输出《岁岁显影对比报告》；确认后可委托 `photo-agent` 建立原生宝宝相册与纪念日相册。
- **FR-03.3 长辈成长周报**：筛选近期 5~9 张归档高光正片，生成温情通俗的家庭群转发文案与图片路径列表。

### FR-04：语录作品博物馆（M3）

- **FR-04.1 童言录音转写**：委托 `knowledge-agent` 转写音频，归档至 `Quotes_Audio/` 并按时间倒序更新 `Quotes_金句语录集.md`。
- **FR-04.2 涂鸦与奖状建档**：按 `YYYY-MM-DD_{月龄}月龄_{主题}.{ext}` 归档至博物馆对应子目录。

### FR-05：时光信箱（M4）

- **FR-05.1 隐藏隔离仓封存**：校验 `unlock_date > 当前日期` 后将原文件移入 `.sealed_vault/<capsule_id>/`，登记为 `LOCKED`。
- **FR-05.2 未到期硬隔离**：`当前日期 < unlock_date` 时常规检索不读取或展示正文内容，仅返回标题与剩余天数。
- **FR-05.3 到期唤醒与开启**：每次唤醒检查 `manifest.json`，到期后在顶部展示开启提醒，经确认并获批后将原文件从 `.sealed_vault/` 移回明面目录并置为 `UNLOCKED`。

## 四、异常处理与安全边界规格

1. **空结果即停**：查询或扫描返回空结果时如实停止并报告，不扩大范围或换用相似文件凑数。
2. **重复与废片清爽隔离**：SHA-256 命中 `index_cache.json` 的重复件移入 `_待人工复核废片/重复文件/`（不写台账）；模糊废片与无关截图移入 `_待人工复核废片/疑似废片/`（零删除）。
3. **计划防漂移与回滚冲突保护**：提交前核验源文件哈希一致；回滚时核验目标文件未被人工改动且原路径无占位文件，遇冲突则跳过告警、绝不静默覆盖。
