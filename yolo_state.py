import time
from dataclasses import dataclass
from typing import List, Optional, Tuple, Dict

import cv2
import mss
from ultralytics import YOLO
import numpy as np
from collections import deque
from dataclasses import dataclass
from typing import Optional, Dict

TEXT_COLOR = (0, 0, 0)  # black


def fmt_score(x: Optional[float]) -> str:
    return "N/A" if x is None else f"{x:.3f}"


# =========================
# Data structures
# =========================
@dataclass
class BBox:
    x1: int
    y1: int
    x2: int
    y2: int
    conf: float = 1.0

    @property
    def w(self) -> int:
        return max(1, self.x2 - self.x1)

    @property
    def h(self) -> int:
        return max(1, self.y2 - self.y1)

    @property
    def cx(self) -> float:
        return 0.5 * (self.x1 + self.x2)

    @property
    def cy(self) -> float:
        return 0.5 * (self.y1 + self.y2)

    @property
    def area(self) -> int:
        return self.w * self.h


# =========================
# Utility
# =========================
def clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


# =========================
# ROI helpers (HUD)
# =========================
def crop_roi(img: np.ndarray, roi: Dict[str, int]) -> np.ndarray:
    x, y, w, h = roi["x"], roi["y"], roi["w"], roi["h"]
    x1 = max(0, min(img.shape[1] - 1, x))
    y1 = max(0, min(img.shape[0] - 1, y))
    x2 = max(0, min(img.shape[1], x + w))
    y2 = max(0, min(img.shape[0], y + h))
    if x2 <= x1 or y2 <= y1:
        return img[0:1, 0:1]
    return img[y1:y2, x1:x2]


def fill_ratio_hsv_range(
    roi_img: np.ndarray,
    h_lo: int,
    h_hi: int,
    s_th: int = 70,
    v_th: int = 60,
) -> float:
    hsv = cv2.cvtColor(roi_img, cv2.COLOR_BGR2HSV)
    h = hsv[:, :, 0]
    s = hsv[:, :, 1]
    v = hsv[:, :, 2]
    mask = (h >= h_lo) & (h <= h_hi) & (s >= s_th) & (v >= v_th)
    return float(np.count_nonzero(mask)) / float(max(1, mask.size))


def warp_bar_to_rect(img_small: np.ndarray, quad: np.ndarray, out_w: int, out_h: int) -> np.ndarray:
    """
    quad: shape (4,2) float32, order = [tl, tr, br, bl]
    """
    dst = np.array([[0, 0], [out_w - 1, 0], [out_w - 1, out_h - 1], [0, out_h - 1]], dtype=np.float32)
    M = cv2.getPerspectiveTransform(quad.astype(np.float32), dst)
    warped = cv2.warpPerspective(img_small, M, (out_w, out_h), flags=cv2.INTER_LINEAR)
    return warped


# 优化后的血量识别算法（线性扫描）
def hp_ratio_robust(
    bar_rect_bgr: np.ndarray,
    is_p1: bool = True,  
    s_th: int = 130,      # 高饱和度阈值
    v_th: int = 150,      # 高亮度阈值
) -> float:
    if bar_rect_bgr is None or bar_rect_bgr.size == 0:
        return 0.0

    H, W = bar_rect_bgr.shape[:2]

    # 只取中间的 30% 区域，避开文字干扰
    y_start = int(H * 0.25)
    y_end = int(H * 0.55)
    roi = bar_rect_bgr[y_start:y_end, :]

    if roi.size == 0:
        return 0.0

    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    s = hsv[:, :, 1]
    v = hsv[:, :, 2]

    # 只有鲜艳且明亮的像素才算血量
    mask = (s > s_th) & (v > v_th)

    total_pixels = roi.shape[0] * roi.shape[1]
    active_pixels = np.count_nonzero(mask)

    if total_pixels == 0:
        return 0.0
    
    ratio = active_pixels / float(total_pixels)
    
    if ratio < 0.01:
        return 0.0
        
    return float(np.clip(ratio, 0.0, 1.0))

# ==========================================
# RL 数据打包器 (State Packer)
# ==========================================
@dataclass
class AgentState:
    # 基础位置 (归一化 0-1)
    x: float = 0.0
    y: float = 0.0
    w: float = 0.0
    h: float = 0.0
    
    # 动态信息 (Delta)
    vx: float = 0.0      # 水平速度 (正=向右)
    vy: float = 0.0      # 垂直速度 (正=向下)
    dw: float = 0.0      # 宽度变化率 (正=变宽/出招)
    
    # 状态标志
    hp: float = 1.0
    drive: float = 1.0
    super_lvl: float = 0.0
    is_jumping: float = 0.0  # float 0.0 or 1.0 for RL
    is_knockdown: float = 0.0
    
    
# =========================
# Appearance matcher (identity)
# =========================
class AppearanceMatcher:
    def __init__(
        self,
        crop_size: Tuple[int, int] = (96, 96),
        bank_max: int = 8,
        add_threshold: float = 0.70,
        switch_frames: int = 6,
        switch_margin: float = 0.06,
        decay_on_ambiguous: int = 1,
    ):
        self.crop_w, self.crop_h = crop_size
        self.bank_max = int(bank_max)
        self.add_threshold = float(add_threshold)

        self.self_bank: List[np.ndarray] = []
        self.opp_bank: List[np.ndarray] = []
        self.initialized: bool = False

        self.current_self_is_left: Optional[bool] = None
        self._switch_cnt: int = 0
        self.switch_frames = max(1, int(switch_frames))
        self.switch_margin = float(switch_margin)
        self.decay_on_ambiguous = max(0, int(decay_on_ambiguous))

    def reset(self) -> None:
        self.self_bank = []
        self.opp_bank = []
        self.initialized = False
        self.current_self_is_left = None
        self._switch_cnt = 0

    def _extract_patch(self, frame_small: np.ndarray, bb: BBox) -> Optional[np.ndarray]:
        x1 = int(clamp(bb.x1, 0, frame_small.shape[1] - 1))
        y1 = int(clamp(bb.y1, 0, frame_small.shape[0] - 1))
        x2 = int(clamp(bb.x2, 0, frame_small.shape[1] - 1))
        y2 = int(clamp(bb.y2, 0, frame_small.shape[0] - 1))
        if x2 <= x1 + 2 or y2 <= y1 + 2:
            return None

        h = y2 - y1
        y2_u = y1 + int(0.60 * h)
        y2_u = max(y1 + 2, min(y2_u, y2))

        crop = frame_small[y1:y2_u, x1:x2]
        if crop.size == 0:
            return None

        crop = cv2.resize(crop, (self.crop_w, self.crop_h), interpolation=cv2.INTER_AREA)
        g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        g = cv2.GaussianBlur(g, (3, 3), 0)
        g = cv2.equalizeHist(g)
        return g

    def _match_score(self, patch: Optional[np.ndarray], bank: List[np.ndarray]) -> Optional[float]:
        if patch is None or not bank:
            return None
        best = -1.0
        for tpl in bank:
            res = cv2.matchTemplate(patch, tpl, cv2.TM_CCOEFF_NORMED)
            score = float(res[0, 0])
            if score > best:
                best = score
        return best

    def init_from_choice(self, frame_small: np.ndarray, left: Optional[BBox], right: Optional[BBox], choose_left_as_self: bool) -> bool:
        if left is None or right is None:
            return False

        self.reset()
        self_bb = left if choose_left_as_self else right
        opp_bb = right if choose_left_as_self else left

        p_self = self._extract_patch(frame_small, self_bb)
        p_opp = self._extract_patch(frame_small, opp_bb)
        if p_self is None or p_opp is None:
            return False

        self.self_bank.append(p_self)
        self.opp_bank.append(p_opp)
        self.initialized = True
        self.current_self_is_left = choose_left_as_self
        self._switch_cnt = 0
        return True

    def decide(
        self, frame_small: np.ndarray, left: Optional[BBox], right: Optional[BBox]
    ) -> Tuple[Optional[BBox], Optional[BBox], Optional[bool], Optional[float], Optional[float]]:
        if not self.initialized or left is None or right is None or self.current_self_is_left is None:
            return None, None, None, None, None

        p_left = self._extract_patch(frame_small, left)
        p_right = self._extract_patch(frame_small, right)

        s_left = self._match_score(p_left, self.self_bank)
        s_right = self._match_score(p_right, self.self_bank)

        if s_left is None or s_right is None:
            if self.decay_on_ambiguous > 0:
                self._switch_cnt = max(0, self._switch_cnt - self.decay_on_ambiguous)
            if self.current_self_is_left:
                return left, right, True, s_left, s_right
            return right, left, False, s_left, s_right

        preferred_self_is_left = (s_left >= s_right)

        if preferred_self_is_left != self.current_self_is_left:
            advantage = (s_left - s_right) if preferred_self_is_left else (s_right - s_left)
            if advantage >= self.switch_margin:
                self._switch_cnt += 1
            else:
                self._switch_cnt = max(0, self._switch_cnt - self.decay_on_ambiguous)

            if self._switch_cnt >= self.switch_frames:
                self.current_self_is_left = preferred_self_is_left
                self._switch_cnt = 0
        else:
            self._switch_cnt = max(0, self._switch_cnt - self.decay_on_ambiguous)

        # online update
        if self.current_self_is_left:
            chosen_patch, chosen_score = p_left, s_left
            other_patch, other_score = p_right, s_right
        else:
            chosen_patch, chosen_score = p_right, s_right
            other_patch, other_score = p_left, s_left

        if chosen_patch is not None and chosen_score is not None and chosen_score >= self.add_threshold:
            self.self_bank.append(chosen_patch)
            if len(self.self_bank) > self.bank_max:
                self.self_bank.pop(0)

        if other_patch is not None and other_score is not None and other_score < (self.add_threshold - 0.10):
            self.opp_bank.append(other_patch)
            if len(self.opp_bank) > self.bank_max:
                self.opp_bank.pop(0)

        if self.current_self_is_left:
            return left, right, True, s_left, s_right
        return right, left, False, s_left, s_right


# =========================
# Vision core (YOLO + jump + knockdown)
# =========================
class SF6Vision:
    def __init__(
        self,
        monitor_index: int = 2,
        roi: Optional[Dict[str, int]] = None,
        yolo_period: int = 1,
        infer_size: Tuple[int, int] = (640, 360),
        conf_th: float = 0.30,
        iou_th: float = 0.50,
        min_area: int = 1500,
        max_boxes_keep: int = 20,
        jump_airborne_ratio: float = 1.0 / 3.0,
        jump_hold_frames: int = 1,
    ):
        self.model = YOLO("yolov8n.pt")
        self.model.fuse()

        self.sct = mss.mss()
        mon = self.sct.monitors[monitor_index]
        if roi is None:
            self.cap_region = dict(mon)
        else:
            self.cap_region = {
                "left": mon["left"] + roi["left"],
                "top": mon["top"] + roi["top"],
                "width": roi["width"],
                "height": roi["height"],
            }

        self.yolo_period = max(1, int(yolo_period))
        self.infer_w, self.infer_h = infer_size
        self.conf_th = float(conf_th)
        self.iou_th = float(iou_th)
        self.min_area = int(min_area)
        self.max_boxes_keep = int(max_boxes_keep)

        self.frame_id = 0
        self.prev_left: Optional[BBox] = None
        self.prev_right: Optional[BBox] = None

        self.knockdown_height_ratio_thresh = 0.55
        self._left_ref_h: Optional[float] = None
        self._right_ref_h: Optional[float] = None

        self.jump_hold_frames = max(1, int(jump_hold_frames))
        self.jump_line_y = int(self.infer_h * (1.0 - float(jump_airborne_ratio)))
        self._left_jump_cnt = 0
        self._right_jump_cnt = 0

    def capture(self) -> np.ndarray:
        return np.array(self.sct.grab(self.cap_region))[:, :, :3]

    def run_yolo(self, img_small: np.ndarray) -> List[BBox]:
        results = self.model(img_small, conf=self.conf_th, iou=self.iou_th, verbose=False)
        out: List[BBox] = []
        for r in results:
            if r.boxes is None:
                continue
            for b in r.boxes[: self.max_boxes_keep]:
                x1, y1, x2, y2 = map(int, b.xyxy[0])
                conf = float(b.conf[0])
                bb = BBox(x1, y1, x2, y2, conf=conf)
                if bb.area >= self.min_area:
                    out.append(bb)
        return out

    def _select_two_players(self, boxes: List[BBox]) -> Tuple[Optional[BBox], Optional[BBox]]:
        if not boxes:
            return None, None
        boxes_sorted = sorted(boxes, key=lambda b: b.area, reverse=True)
        top2 = boxes_sorted[:2]
        if len(top2) == 1:
            return top2[0], None
        left, right = (top2[0], top2[1]) if top2[0].cx <= top2[1].cx else (top2[1], top2[0])
        return left, right

    def _update_reference_heights(self, left: Optional[BBox], right: Optional[BBox]) -> None:
        alpha = 0.05
        if left is not None:
            if self._left_ref_h is None:
                self._left_ref_h = float(left.h)
            else:
                if left.h > 0.6 * self._left_ref_h:
                    self._left_ref_h = (1 - alpha) * self._left_ref_h + alpha * float(left.h)
        if right is not None:
            if self._right_ref_h is None:
                self._right_ref_h = float(right.h)
            else:
                if right.h > 0.6 * self._right_ref_h:
                    self._right_ref_h = (1 - alpha) * self._right_ref_h + alpha * float(right.h)

    def _is_knockdown(self, bb: BBox, ref_h: Optional[float]) -> bool:
        if ref_h is None:
            return False
        return bb.h < self.knockdown_height_ratio_thresh * ref_h

    def _jump_by_screen_bottom(self, bb: Optional[BBox], cnt: int) -> Tuple[bool, int]:
        if bb is None:
            return False, 0
        airborne_now = bb.y2 < self.jump_line_y
        if airborne_now:
            cnt = min(cnt + 1, 999)
        else:
            cnt = 0
        airborne = cnt >= self.jump_hold_frames
        return airborne, cnt

    @staticmethod
    def _distance_bin(dist_norm: float) -> int:
        if dist_norm < 0.10:
            return 0
        if dist_norm < 0.22:
            return 1
        if dist_norm < 0.40:
            return 2
        return 3

    def step(self) -> Tuple[np.ndarray, Optional[BBox], Optional[BBox], bool, bool, bool, bool]:
        self.frame_id += 1
        frame = self.capture()
        small = cv2.resize(frame, (self.infer_w, self.infer_h))

        if (self.frame_id % self.yolo_period) == 0:
            boxes = self.run_yolo(small)
            left, right = self._select_two_players(boxes)
            self.prev_left, self.prev_right = left, right
        else:
            left, right = self.prev_left, self.prev_right

        self._update_reference_heights(left, right)

        left_jump, self._left_jump_cnt = self._jump_by_screen_bottom(left, self._left_jump_cnt)
        right_jump, self._right_jump_cnt = self._jump_by_screen_bottom(right, self._right_jump_cnt)

        left_knock = left is not None and self._is_knockdown(left, self._left_ref_h)
        right_knock = right is not None and self._is_knockdown(right, self._right_ref_h)

        return small, left, right, left_jump, right_jump, left_knock, right_knock


# =========================
# Digit reader (Super number)
# =========================
class DigitReader:
    def __init__(
        self,
        crop_size: Tuple[int, int] = (32, 32),
        bank_max_per_digit: int = 12,
        switch_frames: int = 4,
        switch_margin: float = 0.04,
        min_conf: float = 0.45,
    ):
        self.w, self.h = int(crop_size[0]), int(crop_size[1])
        self.bank_max = int(bank_max_per_digit)

        self.switch_frames = int(switch_frames)
        self.switch_margin = float(switch_margin)
        self.min_conf = float(min_conf)

        self.templates: Dict[int, List[np.ndarray]] = {d: [] for d in range(10)}

        self.cur_digit: Optional[int] = None
        self.cur_score: Optional[float] = None
        self._pending_digit: Optional[int] = None
        self._pending_cnt: int = 0

    def _prep(self, roi_bgr: np.ndarray) -> Optional[np.ndarray]:
        if roi_bgr is None or roi_bgr.size == 0:
            return None
        g = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2GRAY)
        g = cv2.resize(g, (self.w, self.h), interpolation=cv2.INTER_AREA)
        g = cv2.GaussianBlur(g, (3, 3), 0)
        g = cv2.equalizeHist(g)

        bw = cv2.adaptiveThreshold(
            g, 255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY,
            11, 2
        )
        bw = cv2.morphologyEx(bw, cv2.MORPH_CLOSE, np.ones((2, 2), np.uint8), iterations=1)
        return bw

    def learn(self, label: int, roi_bgr: np.ndarray) -> bool:
        if label < 0 or label > 9:
            return False
        patch = self._prep(roi_bgr)
        if patch is None:
            return False
        self.templates[label].append(patch)
        if len(self.templates[label]) > self.bank_max:
            self.templates[label].pop(0)
        return True

    def _score_against_digit(self, patch: np.ndarray, d: int) -> Optional[float]:
        bank = self.templates.get(d, [])
        if not bank:
            return None
        best = -1.0
        for tpl in bank:
            s = float(cv2.matchTemplate(patch, tpl, cv2.TM_CCOEFF_NORMED)[0, 0])
            if s > best:
                best = s
        return best

    def predict(self, roi_bgr: np.ndarray, candidates: Tuple[int, ...] = (0, 1, 2, 3)) -> Tuple[Optional[int], Optional[float]]:
        patch = self._prep(roi_bgr)
        if patch is None:
            return self.cur_digit, self.cur_score

        best_d: Optional[int] = None
        best_s: float = -1.0

        for d in candidates:
            s = self._score_against_digit(patch, d)
            if s is None:
                continue
            if s > best_s:
                best_s = s
                best_d = d

        if best_d is None or best_s < self.min_conf:
            return self.cur_digit, best_s if best_d is not None else self.cur_score

        if self.cur_digit is None:
            self.cur_digit, self.cur_score = best_d, best_s
            self._pending_digit, self._pending_cnt = None, 0
            return self.cur_digit, self.cur_score

        if best_d == self.cur_digit:
            self.cur_score = best_s
            self._pending_digit, self._pending_cnt = None, 0
            return self.cur_digit, self.cur_score

        advantage = best_s - (self.cur_score if self.cur_score is not None else 0.0)
        if advantage >= self.switch_margin:
            if self._pending_digit == best_d:
                self._pending_cnt += 1
            else:
                self._pending_digit = best_d
                self._pending_cnt = 1

            if self._pending_cnt >= self.switch_frames:
                self.cur_digit, self.cur_score = best_d, best_s
                self._pending_digit, self._pending_cnt = None, 0
        else:
            self._pending_cnt = max(0, self._pending_cnt - 1)
            if self._pending_cnt == 0:
                self._pending_digit = None

        return self.cur_digit, self.cur_score


# =========================
# HUD Reader (HP/Drive bars + Super digit)
# =========================
class HUDReader:
    def __init__(
        self,
        # HP quads (in 640x360 coordinates)
        p1_hp_quad: np.ndarray,
        p2_hp_quad: np.ndarray,
        # drive/super are rectangular ROIs
        p1_drive_roi: Dict[str, int],
        p2_drive_roi: Dict[str, int],
        p1_super_roi: Dict[str, int],
        p2_super_roi: Dict[str, int],
        alpha: float = 0.15,
        hp_rect_size: Tuple[int, int] = (320, 24),
    ):
        self.p1_hp_quad = p1_hp_quad.astype(np.float32)
        self.p2_hp_quad = p2_hp_quad.astype(np.float32)
        self.p1_drive_roi = p1_drive_roi
        self.p2_drive_roi = p2_drive_roi
        self.p1_super_roi = p1_super_roi
        self.p2_super_roi = p2_super_roi

        self.hp_rect_w, self.hp_rect_h = int(hp_rect_size[0]), int(hp_rect_size[1])

        self.alpha = float(alpha)

        self._p1_hp: Optional[float] = None
        self._p2_hp: Optional[float] = None
        self._p1_drive: Optional[float] = None
        self._p2_drive: Optional[float] = None

        self.p1_super_digit = DigitReader()
        self.p2_super_digit = DigitReader()

        self._p1_super_level: Optional[int] = None
        self._p2_super_level: Optional[int] = None
        self._p1_super_score: Optional[float] = None
        self._p2_super_score: Optional[float] = None

        # debug: expose last warped bars
        self.last_p1_bar: Optional[np.ndarray] = None
        self.last_p2_bar: Optional[np.ndarray] = None

    def _ema(self, prev: Optional[float], cur: float) -> float:
        if prev is None:
            return cur
        return (1.0 - self.alpha) * prev + self.alpha * cur

    def read(self, img_small: np.ndarray) -> Dict[str, Optional[float]]:
        # ---- HP via warp ----
        p1_bar = warp_bar_to_rect(img_small, self.p1_hp_quad, self.hp_rect_w, self.hp_rect_h)
        p2_bar = warp_bar_to_rect(img_small, self.p2_hp_quad, self.hp_rect_w, self.hp_rect_h)
        self.last_p1_bar = p1_bar
        self.last_p2_bar = p2_bar

        # 使用优化后的 robust 算法
        p1_hp = hp_ratio_robust(p1_bar, is_p1=True)
        p2_hp = hp_ratio_robust(p2_bar, is_p1=False)

        # ---- Drive (yellow-green) ----
        p1_drive = fill_ratio_hsv_range(crop_roi(img_small, self.p1_drive_roi), h_lo=20, h_hi=85, s_th=70, v_th=60)
        p2_drive = fill_ratio_hsv_range(crop_roi(img_small, self.p2_drive_roi), h_lo=20, h_hi=85, s_th=70, v_th=60)

        self._p1_hp = self._ema(self._p1_hp, p1_hp)
        self._p2_hp = self._ema(self._p2_hp, p2_hp)
        self._p1_drive = self._ema(self._p1_drive, p1_drive)
        self._p2_drive = self._ema(self._p2_drive, p2_drive)

        # ---- Super digit ----
        p1_super_roi_img = crop_roi(img_small, self.p1_super_roi)
        p2_super_roi_img = crop_roi(img_small, self.p2_super_roi)

        p1_level, p1_score = self.p1_super_digit.predict(p1_super_roi_img, candidates=(0, 1, 2, 3))
        p2_level, p2_score = self.p2_super_digit.predict(p2_super_roi_img, candidates=(0, 1, 2, 3))

        self._p1_super_level = p1_level
        self._p2_super_level = p2_level
        self._p1_super_score = p1_score
        self._p2_super_score = p2_score

        return {
            "p1_hp": self._p1_hp,
            "p2_hp": self._p2_hp,
            "p1_drive": self._p1_drive,
            "p2_drive": self._p2_drive,
            "p1_super_level": float(p1_level) if p1_level is not None else None,
            "p2_super_level": float(p2_level) if p2_level is not None else None,
            "p1_super_score": self._p1_super_score,
            "p2_super_score": self._p2_super_score,
        }

    def draw_debug(self, img_small: np.ndarray) -> None:
        def draw(roi, label):
            x, y, w, h = roi["x"], roi["y"], roi["w"], roi["h"]
            cv2.rectangle(img_small, (x, y), (x + w, y + h), (0, 0, 0), 1)
            cv2.putText(img_small, label, (x, max(0, y - 4)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.45, TEXT_COLOR, 1)

        draw(self.p1_drive_roi, "P1_DRIVE")
        draw(self.p2_drive_roi, "P2_DRIVE")
        draw(self.p1_super_roi, "P1_SUPER_DIGIT")
        draw(self.p2_super_roi, "P2_SUPER_DIGIT")

        # draw HP quads
        def draw_quad(q: np.ndarray, label: str):
            pts = q.astype(np.int32).reshape(-1, 1, 2)
            cv2.polylines(img_small, [pts], isClosed=True, color=(0, 0, 0), thickness=1)
            x, y = int(q[0, 0]), int(q[0, 1])
            cv2.putText(img_small, label, (x, max(0, y - 4)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.45, TEXT_COLOR, 1)

        draw_quad(self.p1_hp_quad, "P1_HP_QUAD")
        draw_quad(self.p2_hp_quad, "P2_HP_QUAD")

import numpy as np
from typing import Tuple, Optional, Dict

# ==========================================
# ★★★ NEW: RL State Packer (23-dim Vector) ★★★
# ==========================================
class RLStatePacker:
    def __init__(self, infer_w: int, infer_h: int):
        self.infer_w = float(infer_w)
        self.infer_h = float(infer_h)

        # 缓存上一帧的状态 (x, y, w, h)
        self.last_self_box: Optional[Tuple[int, int, int, int]] = None
        self.last_opp_box: Optional[Tuple[int, int, int, int]] = None

        # 血量历史记录 (用于检测命中)
        self.opp_hp_history: list = [1.0, 1.0]  # [上上帧, 上一帧]
        self.self_hp_history: list = [1.0, 1.0]  # [上上帧, 上一帧] (可选)

    def _get_physics(self, box, prev_box):
        """
        计算物理信息：归一化坐标(x,y,w,h) + 速度(vx,vy) + 形变(dw,dh)
        """
        if box is None:
            # 丢失目标时，返回全0
            return 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, None

        # 1. 归一化基础数值 (0.0 - 1.0)
        # 坐标中心点
        nx = box.cx / self.infer_w
        ny = box.cy / self.infer_h
        # 宽高
        nw = box.w / self.infer_w
        nh = box.h / self.infer_h

        # 2. 计算 Delta (变化量/速度)
        vx, vy, dw, dh = 0.0, 0.0, 0.0, 0.0
        
        if prev_box is not None:
            prev_cx = prev_box[0] + prev_box[2] / 2.0
            prev_cy = prev_box[1] + prev_box[3] / 2.0
            prev_w = prev_box[2]
            prev_h = prev_box[3]
            
            # 速度: (当前 - 上一帧)
            vx = (box.cx - prev_cx) / self.infer_w
            vy = (box.cy - prev_cy) / self.infer_h
            
            # 形变: (当前 - 上一帧)
            dw = (box.w - prev_w) / self.infer_w  # >0 变宽(出招), <0 变窄(收招)
            dh = (box.h - prev_h) / self.infer_h  # >0 变高(起跳/站立), <0 变矮(下蹲)

        # 更新缓存
        current_tuple = (box.x1, box.y1, box.w, box.h)
        return nx, ny, nw, nh, vx, vy, dw, dh, current_tuple

    def pack(
        self,
        self_box: Optional['BBox'],
        opp_box: Optional['BBox'],
        self_is_left: bool,
        self_status: Dict[str, float],
        opp_status: Dict[str, float],
    ) -> np.ndarray:

        # 1. 计算物理状态 (增加 dh)
        sx, sy, sw, sh, svx, svy, sdw, sdh, s_cache = self._get_physics(self_box, self.last_self_box)
        ox, oy, ow, oh, ovx, ovy, odw, odh, o_cache = self._get_physics(opp_box, self.last_opp_box)

        self.last_self_box = s_cache if self_box else self.last_self_box
        self.last_opp_box = o_cache if opp_box else self.last_opp_box

        # 2. 计算相对距离
        # 水平距离: 正数=敌在前, 负数=敌在后(Cross up)
        dist_x = (ox - sx) if self_is_left else (sx - ox)
        # 垂直距离: 正数=敌在下, 负数=敌在上
        dist_y = oy - sy

        # 3. 墙角距离 (Corner Awareness)
        # 如果 self_is_left (我面朝右)，我的背后是 x=0 (Left Wall)，敌人的背后是 x=1 (Right Wall)
        # sx 已经是归一化 0-1 的坐标，所以 sx 本身就是"离左墙距离"，(1-sx) 是"离右墙距离"
        wall_dist_self = sx if self_is_left else (1.0 - sx)
        wall_dist_opp  = (1.0 - ox) if self_is_left else ox

        # 4. 获取当前血量
        current_opp_hp = opp_status.get('hp', 0.0)
        current_self_hp = self_status.get('hp', 0.0)

        # 5. 组装向量 (总维度: 26 = 23 + 3)
        state_vec = np.array([
            # --- Self Physics (8) ---
            sw, sh,       # 体型
            svx, svy,     # 速度
            sdw,          # 宽度变化 (出招检测)
            sdh,          # ★ 高度变化 (下蹲检测) ★
            wall_dist_self, # ★ 离墙距离 (防守压力) ★
            float(self_status.get('is_jumping', False)), # 状态位直接给 float

            # --- Self Resources (3) ---
            current_self_hp,
            self_status.get('drive', 0),
            self_status.get('super', 0) / 3.0,

            # --- Opponent Physics (8) ---
            ow, oh,
            ovx, ovy,
            odw,
            odh,          # ★ 对手下蹲/变矮 ★
            wall_dist_opp,  # ★ 对手离墙距离 (进攻机会) ★
            float(opp_status.get('is_jumping', False)),

            # --- Opponent Resources (3) ---
            current_opp_hp,
            opp_status.get('drive', 0),
            opp_status.get('super', 0) / 3.0,

            # --- Relative Spatial (1) ---
            dist_x,       # 敌我水平距离 (最关键的数据)

            # --- ★★★ Hit Detection (3) ★★★ ---
            self.opp_hp_history[1],  # Index 23: 对手上一帧血量
            self.opp_hp_history[0],  # Index 24: 对手上上帧血量
            current_opp_hp,          # Index 25: 对手当前血量 (用于对比)

        ], dtype=np.float32)

        # 6. 更新血量历史 (循环队列)
        self.opp_hp_history[0] = self.opp_hp_history[1]  # 上上帧 = 上一帧
        self.opp_hp_history[1] = current_opp_hp          # 上一帧 = 当前帧

        self.self_hp_history[0] = self.self_hp_history[1]
        self.self_hp_history[1] = current_self_hp

        return state_vec


# =========================
# Main Function
# =========================
def main():
    vision = SF6Vision(
        monitor_index=2,
        roi=None,
        yolo_period=1,
        infer_size=(640, 360),
        conf_th=0.30,
        iou_th=0.50,
        min_area=1500,
        jump_airborne_ratio=1.0 / 3.0,
        jump_hold_frames=1,
    )

    matcher = AppearanceMatcher(
        crop_size=(96, 96),
        bank_max=8,
        add_threshold=0.70,
        switch_frames=6,
        switch_margin=0.06,
        decay_on_ambiguous=1,
    )

    # ... (坐标定义部分保持不变) ...
    P1_HP_QUAD = np.array([[57, 23],[282, 23],[290, 31],[65, 31]], dtype=np.float32)
    P2_HP_QUAD = np.array([[357, 23],[582, 23],[574, 31],[349, 31]], dtype=np.float32)
    p1_drive_roi = dict(x=185, y=36, w=110, h=8)
    p2_drive_roi = dict(x=340, y=36, w=110, h=8)
    p1_super_roi = dict(x=30, y=320, w=20, h=24)
    p2_super_roi = dict(x=590, y=320, w=20, h=24)

    hud = HUDReader(
        p1_hp_quad=P1_HP_QUAD,
        p2_hp_quad=P2_HP_QUAD,
        p1_drive_roi=p1_drive_roi,
        p2_drive_roi=p2_drive_roi,
        p1_super_roi=p1_super_roi,
        p2_super_roi=p2_super_roi,
        alpha=0.15,
        hp_rect_size=(320, 24),
    )

    show_hud_debug = True

    # print("Starting. Press ESC to quit.")
    # print("SET IDENTITY: Press '1' if you are P1 (Left Start), '2' if P2 (Right Start).")
    # print("Identity determines HP/Drive source. Matcher tracks Jump/Distance.")

    fps_smooth = 0.0
    last_print = time.time()
    # last_debug_print = time.time() # 调试打印频率控制

    # 初始化 FPS 计数器
    fps_counter = 0
    fps_start_time = time.time()

    # 初始化 RL 打包器
    packer = RLStatePacker(infer_w=640, infer_h=360)

    # ★★★ 新增：全局身份标记 ★★★
    # True = 我是 P1, False = 我是 P2, None = 未知
    am_i_p1: Optional[bool] = None

    while True:
        t0 = time.time()

        img, left, right, left_jump, right_jump, left_knock, right_knock = vision.step()

        dt = time.time() - t0
        inst_fps = 1.0 / max(1e-6, dt)
        fps_smooth = 0.9 * fps_smooth + 0.1 * inst_fps

        # FPS 计数器 - 每秒打印一次
        fps_counter += 1
        now = time.time()
        if now - fps_start_time >= 1.0:
            actual_fps = fps_counter / (now - fps_start_time)
            print(f"推理FPS: {actual_fps:.2f}")
            fps_counter = 0
            fps_start_time = now

        key = cv2.waitKey(1) & 0xFF
        if key == 27:
            break
        if key in (ord('r'), ord('R')):
            matcher.reset()
            # print("Matcher reset.")

        # ==========================================
        # ★★★ 改进的身份设定逻辑 ★★★
        # ==========================================
        # 按 '1'：我是 P1 (通常开局在左)
        if key == ord('1'):
            am_i_p1 = True  # 锁定 UI 数据源为 P1
            # print("Identity Set: I AM P1. (Self HP = P1 bar)")
            # 同时也顺便初始化视觉匹配器 (假定 P1 目前在左边)
            if left is not None and right is not None:
                matcher.init_from_choice(img, left, right, choose_left_as_self=True)

        # 按 '2'：我是 P2 (通常开局在右)
        elif key == ord('2'):
            am_i_p1 = False # 锁定 UI 数据源为 P2
            # print("Identity Set: I AM P2. (Self HP = P2 bar)")
            # 同时也顺便初始化视觉匹配器 (假定 P2 目前在右边)
            if left is not None and right is not None:
                matcher.init_from_choice(img, left, right, choose_left_as_self=False)

        # 视觉追踪逻辑 (依然需要，用来算距离和跳跃)
        self_box = opp_box = None
        self_is_left = None
        s_left = s_right = None
        
        # 只有在视觉识别成功时，才更新位置信息
        if matcher.initialized and left is not None and right is not None:
            self_box, opp_box, self_is_left, s_left, s_right = matcher.decide(img, left, right)

        # ==========================================
        # ★★★ DEBUG BLOCK: 距离计算诊断 ★★★
        # ==========================================
        # 放在 pack 之前，用于诊断原始数据
        now = time.time()
        # if now - last_debug_print > 0.5:  # 每0.5秒打印一次
        #     last_debug_print = now
        #     if left is not None and right is not None:
        #         raw_dist_px = abs(right.cx - left.cx)
        #         calc_norm_dist = raw_dist_px / float(vision.infer_w)
        #         # 仅打印诊断信息
        #         print(f"[DEBUG] Raw Dist Px: {raw_dist_px:.1f} | Norm Dist: {calc_norm_dist:.4f}")

        # ==========================================
        # 视觉状态映射 (Jump/Knockdown/Facing)
        # ==========================================
        # 这些必须依赖 BBox，所以如果没有识别到人，这些状态会是 False/None
        self_jump = opp_jump = False
        self_kd = opp_kd = False
        facing_right = None
        distance_norm = None
        distance_bin = None

        # 计算距离
        if left is not None and right is not None:
            distance_px = abs(right.cx - left.cx)
            distance_norm = clamp(distance_px / float(vision.infer_w), 0.0, 1.0)
            distance_bin = vision._distance_bin(distance_norm)

        # 映射动作状态 (依赖 self_is_left)
        if self_is_left is not None:
            self_jump = left_jump if self_is_left else right_jump
            opp_jump = right_jump if self_is_left else left_jump
            self_kd = left_knock if self_is_left else right_knock
            opp_kd = right_knock if self_is_left else left_knock
            facing_right = True if self_is_left else False

        # ==========================================
        # ★★★ UI 数据映射 (HP/Drive/Super) ★★★
        # ==========================================
        # 读取原始数据
        hud_vals = hud.read(img)
        
        # 初始化输出变量
        self_hp = opp_hp = None
        self_drive = opp_drive = None
        self_super = opp_super = None

        # 只要设定了身份 (am_i_p1)，无论 YOLO 是否识别到人，都能读到血量
        if am_i_p1 is not None:
            if am_i_p1: # 我是 P1
                self_hp = hud_vals["p1_hp"]
                opp_hp  = hud_vals["p2_hp"]
                self_drive = hud_vals["p1_drive"]
                opp_drive  = hud_vals["p2_drive"]
                self_super = hud_vals["p1_super_level"]
                opp_super  = hud_vals["p2_super_level"]
            else:       # 我是 P2
                self_hp = hud_vals["p2_hp"]
                opp_hp  = hud_vals["p1_hp"]
                self_drive = hud_vals["p2_drive"]
                opp_drive  = hud_vals["p1_drive"]
                self_super = hud_vals["p2_super_level"]
                opp_super  = hud_vals["p1_super_level"]

        # Debug 绘图
        if show_hud_debug:
            hud.draw_debug(img)
            # 画跳跃线
            cv2.line(img, (0, vision.jump_line_y), (vision.infer_w - 1, vision.jump_line_y), (0, 0, 0), 1)
            # 画框
            if left: cv2.rectangle(img, (left.x1, left.y1), (left.x2, left.y2), (0,255,0), 2)
            if right: cv2.rectangle(img, (right.x1, right.y1), (right.x2, right.y2), (255,0,0), 2)
            # 画 Warp
            # if hud.last_p1_bar is not None: cv2.imshow("P1_HP_BAR_WARP", hud.last_p1_bar)
            # if hud.last_p2_bar is not None: cv2.imshow("P2_HP_BAR_WARP", hud.last_p2_bar)

        s_stats = {
            'hp': self_hp if self_hp is not None else 0.0,
            'drive': self_drive if self_drive is not None else 0.0,
            'super': self_super if self_super is not None else 0.0,
            'jump': self_jump,
            'kd': self_kd
        }
        o_stats = {
            'hp': opp_hp if opp_hp is not None else 0.0,
            'drive': opp_drive if opp_drive is not None else 0.0,
            'super': opp_super if opp_super is not None else 0.0,
            'jump': opp_jump,
            'kd': opp_kd
        }

        
        # ★★★ 打包数据 ★★★
        # 只有当身份确立且知道谁在左谁在右时，才能打包
        if am_i_p1 is not None and self_is_left is not None:
            rl_observation = packer.pack(
                self_box=self_box, 
                opp_box=opp_box, 
                self_is_left=self_is_left,
                self_status=s_stats,
                opp_status=o_stats
            )



            # --- 打印 RL 观察向量 (Debug) ---
            # 现在是 26 维向量 (23 + 3)
            # Index 16 = Opponent Delta Width (对手出招检测)
            # Index 22 = Distance X (敌我距离)
            # Index 23 = 对手上一帧血量
            # Index 24 = 对手上上帧血量
            # Index 25 = 对手当前血量
            # if now - last_print > 0.2: # 控制打印频率
            #     last_print = now

            #     # 计算血量变化 (命中检测)
            #     hp_diff_last = rl_observation[23] - rl_observation[25]  # 上一帧 - 当前帧
            #     hit_detected = "🎯 HIT!" if hp_diff_last > 0.005 else ""

            #     print(f"RL Vec: {rl_observation.shape} | "
            #           f"O_DW: {rl_observation[16]:.3f} | "  # 对手宽度突变
            #           f"Dist: {rl_observation[22]:.3f} | "  # 敌我距离
            #           f"OppHP: [{rl_observation[24]:.3f}, {rl_observation[23]:.3f}, {rl_observation[25]:.3f}] | "  # [上上帧, 上一帧, 当前]
            #           f"Δ: {hp_diff_last:.4f} {hit_detected}")  # 血量变化
            
        # cv2.imshow("SF6 Vision (Monitor 2)", img)

    # cv2.destroyAllWindows()


if __name__ == "__main__":
    main()