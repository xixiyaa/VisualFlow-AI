# 电商产品图 AI 工作流桌面版 v10

这是 CustomTkinter 桌面 UI 版本，双击运行后直接打开软件窗口，不需要浏览器。

## 这一版重构内容

- 从旧版串行 `Agent1 -> Agent2 -> Agent3 -> 统一生图` 改成三条独立流水线：
  - `SKU图 Agent`：生成 3 张 SKU 图提示词，并调用对应 SKU 生图模型。
  - `主图 Agent`：生成 5 张主图提示词，并调用对应主图生图模型。
  - `详情页 Agent`：生成 12 张详情页提示词，并调用对应详情页生图模型。
- 三个任务都可以单独开启/关闭。
- 开启哪个提示词 Agent，就会自动运行对应的生图模型。
- 三条开启的任务会并行运行，适合同时生成 SKU、主图、详情页。
- 首页可上传产品图片、产品名称、产品介绍。
- 提示词 Agent 会读取全部上传图片 + 商品名称 + 商品介绍。
- 生图 Agent 最多读取 10 张参考图，可在图片列表里手动勾选要喂给生图模型的图片。
- 每个任务可选择：
  - 清晰度：`1K / 2K / 4K`
  - 比例：`1:1 / 3:4 / 4:3 / 16:9 / 9:16 / 2:3 / 3:2`
  - 失败重试次数：`0-5`
- 每次生图都会在「图片预览」里显示：
  - 生成图片
  - 完整喂给生图模型的提示词
  - 本次生图读取的参考图片列表
  - 输出文件夹和图片路径
- 输出自动分文件夹：
  - `outputs/SKU图/`
  - `outputs/主图/`
  - `outputs/详情页/`
- 内置测试功能：
  - 单独测试某个提示词 Agent 的 output
  - 粘贴一段提示词单独测试某个生图模型
  - 打开顶部「测试模式/不调用模型」后，不消耗 API，直接生成占位图测试完整流程

## Windows 运行

第一次使用：

1. 解压 zip
2. 双击 `install_and_run_windows.bat`

以后使用：

- 双击 `run_windows.bat`

也可以手动运行：

```powershell
python -m venv .venv
.\.venv\Scripts\activate
python -m pip install -r requirements.txt
python app.py
```

## Mac 运行

第一次使用：

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 app.py
```

以后使用：

- 双击 `run_mac.command`

## 模型接口说明

提示词模型默认按 OpenAI 兼容接口调用：

```text
{Base URL}/chat/completions
```

生图模型会在 `app.py` 里自动识别常见 API：

- OpenAI 兼容 `/images/generations`
- OpenAI `gpt-image-*` 带参考图时自动尝试 `/images/edits`
- OpenRouter `/chat/completions` + `modalities=["image"]`
- Gemini `generateContent`
- Stability 常见 `stable-image` 接口

如果你后面要接即梦、豆包、Coze、ComfyUI、Liblib 等特殊接口，主要改 `app.py` 里的这些函数：

- `detect_image_api()`
- `call_image_model()`
- `call_openai_image_generation()`
- `call_openrouter_image()`
- 或新增自己的 `call_xxx_image()`

## 提示词文件

提示词都在 `prompts/` 文件夹中，可以直接编辑，也可以在软件里编辑保存：

- `prompts/sku_system.txt`
- `prompts/sku_user.txt`
- `prompts/main_system.txt`
- `prompts/main_user.txt`
- `prompts/detail_system.txt`
- `prompts/detail_user.txt`

## 配置文件

模型配置保存在：

```text
config.json
```

为了安全，正式使用时不要把带 API Key 的 `config.json` 发给别人。
