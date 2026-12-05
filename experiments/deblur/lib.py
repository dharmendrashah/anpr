import os, json, re, cv2, numpy as np
W, H = 192, 64
IMG = "/tmp/deblur/img/"
MODELS = "/Users/soni/work/linqhaul/jss/anpr-detections/models/"

def load_crops(rows):
    out = []
    for r in rows:
        img = cv2.imread(IMG + os.path.basename(r["uri"]))
        if img is None: continue
        h, w = img.shape[:2]; cx, cy, bw, bh = r["box"]
        pw, ph = bw * 0.12, bh * 0.18                      # a little margin
        x1, y1 = int(max(0, (cx - bw/2 - pw) * w)), int(max(0, (cy - bh/2 - ph) * h))
        x2, y2 = int(min(w, (cx + bw/2 + pw) * w)), int(min(h, (cy + bh/2 + ph) * h))
        c = img[y1:y2, x1:x2]
        if c.shape[0] < 12 or c.shape[1] < 30: continue
        out.append((r, cv2.resize(c, (W, H), interpolation=cv2.INTER_AREA)))
    return out

def sharp_score(c):
    g = cv2.cvtColor(c, cv2.COLOR_BGR2GRAY).astype(np.float32)
    gx = np.abs(cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3))
    contrast = np.percentile(g, 95) - np.percentile(g, 5) + 1
    return float(np.percentile(gx, 95) / contrast)

def motion_kernel(length, angle):
    k = np.zeros((length, length), np.float32); c = length // 2
    cv2.line(k, (0, c), (length - 1, c), 1, 1)
    M = cv2.getRotationMatrix2D((c, c), angle, 1); k = cv2.warpAffine(k, M, (length, length))
    return k / max(k.sum(), 1e-6)

def blur(c, rng, length=None):
    """Streak blur like a fast vehicle: a line kernel, bright parts bleed and clip, plus noise."""
    L = int(length if length is not None else rng.integers(7, 45)) | 1
    k = motion_kernel(L, float(rng.uniform(-14, 14)))
    f = c.astype(np.float32) / 255
    gain = float(rng.uniform(1.0, 1.7))                    # over-exposure makes streaks saturate
    b = np.clip(cv2.filter2D(f, -1, k, borderType=cv2.BORDER_REPLICATE) * gain, 0, 1)
    b = b + rng.normal(0, rng.uniform(0.0, 0.03), b.shape).astype(np.float32)
    b = np.clip(b, 0, 1)
    ok, enc = cv2.imencode(".jpg", (b * 255).astype(np.uint8), [cv2.IMWRITE_JPEG_QUALITY, int(rng.integers(55, 92))])
    return cv2.imdecode(enc, cv2.IMREAD_COLOR)

import sys
sys.path.insert(0, "/Users/soni/work/linqhaul/jss/anpr-detections/vendor/anpr")
_reader = None
def read_digits(c):
    """The company's own digit reader (CNN + BiLSTM, CTC). Returns (digits, confidence)."""
    global _reader
    import torch
    from PIL import Image
    from utils.ocr.oman_lp_ocr_digit_inference import load_oman_lp_digit_model, recognize_oman_lp_digits_with_confidence
    if _reader is None: _reader = load_oman_lp_digit_model(MODELS + "oman-lp-ocr-digit.pt", "cpu")
    img = Image.fromarray(cv2.cvtColor(c, cv2.COLOR_BGR2RGB))
    r = recognize_oman_lp_digits_with_confidence(_reader, img, "cpu")
    return r.digits, float(r.confidence)
