"""People in a picture: a small YOLO detector run with onnxruntime (class 0 of COCO is the person).

The model file is not part of the repository: `ensure_model` downloads it once into the user data folder, and any YOLOv8-shaped ONNX file
put there under the same name replaces it."""
from __future__ import annotations

import urllib.request
from pathlib import Path
from typing import List, Tuple

import cv2
import numpy as np

cv2.setNumThreads(1)

MODEL_URL = "https://huggingface.co/unity/inference-engine-yolo/resolve/main/models/yolov8n.onnx"
MODEL_NAME = "yolov8n.onnx"
SIZE = 640
NMS_IOU = 0.5


def ensure_model(directory: Path | str, url: str = MODEL_URL) -> Path:
    target = Path(directory) / MODEL_NAME
    if target.exists() and target.stat().st_size > 1_000_000:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".part")
    with urllib.request.urlopen(url, timeout=60) as r, open(tmp, "wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
    tmp.replace(target)
    return target


class PersonDetector:
    def __init__(self, model: Path | str, confidence: float = 0.5) -> None:
        import onnxruntime as ort
        self.confidence = confidence
        opts = ort.SessionOptions()
        opts.intra_op_num_threads, opts.inter_op_num_threads = 2, 1                     # a few threads, and none waiting in a busy loop: the watch runs all day
        opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self._session = ort.InferenceSession(str(model), sess_options=opts, providers=["CPUExecutionProvider"])
        self._input = self._session.get_inputs()[0].name
        self._dtype = np.float16 if "float16" in self._session.get_inputs()[0].type else np.float32

    def people(self, frame: np.ndarray) -> List[Tuple[float, Tuple[int, int, int, int]]]:
        """(confidence, (x, y, w, h)) of each person in a BGR picture, in the picture's own pixels."""
        h, w = frame.shape[:2]
        scale = SIZE / max(h, w)
        nh, nw = int(round(h * scale)), int(round(w * scale))
        canvas = np.full((SIZE, SIZE, 3), 114, np.uint8)
        canvas[:nh, :nw] = cv2.resize(frame, (nw, nh))
        blob = np.ascontiguousarray(canvas[:, :, ::-1].transpose(2, 0, 1)[None]).astype(np.float32) / 255.0
        out = self._session.run(None, {self._input: blob.astype(self._dtype)})[0][0].astype(np.float32)            # (4 + classes, boxes)
        scores = out[4]                                                     # the person is the first class
        keep = scores >= self.confidence
        if not keep.any():
            return []
        boxes = out[:4, keep].T                                             # centre x, centre y, width, height in the 640 square
        conf = scores[keep]
        xywh = [[int((cx - bw / 2) / scale), int((cy - bh / 2) / scale), int(bw / scale), int(bh / scale)] for cx, cy, bw, bh in boxes]
        picked = cv2.dnn.NMSBoxes(xywh, conf.tolist(), self.confidence, NMS_IOU)
        return [(float(conf[i]), tuple(xywh[i])) for i in np.array(picked).reshape(-1)]
