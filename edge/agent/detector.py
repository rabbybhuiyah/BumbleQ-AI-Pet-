"""Object detector. Metrics only use people; the live view also names other objects."""
from __future__ import annotations

from typing import Protocol

import cv2
import numpy as np


# The COCO classes in model order, with plainer names for a few.
CLASS_NAMES = (
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck", "boat", "traffic light",
    "fire hydrant", "stop sign", "parking meter", "bench", "bird", "cat", "dog", "horse", "sheep", "cow",
    "elephant", "bear", "zebra", "giraffe", "backpack", "umbrella", "handbag", "tie", "suitcase", "frisbee",
    "skis", "snowboard", "ball", "kite", "baseball bat", "baseball glove", "skateboard", "surfboard",
    "tennis racket", "bottle", "wine glass", "cup", "fork", "knife", "spoon", "bowl", "banana", "apple",
    "sandwich", "orange", "broccoli", "carrot", "hot dog", "pizza", "donut", "cake", "chair", "sofa",
    "plant", "bed", "table", "toilet", "tv", "laptop", "mouse", "remote", "keyboard", "phone", "microwave",
    "oven", "toaster", "sink", "refrigerator", "book", "clock", "vase", "scissors", "teddy bear",
    "hair dryer", "toothbrush",
)


class Detector(Protocol):
    def detect(self, frame: np.ndarray) -> np.ndarray:
        """Returns an (N, 5) array of person boxes: x1, y1, x2, y2, score (pixels)."""
        ...

    def analyse(self, frame: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Returns the same person boxes, and an (M, 6) array of every recognised
        object, people included: x1, y1, x2, y2, score, index into CLASS_NAMES."""
        ...


class YoloxDetector:
    """YOLOX (Apache-2.0) exported to ONNX, run with ONNX Runtime.

    Works with the official yolox_{nano,tiny,s,m}.onnx exports, which take a
    letterboxed BGR image with raw 0..255 values and return undecoded outputs.
    """

    PERSON_CLASS = 0

    def __init__(self, model_path: str, score_threshold: float = 0.25, nms_threshold: float = 0.45):
        import onnxruntime as ort

        providers = [p for p in ("CUDAExecutionProvider", "CPUExecutionProvider")
                     if p in ort.get_available_providers()]
        self._session = ort.InferenceSession(model_path, providers=providers)
        inp = self._session.get_inputs()[0]
        self._input_name = inp.name
        self._size = (int(inp.shape[2]), int(inp.shape[3]))  # h, w
        self.score_threshold = score_threshold
        self.nms_threshold = nms_threshold
        self._grids, self._strides = self._make_grids(self._size)

    @staticmethod
    def _make_grids(size: tuple[int, int]) -> tuple[np.ndarray, np.ndarray]:
        grids, strides = [], []
        for stride in (8, 16, 32):
            h, w = size[0] // stride, size[1] // stride
            xv, yv = np.meshgrid(np.arange(w), np.arange(h))
            grids.append(np.stack((xv, yv), 2).reshape(-1, 2))
            strides.append(np.full((h * w, 1), stride))
        return np.concatenate(grids).astype(np.float32), np.concatenate(strides).astype(np.float32)

    def detect(self, frame: np.ndarray) -> np.ndarray:
        out, ratio = self._infer(frame)
        return self._people(out, ratio)

    def analyse(self, frame: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        out, ratio = self._infer(frame)
        return self._people(out, ratio), self._objects(out, ratio)

    def _infer(self, frame: np.ndarray) -> tuple[np.ndarray, float]:
        h, w = self._size
        ratio = min(h / frame.shape[0], w / frame.shape[1])
        resized = cv2.resize(
            frame, (int(frame.shape[1] * ratio), int(frame.shape[0] * ratio)),
            interpolation=cv2.INTER_LINEAR,
        )
        padded = np.full((h, w, 3), 114, dtype=np.uint8)
        padded[: resized.shape[0], : resized.shape[1]] = resized
        blob = padded.transpose(2, 0, 1)[None].astype(np.float32)

        return self._session.run(None, {self._input_name: blob})[0][0], ratio

    def _boxes(self, out: np.ndarray, keep: np.ndarray, ratio: float) -> np.ndarray:
        out, grids, strides = out[keep], self._grids[keep], self._strides[keep]
        centers = (out[:, :2] + grids) * strides
        sizes = np.exp(out[:, 2:4]) * strides
        return np.concatenate((centers - sizes / 2, centers + sizes / 2), axis=1) / ratio

    def _objects(self, out: np.ndarray, ratio: float) -> np.ndarray:
        classes = out[:, 5:].argmax(axis=1)
        scores = out[:, 4] * out[np.arange(len(out)), 5 + classes]
        keep = scores > self.score_threshold
        if not keep.any():
            return np.zeros((0, 6), dtype=np.float32)
        boxes, scores, classes = self._boxes(out, keep, ratio), scores[keep], classes[keep]
        xywh = np.concatenate((boxes[:, :2], boxes[:, 2:] - boxes[:, :2]), axis=1)
        idx = cv2.dnn.NMSBoxesBatched(xywh.tolist(), scores.tolist(), classes.tolist(),
                                      self.score_threshold, self.nms_threshold)
        idx = np.asarray(idx, dtype=int).reshape(-1)
        return np.concatenate((boxes[idx], scores[idx, None], classes[idx, None]), axis=1).astype(np.float32)

    def _people(self, out: np.ndarray, ratio: float) -> np.ndarray:
        scores = out[:, 4] * out[:, 5 + self.PERSON_CLASS]
        keep = scores > self.score_threshold
        if not keep.any():
            return np.zeros((0, 5), dtype=np.float32)
        boxes, scores = self._boxes(out, keep, ratio), scores[keep]
        xywh = np.concatenate((boxes[:, :2], boxes[:, 2:] - boxes[:, :2]), axis=1)
        idx = cv2.dnn.NMSBoxes(xywh.tolist(), scores.tolist(), self.score_threshold, self.nms_threshold)
        idx = np.asarray(idx, dtype=int).reshape(-1)
        return np.concatenate((boxes[idx], scores[idx, None]), axis=1).astype(np.float32)
