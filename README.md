# H3 直播间布景生成器（LiveBG）

页面默认打开「海报直播素材」。商品图可一次多选，也可分次追加，每组最多 5 张。页面逐张显示已上传的图片，打开历史任务时可看到当时使用的图片组。确认后点击「生成直播素材」。

1. DeepSeek 读取商品图和 RunningHub 应用 `2061830392012955649` 的默认提示词，生成适合商品的标题、标语和海报提示词。该应用生成竖屏海报作为背景。
2. 现有 MiniMax H3 工作流接收商品参考图，生成带商品的展台，再去掉纯色衬底，保存透明前景。
3. DeepSeek 看实际背景和前景并润色合成提示词。RunningHub 应用 `2032501232161525762` 根据这些参考图生成整图。

每次任务的 `out/jobs/<任务ID>/` 提供 `background.png`、`foreground.png` 和 `composite.png`。素材区支持单张下载。接口调用时，在 `POST /api/generate` 中传入商品 `id` 和 `"scene_mode": "poster"`。

页面的「原直播间布景」入口提供以下流程。

```
商品图（1~5 张，可多品）
 → DS 现写背景场景
 → MiniMax H3-Image 生成整图（9:16，带台面 + 台面商品 + 墙面陈列）
 → 台面校验（没有展示台就换种子重抽）
 → Qwen-Image 2.1 自适应拆分：透明前景（桌台）+ 补墙背景
 → 3 张商品堆叠透明图（+ 贴台预览）
 → 4 张贴片（2 横幅 + 1 标语 + 1 角标，文案由 DS 现写）
```

商品上传区可额外添加一张「参考场景图」。DeepSeek 提取截图的布局、材质和光照，忽略其中的人物、商品、文字和直播界面，再结合当前商品信息设计布景。H3 接收布景文字和当前商品图。留空或场景读图失败时，使用原来的自动布景流程。

## 1. 环境要求

| 项 | 说明 |
| --- | --- |
| Python | 3.10+ |
| 系统工具 | `tesseract-ocr`（可选，OCR 校验用） |
| 网络 | 能访问 `api.deepseek.com`、`www.runninghub.cn` |
| 账号 | RunningHub API Key（画图）、DeepSeek API Key（写文案/看图） |

安装依赖：

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

## 2. 配置

复制 `.env.example` 为 `.env` 并填值，或者直接导出环境变量：

```bash
export RH_API_KEY=你的_runninghub_key
export DEEPSEEK_API_KEY=你的_deepseek_key
export PORT=3099
```

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `RH_API_KEY` | — | RunningHub API Key（必填） |
| `DEEPSEEK_API_KEY` | — | DeepSeek API Key（必填；也可写在 `~/.dsh/.credentials.yaml`） |
| `PORT` | `3099` | 监听端口 |
| `H3_PIPELINE2` | `1` | 新链路（SAM3/商品抠图 + 形态判定） |
| `H3_PIPELINE2_BG` | `0` | 背景是否走 pipeline2（默认走整图链路） |
| `H3_Q21_SPLIT` | `1` | 用 Qwen2.1 拆分前景/背景 |
| `H3_ROOM` | `1` | 一次生成整间直播间（含台面+商品） |
| `H3_Q21_STICKER` | `1` | 贴片用 Qwen2.1（失败回退 H3） |
| `H3_SHOW_PRODUCT` | `0` | 是否在界面暴露商品图功能 |
| `BREFNET_PY` / `BREFNET_WEIGHT` / `BREFNET_MODULE` | — | 可选：本地 BiRefNet 抠图（不配就走在线 SAM3） |

RunningHub 密钥通过 `RH_API_KEY` 环境变量配置，`start.sh` 可从 `.env` 读取。本机迁移的旧配置存放于 `.runninghub-key`，作为环境变量缺失时的备用来源。

## 3. 启动

```bash
./start.sh                # 默认端口 3099
./start.sh 8099           # 在端口 8099 启动
```

启动脚本读取项目里的 `.env`，优先使用项目里的 `.venv`。也可通过 `H3_ENV_FILE` 和 `H3_PYTHON` 指定配置文件和 Python 解释器。

服务监听 `0.0.0.0`。同一局域网里的设备打开 `http://<服务器局域网 IP>:<端口>/`，本机可用 `http://127.0.0.1:<端口>/`。

## 4. 用 systemd 常驻（可选）

```bash
sudo cp deploy/h3livebg.service /etc/systemd/system/
# 按实际路径修改 WorkingDirectory / ExecStart
sudo systemctl daemon-reload
sudo systemctl enable --now h3livebg
```

`deploy/h3livebg.service` 已给出模板。

## 5. 目录说明

| 目录 | 内容 |
| --- | --- |
| `static/` | 前端页面（`index.html`） |
| `hosts/` | 主播抠图素材（`cut_*.png`） |
| `vendor/` | `runninghub_client.py`（RunningHub 客户端） |
| `uploads/` | 上传的商品图 |
| `fg/` | 商品抠图、贴片等素材缓存 |
| `out/jobs/<任务ID>/` | 每次生成的背景图、分层、摆拍图、合成图 |

以上三个运行目录会自动创建，可随时清空（只影响历史缓存）。

## 6. 主要接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/upload` | 上传商品图（`files` 多文件） |
| POST | `/api/scene-reference` | 上传一张可选的参考场景图（`file`），返回参考图 ID 和预览地址 |
| POST | `/api/analyze` | 商品分析（品类/材质/配色/风格） |
| POST | `/api/generate` | 生成布景（`id`、`count`、`aspect`、可选 `scene_reference_id` 等） |
| GET | `/api/job/{job_id}` | 任务状态与结果 |
| POST | `/api/compose` | 主播合成（含自动拆分前景） |
| POST | `/api/splitjob` | 手动拆分某张背景（前景/背景） |
| GET | `/api/assets/{job_id}` | 素材清单 |
| POST | `/api/stickers/{pid}` | 生成贴片 |

## 7. 成本与耗时（参考）

| 步骤 | 点数 | 时间 |
| --- | --- | --- |
| 整图生成 | ~10 | 1.5–3 min |
| 拆分（1 张） | ~20 | 2–4 min |
| 商品堆叠透明 ×3 | ~30 | 2–4 min |
| 贴片 ×4 | ~40 | 2–3 min |
| **合计** | **~110** | **6–10 min** |

## 8. 常见问题

| 现象 | 原因 / 处理 |
| --- | --- |
| `TASK_QUEUE_MAXED` | RunningHub 队列满，程序会排队等待，稍候即可 |
| 任务显示“生成失败” | 看 `out/app.log`；常见是密钥失效或余额不足 |
| 分层不对 | 点素材区「拆分第 1 张（前景/背景）」重拆；程序带 DS 校验+重试+兜底清理 |
| 贴片带文字错误 | 贴片由 Qwen2.1 生成，仍有概率出错，可重跑 |
| 没有台面 | 生成后会校验，没有台面会自动换种子重抽（最多 4 次） |


## 9. 自检清单（部署后 3 分钟）

1. 打开 `http://IP:PORT/`，界面正常
2. 右上角「RunningHub 就绪 / 余额」是否显示数字 → Key 可用
3. 传一张商品图 → 点「开始布景」→ 进度是否推进
4. 生成完素材区应有：背景图 1、分层 1 组、商品透明图 3、贴片 4
5. 点「合成」是否能出「人 + 台面」合成图

任一步失败，先看 `out/app.log` 末尾报错。
