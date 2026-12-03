<div align="center">

# Background Designer · AI 直播间布景与多语言贴片工坊

**面向电商与跨境直播间的一站式 AI 分层布景、多形态透明商品前景与 15 国语言贴片工作台**

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![RunningHub](https://img.shields.io/badge/RunningHub-Seedream%205.5-6C5CE7?style=flat-square)](https://www.runninghub.cn/)
[![DeepSeek](https://img.shields.io/badge/DeepSeek-Vision%20%26%20Translate-1E88E5?style=flat-square)](https://www.deepseek.com/)
[![Resolution](https://img.shields.io/badge/Export-1440%C3%972560%209%3A16-FF6B6B?style=flat-square)](#全透明分层与无损导出)
[![Languages](https://img.shields.io/badge/Languages-15%20Locales-F59E0B?style=flat-square)](#15-种跨境语言一键翻译与渲染)

[✨ 核心亮点](#-核心亮点) · [🎨 效果展示](#-效果展示) · [🏗️ 技术架构](#️-工作流与技术架构) · [🚀 快速开始](#-快速开始) · [📡 接口文档](#-核心-api-接口)

<br/>

<img src="docs/assets/cover_banner.jpg" alt="Background Designer 直播间布景与多语言贴片成品展示" width="100%" />

</div>

---

## 📖 项目简介

**Background Designer（原 H3 LiveBG）** 是由 **RunningHub Seedream 5.5 + DeepSeek** 联合驱动的竖屏（9:16）直播间布景与贴片素材生成系统。

只需上传 **1–5 张商品实拍图**，系统即可自动识别商品材质、体量与品类气质，一站式产出：
- **AI 3D 场景底板**（天然预留中央主播/数字人口播空间）与 **配套渐变底板**
- **多形态透明商品前景**（按物理形态智能匹配悬挂、落地、篮筐、纯商品或阶梯/扇形展台）
- **5 大独立透明贴片组件**（顶部主标题牌、副横幅、左侧贴片、右侧三格卡、底部通栏）
- **实时 60fps 拖拽缩放编辑 + 15 种语言自动翻译**，一键打包导出 **1440 × 2560** 全高清整图与分层 PNG 素材包。

---

## ✨ 核心亮点

| 模块 | 能力说明 |
| :--- | :--- |
| 🎯 **商品定制 & 随机灵感** | 支持上传 1–5 张同品或多品图定制 1 套 / 3 套差异化视觉方案（可选风格偏好）；也可不传商品图，直接生成随机风格空白贴片库。 |
| 🪝 **6 种多形态透明前景** | 告别所有商品“硬摆桌面”的违和感。DeepSeek 自动判别商品软硬材质与体量，在 **AI 智能匹配**、**自然悬挂**、**落地直立**、**篮筐/托盘软陈列**、**纯商品无展台**、**阶梯错层展台**、**扇形台面展台** 中选用最自然的形态并自动抠出透明前景。 |
| 🖱️ **60fps 实时拖拽与缩放** | 竖屏预览支持任意组件实时拖拽移动、四角等比缩放、居中磁吸辅助线、方向键微调与双击单组件复位；文案直接绘制在贴片上天然跟随移动，导出结果与预览 1:1 像素一致。 |
| 🌍 **15 种跨境语言自动翻译** | 内置 DeepSeek 批量电商翻译（含 LRU 缓存与逐字段底稿追踪）与 Google Noto 多语种字体库，支持在任意语言视图下直接改写并一键翻译，覆盖东亚、东南亚及俄语主流跨境市场。 |
| 🧩 **全透明分层与跨套混搭** | 素材库分栏管理「商品定制」与「随机素材」，支持背景、主标题、副横幅、侧边卡、商品前景、底栏跨套自由混搭，支持单套「还原默认」与「删除」。 |
| 🛡️ **多 Key 容灾与断点恢复** | 支持配置 `RH_API_KEYS` 备用密钥列表，遇到余额不足、密钥失效或队列满时自动切换/排队重试；刷新页面或重连后自动恢复正在进行的生成任务进度。 |

---

## 🎨 效果展示

### 1. 多形态透明商品前景 · 物理属性智能匹配

系统根据商品真实物理形态自动规划展示方式与构图比例，并通过自适应色幕抠图输出干净的透明 PNG 前景：

<div align="center">
  <img src="docs/assets/showcase_foreground_modes.jpg" alt="多形态透明商品前景展示：自然悬挂、纯商品无展台、阶梯错层展台" width="100%" />
</div>

- **`auto`（AI 智能匹配，默认）**：柔软织物/抹布/围裙/服饰 → 自动匹配 `hanging`；大型家电/收纳箱/家具 → 自动匹配 `floor_ground`；软包/散件/日用纺织 → `basket_drape`；精致单品/瓶罐 → `floating_clean` / `tiered` / `fan`。
- 也可在生成前通过下拉菜单手动锁定任意一种前景形态。

---

### 2. 15 种跨境语言一键翻译与渲染

内置 **简体中文、英语、新加坡语、越南语、泰语、马来语、菲律宾语、印尼语、高棉语、缅甸语、老挝语、繁体中文、日语、韩语、俄语** 15 种目标语言。支持「随套装艺术字 / 简洁字」与侧边贴片横排/竖排切换，自动按贴片安全区缩放换行：

<div align="center">
  <img src="docs/assets/showcase_multilingual.jpg" alt="15种语言一键翻译与本地化艺术字渲染对比" width="100%" />
</div>

---

### 3. 全透明分层与无损导出

每一套生成的素材均严格分层，既可直接导出成品整图，也可在 OBS / 剪映 / 数字人播报系统中按 **AI 底板 → 数字人透明层 → 商品前景 → 文案贴片** 的顺序自由叠加：

<div align="center">
  <img src="docs/assets/showcase_layers.jpg" alt="全透明分层拆解与 1440x2560 成图合成示意" width="100%" />
</div>

ZIP 导出包内包含：
- `ai-background.png` / `ai-preview.png`：AI 场景底板与对应 1440×2560 合成整图
- `gradient-background.png` / `gradient-preview.png`：配套渐变底板与合成整图
- `overlay.png` / `white-preview.png`：全透明前景叠加层与白底校对图
- `components/`：含当前排版文案的独立透明组件 PNG（含 `scene_fg.png` 透明商品前景）
- `blank-components/`：无字原始透明贴片底板 PNG，方便二次精修

---

## 🏗️ 工作流与技术架构

```mermaid
flowchart LR
    A["商品图 1~5 张<br/>+ 风格/形态偏好"] --> B["DeepSeek Flash<br/>识别材质体量 · 规划配色与前景形态"]
    B --> C1["RunningHub Seedream 5.5<br/>文生图 · 9:16 3D 场景底板"]
    B --> C2["RunningHub Seedream 5.5<br/>图生图 · 5 块无字透明贴片"]
    B --> C3["RunningHub Seedream 5.5<br/>图生图 · 多形态透明商品前景"]
    C2 --> D["自适应色幕抠图 + 分件校验"]
    C3 --> D
    C1 --> E["本地排版渲染引擎<br/>Noto 多语种艺术字 + 60fps 拖拽缩放"]
    D --> E
    F["DeepSeek 批量翻译<br/>15 种目标语言"] --> E
    E --> G["1440×2560 整图 / 透明分层 ZIP"]
```

### 核心目录结构

| 路径 | 说明 |
| :--- | :--- |
| `app.py` | FastAPI 主服务入口，挂载统一单页工坊、余额查询与任务接口 |
| `sticker_studio.py` | 贴片与商品定制核心引擎（DeepSeek 方案规划、多形态前景、分层渲染、ZIP 打包、15 国翻译） |
| `runninghub_scene.py` | RunningHub Seedream 5.5 文生图/图生图调用、自适应色幕选择与精准抠图 |
| `rh_h3.py` | RunningHub 客户端封装与多 Key 自动故障转移（余额/鉴权/队列满容错） |
| `sticker_fonts.py` / `sticker_text_layout.py` / `sticker_typography.py` | 多语种字体路由、横竖排自动换行缩字、套装艺术字效渲染 |
| `static/sticker_studio.html` | 统一单页 Web 工作台（商品定制、素材库、60fps 拖拽缩放预览、翻译面板） |
| `static/sticker-fonts/` | 内置 Google Noto 多语种 OFL 字体与毛笔艺术字体 |
| `static/sticker-presets/` | 内部几何版式引导参考图（供 RunningHub 贴片布局对齐） |
| `deploy/h3livebg.service` | systemd 后台常驻服务模板 |

---

## 🚀 快速开始

### 1. 环境准备

- **Python**: `3.10+`
- **网络**: 可访问 `www.runninghub.cn` 与 `api.deepseek.com`
- **中文字体（推荐）**: Linux 服务器建议安装 `fonts-noto-cjk` 以获得最佳中文粗体/衬线排版效果

```bash
git clone https://github.com/ZR-AI/Background-Designer.git
cd Background-Designer

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. 配置密钥

复制环境变量模板并填入 RunningHub 与 DeepSeek 密钥：

```bash
cp .env.example .env
```

编辑 `.env`：

```dotenv
# RunningHub 主密钥（支持配置多个备用 key，遇到队列满或余额不足自动切换）
RH_API_KEY=你的_runninghub_api_key
# RH_API_KEYS=备用key1,备用key2

# DeepSeek 密钥（用于商品视觉分析、方案规划与 15 国语言批量翻译）
DEEPSEEK_API_KEY=你的_deepseek_api_key

# 服务监听端口
PORT=3099
```

<details>
<summary>查看完整环境变量说明</summary>

| 变量 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `RH_API_KEY` | — | RunningHub 主 API Key（必填，也支持逗号分隔多个 key） |
| `RH_API_KEYS` | — | 可选，逗号分隔的备用 RunningHub Key 列表，自动故障转移 |
| `DEEPSEEK_API_KEY` | — | DeepSeek API Key（必填），也可配置在 `~/.dsh/.credentials.yaml` |
| `PORT` | `3099` | Web 服务监听端口 |
| `BREFNET_PY` / `BREFNET_WEIGHT` / `BREFNET_MODULE` | — | 可选，本地 BiRefNet 抠图配置（未配置时自动使用在线/色幕链路） |

</details>

### 3. 启动服务

```bash
./start.sh          # 默认在 0.0.0.0:3099 启动
./start.sh 8099     # 指定端口启动
```

浏览器打开 `http://127.0.0.1:3099/`（或 `http://<服务器局域网IP>:3099/`）即可开始使用。右上角显示 **RunningHub 就绪 / 余额** 即表示密钥配置生效。

<details>
<summary>使用 systemd 后台常驻部署（可选）</summary>

```bash
sudo cp deploy/h3livebg.service /etc/systemd/system/
# 按实际项目路径修改 WorkingDirectory 与 ExecStart
sudo systemctl daemon-reload
sudo systemctl enable --now h3livebg
```

</details>

---

## 📡 核心 API 接口

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `GET` | `/` · `/sticker-studio` | 统一单页直播间布景与贴片工作台 |
| `GET` | `/api/points` | 查询当前 RunningHub 账户余额与点数 |
| `POST` | `/api/sticker-studio/product-images` | 上传 1–5 张商品参考图（自动 EXIF 纠偏与压缩） |
| `POST` | `/api/sticker-studio/jobs` | 发起商品定制或随机素材生成任务（支持 `display_layout` / `generate_backdrop` / `generate_foreground`） |
| `GET` | `/api/sticker-studio/active` | 查询并恢复当前运行中的生成批次 |
| `GET` | `/api/sticker-studio/library` | 获取「商品定制」与「随机素材」素材库列表 |
| `DELETE` | `/api/sticker-studio/library/{batch_id}/{style_id}` | 删除指定素材套组 |
| `POST` | `/api/sticker-studio/jobs/{job_id}/{style_id}/layers` | 获取可拖拽缩放的独立透明图层与默认归一化坐标 |
| `POST` | `/api/sticker-studio/jobs/{job_id}/{style_id}/render` | 按当前文案、语言、排版与拖拽坐标渲染 `preview` / `overlay` / `gradient` / `zip` |
| `POST` | `/api/sticker-studio/translate` | 调用 DeepSeek 将全套贴片文案批量翻译至目标语言（支持 15 种语言） |

---

## ❓ 常见问题

<details>
<summary><b>1. 提示 <code>TASK_QUEUE_MAXED</code> 或等待时间较长？</b></summary>
RunningHub 账号当前并发任务已达上限。系统内置最长 180 秒自动排队等待，若配置了 <code>RH_API_KEYS</code> 备用密钥也会自动切换重试。
</details>

<details>
<summary><b>2. 如何在数字人直播间中叠加使用导出的素材？</b></summary>
下载 ZIP 素材包后，在 OBS 或数字人推流软件中按从底到顶的图层顺序摆放：<b><code>ai-background.png</code>（背景底板） → 数字人透明视频流 → <code>components/scene_fg.png</code>（商品前景） → 贴片组件 PNG</b>，即可实现主播站在商品与贴片后方的真实纵深效果。
</details>

<details>
<summary><b>3. 为什么生成抹布/衣物时不再出现桌子和展台？</b></summary>
「前景陈列」默认开启 <b>AI 智能匹配（auto）</b>，系统会识别商品软硬材质并自动切换为「自然悬挂」「篮筐软陈列」等形态。如果你希望强制使用台面展台，可在生成面板的「前景陈列」下拉框中手动选择「阶梯错层展台」或「扇形台面展台」。
</details>

---

<div align="center">
  <sub>Built with FastAPI · RunningHub Seedream 5.5 · DeepSeek · Pillow · Google Noto Fonts</sub>
</div>
