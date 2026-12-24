"""`analyze_image`: looks at an image with whatever the person chose for visual analysis.

The choice lives in the capability settings (`tadamoo/capabilities.py`): the model's own vision projector, a skill or an MCP
server found on this PC and approved, or nothing. With the model's own vision the image is cropped and enlarged on request
(fine detail is read better from a close-up), limited in size, and sent to the loaded model. When vision is off the tool says so
and what to do; it never pretends to have seen the image.
"""
from __future__ import annotations

import base64
import io
import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, List, Optional, Sequence

from tadamoo.capabilities import CapabilityIndex
from tadamoo.side import side_context, side_extra

MAX_BYTES = 12_000_000
LONG_EDGE = 1568                      # larger images are reduced: more pixels cost tokens without showing more
MIN_EDGE = 640                        # a small crop is enlarged to this so the detail is readable
FORMATS = {"PNG", "JPEG", "WEBP", "GIF", "BMP"}
# vision models give positions on a 0-1000 scale of the image (Qwen-VL does whatever it is asked): asked so, said so to the agent
POSITIONS_ASKED = "If you give a position, give it as x and y on a 0-1000 scale of the image's width and height (0,0 top left; 1000,1000 bottom right)."
POSITIONS_NOTE = "[positions above are on a 0-1000 scale of the picture, the scale the computer tools take: give them as they are]"


def positions_note(crop: Optional[Sequence[float]] = None) -> str:
    """How the positions of an answer are used; those of a crop are turned into positions of the whole picture first."""
    if crop is None:
        return POSITIONS_NOTE
    x0, y0, x1, y1 = (min(1.0, max(0.0, float(v))) for v in crop)
    return (f"[positions above are on a 0-1000 scale of the crop: on the whole picture x = {x0 * 1000:.0f} + x * {x1 - x0:.3f} and y = {y0 * 1000:.0f} + y * {y1 - y0:.3f}, "
            "which the computer tools take]")


def vision_loaded(endpoint: str, api_key: Optional[str], timeout: float = 5.0) -> bool:
    """Whether the loaded model takes images (`/v1/models` lists its input modalities). A list where no model says its modalities
    (TaDaMoo's own server, which the conversations talk to, lists only "tadamoo-agent") is not a no: the engine behind it answers."""
    req = urllib.request.Request(endpoint.rstrip("/") + "/v1/models", headers={"Authorization": f"Bearer {api_key}"} if api_key else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        said = [(m.get("architecture") or {}).get("input_modalities") for m in data.get("data", [])]
        if said and not any(said):
            return True
        return any("image" in (s or []) for s in said)
    except (urllib.error.URLError, OSError, ValueError):
        return False


def prepare_image(raw: bytes, crop: Optional[Sequence[float]] = None) -> str:
    """The image as a data URL: opened and checked, cropped to a region (fractions of the width and height), kept within the
    long edge and enlarged when the region is small."""
    from PIL import Image
    if len(raw) > MAX_BYTES:
        raise ValueError(f"The file is {len(raw) // 1_000_000} MB; the most is {MAX_BYTES // 1_000_000} MB.")
    try:
        img = Image.open(io.BytesIO(raw))
    except Exception:
        raise ValueError("That is not an image I can read (PNG, JPEG, WEBP, GIF or BMP).") from None
    if (img.format or "") not in FORMATS:
        raise ValueError("That is not an image I can read (PNG, JPEG, WEBP, GIF or BMP).")
    img.load()
    img = img.convert("RGB")
    if crop is not None:
        if len(crop) != 4 or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in crop):
            raise ValueError("crop is four numbers from 0 to 1: left, top, right, bottom.")
        x0, y0, x1, y1 = (min(1.0, max(0.0, float(v))) for v in crop)
        if x1 - x0 < 0.02 or y1 - y0 < 0.02:
            raise ValueError("The crop is too small or inverted: left < right and top < bottom.")
        w, h = img.size
        img = img.crop((int(x0 * w), int(y0 * h), max(int(x0 * w) + 1, int(x1 * w)), max(int(y0 * h) + 1, int(y1 * h))))
    long_edge = max(img.size)
    scale = LONG_EDGE / long_edge if long_edge > LONG_EDGE else (MIN_EDGE / long_edge if crop is not None and long_edge < MIN_EDGE else 1.0)
    if scale != 1.0:
        img = img.resize((max(1, round(img.width * scale)), max(1, round(img.height * scale))), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, "PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode("ascii")


def register_vision_tool(registry: Any, index: CapabilityIndex, read_path: Callable[[str], Path], endpoint: str, api_key: Optional[str],
                         client: Any, vision_check: Optional[Callable[[], bool]] = None) -> None:
    """Adds `analyze_image`. `read_path` turns the model's path into one inside the workspace (and refuses an escape)."""
    from tadamoo.tools.registry import EffectClass
    check = vision_check or (lambda: vision_loaded(endpoint, api_key))

    def analyze_image(path: str, question: str, crop: Optional[List[float]] = None) -> str:
        choice = index.settings()["visual"]
        if choice == "none":
            return "Visual analysis is not set up. Ask the person to choose one in Settings, under Capabilities."
        if choice != "builtin":
            entry = index.get(choice)
            if entry is None or entry["state"] != "approved":
                return f"The visual analysis the person chose ({choice}) is not available or not approved: Settings, under Capabilities."
            if entry["kind"] == "skill":
                try:
                    return f"Use this skill to look at the image {path} and answer: {question}\n\n{index.body(choice)}"
                except (KeyError, ValueError, PermissionError) as exc:
                    return str(exc.args[0] if exc.args else exc)
            return (f"Use call_capability with id '{choice}': leave tool empty to list its tools, then call the one that analyses an image, "
                    f"giving it the path {path}. The question is: {question}")
        try:
            raw = read_path(path).read_bytes()
            url = prepare_image(raw, crop)
        except (OSError, PermissionError) as exc:
            return f"Could not read the image: {exc}"
        except ValueError as exc:
            return str(exc)
        except Exception as exc:                                  # a damaged file raises many kinds of error
            return f"That file could not be opened as an image ({type(exc).__name__})."
        if not check():
            return ("The loaded model cannot see images: its vision is off. Tell the person; they can turn it on in the model's settings "
                    "(vision: dynamic, then restart the server), or choose another visual analysis in Settings.")
        own = side_extra(client, "vision")                         # a call of its own: read in the conversation's slot it would push the conversation out of the cache
        try:
            reply = client.chat_completion(**({"extra": own, "max_tokens": side_context(client, "vision") // 2} if own else {}),
                messages=[{"role": "user", "content": [{"type": "image_url", "image_url": {"url": url}},
                                                       {"type": "text", "text": str(question)[:2000] + "\n\n" + POSITIONS_ASKED}]}],
                timeout=180.0)
            text = (reply["choices"][0]["message"].get("content") or "").strip()
            return (text + "\n\n" + positions_note(crop)) if text else "The model returned no description."
        except Exception as exc:
            return f"The model could not look at the image: {type(exc).__name__}: {exc}"

    registry.register(
        "analyze_image", "Looks at an image file in the workspace and answers a question about it. For fine detail pass `crop` "
                         "[left, top, right, bottom] as fractions of the image (0 to 1): the region is enlarged.",
        {"type": "object", "properties": {"path": {"type": "string"}, "question": {"type": "string"},
                                          "crop": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4}},
         "required": ["path", "question"]}, EffectClass.PURE, analyze_image, untrusted=True)
