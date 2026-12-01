# H3 直播间布景生成器（LiveBG）

## 直播间贴片素材

从首页点击「直播间贴片素材」，或打开 `/sticker-studio`。点击「运行生成」可获得三套素材。每套包括顶部主标题牌、副横幅、左侧贴片、含三格的右侧卡片和底栏。预览默认使用与套装配色一致的渐变背景，中央保留主播空间。也可切换白底或透明底。

素材库自动收录以前和新批次里生成成功的套装，也可直接选用三套内置示例。素材保存在项目服务器上，重启服务后仍可使用。选中一套后，逐个填写组件的文案。系统根据该套素材匹配字体、文字色和描边，并在组件范围内自动缩放字号。同一浏览器保存各套文案草稿，刷新或重开标签页可继续编辑。

文案样式默认使用「随套装艺术字」。贝母和缎带套装使用柔和的珠光浮雕字，海滨水彩和宣纸套装的主标题可使用笔触字形并按套装上色，其他主题也会搭配相应的轮廓和质感。正文、副标题和小卡采用较轻的效果。也可切换「简洁字」。预览、整图和组件导出使用同一排版设置，文案在服务器本地渲染。

左侧贴片及右侧上、中、下三格可分别选择横排或竖排。每格最多输入 40 个字符，横排按可用宽度自动换行，竖排从上到下写、列从右到左排。可在输入框内按回车指定新行或新列。版式跟随当前套装的文案草稿保存，也会应用到导出的组件和整图。

可在「搭配组件」为背景底图、顶部主标题、副横幅、左侧贴片、右侧三格卡、底部商品展台和底栏分别选择来源或设为「不显示」。素材库将「生成素材」「AI自动布景」「内置示例」分栏管理，互不混杂；在「AI自动布景」生成的商品海报背景、透明商品展台和左右竖牌会自动收录，既可单独选用，也可与贴片素材跨套自由搭配。组合和文案随当前套装的浏览器草稿保存。

可单独下载 **1440 × 2560** 的渐变整图或透明整图。ZIP 中的 `blank-components/` 含五张始终无字的透明原始底板，`components/` 含按当前文案排版后的透明组件，同时提供独立渐变背景、渐变整图、透明整图和白底预览。

配置 `OPENAI_API_KEY` 后，每批调用一次 GPT 设计三套风格和提示词，再各调用一次生图模型生成底板。在页面点击「重新运行」时会选用与上一批不同的设计方向。提示词规划沿用 `OPENAI_SCENE_TEXT_MODEL`，生图沿用 `OPENAI_SCENE_IMAGE_MODEL` 和 `OPENAI_SCENE_IMAGE_QUALITY`。未配置密钥时，每次运行都载入同三套可编辑的内置示例。中文排版建议安装 Noto Sans CJK 和 Noto Serif CJK。批次文件保存于 `out/sticker-studio/<批次ID>/`。

## RunningHub + DeepSeek

在服务端 `.env` 配置 `RH_API_KEY` 和 `DEEPSEEK_API_KEY`，重启服务。在首页的「AI 自动布景」或「直播间贴片素材」页面选择「RunningHub + DeepSeek」。也可以选择原有的 OpenAI 方式。

- DeepSeek Flash 负责识别商品、生成文案和设计提示词。贴片工坊运行时由它为当前批次设计三套风格。
- RunningHub Seedream 5.5 文生图应用 `2121561281105850370` 生成直播背景。
- RunningHub Seedream 5.5 图生图应用 `2120340341193793538` 生成商品前景及左右贴片。贴片工坊也用这个应用，输入包含五块无字组件的排版参考图，按本批风格重新设计底板。
- 这两个应用的公开配置没有透明背景参数。需要透明层时，由项目请求纯色色幕并在本地抠图。贴片工坊单独校验板件分离和色幕残留，失败的套装会显示原因。实际生图提示词和平台原图保存在对应批次的 `diagnostics/` 目录。

接口调用时，商品布景在 `POST /api/generate` 的原请求中添加 `"image_provider": "runninghub"`，`scene_mode` 仍使用兼容值 `openai_scene`。贴片工坊使用 `POST /api/sticker-studio/jobs?provider=runninghub`。

## OpenAI 自动布景

在项目的 `.env` 中设置 `OPENAI_API_KEY`，重启 `./start.sh`。打开页面，选择「AI 自动布景」中的 OpenAI 方式，上传 1–5 张商品图，点击生成。可一次多选或分次追加，多图时每件不同商品上传一张。这个模式只需 OpenAI 的密钥，配置后页面会默认选中。

1. GPT 通过 Responses API 按顺序读取每张商品图，识别各自的外观和包装，自动生成适合整组商品的中文主标题、商品名条，以及配套的背景和前景提示词。
2. OpenAI Image API 先生成竖版电商海报背景，中央保留数字人口播位置。再参考所有原始商品图和海报配色，生成底部的透明展台前景。单图按「阶梯错层」或「扇形陈列」摆放三件同款商品。多图自动使用「多商品自由陈列」，根据不同商品的形状和相对大小做高低错层、分组并排或适当堆叠，提示词要求每种商品至少出现一件。
3. 后端把两个图层放到同一张 **1440 × 2560** 画布上，直接叠加生成预览。数字人口播的叠放顺序从底到顶为 **背景 → 数字人透明图层 → 展台与商品前景**。
4. 默认勾选「生成左右竖版贴片」。基础素材可下载后，GPT 读取这次生成的背景，分析颜色、光效和两侧可用位置。生图模型生成配套的窄长竖牌，项目将「甄选正品」「快速送达」「火爆甩卖」「先到先得」的四个字分别从上到下排版。左右各两张竖牌，从标题下方紧凑排到商品上方，中央留给数字人。启用时额外调用一次读图和一次生图。

素材区可分别下载 `scene_background.png`、`scene_foreground.png` 和 `scene_preview.png`，也可查看生图提示词。贴片完成后会增加 `stickers/scene_stickers.png`（透明贴片层）和 `stickers/scene_decorated.png`（含贴片整图）。合成数字人时，可在商品前景上方再叠加透明贴片层。贴片生成失败时，仍可下载基础素材。

图层和包含提示词的 `job.json` 保存在 `out/jobs/<任务ID>/`。默认文本模型是 `gpt-6.2-sol`，图像模型是 `gpt-image-2.6-flare`，画质是 `medium`。更换图像模型时，需要支持 1440 × 2560 和透明背景输出。贴片中文排版使用系统中文字体，例如 Noto Sans CJK SC。

通过接口调用时，向 `POST /api/upload` 提交 `scene_mode=openai_scene` 和 1–5 张同名 `files` 表单文件。单图也接受 `file` 字段。分次上传时传入上一组的 `previous_id`，并使用追加后返回的新 ID。随后向 `POST /api/generate` 提交 `{"id":"<商品组ID>","scene_mode":"openai_scene"}`。单图的可选字段 `display_layout` 支持 `tiered`（默认阶梯错层）和 `fan`（扇形陈列），多图会自动使用 `mixed`（多商品自由陈列）。传入 `"stick": false` 可跳过左右贴片。用 `GET /api/job/{job_id}` 查看进度、`scene_plan` 和 `sticker_plan`，用 `GET /api/assets/{job_id}` 获取素材。

## 自带背景

选择「自带背景」。上传一张背景，或在下拉框选择已保存的背景，再上传 1–5 张商品图。背景保存为本地 PNG，服务重启后可继续选择。可选文案语言、价格和独立贴片。

1. DeepSeek 同时读取背景和商品图，为展台造型、配色、光线及商品陈列润色提示词。沿用 MiniMax H3 工作流生成展台与商品，抠出透明前景并贴齐画布底部。
2. DeepSeek 根据商品图生成标题，参考背景的配色设计横幅。本地把标题排版到独立横幅。勾选贴片时，继续沿用原贴片生成器输出各张贴片。
3. DeepSeek 润色融合提示词，RunningHub 应用 `2032501232161525762` 接收背景和前景。最终整图借用融合结果的边缘光影，把全宽商品前景固定在底部、独立横幅固定在顶部，保留中间的直播空间。

素材区可下载原背景、透明前景、顶部横幅、贴片、工作流融合图和最终整图。背景库保存在 `uploads/backgrounds/`，各任务输出保存在 `out/jobs/<任务ID>/`。

接口调用时，向 `POST /api/backgrounds` 上传表单字段 `file`，用 `GET /api/backgrounds` 查询已保存素材。向 `POST /api/generate` 传入商品 `id`、`"scene_mode": "layered"` 和 `background_id`，可指定 `lang`、`price` 和 `stick`。

## 自动海报

页面的「自动海报」可从商品图生成背景。商品图可一次多选，也可分次追加，每组最多 5 张。大标题按所选语言生成，靠近画布最上沿。价格可选填，填写后带货币符号并入标题。「自定义海报文字」按行输入，单独生成文案贴片。打开历史任务时会恢复当时的输入。

1. DeepSeek 读取商品图和 RunningHub 应用 `2061830392012955649` 的默认提示词，设计 3D 卡通海报的艺术字标题、满版渐变底色和四周插画。中央显露连续的底色，留作主播空间。
2. 现有 MiniMax H3 工作流接收商品参考图，按商品体积、品类和包装形态生成分组错层的展台陈列，再去掉纯色衬底，保存透明前景。
3. DeepSeek 看实际背景和前景并润色合成提示词。RunningHub 应用 `2032501232161525762` 根据这些参考图生成整图。
4. 填写自定义文字时，DeepSeek 读取实际背景，参考配色、材质和字形写贴片提示词，并结合整图找摆放位置。沿用旧流程的贴片工作流生成透明 PNG，再将贴片叠到整图。

每次任务的 `out/jobs/<任务ID>/` 提供 `background.png`、`foreground.png` 和 `composite.png`。有自定义文案时还提供独立的 `custom_sticker.png`。素材区支持单张下载。接口调用时，在 `POST /api/generate` 中传入商品 `id` 和 `"scene_mode": "poster"`，可一并传入 `lang`、`price` 和多行字符串 `extra_copy`。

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
| 网络 | OpenAI 自动布景访问 `api.openai.com`，其他模式访问 `api.deepseek.com`、`www.runninghub.cn` |
| 账号 | OpenAI 自动布景使用 OpenAI API Key，其他模式使用 RunningHub 和 DeepSeek API Key |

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
| `OPENAI_API_KEY` | — | OpenAI 自动布景所需的服务端密钥 |
| `RH_API_KEY` | — | 使用 RunningHub 的模式所需主密钥（也支持逗号分隔多个 key） |
| `RH_API_KEYS` | — | 可选：RunningHub 备用密钥列表（逗号分隔）；当当前 key 队列满、余额不足或失效时自动切换 |
| `DEEPSEEK_API_KEY` | — | 使用 DeepSeek 的模式所需密钥，也可写在 `~/.dsh/.credentials.yaml` |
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
| `uploads/` | 上传的商品图和本地背景库 |
| `fg/` | 商品抠图、贴片等素材缓存 |
| `out/jobs/<任务ID>/` | 每次生成的背景图、分层、摆拍图、合成图 |

运行目录会自动创建。`uploads/backgrounds/` 存放用户保存的背景素材。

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
