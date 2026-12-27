"""The 68 face points of DWPose, from the ONNX file its authors publish (yzd-v/DWPose, dw-ll_ucoco_384.onnx), with onnxruntime.

TaDaMoo's replacement for mmpose's `init_model` and `inference_topdown` in this vendored copy: mmpose needs mmcv, which has no ready build for the PyTorch in use and had to be
compiled on the PC. The steps are those of the config (rtmpose-l_8xb32-270e_coco-ubody-wholebody-384x288.py): the whole picture as the box with 1.25 of padding, a 288x384 input
in RGB, the SimCC maximum at half a pixel, and the average with the mirrored picture (`flip_test`)."""
import cv2
import numpy as np

INPUT = (288, 384)                                       # width, height
SPLIT = 2.0
PADDING = 1.25
MEAN = np.array([123.675, 116.28, 103.53], np.float32)
STD = np.array([58.395, 57.12, 57.375], np.float32)
FACE = slice(23, 91)                                     # the 68 face points among the 133 of the whole body
# the point each face point becomes in a mirrored picture (the 68-point layout)
MIRROR = np.array([*range(16, -1, -1), *range(26, 16, -1), 27, 28, 29, 30, 35, 34, 33, 32, 31, 45, 44, 43, 42, 47, 46, 39, 38, 37, 36, 41, 40,
                   54, 53, 52, 51, 50, 49, 48, 59, 58, 57, 56, 55, 64, 63, 62, 61, 60, 67, 66, 65])


def box(width, height):
    """(center, scale) of the whole picture, widened to the shape of the input."""
    w, h = width * PADDING, height * PADDING
    ratio = INPUT[0] / INPUT[1]
    if w > h * ratio:
        h = w / ratio
    else:
        w = h * ratio
    return np.array([width / 2, height / 2], np.float32), np.array([w, h], np.float32)


def decode(x, y, center, scale):
    """Points in the picture from the two SimCC outputs, each (points, bins)."""
    at = np.stack([x.argmax(-1), y.argmax(-1)], -1).astype(np.float32) / SPLIT
    return at / np.array(INPUT, np.float32) * scale + center - scale / 2


class FacePoints:
    """`FacePoints(path)(frame)` -> (68, 2) points of a BGR frame. It runs on the processor: it only prepares a clip, and takes no VRAM."""

    def __init__(self, path):
        import onnxruntime
        options = onnxruntime.SessionOptions()
        options.log_severity_level = 3
        self.session = onnxruntime.InferenceSession(path, options, providers=["CPUExecutionProvider"])
        self.input = self.session.get_inputs()[0].name

    def _run(self, picture):
        x, y = self.session.run(None, {self.input: picture.transpose(2, 0, 1)[None]})[:2]
        return x[0][FACE], y[0][FACE]

    def __call__(self, frame):
        height, width = frame.shape[:2]
        center, scale = box(width, height)
        ratio = INPUT[0] / scale[0]
        move = np.array([[ratio, 0, INPUT[0] / 2 - ratio * center[0]], [0, ratio, INPUT[1] / 2 - ratio * center[1]]], np.float32)
        picture = cv2.cvtColor(cv2.warpAffine(frame, move, INPUT, flags=cv2.INTER_LINEAR), cv2.COLOR_BGR2RGB)
        picture = ((picture.astype(np.float32) - MEAN) / STD).astype(np.float32)
        x, y = self._run(picture)
        fx, fy = self._run(np.ascontiguousarray(picture[:, ::-1]))
        return decode((x + fx[MIRROR][:, ::-1]) / 2, (y + fy[MIRROR]) / 2, center, scale)
