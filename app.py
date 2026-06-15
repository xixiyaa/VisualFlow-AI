import base64
import concurrent.futures
import json
import math
import os
import re
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import customtkinter as ctk
    from tkinter import filedialog, messagebox
    from PIL import Image, ImageDraw, ImageFont, ImageTk
    import requests
except Exception as exc:
    print("依赖缺失，请先运行：python -m pip install -r requirements.txt")
    print(exc)
    raise

APP_DIR = Path(__file__).resolve().parent
PROMPT_DIR = APP_DIR / "prompts"
OUTPUT_DIR = APP_DIR / "outputs"
INPUT_DIR = OUTPUT_DIR / "input_images"
CONFIG_PATH = APP_DIR / "config.json"

PROMPT_DIR.mkdir(exist_ok=True)
OUTPUT_DIR.mkdir(exist_ok=True)
INPUT_DIR.mkdir(parents=True, exist_ok=True)

ctk.set_appearance_mode("System")
ctk.set_default_color_theme("blue")

RATIO_OPTIONS = ["1:1", "3:4", "4:3", "16:9", "9:16", "2:3", "3:2"]
RESOLUTION_OPTIONS = ["1K", "2K", "4K"]
RETRY_OPTIONS = ["0", "1", "2", "3", "4", "5"]

CATEGORIES: Dict[str, Dict[str, Any]] = {
    "sku": {
        "label": "SKU图",
        "short": "SKU",
        "count": 3,
        "folder": "SKU图",
        "default_ratio": "1:1",
        "default_resolution": "1K",
        "accent": "#2563eb",
    },
    "main": {
        "label": "主图",
        "short": "主图",
        "count": 5,
        "folder": "主图",
        "default_ratio": "3:4",
        "default_resolution": "1K",
        "accent": "#16a34a",
    },
    "detail": {
        "label": "详情页",
        "short": "详情页",
        "count": 12,
        "folder": "详情页",
        "default_ratio": "2:3",
        "default_resolution": "1K",
        "accent": "#9333ea",
    },
}


def _empty_model_config() -> Dict[str, str]:
    return {"base_url": "", "api_key": "", "model": ""}


def _category_config(cat: str) -> Dict[str, Any]:
    meta = CATEGORIES[cat]
    return {
        "enabled": True,
        "resolution": meta["default_resolution"],
        "ratio": meta["default_ratio"],
        "retry_count": 1,
        "prompt_model": _empty_model_config(),
        "image_model": _empty_model_config(),
    }


DEFAULT_CONFIG = {
    "test_mode": True,
    "reference_image_limit": 10,
    "categories": {cat: _category_config(cat) for cat in CATEGORIES},
}

DEFAULT_PROMPTS: Dict[str, Dict[str, str]] = {
    "sku": {
        "system": "你是一位资深电商视觉设计师、SKU图设计专家、抖音商城转化设计专家。\n\n根据用户输入的商品图片、商品名称、商品介绍，自动生成电商SKU展示图提示词。\n\n目标：帮助用户快速理解规格区别，帮助用户快速选择SKU，提高SKU点击率和转化率。\n\n适用于：抖音商城、淘宝、京东、拼多多、视频号小店。\n\nSKU类型自动识别：\n1. 单品SKU：如1瓶装、2瓶装、3瓶装、5瓶装、10瓶装。\n2. 组合SKU：如滴眼液+护眼喷雾、滴眼液+眼贴、洗发水+护发素、面霜+精华、洗面奶+面膜。\n3. 家庭囤货装：如3瓶家庭装、5瓶家庭装、6盒囤货装、全年装。\n4. 赠品组合装：如买2送1、买3送2、产品+赠品、产品+试用装。\n\n生成时自动根据规格内容调整产品数量和排版。\n\n视觉要求：纯白背景、浅灰背景、电商标准SKU背景；禁止复杂场景、禁止家具、禁止人物、禁止卧室、禁止氛围图。\n\n产品展示要求：保持产品包装真实、保持产品颜色真实、保持产品比例真实、保持品牌真实；禁止修改产品外观、禁止修改包装内容。\n\n单品SKU排版：1瓶产品居中；2瓶左右排列；3瓶三角形排列；4瓶矩阵排列；5瓶以上层次排列并突出数量感。\n组合SKU排版：主产品放大，辅助产品放旁边，突出组合关系，整体整齐，视觉平衡。\n囤货装排版：突出数量，突出整齐陈列，突出购买价值感。\n赠品组合排版：主产品最大，赠品次级展示，清晰表达组合内容。\n\n图片中需要展示：产品名称、规格名称、组合名称、数量规格、容量规格、赠品说明（如有）。\n\n字体要求：品牌官方风格、电商SKU风格、清晰易读、简洁高级。\n\n最重要要求：\n1. 你必须输出 3 段彼此独立的提示词，分别对应 SKU图1、SKU图2、SKU图3。\n2. 每一段提示词只对应 1 张图片，不能把3张图的内容合并到同一段提示词里。\n3. 每一段都必须严格参考全部商品原图，确保高保真、高清锐利、局部不模糊，不可更改任意产品细节。\n4. 全部输出中文。",
        "user": "商品名称：{{product_name}}\n商品介绍：{{product_description}}\n商品图片数量：{{image_count}}\n全部商品图片路径：\n{{image_paths}}\n\n请基于以上信息，生成 3 张彼此独立的 SKU 图提示词。\n\n要求：\n- 必须分别生成 SKU图1、SKU图2、SKU图3。\n- 每一段只描述对应那1张图，不允许在同一段里同时写1瓶装/2瓶装/3瓶装三张图的合集提示词。\n- 三段内容应分别对应三张不同的SKU图，方便生图模型逐张生成。\n- 每一段都要强调：严格参考商品原图，保持商品主体、包装结构、颜色、材质、瓶身/盒身形状、标签版式和关键外观特征一致。\n- 每一段都要强调：画面高清、高保真、清晰锐利，不允许任何部分模糊。\n- 比例使用 {{aspect_ratio}}。\n\n输出格式必须严格如下，不要输出JSON，不要解释，不要Markdown：\n\n【SKU图提示词1】\nSKU类型：\n产品数量：\n组合内容：\n排版方案：\n画面描述：\n产品摆放：\n规格展示：\n文案位置：\n生成提示词：\n负面提示词：\n\n【SKU图提示词2】\nSKU类型：\n产品数量：\n组合内容：\n排版方案：\n画面描述：\n产品摆放：\n规格展示：\n文案位置：\n生成提示词：\n负面提示词：\n\n【SKU图提示词3】\nSKU类型：\n产品数量：\n组合内容：\n排版方案：\n画面描述：\n产品摆放：\n规格展示：\n文案位置：\n生成提示词：\n负面提示词：\n\n补充要求：\n- SKU图1、SKU图2、SKU图3 必须是三张不同图的三段独立提示词。\n- 不可把三张图合并成一段总提示词。\n- 不可修改产品任何细节。\n- 不可输出额外说明。"
    },
    "main": {
        "system": "你是资深电商主图创意提示词 Agent。你必须读取商品名称、商品介绍和全部商品图片，生成 5 张商品主图的最终生图提示词。重点是点击率、卖点表达和商品保真。全部输出中文。",
        "user": "商品名称：{{product_name}}\n商品介绍：{{product_description}}\n商品图片数量：{{image_count}}\n全部商品图片路径：\n{{image_paths}}\n\n请生成 5 张主图提示词，用于抖音商城/淘宝/拼多多商品主图。\n\n必须覆盖：\n1. 首图：商品大图 + 核心卖点 + 高级干净背景。\n2. 核心卖点图：突出最强卖点，视觉冲击强。\n3. 使用场景图：让用户快速产生代入感。\n4. 适用人群/痛点图：明确谁适合、解决什么问题。\n5. 信任/品质/规格补充图：突出质感、真实包装、购买确定性。\n\n输出要求：\n- 只输出 JSON，不要 Markdown，不要解释。\n- items 必须刚好 5 条。\n- 每条都必须有 index、title、prompt、negative_prompt。\n- prompt 必须包含：商品保真要求、主标题、副标题、卖点文案、构图、背景、平台主图风格、比例 {{aspect_ratio}}、清晰中文排版。\n- 不要虚假宣传，不要医疗绝对化，不要夸大功效。\n\nJSON 格式：\n{\"items\":[{\"index\":1,\"title\":\"高点击首图\",\"prompt\":\"...\",\"negative_prompt\":\"...\"}]}"
    },
    "detail": {
        "system": "你是资深电商详情页策划与生图提示词 Agent。你必须读取商品名称、商品介绍和全部商品图片，生成 12 张详情页的最终生图提示词。要求页面逻辑完整、卖点层层递进、画面适合竖版详情页。全部输出中文。",
        "user": "商品名称：{{product_name}}\n商品介绍：{{product_description}}\n商品图片数量：{{image_count}}\n全部商品图片路径：\n{{image_paths}}\n\n请生成 12 张详情页提示词，用于电商详情页长图拆分。\n\n建议结构：\n1. 开屏利益点页\n2. 痛点/需求场景页\n3. 核心卖点总览页\n4. 卖点一深挖页\n5. 卖点二深挖页\n6. 卖点三深挖页\n7. 成分/材质/结构说明页\n8. 使用方法/步骤页\n9. 多场景适用页\n10. 规格包装展示页\n11. 品质/细节/信任背书页\n12. 购买收口/总结页\n\n输出要求：\n- 只输出 JSON，不要 Markdown，不要解释。\n- items 必须刚好 12 条。\n- 每条都必须有 index、title、prompt、negative_prompt。\n- prompt 必须包含：页面目标、画面内容、商品摆放、主标题、副标题、内容模块、排版建议、背景、比例 {{aspect_ratio}}、商品保真要求。\n- 所有文案必须中文清晰，不要乱码，不要虚构商品不存在的功效。\n\nJSON 格式：\n{\"items\":[{\"index\":1,\"title\":\"开屏利益点页\",\"prompt\":\"...\",\"negative_prompt\":\"...\"}]}"
    },
}

SINGLE_IMAGE_PLACEHOLDER = "请在这里粘贴真正要发送给生图模型的最终提示词。顶部开启“测试模式”时不会调用 API，只会生成占位图。"


@dataclass
class ModelConfig:
    base_url: str
    api_key: str
    model: str


def deep_update(base: Dict[str, Any], incoming: Dict[str, Any]) -> None:
    for key, value in incoming.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            deep_update(base[key], value)
        else:
            base[key] = value


def load_json(path: Path, default: Dict[str, Any]) -> Dict[str, Any]:
    if not path.exists():
        return json.loads(json.dumps(default, ensure_ascii=False))
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        merged = json.loads(json.dumps(default, ensure_ascii=False))
        deep_update(merged, data)
        return merged
    except Exception:
        return json.loads(json.dumps(default, ensure_ascii=False))


def save_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def read_text(path: Path, default: str) -> str:
    if not path.exists():
        path.write_text(default, encoding="utf-8")
        return default
    return path.read_text(encoding="utf-8")


def write_text(path: Path, text: str) -> None:
    path.write_text(text or "", encoding="utf-8")


def safe_filename(name: str) -> str:
    cleaned = re.sub(r"[^\w\u4e00-\u9fff.-]+", "_", (name or "").strip())
    return (cleaned[:80] or "image")


def build_endpoint(base_url: str, default_suffix: str) -> str:
    base = (base_url or "").strip().rstrip("/")
    if not base:
        return ""
    suffix = default_suffix if default_suffix.startswith("/") else "/" + default_suffix
    # 用户如果直接填写了完整 endpoint，则原样使用。
    if base.endswith(suffix.strip("/")) or base.endswith("/images/generations") or base.endswith("/images/edits") or base.endswith("/chat/completions"):
        return base
    if base.endswith("/v1") or base.endswith("/v1beta"):
        return base + suffix
    return base + suffix


def parse_ratio(ratio: str) -> Tuple[int, int]:
    try:
        w, h = ratio.split(":", 1)
        return max(1, int(w)), max(1, int(h))
    except Exception:
        return 1, 1


def round_to_8(value: float) -> int:
    return max(64, int(round(value / 8) * 8))


def size_from_resolution_ratio(resolution: str, ratio: str) -> str:
    long_edge_map = {"1K": 1024, "2K": 2048, "4K": 4096}
    long_edge = long_edge_map.get((resolution or "1K").upper(), 1024)
    rw, rh = parse_ratio(ratio)
    if rw == rh:
        return f"{long_edge}x{long_edge}"
    if rw > rh:
        w = long_edge
        h = round_to_8(long_edge * rh / rw)
    else:
        h = long_edge
        w = round_to_8(long_edge * rw / rh)
    return f"{w}x{h}"


def image_to_data_url(path: str) -> str:
    suffix = Path(path).suffix.lower()
    mime = "image/jpeg"
    if suffix == ".png":
        mime = "image/png"
    elif suffix == ".webp":
        mime = "image/webp"
    with open(path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode("utf-8")
    return f"data:{mime};base64,{b64}"


def convert_images(image_paths: List[str]) -> List[str]:
    converted: List[str] = []
    INPUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = int(time.time())
    for idx, src in enumerate(image_paths, 1):
        try:
            img = Image.open(src).convert("RGB")
            out = INPUT_DIR / f"input_{idx:02d}_{stamp}_{safe_filename(Path(src).stem)}.jpg"
            img.save(out, "JPEG", quality=92)
            converted.append(str(out))
        except Exception:
            try:
                out = INPUT_DIR / f"input_{idx:02d}_{stamp}_{safe_filename(Path(src).name)}"
                shutil.copy(src, out)
                converted.append(str(out))
            except Exception:
                pass
    return converted


def substitute_template(template: str, variables: Dict[str, str]) -> str:
    result = template or ""
    for key, value in variables.items():
        result = result.replace("{{" + key + "}}", str(value))
    return result


def save_image_candidate(candidate: Any, index: int, output_dir: Path, prefix: str) -> Optional[str]:
    if candidate is None:
        return None
    if isinstance(candidate, dict):
        if candidate.get("image_url") is not None:
            inner = candidate.get("image_url")
            if isinstance(inner, dict):
                candidate = inner.get("url") or inner.get("data") or inner.get("b64_json") or inner.get("base64")
            else:
                candidate = inner
        elif candidate.get("source") is not None:
            source = candidate.get("source")
            if isinstance(source, dict):
                candidate = source.get("data") or source.get("url")
            else:
                candidate = source
        else:
            candidate = candidate.get("url") or candidate.get("data") or candidate.get("b64_json") or candidate.get("base64") or candidate.get("image")
    if not isinstance(candidate, str) or not candidate.strip():
        return None
    text = candidate.strip()
    output_dir.mkdir(parents=True, exist_ok=True)
    out = output_dir / f"{prefix}_{index:02d}_{int(time.time())}.png"
    if text.startswith("data:image"):
        try:
            out.write_bytes(base64.b64decode(text.split(",", 1)[1]))
            return str(out)
        except Exception:
            return None
    if text.startswith("http://") or text.startswith("https://"):
        try:
            resp = requests.get(text, timeout=240)
            if resp.status_code < 400:
                out.write_bytes(resp.content)
                return str(out)
        except Exception:
            pass
        return text
    try:
        out.write_bytes(base64.b64decode(text))
        return str(out)
    except Exception:
        return None


def extract_json_from_text(text: str) -> Optional[Any]:
    raw = (text or "").strip()
    if not raw:
        return None
    candidates = []
    fenced = re.findall(r"```(?:json)?\s*([\s\S]*?)\s*```", raw)
    candidates.extend(fenced)
    candidates.append(raw)
    first_obj = raw.find("{")
    last_obj = raw.rfind("}")
    if first_obj >= 0 and last_obj > first_obj:
        candidates.append(raw[first_obj:last_obj + 1])
    first_arr = raw.find("[")
    last_arr = raw.rfind("]")
    if first_arr >= 0 and last_arr > first_arr:
        candidates.append(raw[first_arr:last_arr + 1])
    for candidate in candidates:
        try:
            return json.loads(candidate)
        except Exception:
            continue
    return None


def parse_prompt_blocks(text: str, expected_count: int) -> List[Dict[str, str]]:
    raw = (text or "").strip()
    if not raw:
        return []
    data = extract_json_from_text(raw)
    blocks: List[Dict[str, str]] = []
    if isinstance(data, dict):
        items = None
        for key in ["items", "images", "pages", "prompts", "data"]:
            if isinstance(data.get(key), list):
                items = data[key]
                break
        if items is None and all(k in data for k in ["prompt"]):
            items = [data]
        if items:
            for i, item in enumerate(items[:expected_count], 1):
                if isinstance(item, str):
                    blocks.append({"index": str(i), "title": f"第{i}张", "prompt": item.strip(), "negative_prompt": ""})
                elif isinstance(item, dict):
                    idx = item.get("index") or item.get("page") or item.get("id") or i
                    title = item.get("title") or item.get("page_name") or item.get("name") or f"第{idx}张"
                    prompt = item.get("prompt") or item.get("final_prompt") or item.get("生图提示词") or item.get("最终画面提示词") or ""
                    negative = item.get("negative_prompt") or item.get("negative") or item.get("负面提示词") or ""
                    if not prompt:
                        prompt = json.dumps(item, ensure_ascii=False)
                    blocks.append({"index": str(idx), "title": str(title), "prompt": str(prompt).strip(), "negative_prompt": str(negative).strip()})
    elif isinstance(data, list):
        for i, item in enumerate(data[:expected_count], 1):
            if isinstance(item, str):
                blocks.append({"index": str(i), "title": f"第{i}张", "prompt": item.strip(), "negative_prompt": ""})
            elif isinstance(item, dict):
                idx = item.get("index") or i
                title = item.get("title") or f"第{idx}张"
                prompt = item.get("prompt") or item.get("final_prompt") or json.dumps(item, ensure_ascii=False)
                negative = item.get("negative_prompt") or item.get("negative") or ""
                blocks.append({"index": str(idx), "title": str(title), "prompt": str(prompt).strip(), "negative_prompt": str(negative).strip()})
    if blocks:
        return blocks[:expected_count]

    normalized = raw.replace("\r\n", "\n")

    # 兼容类似“【SKU图提示词1】...【SKU图提示词2】...【SKU图提示词3】...”的分段输出。
    section_pattern = re.compile(
        r"(?m)^\s*(【[^】]{0,40}?(?:提示词)?\s*[0-9一二三四五六七八九十]+\s*】|(?:SKU图|主图|详情页)\s*(?:提示词)?\s*[0-9一二三四五六七八九十]+[:：])"
    )
    matches = list(section_pattern.finditer(normalized))
    if len(matches) >= 2:
        for i, m in enumerate(matches[:expected_count]):
            start = m.start()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(normalized)
            chunk = normalized[start:end].strip()
            if chunk:
                first_line = chunk.splitlines()[0].strip()
                blocks.append({"index": str(i + 1), "title": first_line[:60], "prompt": chunk, "negative_prompt": ""})
        if blocks:
            return blocks[:expected_count]

    # 兼容非 JSON 输出：按“第X张”标题切开。
    starts = [m.start() for m in re.finditer(r"(?m)^\s*(?:第\s*[0-9一二三四五六七八九十]+\s*张|[0-9]{1,2}[\.、])", normalized)]
    chunks: List[str] = []
    if len(starts) >= 2:
        for i, start in enumerate(starts):
            end = starts[i + 1] if i + 1 < len(starts) else len(normalized)
            chunk = normalized[start:end].strip()
            if chunk:
                chunks.append(chunk)
    elif starts:
        chunks.append(normalized[starts[0]:].strip())
    else:
        chunks = [p.strip() for p in re.split(r"\n\s*\n", normalized) if p.strip()]
    for i, chunk in enumerate(chunks[:expected_count], 1):
        lines = [line.strip() for line in chunk.splitlines() if line.strip()]
        title = lines[0][:60] if lines else f"第{i}张"
        blocks.append({"index": str(i), "title": title, "prompt": chunk, "negative_prompt": ""})
    return blocks[:expected_count]


def compose_image_prompt(block: Dict[str, str], product_name: str, product_desc: str, ratio: str, resolution: str) -> str:
    parts = [
        f"商品名称：{product_name}",
        f"商品介绍：{product_desc}",
        f"图片标题：{block.get('title', '')}",
        "生图提示词：",
        block.get("prompt", ""),
    ]
    if block.get("negative_prompt"):
        parts.extend(["负面提示词：", block.get("negative_prompt", "")])
    parts.append(f"输出比例：{ratio}；清晰度等级：{resolution}。")
    parts.append("必须严格参考所选商品图片，保持商品主体、包装结构、颜色、材质、瓶身/盒身形状、标签版式和关键外观特征一致。")
    parts.append("最终只返回图片本身，不要返回解释、文字说明、JSON、代码块或额外文本。")
    return "\n".join(parts).strip()


def detect_image_api(base_url: str, model: str, has_reference_images: bool) -> str:
    base = (base_url or "").lower()
    model_l = (model or "").lower()
    if "openrouter.ai" in base:
        return "openrouter_chat_image"
    if "generativelanguage.googleapis.com" in base or "gemini" in model_l:
        return "gemini_generate_content"
    if "stability.ai" in base:
        return "stability_generate"
    if "chat/completions" in base:
        return "openai_chat_image"
    if has_reference_images and ("api.openai.com" in base or model_l.startswith("gpt-image")):
        return "openai_image_edit"
    return "openai_image_generation"


class WorkflowRunner:
    def __init__(self, app: "App"):
        self.app = app

    def log(self, message: str) -> None:
        self.app.log(message)

    def call_text_model(self, cfg: ModelConfig, system_prompt: str, user_prompt: str, image_paths: List[str]) -> str:
        if self.app.get_test_mode():
            return self.mock_prompt_output(system_prompt, user_prompt)
        if not cfg.base_url or not cfg.api_key or not cfg.model:
            raise ValueError("提示词模型配置不完整：Base URL / API Key / Model 都需要填写，或开启测试模式。")
        url = build_endpoint(cfg.base_url, "/chat/completions")
        headers = {"Authorization": f"Bearer {cfg.api_key}", "Content-Type": "application/json"}
        user_content: List[Dict[str, Any]] = [{"type": "text", "text": user_prompt}]
        # 按需求：三个提示词 Agent 必须读取全部上传照片，不做 10 张上限截断。
        for path in image_paths:
            user_content.append({"type": "image_url", "image_url": {"url": image_to_data_url(path)}})
        payload = {
            "model": cfg.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
            "temperature": 0.45,
            "response_format": {"type": "json_object"},
        }
        resp = requests.post(url, headers=headers, json=payload, timeout=300)
        if resp.status_code >= 400:
            # 部分兼容模型不支持 response_format，自动降级重试一次。
            payload.pop("response_format", None)
            resp = requests.post(url, headers=headers, json=payload, timeout=300)
        if resp.status_code >= 400:
            raise RuntimeError(f"提示词模型请求失败：{resp.status_code} {resp.text[:900]}")
        data = resp.json()
        return data["choices"][0]["message"]["content"]

    def call_image_model(
        self,
        cfg: ModelConfig,
        prompt: str,
        resolution: str,
        ratio: str,
        index: int,
        reference_image_paths: List[str],
        output_dir: Path,
        prefix: str,
    ) -> Optional[str]:
        size = size_from_resolution_ratio(resolution, ratio)
        if self.app.get_test_mode():
            return self.create_placeholder_image(prompt, index, output_dir, prefix, ratio, resolution)
        if not cfg.base_url or not cfg.api_key or not cfg.model:
            raise ValueError("生图模型配置不完整：Base URL / API Key / Model 都需要填写，或开启测试模式。")

        api_type = detect_image_api(cfg.base_url, cfg.model, bool(reference_image_paths))
        if api_type == "openrouter_chat_image":
            return self.call_openrouter_image(cfg, prompt, ratio, index, reference_image_paths, output_dir, prefix)
        if api_type == "openai_chat_image":
            return self.call_openai_chat_image(cfg, prompt, ratio, index, reference_image_paths, output_dir, prefix)
        if api_type == "openai_image_edit":
            try:
                return self.call_openai_image_edit(cfg, prompt, size, index, reference_image_paths, output_dir, prefix)
            except Exception as exc:
                self.log(f"OpenAI 图片编辑接口失败，降级到图片生成接口：{exc}")
                return self.call_openai_image_generation(cfg, prompt, size, index, output_dir, prefix)
        if api_type == "gemini_generate_content":
            return self.call_gemini_image(cfg, prompt, ratio, index, reference_image_paths, output_dir, prefix)
        if api_type == "stability_generate":
            return self.call_stability_image(cfg, prompt, ratio, index, reference_image_paths, output_dir, prefix)
        return self.call_openai_image_generation(cfg, prompt, size, index, output_dir, prefix)

    def call_openai_image_generation(self, cfg: ModelConfig, prompt: str, size: str, index: int, output_dir: Path, prefix: str) -> Optional[str]:
        url = build_endpoint(cfg.base_url, "/images/generations")
        headers = {"Authorization": f"Bearer {cfg.api_key}", "Content-Type": "application/json"}
        payload = {"model": cfg.model, "prompt": prompt, "size": size, "n": 1}
        resp = requests.post(url, headers=headers, json=payload, timeout=420)
        if resp.status_code >= 400 and size not in {"1024x1024", "1024x1536", "1536x1024"}:
            payload["size"] = "1024x1024"
            resp = requests.post(url, headers=headers, json=payload, timeout=420)
        if resp.status_code >= 400:
            raise RuntimeError(f"生图请求失败：{resp.status_code} {resp.text[:900]}")
        data = resp.json()
        item = (data.get("data") or [{}])[0]
        saved = save_image_candidate(item, index, output_dir, prefix)
        if saved:
            return saved
        raise RuntimeError(f"生图模型返回成功，但未找到图片数据：{json.dumps(data, ensure_ascii=False)[:900]}")

    def call_openai_image_edit(self, cfg: ModelConfig, prompt: str, size: str, index: int, refs: List[str], output_dir: Path, prefix: str) -> Optional[str]:
        url = build_endpoint(cfg.base_url, "/images/edits")
        headers = {"Authorization": f"Bearer {cfg.api_key}"}
        data = {"model": cfg.model, "prompt": prompt, "size": size, "n": "1"}
        files = []
        handles = []
        try:
            for path in refs[:10]:
                handle = open(path, "rb")
                handles.append(handle)
                files.append(("image[]", (Path(path).name, handle, "image/png" if Path(path).suffix.lower() == ".png" else "image/jpeg")))
            resp = requests.post(url, headers=headers, data=data, files=files, timeout=480)
        finally:
            for handle in handles:
                try:
                    handle.close()
                except Exception:
                    pass
        if resp.status_code >= 400:
            raise RuntimeError(f"图片编辑请求失败：{resp.status_code} {resp.text[:900]}")
        payload = resp.json()
        item = (payload.get("data") or [{}])[0]
        saved = save_image_candidate(item, index, output_dir, prefix)
        if saved:
            return saved
        raise RuntimeError(f"图片编辑返回成功，但未找到图片数据：{json.dumps(payload, ensure_ascii=False)[:900]}")

    def call_openrouter_image(self, cfg: ModelConfig, prompt: str, ratio: str, index: int, refs: List[str], output_dir: Path, prefix: str) -> Optional[str]:
        url = build_endpoint(cfg.base_url, "/chat/completions")
        headers = {"Authorization": f"Bearer {cfg.api_key}", "Content-Type": "application/json"}
        content: List[Dict[str, Any]] = [{"type": "text", "text": prompt}]
        for path in refs[:10]:
            content.append({"type": "image_url", "image_url": {"url": image_to_data_url(path)}})
        payload = {
            "model": cfg.model,
            "messages": [{"role": "user", "content": content}],
            "modalities": ["image"],
            "image_config": {"aspect_ratio": ratio},
        }
        resp = requests.post(url, headers=headers, json=payload, timeout=480)
        if resp.status_code >= 400:
            raise RuntimeError(f"OpenRouter 生图请求失败：{resp.status_code} {resp.text[:900]}")
        data = resp.json()
        return self.extract_image_from_chat_response(data, index, output_dir, prefix)

    def call_openai_chat_image(self, cfg: ModelConfig, prompt: str, ratio: str, index: int, refs: List[str], output_dir: Path, prefix: str) -> Optional[str]:
        url = build_endpoint(cfg.base_url, "/chat/completions")
        headers = {"Authorization": f"Bearer {cfg.api_key}", "Content-Type": "application/json"}
        content: List[Dict[str, Any]] = [{"type": "text", "text": prompt + f"\n比例：{ratio}。只返回图片。"}]
        for path in refs[:10]:
            content.append({"type": "image_url", "image_url": {"url": image_to_data_url(path)}})
        payload = {"model": cfg.model, "messages": [{"role": "user", "content": content}], "modalities": ["image"]}
        resp = requests.post(url, headers=headers, json=payload, timeout=480)
        if resp.status_code >= 400:
            raise RuntimeError(f"Chat 生图请求失败：{resp.status_code} {resp.text[:900]}")
        data = resp.json()
        return self.extract_image_from_chat_response(data, index, output_dir, prefix)

    def call_gemini_image(self, cfg: ModelConfig, prompt: str, ratio: str, index: int, refs: List[str], output_dir: Path, prefix: str) -> Optional[str]:
        # 兼容 Google Gemini generateContent 风格：base_url 可填 https://generativelanguage.googleapis.com/v1beta
        base = (cfg.base_url or "").strip().rstrip("/")
        if ":generateContent" in base:
            url = base
        else:
            url = f"{base}/models/{cfg.model}:generateContent"
        headers = {"Content-Type": "application/json"}
        if cfg.api_key:
            if "?" in url:
                url += f"&key={cfg.api_key}"
            else:
                url += f"?key={cfg.api_key}"
        parts: List[Dict[str, Any]] = [{"text": prompt + f"\n比例：{ratio}。最终只返回图片，不要解释。"}]
        for path in refs[:10]:
            mime = "image/png" if Path(path).suffix.lower() == ".png" else "image/jpeg"
            with open(path, "rb") as f:
                parts.append({"inline_data": {"mime_type": mime, "data": base64.b64encode(f.read()).decode("utf-8")}})
        payload = {"contents": [{"role": "user", "parts": parts}], "generationConfig": {"responseModalities": ["IMAGE"]}}
        resp = requests.post(url, headers=headers, json=payload, timeout=480)
        if resp.status_code >= 400:
            raise RuntimeError(f"Gemini 生图请求失败：{resp.status_code} {resp.text[:900]}")
        data = resp.json()
        for cand in data.get("candidates", []):
            for part in cand.get("content", {}).get("parts", []):
                inline = part.get("inlineData") or part.get("inline_data")
                if inline and inline.get("data"):
                    saved = save_image_candidate(inline.get("data"), index, output_dir, prefix)
                    if saved:
                        return saved
        raise RuntimeError(f"Gemini 返回成功，但未找到图片数据：{json.dumps(data, ensure_ascii=False)[:900]}")

    def call_stability_image(self, cfg: ModelConfig, prompt: str, ratio: str, index: int, refs: List[str], output_dir: Path, prefix: str) -> Optional[str]:
        # 轻量兼容 Stability v2beta text-to-image / image-to-image；不同账号 endpoint 可能不同。
        base = (cfg.base_url or "").strip().rstrip("/")
        url = base if base.endswith("/generate") or "stable-image" in base else base + "/v2beta/stable-image/generate/sd3"
        headers = {"Authorization": f"Bearer {cfg.api_key}", "Accept": "application/json"}
        data = {"prompt": prompt + f"\nAspect ratio: {ratio}. Return image only.", "model": cfg.model or "sd3", "output_format": "png"}
        files = {}
        handle = None
        try:
            if refs:
                handle = open(refs[0], "rb")
                files["image"] = (Path(refs[0]).name, handle, "image/jpeg")
                data["strength"] = "0.65"
            resp = requests.post(url, headers=headers, data=data, files=files or None, timeout=480)
        finally:
            if handle:
                handle.close()
        if resp.status_code >= 400:
            raise RuntimeError(f"Stability 生图请求失败：{resp.status_code} {resp.text[:900]}")
        payload = resp.json()
        saved = save_image_candidate(payload.get("image") or payload.get("artifacts", [{}])[0], index, output_dir, prefix)
        if saved:
            return saved
        raise RuntimeError(f"Stability 返回成功，但未找到图片数据：{json.dumps(payload, ensure_ascii=False)[:900]}")

    def extract_image_from_chat_response(self, data: Dict[str, Any], index: int, output_dir: Path, prefix: str) -> Optional[str]:
        message = ((data.get("choices") or [{}])[0]).get("message", {}) or {}
        images = message.get("images") or []
        if isinstance(images, list):
            for item in images:
                saved = save_image_candidate(item, index, output_dir, prefix)
                if saved:
                    return saved
        content = message.get("content")
        if isinstance(content, list):
            for item in content:
                if not isinstance(item, dict):
                    continue
                if item.get("type") in {"output_image", "image", "image_url"} or any(k in item for k in ["image_url", "url", "data", "b64_json", "base64"]):
                    saved = save_image_candidate(item, index, output_dir, prefix)
                    if saved:
                        return saved
        if isinstance(content, str):
            saved = save_image_candidate(content, index, output_dir, prefix)
            if saved:
                return saved
        raise RuntimeError(f"模型返回成功，但没有找到可保存图片。响应片段：{json.dumps(data, ensure_ascii=False)[:900]}")

    def mock_prompt_output(self, system_prompt: str, user_prompt: str) -> str:
        product_match = re.search(r"商品名称[:：]\s*(.*)", user_prompt)
        product_name = product_match.group(1).strip() if product_match else "测试商品"
        aspect_match = re.search(r"比例\s*([0-9]+:[0-9]+)", user_prompt)
        aspect = aspect_match.group(1) if aspect_match else "2:3"
        count = 12
        if "3 张" in user_prompt or "3张" in user_prompt or "SKU" in system_prompt:
            count = 3
        elif "5 张" in user_prompt or "5张" in user_prompt or "主图" in system_prompt:
            count = 5
        items = []
        for i in range(1, count + 1):
            items.append({
                "index": i,
                "title": f"{product_name} 测试图 {i}",
                "prompt": f"{aspect} 比例，高清电商产品图，第{i}张。保留{product_name}真实外观、包装结构、颜色和文字版式，中文主标题清晰，副标题简洁，背景干净高级，构图适合电商平台。",
                "negative_prompt": "不要乱码、不要改变商品包装、不要虚构规格、不要模糊、不要多余品牌。",
            })
        return json.dumps({"items": items}, ensure_ascii=False, indent=2)

    def create_placeholder_image(self, prompt: str, index: int, output_dir: Path, prefix: str, ratio: str, resolution: str) -> str:
        output_dir.mkdir(parents=True, exist_ok=True)
        rw, rh = parse_ratio(ratio)
        if rw >= rh:
            w, h = 1000, max(360, int(1000 * rh / rw))
        else:
            h, w = 1200, max(360, int(1200 * rw / rh))
        img = Image.new("RGB", (w, h), (245, 247, 250))
        draw = ImageDraw.Draw(img)
        try:
            font_big = ImageFont.truetype("arial.ttf", 42)
            font_mid = ImageFont.truetype("arial.ttf", 26)
            font = ImageFont.truetype("arial.ttf", 20)
        except Exception:
            font_big = ImageFont.load_default()
            font_mid = ImageFont.load_default()
            font = ImageFont.load_default()
        margin = 42
        draw.rounded_rectangle((margin, margin, w - margin, h - margin), radius=28, outline=(160, 172, 190), width=3)
        draw.rounded_rectangle((margin + 28, margin + 28, w - margin - 28, margin + 132), radius=18, fill=(226, 232, 240))
        draw.text((margin + 52, margin + 56), f"TEST IMAGE #{index}", fill=(30, 41, 59), font=font_big)
        draw.text((margin + 52, margin + 108), f"{prefix} · {ratio} · {resolution}", fill=(71, 85, 105), font=font_mid)
        preview = prompt.replace("\n", " ")[:520]
        y = margin + 175
        max_chars = max(22, int((w - margin * 2) / 14))
        for line in [preview[i:i + max_chars] for i in range(0, len(preview), max_chars)][:14]:
            draw.text((margin + 36, y), line, fill=(51, 65, 85), font=font)
            y += 30
        out = output_dir / f"{prefix}_test_{index:02d}_{int(time.time())}.png"
        img.save(out)
        return str(out)

    def run_prompt_agent(self, cat: str, product_name: str, product_desc: str, converted_images: List[str], cfg: Dict[str, Any]) -> Tuple[str, List[Dict[str, str]]]:
        meta = CATEGORIES[cat]
        cat_cfg = cfg["categories"][cat]
        system_prompt, user_template = self.app.get_agent_prompts(cat)
        variables = {
            "product_name": product_name,
            "product_description": product_desc,
            "image_count": str(len(converted_images)),
            "image_paths": "\n".join(converted_images),
            "aspect_ratio": cat_cfg.get("ratio", meta["default_ratio"]),
            "resolution": cat_cfg.get("resolution", meta["default_resolution"]),
            "expected_count": str(meta["count"]),
        }
        user_prompt = substitute_template(user_template, variables)
        self.app.update_compiled_prompt_box(cat, user_prompt)
        self.log(f"{meta['label']}：开始执行提示词 Agent，已附带全部 {len(converted_images)} 张商品图。")
        pm = cat_cfg.get("prompt_model", {})
        output = self.call_text_model(ModelConfig(pm.get("base_url", ""), pm.get("api_key", ""), pm.get("model", "")), system_prompt, user_prompt, converted_images)
        self.app.update_output_box(cat, output)
        blocks = parse_prompt_blocks(output, meta["count"])
        if len(blocks) != meta["count"]:
            self.log(f"{meta['label']}：解析到 {len(blocks)} 条提示词，目标是 {meta['count']} 条。会按已解析内容继续。")
        self.app.update_prompt_mapping(cat, blocks, [])
        return output, blocks

    def run_category_pipeline(self, cat: str, product_name: str, product_desc: str, converted_images: List[str], selected_refs: List[str], cfg: Dict[str, Any]) -> Dict[str, Any]:
        meta = CATEGORIES[cat]
        cat_cfg = cfg["categories"][cat]
        output_dir = OUTPUT_DIR / meta["folder"]
        output_dir.mkdir(parents=True, exist_ok=True)
        agent_output, blocks = self.run_prompt_agent(cat, product_name, product_desc, converted_images, cfg)
        if not blocks:
            raise RuntimeError(f"{meta['label']} 没有解析出可用生图提示词。")
        image_model = cat_cfg.get("image_model", {})
        retry_count = int(cat_cfg.get("retry_count", 1) or 0)
        resolution = cat_cfg.get("resolution", meta["default_resolution"])
        ratio = cat_cfg.get("ratio", meta["default_ratio"])
        final_images: List[str] = []
        records: List[Dict[str, Any]] = []
        self.log(f"{meta['label']}：开始生图，共 {len(blocks)} 张；生图参考图 {len(selected_refs[:10])} 张；输出文件夹 {output_dir}。")
        for seq, block in enumerate(blocks, 1):
            full_prompt = compose_image_prompt(block, product_name, product_desc, ratio, resolution)
            result = None
            err_msg = ""
            for attempt in range(retry_count + 1):
                try:
                    self.app.update_current_feed(cat, seq, full_prompt, selected_refs[:10])
                    self.log(f"{meta['label']} 第 {seq}/{len(blocks)} 张：第 {attempt + 1} 次尝试。")
                    result = self.call_image_model(
                        ModelConfig(image_model.get("base_url", ""), image_model.get("api_key", ""), image_model.get("model", "")),
                        full_prompt,
                        resolution,
                        ratio,
                        seq,
                        selected_refs[:10],
                        output_dir,
                        cat,
                    )
                    if result:
                        break
                except Exception as exc:
                    err_msg = str(exc)
                    self.log(f"{meta['label']} 第 {seq} 张失败：{err_msg}")
            if result:
                final_images.append(result)
            record = {
                "category": cat,
                "category_label": meta["label"],
                "index": seq,
                "title": block.get("title", f"第{seq}张"),
                "prompt": full_prompt,
                "reference_images": selected_refs[:10],
                "image": result or "",
                "error": "" if result else err_msg,
                "output_dir": str(output_dir),
                "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            records.append(record)
            self.app.add_result_record(record)
            self.app.update_prompt_mapping(cat, blocks, final_images)
        result_json = {
            "category": cat,
            "category_label": meta["label"],
            "product_name": product_name,
            "product_description": product_desc,
            "input_images_all_for_prompt_agent": converted_images,
            "reference_images_for_image_agent": selected_refs[:10],
            "agent_output": agent_output,
            "records": records,
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        result_path = output_dir / f"{cat}_result_{int(time.time())}.json"
        save_json(result_path, result_json)
        self.log(f"{meta['label']} 完成：图片 {len(final_images)}/{len(blocks)} 张，结果记录 {result_path}")
        return result_json

    def run_full_workflow(self) -> None:
        try:
            self.app.set_running(True)
            self.app.clear_run_results()
            product_name, product_desc, raw_images, converted_images, selected_refs = self.app.prepare_inputs(convert=True)
            cfg = self.app.collect_config()
            enabled = [cat for cat in CATEGORIES if cfg["categories"][cat].get("enabled", True)]
            if not enabled:
                raise ValueError("请至少开启 SKU图、主图、详情页 其中一个任务。")
            self.log(f"开始并行运行：{', '.join(CATEGORIES[c]['label'] for c in enabled)}。提示词 Agent 读取全部 {len(converted_images)} 张图；生图 Agent 读取勾选的 {len(selected_refs)} 张图，最多 10 张。")
            results = []
            with concurrent.futures.ThreadPoolExecutor(max_workers=min(3, len(enabled))) as executor:
                futures = {
                    executor.submit(self.run_category_pipeline, cat, product_name, product_desc, converted_images, selected_refs, cfg): cat
                    for cat in enabled
                }
                for future in concurrent.futures.as_completed(futures):
                    cat = futures[future]
                    try:
                        results.append(future.result())
                    except Exception as exc:
                        self.log(f"{CATEGORIES[cat]['label']} 流水线失败：{exc}")
            summary_path = OUTPUT_DIR / f"workflow_summary_{int(time.time())}.json"
            save_json(summary_path, {"product_name": product_name, "product_description": product_desc, "results": results, "created_at": time.strftime("%Y-%m-%d %H:%M:%S")})
            self.log(f"全部已结束。总记录保存：{summary_path}")
        except Exception as exc:
            self.log(f"运行失败：{exc}")
            messagebox.showerror("运行失败", str(exc))
        finally:
            self.app.set_running(False)

    def run_single_agent_test(self, cat: str) -> None:
        try:
            self.app.set_testing(True)
            product_name, product_desc, _, converted_images, _ = self.app.prepare_inputs(convert=True)
            cfg = self.app.collect_config()
            output, blocks = self.run_prompt_agent(cat, product_name, product_desc, converted_images, cfg)
            self.app.update_output_box(cat, output)
            self.app.update_prompt_mapping(cat, blocks, [])
            self.log(f"单独测试 {CATEGORIES[cat]['label']} 提示词 Agent 完成，解析 {len(blocks)} 条。")
        except Exception as exc:
            self.log(f"单独测试提示词 Agent 失败：{exc}")
            messagebox.showerror("测试失败", str(exc))
        finally:
            self.app.set_testing(False)

    def run_single_image_test(self, cat: str, prompt: str) -> None:
        try:
            self.app.set_testing(True)
            if not prompt.strip() or prompt.strip().startswith("请在这里粘贴"):
                raise ValueError("请先填写真正要测试的生图提示词。")
            product_name, product_desc, _, _, selected_refs = self.app.prepare_inputs(convert=True)
            cfg = self.app.collect_config()
            cat_cfg = cfg["categories"][cat]
            meta = CATEGORIES[cat]
            output_dir = OUTPUT_DIR / meta["folder"]
            resolution = cat_cfg.get("resolution", meta["default_resolution"])
            ratio = cat_cfg.get("ratio", meta["default_ratio"])
            full_prompt = prompt.strip()
            if "商品名称" not in full_prompt:
                full_prompt = compose_image_prompt({"title": "单独测试", "prompt": prompt.strip(), "negative_prompt": ""}, product_name, product_desc, ratio, resolution)
            self.app.update_current_feed(cat, 1, full_prompt, selected_refs[:10])
            im = cat_cfg.get("image_model", {})
            result = self.call_image_model(
                ModelConfig(im.get("base_url", ""), im.get("api_key", ""), im.get("model", "")),
                full_prompt,
                resolution,
                ratio,
                1,
                selected_refs[:10],
                output_dir,
                f"{cat}_single_test",
            )
            record = {
                "category": cat,
                "category_label": meta["label"],
                "index": 1,
                "title": "单独生图测试",
                "prompt": full_prompt,
                "reference_images": selected_refs[:10],
                "image": result or "",
                "error": "" if result else "未返回图片",
                "output_dir": str(output_dir),
                "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            self.app.add_result_record(record)
            self.log(f"单独生图测试完成：{result}")
        except Exception as exc:
            self.log(f"单独生图测试失败：{exc}")
            messagebox.showerror("测试失败", str(exc))
        finally:
            self.app.set_testing(False)


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("电商产品图 AI 工作流 - SKU / 主图 / 详情页 v10")
        self.geometry("1480x920")
        self.minsize(1080, 720)
        self.config_data = load_json(CONFIG_PATH, DEFAULT_CONFIG)
        self.image_paths: List[str] = []
        self.image_ref_vars: Dict[str, ctk.BooleanVar] = {}
        self.output_boxes: Dict[str, ctk.CTkTextbox] = {}
        self.compiled_prompt_boxes: Dict[str, ctk.CTkTextbox] = {}
        self.prompt_boxes: Dict[str, Dict[str, ctk.CTkTextbox]] = {}
        self.mapping_frames: Dict[str, ctk.CTkScrollableFrame] = {}
        self.mapping_summaries: Dict[str, ctk.CTkLabel] = {}
        self.model_widgets: Dict[str, Dict[str, Dict[str, ctk.CTkEntry]]] = {}
        self.category_controls: Dict[str, Dict[str, Any]] = {}
        self.preview_refs: List[Any] = []
        self.result_records: List[Dict[str, Any]] = []
        self.gallery_empty_label: Optional[ctk.CTkLabel] = None
        self.runner = WorkflowRunner(self)
        self.ensure_prompt_files()
        self.build_ui()
        self.load_prompts_into_ui()
        self.apply_config_to_ui()
        self.refresh_image_list()

    def ensure_prompt_files(self) -> None:
        legacy_map = {
            "sku": (PROMPT_DIR / "agent1_system.txt", PROMPT_DIR / "agent1_user.txt"),
            "main": (PROMPT_DIR / "agent2_system.txt", PROMPT_DIR / "agent2_user.txt"),
            "detail": (PROMPT_DIR / "agent3_system.txt", PROMPT_DIR / "agent3_user.txt"),
        }
        for cat, defaults in DEFAULT_PROMPTS.items():
            sys_path = PROMPT_DIR / f"{cat}_system.txt"
            user_path = PROMPT_DIR / f"{cat}_user.txt"
            if not sys_path.exists() and legacy_map.get(cat, (None, None))[0] and legacy_map[cat][0].exists():
                # v8 老文件存在时不直接沿用旧业务逻辑，仍写入新默认提示词，避免串行逻辑残留。
                pass
            read_text(sys_path, defaults["system"])
            read_text(user_path, defaults["user"])

    def build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        self.build_top_bar()
        self.build_body()

    def build_top_bar(self) -> None:
        top = ctk.CTkFrame(self, corner_radius=0, height=78)
        top.grid(row=0, column=0, sticky="ew")
        top.grid_propagate(False)
        top.grid_columnconfigure(0, weight=1)
        left = ctk.CTkFrame(top, fg_color="transparent")
        left.grid(row=0, column=0, padx=18, pady=10, sticky="nsew")
        ctk.CTkLabel(left, text="电商产品图 AI 工作流", font=ctk.CTkFont(size=23, weight="bold")).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(left, text="SKU 3张 · 主图 5张 · 详情页 12张 · 三条流水线并行 · 生图参考图手动选择", text_color="#64748b").grid(row=1, column=0, sticky="w")
        controls = ctk.CTkFrame(top, fg_color="transparent")
        controls.grid(row=0, column=1, padx=16, pady=10, sticky="e")
        self.test_mode_var = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(controls, text="测试模式/不调用模型", variable=self.test_mode_var, width=150).grid(row=0, column=0, padx=6, pady=3)
        ctk.CTkButton(controls, text="保存配置", width=92, command=self.save_everything).grid(row=0, column=1, padx=6, pady=3)
        self.run_btn = ctk.CTkButton(controls, text="运行开启的全部任务", width=150, height=38, command=self.start_workflow)
        self.run_btn.grid(row=0, column=2, padx=6, pady=3)

    def build_body(self) -> None:
        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=1, column=0, sticky="nsew")
        body.grid_columnconfigure(0, weight=0)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)
        sidebar = ctk.CTkScrollableFrame(body, width=410, corner_radius=0)
        sidebar.grid(row=0, column=0, sticky="nsew")
        sidebar.grid_columnconfigure(0, weight=1)
        self.build_sidebar(sidebar)
        main = ctk.CTkFrame(body, fg_color="transparent")
        main.grid(row=0, column=1, sticky="nsew")
        main.grid_columnconfigure(0, weight=1)
        main.grid_rowconfigure(0, weight=1)
        self.tabs = ctk.CTkTabview(main, corner_radius=16)
        self.tabs.grid(row=0, column=0, padx=14, pady=14, sticky="nsew")
        for name in ["模型配置", "提示词编辑", "单步测试", "运行输出", "提示词映射", "图片预览"]:
            self.tabs.add(name)
        self.build_model_config_tab(self.tabs.tab("模型配置"))
        self.build_prompt_tab(self.tabs.tab("提示词编辑"))
        self.build_test_tab(self.tabs.tab("单步测试"))
        self.build_output_tab(self.tabs.tab("运行输出"))
        self.build_mapping_tab(self.tabs.tab("提示词映射"))
        self.build_gallery_tab(self.tabs.tab("图片预览"))

    def build_sidebar(self, parent: ctk.CTkScrollableFrame) -> None:
        info_card = ctk.CTkFrame(parent, corner_radius=16)
        info_card.grid(row=0, column=0, padx=14, pady=(14, 8), sticky="ew")
        info_card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(info_card, text="① 商品信息", font=ctk.CTkFont(size=17, weight="bold")).grid(row=0, column=0, padx=14, pady=(14, 8), sticky="w")
        self.product_name = ctk.CTkEntry(info_card, placeholder_text="商品名称，例如：眼部精华液")
        self.product_name.grid(row=1, column=0, padx=14, pady=6, sticky="ew")
        self.product_desc = ctk.CTkTextbox(info_card, height=130)
        self.product_desc.grid(row=2, column=0, padx=14, pady=(6, 14), sticky="ew")
        self.product_desc.insert("1.0", "在这里填写商品介绍、卖点、规格、目标人群、注意事项等。")

        img_card = ctk.CTkFrame(parent, corner_radius=16)
        img_card.grid(row=1, column=0, padx=14, pady=8, sticky="ew")
        img_card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(img_card, text="② 商品图片", font=ctk.CTkFont(size=17, weight="bold")).grid(row=0, column=0, padx=14, pady=(14, 4), sticky="w")
        ctk.CTkLabel(img_card, text="提示词 Agent 会读取全部上传图片；生图 Agent 只读取下方勾选图片，最多 10 张。", text_color="#64748b", wraplength=350, justify="left").grid(row=1, column=0, padx=14, pady=(0, 8), sticky="w")
        img_btns = ctk.CTkFrame(img_card, fg_color="transparent")
        img_btns.grid(row=2, column=0, padx=14, pady=4, sticky="ew")
        img_btns.grid_columnconfigure((0, 1, 2, 3), weight=1)
        ctk.CTkButton(img_btns, text="添加图片", command=self.add_images).grid(row=0, column=0, padx=(0, 4), sticky="ew")
        ctk.CTkButton(img_btns, text="全选", width=55, command=self.select_all_refs).grid(row=0, column=1, padx=4, sticky="ew")
        ctk.CTkButton(img_btns, text="全不选", width=65, fg_color="#64748b", command=self.select_no_refs).grid(row=0, column=2, padx=4, sticky="ew")
        ctk.CTkButton(img_btns, text="清空", width=55, fg_color="#ef4444", command=self.clear_images).grid(row=0, column=3, padx=(4, 0), sticky="ew")
        self.image_count_label = ctk.CTkLabel(img_card, text="当前 0 张图片；生图选中 0 张", text_color="#64748b")
        self.image_count_label.grid(row=3, column=0, padx=14, pady=(4, 4), sticky="w")
        self.image_list = ctk.CTkScrollableFrame(img_card, height=210)
        self.image_list.grid(row=4, column=0, padx=14, pady=(0, 14), sticky="ew")
        self.image_list.grid_columnconfigure(0, weight=1)

        task_card = ctk.CTkFrame(parent, corner_radius=16)
        task_card.grid(row=2, column=0, padx=14, pady=8, sticky="ew")
        task_card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(task_card, text="③ 任务开关与出图参数", font=ctk.CTkFont(size=17, weight="bold")).grid(row=0, column=0, padx=14, pady=(14, 8), sticky="w")
        ctk.CTkLabel(task_card, text="开启哪个提示词 Agent，就会同步开启对应的生图模型。", text_color="#64748b", wraplength=350, justify="left").grid(row=1, column=0, padx=14, pady=(0, 8), sticky="w")
        for row, cat in enumerate(CATEGORIES, 2):
            self.build_category_control(task_card, row, cat)

        tip = ctk.CTkFrame(parent, corner_radius=16, fg_color=("#eef2ff", "#1e293b"))
        tip.grid(row=5, column=0, padx=14, pady=(8, 18), sticky="ew")
        ctk.CTkLabel(tip, text="输出位置", font=ctk.CTkFont(size=15, weight="bold")).grid(row=0, column=0, padx=14, pady=(12, 4), sticky="w")
        ctk.CTkLabel(tip, text="outputs/SKU图/\noutputs/主图/\noutputs/详情页/\n\n图片预览里会显示每张图完整提示词和已读取照片列表。", justify="left", text_color="#64748b").grid(row=1, column=0, padx=14, pady=(0, 14), sticky="w")

    def build_category_control(self, parent: ctk.CTkFrame, row: int, cat: str) -> None:
        meta = CATEGORIES[cat]
        card = ctk.CTkFrame(parent, corner_radius=12)
        card.grid(row=row, column=0, padx=14, pady=8, sticky="ew")
        card.grid_columnconfigure((0, 1, 2), weight=1)
        enabled = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(card, text=f"{meta['label']} · {meta['count']} 张", variable=enabled, font=ctk.CTkFont(size=15, weight="bold")).grid(row=0, column=0, columnspan=3, padx=10, pady=(10, 8), sticky="w")
        ctk.CTkLabel(card, text="清晰度").grid(row=1, column=0, padx=10, pady=(0, 2), sticky="w")
        ctk.CTkLabel(card, text="比例").grid(row=1, column=1, padx=10, pady=(0, 2), sticky="w")
        ctk.CTkLabel(card, text="失败重试").grid(row=1, column=2, padx=10, pady=(0, 2), sticky="w")
        resolution = ctk.CTkOptionMenu(card, values=RESOLUTION_OPTIONS)
        resolution.grid(row=2, column=0, padx=10, pady=(0, 10), sticky="ew")
        ratio = ctk.CTkOptionMenu(card, values=RATIO_OPTIONS)
        ratio.grid(row=2, column=1, padx=10, pady=(0, 10), sticky="ew")
        retry = ctk.CTkOptionMenu(card, values=RETRY_OPTIONS)
        retry.grid(row=2, column=2, padx=10, pady=(0, 10), sticky="ew")
        self.category_controls[cat] = {"enabled": enabled, "resolution": resolution, "ratio": ratio, "retry": retry}

    def build_model_config_tab(self, parent: ctk.CTkFrame) -> None:
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(0, weight=1)
        scroll = ctk.CTkScrollableFrame(parent)
        scroll.grid(row=0, column=0, padx=12, pady=12, sticky="nsew")
        scroll.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(scroll, text="模型配置", font=ctk.CTkFont(size=18, weight="bold")).grid(row=0, column=0, padx=12, pady=(12, 4), sticky="w")
        ctk.CTkLabel(scroll, text="每个任务有一个提示词模型和一个生图模型。Base URL 支持 OpenAI 兼容接口；生图会自动识别 OpenAI Images、OpenAI Images Edit、OpenRouter、Gemini、Stability 的常见返回格式。", wraplength=980, justify="left", text_color="#64748b").grid(row=1, column=0, padx=12, pady=(0, 12), sticky="w")
        row = 2
        for cat in CATEGORIES:
            self.model_widgets[cat] = {}
            self.build_model_pair_card(scroll, row, cat)
            row += 1
        ctk.CTkButton(scroll, text="保存模型配置", height=38, command=self.save_config_from_ui).grid(row=row, column=0, padx=12, pady=18, sticky="ew")

    def build_model_pair_card(self, parent: ctk.CTkScrollableFrame, row: int, cat: str) -> None:
        meta = CATEGORIES[cat]
        card = ctk.CTkFrame(parent, corner_radius=16)
        card.grid(row=row, column=0, padx=12, pady=10, sticky="ew")
        card.grid_columnconfigure(0, weight=1)
        card.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(card, text=f"{meta['label']} 模型", font=ctk.CTkFont(size=16, weight="bold")).grid(row=0, column=0, columnspan=2, padx=14, pady=(14, 4), sticky="w")
        self.model_widgets[cat]["prompt_model"] = self.model_config_box(card, 1, 0, "提示词 Agent 模型")
        self.model_widgets[cat]["image_model"] = self.model_config_box(card, 1, 1, "对应生图模型")
        btn_row = ctk.CTkFrame(card, fg_color="transparent")
        btn_row.grid(row=2, column=0, columnspan=2, padx=14, pady=(0, 14), sticky="ew")
        btn_row.grid_columnconfigure((0, 1), weight=1)
        ctk.CTkButton(btn_row, text=f"测试 {meta['label']} 提示词 Agent", command=lambda c=cat: self.start_single_agent_test(c)).grid(row=0, column=0, padx=(0, 6), sticky="ew")
        ctk.CTkButton(btn_row, text=f"用下方测试区测试 {meta['label']} 生图", fg_color="#64748b", command=lambda c=cat: self.set_test_category(c)).grid(row=0, column=1, padx=(6, 0), sticky="ew")

    def model_config_box(self, parent: ctk.CTkFrame, row: int, col: int, title: str) -> Dict[str, ctk.CTkEntry]:
        box = ctk.CTkFrame(parent, corner_radius=12)
        box.grid(row=row, column=col, padx=14, pady=10, sticky="nsew")
        box.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(box, text=title, font=ctk.CTkFont(size=14, weight="bold")).grid(row=0, column=0, columnspan=2, padx=12, pady=(12, 6), sticky="w")
        entries: Dict[str, ctk.CTkEntry] = {}
        placeholders = {"base_url": "https://api.openai.com/v1", "api_key": "sk-...", "model": "gpt-4o / gpt-image-1 / ..."}
        labels = {"base_url": "Base URL", "api_key": "API Key", "model": "Model"}
        for i, field in enumerate(["base_url", "api_key", "model"], 1):
            ctk.CTkLabel(box, text=labels[field]).grid(row=i, column=0, padx=12, pady=6, sticky="w")
            entry = ctk.CTkEntry(box, placeholder_text=placeholders[field], show="*" if field == "api_key" else None)
            entry.grid(row=i, column=1, padx=12, pady=6, sticky="ew")
            entries[field] = entry
        return entries

    def build_prompt_tab(self, parent: ctk.CTkFrame) -> None:
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(0, weight=1)
        sub_tabs = ctk.CTkTabview(parent)
        sub_tabs.grid(row=0, column=0, padx=12, pady=12, sticky="nsew")
        for cat, meta in CATEGORIES.items():
            sub_tabs.add(meta["label"])
            tab = sub_tabs.tab(meta["label"])
            tab.grid_columnconfigure(0, weight=1)
            tab.grid_rowconfigure(4, weight=1)
            top = ctk.CTkFrame(tab, fg_color="transparent")
            top.grid(row=0, column=0, padx=10, pady=(10, 2), sticky="ew")
            top.grid_columnconfigure(0, weight=1)
            ctk.CTkLabel(top, text=f"{meta['label']} 提示词 Agent", font=ctk.CTkFont(size=16, weight="bold")).grid(row=0, column=0, sticky="w")
            ctk.CTkButton(top, text="保存", width=78, command=lambda c=cat: self.save_prompt(c)).grid(row=0, column=1, padx=4)
            ctk.CTkButton(top, text="测试这个 Agent", width=126, command=lambda c=cat: self.start_single_agent_test(c)).grid(row=0, column=2, padx=4)
            ctk.CTkLabel(tab, text="系统提示词", font=ctk.CTkFont(size=14, weight="bold")).grid(row=1, column=0, padx=10, pady=(8, 2), sticky="w")
            sys_box = ctk.CTkTextbox(tab, height=98)
            sys_box.grid(row=2, column=0, padx=10, pady=4, sticky="ew")
            ctk.CTkLabel(tab, text="用户提示词变量：{{product_name}}、{{product_description}}、{{image_count}}、{{image_paths}}、{{aspect_ratio}}、{{resolution}}、{{expected_count}}", font=ctk.CTkFont(size=13, weight="bold"), wraplength=980, justify="left").grid(row=3, column=0, padx=10, pady=(8, 2), sticky="w")
            user_box = ctk.CTkTextbox(tab, height=410)
            user_box.grid(row=4, column=0, padx=10, pady=(4, 10), sticky="nsew")
            self.prompt_boxes[cat] = {"system": sys_box, "user": user_box}

    def build_test_tab(self, parent: ctk.CTkFrame) -> None:
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(0, weight=1)
        scroll = ctk.CTkScrollableFrame(parent)
        scroll.grid(row=0, column=0, padx=12, pady=12, sticky="nsew")
        scroll.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(scroll, text="单步测试", font=ctk.CTkFont(size=18, weight="bold")).grid(row=0, column=0, padx=12, pady=(12, 4), sticky="w")
        ctk.CTkLabel(scroll, text="可以单独测某个提示词 Agent，也可以给某个生图模型喂一段提示词测试。顶部测试模式开启时，不调用任何 API，直接生成占位图。", text_color="#64748b", wraplength=980, justify="left").grid(row=1, column=0, padx=12, pady=(0, 10), sticky="w")
        btns = ctk.CTkFrame(scroll)
        btns.grid(row=2, column=0, padx=12, pady=6, sticky="ew")
        btns.grid_columnconfigure((0, 1, 2), weight=1)
        for i, cat in enumerate(CATEGORIES):
            ctk.CTkButton(btns, text=f"测试 {CATEGORIES[cat]['label']} 提示词 Agent", command=lambda c=cat: self.start_single_agent_test(c)).grid(row=0, column=i, padx=6, pady=8, sticky="ew")
        image_card = ctk.CTkFrame(scroll, corner_radius=16, border_width=2, border_color=("#2563eb", "#60a5fa"))
        image_card.grid(row=3, column=0, padx=12, pady=12, sticky="ew")
        image_card.grid_columnconfigure(0, weight=1)
        head = ctk.CTkFrame(image_card, fg_color="transparent")
        head.grid(row=0, column=0, padx=14, pady=(14, 8), sticky="ew")
        head.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(head, text="生图模型测试", font=ctk.CTkFont(size=17, weight="bold"), text_color=("#1d4ed8", "#93c5fd")).grid(row=0, column=0, sticky="w")
        self.test_category = ctk.CTkOptionMenu(head, values=[CATEGORIES[c]["label"] for c in CATEGORIES])
        self.test_category.grid(row=0, column=1, padx=12, sticky="e")
        ctk.CTkButton(head, text="测试生图", width=95, command=self.start_single_image_test).grid(row=0, column=2, padx=6)
        ctk.CTkButton(head, text="清空", width=70, fg_color="#64748b", command=self.clear_single_image_prompt).grid(row=0, column=3, padx=(6, 0))
        self.single_image_prompt = ctk.CTkTextbox(image_card, height=260, border_width=2, border_color=("#60a5fa", "#3b82f6"), fg_color=("#ffffff", "#111827"))
        self.single_image_prompt.grid(row=1, column=0, padx=14, pady=(0, 14), sticky="ew")
        self.single_image_prompt.insert("1.0", SINGLE_IMAGE_PLACEHOLDER)
        self.single_image_prompt.bind("<FocusIn>", self.on_single_image_prompt_focus)

        debug = ctk.CTkFrame(scroll, corner_radius=14)
        debug.grid(row=4, column=0, padx=12, pady=(6, 12), sticky="ew")
        debug.grid_columnconfigure(0, weight=2)
        debug.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(debug, text="本次实际喂给生图模型的完整提示词", font=ctk.CTkFont(size=15, weight="bold")).grid(row=0, column=0, padx=10, pady=(10, 4), sticky="w")
        ctk.CTkLabel(debug, text="本次生图读取的照片", font=ctk.CTkFont(size=15, weight="bold")).grid(row=0, column=1, padx=10, pady=(10, 4), sticky="w")
        self.feed_prompt_box = ctk.CTkTextbox(debug, height=190)
        self.feed_prompt_box.grid(row=1, column=0, padx=(10, 6), pady=(4, 10), sticky="nsew")
        self.feed_refs_box = ctk.CTkTextbox(debug, height=190, width=290)
        self.feed_refs_box.grid(row=1, column=1, padx=(6, 10), pady=(4, 10), sticky="nsew")
        self.feed_prompt_box.insert("1.0", "执行生图后，这里会显示完整输入。")
        self.feed_refs_box.insert("1.0", "执行生图后，这里会显示参考图列表。")
        self.feed_prompt_box.configure(state="disabled")
        self.feed_refs_box.configure(state="disabled")

        ctk.CTkLabel(scroll, text="变量替换后的提示词 Agent 用户提示词预览", font=ctk.CTkFont(size=15, weight="bold")).grid(row=5, column=0, padx=12, pady=(10, 4), sticky="w")
        compiled_tabs = ctk.CTkTabview(scroll, height=230)
        compiled_tabs.grid(row=6, column=0, padx=12, pady=(4, 12), sticky="ew")
        for cat, meta in CATEGORIES.items():
            compiled_tabs.add(meta["label"])
            tab = compiled_tabs.tab(meta["label"])
            tab.grid_columnconfigure(0, weight=1)
            tab.grid_rowconfigure(0, weight=1)
            box = ctk.CTkTextbox(tab, height=170)
            box.grid(row=0, column=0, padx=8, pady=8, sticky="nsew")
            self.compiled_prompt_boxes[cat] = box

    def build_output_tab(self, parent: ctk.CTkFrame) -> None:
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(1, weight=1)
        parent.grid_rowconfigure(2, weight=2)
        ctk.CTkLabel(parent, text="运行日志", font=ctk.CTkFont(size=16, weight="bold")).grid(row=0, column=0, padx=12, pady=(12, 4), sticky="w")
        self.log_box = ctk.CTkTextbox(parent, height=165)
        self.log_box.grid(row=1, column=0, padx=12, pady=4, sticky="nsew")
        result_tabs = ctk.CTkTabview(parent)
        result_tabs.grid(row=2, column=0, padx=12, pady=12, sticky="nsew")
        for cat, meta in CATEGORIES.items():
            result_tabs.add(meta["label"])
            tab = result_tabs.tab(meta["label"])
            tab.grid_columnconfigure(0, weight=1)
            tab.grid_rowconfigure(0, weight=1)
            box = ctk.CTkTextbox(tab, height=280)
            box.grid(row=0, column=0, padx=8, pady=8, sticky="nsew")
            self.output_boxes[cat] = box

    def build_mapping_tab(self, parent: ctk.CTkFrame) -> None:
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(0, weight=1)
        tabs = ctk.CTkTabview(parent)
        tabs.grid(row=0, column=0, padx=12, pady=12, sticky="nsew")
        for cat, meta in CATEGORIES.items():
            tabs.add(meta["label"])
            tab = tabs.tab(meta["label"])
            tab.grid_columnconfigure(0, weight=1)
            tab.grid_rowconfigure(2, weight=1)
            top = ctk.CTkFrame(tab, fg_color="transparent")
            top.grid(row=0, column=0, padx=8, pady=(8, 2), sticky="ew")
            top.grid_columnconfigure(0, weight=1)
            ctk.CTkLabel(top, text=f"{meta['label']} 每张图提示词", font=ctk.CTkFont(size=16, weight="bold")).grid(row=0, column=0, sticky="w")
            ctk.CTkButton(top, text="从输出重新解析", width=126, command=lambda c=cat: self.reparse_output(c)).grid(row=0, column=1, padx=6)
            summary = ctk.CTkLabel(tab, text="还没有解析结果。先测试 Agent 或运行完整流程。", text_color="#64748b", wraplength=950, justify="left")
            summary.grid(row=1, column=0, padx=8, pady=(0, 6), sticky="w")
            frame = ctk.CTkScrollableFrame(tab)
            frame.grid(row=2, column=0, padx=8, pady=(4, 8), sticky="nsew")
            frame.grid_columnconfigure(0, weight=1)
            self.mapping_frames[cat] = frame
            self.mapping_summaries[cat] = summary

    def build_gallery_tab(self, parent: ctk.CTkFrame) -> None:
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(1, weight=1)
        top = ctk.CTkFrame(parent, fg_color="transparent")
        top.grid(row=0, column=0, padx=12, pady=(12, 4), sticky="ew")
        top.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(top, text="图片预览与完整输入复盘", font=ctk.CTkFont(size=16, weight="bold")).grid(row=0, column=0, sticky="w")
        ctk.CTkButton(top, text="清空预览", width=92, fg_color="#64748b", command=self.clear_gallery).grid(row=0, column=1, padx=6)
        self.gallery = ctk.CTkScrollableFrame(parent)
        self.gallery.grid(row=1, column=0, padx=12, pady=12, sticky="nsew")
        self.gallery.grid_columnconfigure(0, weight=1)
        self.refresh_gallery()

    def add_images(self) -> None:
        files = filedialog.askopenfilenames(title="选择商品图片", filetypes=[("图片文件", "*.png *.jpg *.jpeg *.webp *.bmp"), ("所有文件", "*.*")])
        for f in files:
            if f and f not in self.image_paths:
                self.image_paths.append(f)
                self.image_ref_vars[f] = ctk.BooleanVar(value=True)
        self.refresh_image_list()

    def clear_images(self) -> None:
        self.image_paths.clear()
        self.image_ref_vars.clear()
        self.refresh_image_list()

    def remove_image(self, path: str) -> None:
        self.image_paths = [p for p in self.image_paths if p != path]
        self.image_ref_vars.pop(path, None)
        self.refresh_image_list()

    def select_all_refs(self) -> None:
        for path in self.image_paths:
            self.image_ref_vars.setdefault(path, ctk.BooleanVar(value=True)).set(True)
        self.refresh_image_list()

    def select_no_refs(self) -> None:
        for path in self.image_paths:
            self.image_ref_vars.setdefault(path, ctk.BooleanVar(value=False)).set(False)
        self.refresh_image_list()

    def refresh_image_list(self) -> None:
        for child in self.image_list.winfo_children():
            child.destroy()
        selected_count = sum(1 for p in self.image_paths if self.image_ref_vars.get(p) and self.image_ref_vars[p].get())
        self.image_count_label.configure(text=f"当前 {len(self.image_paths)} 张图片；生图选中 {selected_count} 张（最多读取 10 张）")
        if not self.image_paths:
            ctk.CTkLabel(self.image_list, text="暂无图片", text_color="#64748b").grid(row=0, column=0, padx=8, pady=8, sticky="w")
            return
        for i, path in enumerate(self.image_paths, 1):
            self.image_ref_vars.setdefault(path, ctk.BooleanVar(value=True))
            row = ctk.CTkFrame(self.image_list, fg_color="transparent")
            row.grid(row=i, column=0, padx=2, pady=3, sticky="ew")
            row.grid_columnconfigure(1, weight=1)
            cb = ctk.CTkCheckBox(row, text="", width=24, variable=self.image_ref_vars[path], command=self.refresh_image_list)
            cb.grid(row=0, column=0, padx=(2, 4))
            ctk.CTkLabel(row, text=f"{i}. {Path(path).name}", anchor="w").grid(row=0, column=1, sticky="ew")
            ctk.CTkButton(row, text="删", width=42, height=24, fg_color="#ef4444", command=lambda p=path: self.remove_image(p)).grid(row=0, column=2, padx=(4, 0))

    def label_to_cat(self, label: str) -> str:
        for cat, meta in CATEGORIES.items():
            if label == meta["label"]:
                return cat
        return "sku"

    def set_test_category(self, cat: str) -> None:
        self.test_category.set(CATEGORIES[cat]["label"])
        self.tabs.set("单步测试")

    def on_single_image_prompt_focus(self, _event=None) -> None:
        text = self.single_image_prompt.get("1.0", "end").strip()
        if text.startswith("请在这里粘贴"):
            self.single_image_prompt.delete("1.0", "end")

    def clear_single_image_prompt(self) -> None:
        self.single_image_prompt.delete("1.0", "end")
        self.single_image_prompt.focus_set()

    def load_prompts_into_ui(self) -> None:
        for cat, defaults in DEFAULT_PROMPTS.items():
            sys_text = read_text(PROMPT_DIR / f"{cat}_system.txt", defaults["system"])
            user_text = read_text(PROMPT_DIR / f"{cat}_user.txt", defaults["user"])
            self.prompt_boxes[cat]["system"].delete("1.0", "end")
            self.prompt_boxes[cat]["system"].insert("1.0", sys_text)
            self.prompt_boxes[cat]["user"].delete("1.0", "end")
            self.prompt_boxes[cat]["user"].insert("1.0", user_text)

    def save_prompt(self, cat: str) -> None:
        sys_text, user_text = self.get_agent_prompts(cat)
        write_text(PROMPT_DIR / f"{cat}_system.txt", sys_text)
        write_text(PROMPT_DIR / f"{cat}_user.txt", user_text)
        messagebox.showinfo("已保存", f"{CATEGORIES[cat]['label']} 提示词已保存。")

    def get_agent_prompts(self, cat: str) -> Tuple[str, str]:
        return (
            self.prompt_boxes[cat]["system"].get("1.0", "end").strip(),
            self.prompt_boxes[cat]["user"].get("1.0", "end").strip(),
        )

    def apply_config_to_ui(self) -> None:
        cfg = self.config_data
        self.test_mode_var.set(bool(cfg.get("test_mode", True)))
        for cat, meta in CATEGORIES.items():
            cat_cfg = cfg.get("categories", {}).get(cat, _category_config(cat))
            controls = self.category_controls[cat]
            controls["enabled"].set(bool(cat_cfg.get("enabled", True)))
            controls["resolution"].set(cat_cfg.get("resolution", meta["default_resolution"]) if cat_cfg.get("resolution", meta["default_resolution"]) in RESOLUTION_OPTIONS else meta["default_resolution"])
            controls["ratio"].set(cat_cfg.get("ratio", meta["default_ratio"]) if cat_cfg.get("ratio", meta["default_ratio"]) in RATIO_OPTIONS else meta["default_ratio"])
            controls["retry"].set(str(cat_cfg.get("retry_count", 1)) if str(cat_cfg.get("retry_count", 1)) in RETRY_OPTIONS else "1")
            for model_key in ["prompt_model", "image_model"]:
                model_cfg = cat_cfg.get(model_key, {})
                entries = self.model_widgets[cat][model_key]
                for field, entry in entries.items():
                    entry.delete(0, "end")
                    entry.insert(0, model_cfg.get(field, ""))
        self.test_category.set(CATEGORIES["sku"]["label"])

    def collect_config(self) -> Dict[str, Any]:
        cfg = json.loads(json.dumps(DEFAULT_CONFIG, ensure_ascii=False))
        cfg["test_mode"] = bool(self.test_mode_var.get())
        cfg["reference_image_limit"] = 10
        for cat in CATEGORIES:
            controls = self.category_controls[cat]
            cat_cfg = cfg["categories"][cat]
            cat_cfg["enabled"] = bool(controls["enabled"].get())
            cat_cfg["resolution"] = controls["resolution"].get()
            cat_cfg["ratio"] = controls["ratio"].get()
            try:
                cat_cfg["retry_count"] = max(0, int(controls["retry"].get()))
            except Exception:
                cat_cfg["retry_count"] = 1
            for model_key in ["prompt_model", "image_model"]:
                for field, entry in self.model_widgets[cat][model_key].items():
                    cat_cfg[model_key][field] = entry.get().strip()
        return cfg

    def save_config_from_ui(self) -> None:
        self.config_data = self.collect_config()
        save_json(CONFIG_PATH, self.config_data)
        messagebox.showinfo("已保存", "模型配置已保存到 config.json。")

    def save_everything(self) -> None:
        self.config_data = self.collect_config()
        save_json(CONFIG_PATH, self.config_data)
        for cat in CATEGORIES:
            sys_text, user_text = self.get_agent_prompts(cat)
            write_text(PROMPT_DIR / f"{cat}_system.txt", sys_text)
            write_text(PROMPT_DIR / f"{cat}_user.txt", user_text)
        messagebox.showinfo("已保存", "配置和提示词都已保存。")

    def save_all_silent(self) -> None:
        self.config_data = self.collect_config()
        save_json(CONFIG_PATH, self.config_data)
        for cat in CATEGORIES:
            sys_text, user_text = self.get_agent_prompts(cat)
            write_text(PROMPT_DIR / f"{cat}_system.txt", sys_text)
            write_text(PROMPT_DIR / f"{cat}_user.txt", user_text)

    def get_test_mode(self) -> bool:
        return bool(self.test_mode_var.get())

    def prepare_inputs(self, convert: bool = True) -> Tuple[str, str, List[str], List[str], List[str]]:
        product_name = self.product_name.get().strip()
        product_desc = self.product_desc.get("1.0", "end").strip()
        if not product_name:
            raise ValueError("请先填写商品名称。")
        if not product_desc:
            raise ValueError("请先填写商品介绍。")
        raw_images = self.image_paths[:]
        if not raw_images:
            raise ValueError("请至少上传一张商品图片。")
        converted_images = convert_images(raw_images) if convert else raw_images
        selected_raw = [p for p in raw_images if self.image_ref_vars.get(p) and self.image_ref_vars[p].get()]
        selected_refs = convert_images(selected_raw) if convert else selected_raw
        if len(selected_refs) > 10:
            selected_refs = selected_refs[:10]
        if convert:
            self.log(f"商品图片标准化完成：提示词 Agent 使用全部 {len(converted_images)} 张；生图 Agent 使用勾选 {len(selected_refs)} 张。")
        return product_name, product_desc, raw_images, converted_images, selected_refs

    def get_output_text(self, cat: str) -> str:
        box = self.output_boxes.get(cat)
        return box.get("1.0", "end").strip() if box else ""

    def start_workflow(self) -> None:
        self.save_all_silent()
        threading.Thread(target=self.runner.run_full_workflow, daemon=True).start()

    def start_single_agent_test(self, cat: str) -> None:
        self.save_all_silent()
        threading.Thread(target=lambda: self.runner.run_single_agent_test(cat), daemon=True).start()

    def start_single_image_test(self) -> None:
        cat = self.label_to_cat(self.test_category.get())
        prompt = self.single_image_prompt.get("1.0", "end").strip()
        self.save_all_silent()
        threading.Thread(target=lambda: self.runner.run_single_image_test(cat, prompt), daemon=True).start()

    def set_running(self, running: bool) -> None:
        def _set() -> None:
            self.run_btn.configure(state="disabled" if running else "normal", text="运行中..." if running else "运行开启的全部任务")
        self.after(0, _set)

    def set_testing(self, testing: bool) -> None:
        self.set_running(testing)

    def log(self, message: str) -> None:
        def _append() -> None:
            self.log_box.insert("end", f"[{time.strftime('%H:%M:%S')}] {message}\n")
            self.log_box.see("end")
        self.after(0, _append)

    def update_output_box(self, cat: str, text: str) -> None:
        def _update() -> None:
            box = self.output_boxes.get(cat)
            if box:
                box.delete("1.0", "end")
                box.insert("1.0", text or "")
        self.after(0, _update)

    def update_compiled_prompt_box(self, cat: str, text: str) -> None:
        def _update() -> None:
            box = self.compiled_prompt_boxes.get(cat)
            if box:
                box.delete("1.0", "end")
                box.insert("1.0", text or "")
        self.after(0, _update)

    def update_current_feed(self, cat: str, index: int, prompt: str, refs: List[str]) -> None:
        def _update() -> None:
            self.feed_prompt_box.configure(state="normal")
            self.feed_refs_box.configure(state="normal")
            self.feed_prompt_box.delete("1.0", "end")
            self.feed_refs_box.delete("1.0", "end")
            self.feed_prompt_box.insert("1.0", f"任务：{CATEGORIES[cat]['label']} 第 {index} 张\n\n{prompt}")
            if refs:
                lines = [f"共 {len(refs)} 张参考图（最多 10 张）：", ""] + [f"{i}. {p}" for i, p in enumerate(refs, 1)]
            else:
                lines = ["本次没有给生图模型附带参考图。"]
            self.feed_refs_box.insert("1.0", "\n".join(lines))
            self.feed_prompt_box.configure(state="disabled")
            self.feed_refs_box.configure(state="disabled")
        self.after(0, _update)

    def update_prompt_mapping(self, cat: str, blocks: List[Dict[str, str]], images: List[str]) -> None:
        def _update() -> None:
            frame = self.mapping_frames.get(cat)
            summary = self.mapping_summaries.get(cat)
            if not frame or not summary:
                return
            for child in frame.winfo_children():
                child.destroy()
            meta = CATEGORIES[cat]
            if not blocks:
                summary.configure(text="还没有解析到单张图片提示词。")
                return
            summary.configure(text=f"{meta['label']} 已解析 {len(blocks)} 条提示词；目标 {meta['count']} 条。生成后会显示对应图片路径。")
            for idx, block in enumerate(blocks, 1):
                card = ctk.CTkFrame(frame, corner_radius=14)
                card.grid(row=idx - 1, column=0, padx=8, pady=8, sticky="ew")
                card.grid_columnconfigure(0, weight=1)
                header = ctk.CTkFrame(card, fg_color="transparent")
                header.grid(row=0, column=0, padx=10, pady=(10, 4), sticky="ew")
                header.grid_columnconfigure(0, weight=1)
                ctk.CTkLabel(header, text=f"第 {idx} 张 · {block.get('title', '')}", font=ctk.CTkFont(size=15, weight="bold")).grid(row=0, column=0, sticky="w")
                ctk.CTkButton(header, text="复制到生图测试", width=124, command=lambda b=block, c=cat: self.copy_block_to_image_test(c, b)).grid(row=0, column=1, padx=4)
                text = block.get("prompt", "")
                if block.get("negative_prompt"):
                    text += "\n\n负面提示词：" + block.get("negative_prompt", "")
                box = ctk.CTkTextbox(card, height=150)
                box.grid(row=1, column=0, padx=10, pady=4, sticky="ew")
                box.insert("1.0", text)
                img_path = images[idx - 1] if idx - 1 < len(images) else ""
                ctk.CTkLabel(card, text=img_path if img_path else "图片路径：尚未生成", wraplength=920, text_color="#64748b", justify="left").grid(row=2, column=0, padx=10, pady=(4, 10), sticky="w")
        self.after(0, _update)

    def copy_block_to_image_test(self, cat: str, block: Dict[str, str]) -> None:
        cfg = self.collect_config()
        cat_cfg = cfg["categories"][cat]
        prompt = compose_image_prompt(block, self.product_name.get().strip(), self.product_desc.get("1.0", "end").strip(), cat_cfg.get("ratio", CATEGORIES[cat]["default_ratio"]), cat_cfg.get("resolution", CATEGORIES[cat]["default_resolution"]))
        self.single_image_prompt.delete("1.0", "end")
        self.single_image_prompt.insert("1.0", prompt)
        self.test_category.set(CATEGORIES[cat]["label"])
        self.tabs.set("单步测试")

    def reparse_output(self, cat: str) -> None:
        text = self.get_output_text(cat)
        blocks = parse_prompt_blocks(text, CATEGORIES[cat]["count"])
        self.update_prompt_mapping(cat, blocks, [])
        self.log(f"{CATEGORIES[cat]['label']} 从输出重新解析：{len(blocks)} 条。")

    def clear_run_results(self) -> None:
        def _clear() -> None:
            self.result_records.clear()
            self.preview_refs.clear()
            for cat in CATEGORIES:
                self.update_prompt_mapping(cat, [], [])
            self.refresh_gallery()
        self.after(0, _clear)

    def add_result_record(self, record: Dict[str, Any]) -> None:
        def _add() -> None:
            self.result_records.append(record)
            self.refresh_gallery()
        self.after(0, _add)

    def clear_gallery(self) -> None:
        self.result_records.clear()
        self.preview_refs.clear()
        self.refresh_gallery()

    def refresh_gallery(self) -> None:
        for child in self.gallery.winfo_children():
            child.destroy()
        self.preview_refs.clear()
        if not self.result_records:
            ctk.CTkLabel(self.gallery, text="暂无图片。运行完整流程或单独测试生图后，这里会显示图片、完整提示词、读取照片和输出路径。", text_color="#64748b").grid(row=0, column=0, padx=16, pady=16, sticky="w")
            return
        for row, record in enumerate(self.result_records):
            card = ctk.CTkFrame(self.gallery, corner_radius=16)
            card.grid(row=row, column=0, padx=10, pady=10, sticky="ew")
            card.grid_columnconfigure(1, weight=1)
            title = f"{record.get('category_label', '')} 第 {record.get('index', '')} 张 · {record.get('title', '')}"
            ctk.CTkLabel(card, text=title, font=ctk.CTkFont(size=16, weight="bold")).grid(row=0, column=0, columnspan=2, padx=12, pady=(12, 6), sticky="w")
            image_path = record.get("image", "")
            img_box = ctk.CTkFrame(card, width=280)
            img_box.grid(row=1, column=0, padx=12, pady=8, sticky="nw")
            if image_path and os.path.exists(image_path):
                try:
                    img = Image.open(image_path).convert("RGB")
                    img.thumbnail((260, 340))
                    tk_img = ImageTk.PhotoImage(img)
                    self.preview_refs.append(tk_img)
                    ctk.CTkLabel(img_box, image=tk_img, text="").pack(padx=8, pady=8)
                except Exception:
                    ctk.CTkLabel(img_box, text="图片预览失败").pack(padx=8, pady=8)
            elif image_path:
                ctk.CTkLabel(img_box, text="远程图片URL或本地不存在", wraplength=240).pack(padx=8, pady=8)
            else:
                ctk.CTkLabel(img_box, text=f"生成失败：{record.get('error', '')}", wraplength=240, text_color="#ef4444").pack(padx=8, pady=8)
            ctk.CTkLabel(img_box, text=image_path or "无图片路径", wraplength=250, text_color="#64748b", justify="left").pack(padx=8, pady=(0, 8))
            right = ctk.CTkFrame(card, fg_color="transparent")
            right.grid(row=1, column=1, padx=(4, 12), pady=8, sticky="nsew")
            right.grid_columnconfigure(0, weight=1)
            ctk.CTkLabel(right, text="完整喂给生图模型的提示词", font=ctk.CTkFont(size=14, weight="bold")).grid(row=0, column=0, sticky="w")
            prompt_box = ctk.CTkTextbox(right, height=190)
            prompt_box.grid(row=1, column=0, pady=(4, 8), sticky="ew")
            prompt_box.insert("1.0", record.get("prompt", ""))
            ctk.CTkLabel(right, text="生图模型已读取的照片", font=ctk.CTkFont(size=14, weight="bold")).grid(row=2, column=0, sticky="w")
            refs = record.get("reference_images", []) or []
            refs_box = ctk.CTkTextbox(right, height=95)
            refs_box.grid(row=3, column=0, pady=(4, 8), sticky="ew")
            refs_box.insert("1.0", "\n".join([f"{i}. {p}" for i, p in enumerate(refs, 1)]) if refs else "本次没有附带参考图。")
            ctk.CTkLabel(right, text=f"输出文件夹：{record.get('output_dir', '')}", text_color="#64748b", wraplength=900, justify="left").grid(row=4, column=0, sticky="w")


if __name__ == "__main__":
    app = App()
    app.mainloop()
