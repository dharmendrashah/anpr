import sys, json, re, math, time, argparse, random
sys.path.insert(0, "/Users/soni/work/linqhaul/jss/anpr-detections/vendor/anpr")
sys.path.insert(0, "/Users/soni/work/linqhaul/jss/lifecycle-anpr/apps/ml/src")
import numpy as np, torch, torch.nn.functional as F
from PIL import Image
from anpr_core.ocr import split_plate, blur_bucket
from anpr_ml.torch_ocr import augment
from utils.ocr.oman_lp_ocr_digit_inference import load_oman_lp_digit_model, recognize_oman_lp_digits_with_confidence
from utils.ocr.oman_lp_ocr_digit_decode import greedy_decode, prefix_beam_decode
from utils.ocr.oman_lp_ocr_digit_model import BLANK_INDEX
WEIGHTS = "/Users/soni/work/linqhaul/jss/anpr-detections/models/oman-lp-ocr-digit.pt"
ap = argparse.ArgumentParser()
ap.add_argument("--epochs", type=int, default=60); ap.add_argument("--lr", type=float, default=3e-4)
ap.add_argument("--aug", type=float, default=0.8); ap.add_argument("--batch", type=int, default=32)
ap.add_argument("--out", default="/tmp/ft/tuned.pt"); ap.add_argument("--baseline-only", action="store_true")
ap.add_argument("--steps", type=int, default=1200); ap.add_argument("--weak-share", type=float, default=0.5); ap.add_argument("--device", default="mps"); ap.add_argument("--seed", type=int, default=0)
a = ap.parse_args()
random.seed(a.seed); torch.manual_seed(a.seed); gen = torch.Generator().manual_seed(a.seed)
items = json.load(open("/tmp/ft/items.json"))
for i in items: i["digits"] = split_plate(i["text"])[0]
ok = [i for i in items if 3 <= len(i["digits"]) <= 5]
golden = [i for i in ok if i["golden"]]
golden_text = {i["text"] for i in items if i["golden"]}
rest = [i for i in ok if not i["golden"] and i["text"] not in golden_text]   # same plate as a golden one: kept out
import hashlib
def is_val(i): return int(hashlib.sha1(("ft:" + i["text"]).encode()).hexdigest()[:6], 16) % 100 < 15
train = [i for i in rest if not is_val(i)]; val = [i for i in rest if is_val(i)]
print(f"plates with 3-5 digits: {len(ok)} of {len(items)} | golden {len(golden)} | train {len(train)} | val {len(val)} | kept out (same plate as golden) {len([i for i in ok if not i['golden'] and i['text'] in golden_text])}", flush=True)

def tensor(batch_items):
    arr = np.stack([np.asarray(Image.open(i["file"]).convert("RGB")) for i in batch_items])
    return torch.from_numpy(arr).permute(0, 3, 1, 2).float() / 255          # (B,3,64,192)
def to_model(x):                                                            # the old reader's own letterbox: 192 px centred on a grey 320 canvas
    pad = (320 - x.shape[-1]) // 2
    x = F.pad(x, (pad, 320 - x.shape[-1] - pad, 0, 0), value=96 / 255)
    return (x - 0.5) / 0.5

def evaluate(model, items_, label):
    model.eval(); rows = []
    for i in items_:
        r = recognize_oman_lp_digits_with_confidence(model, Image.open(i["file"]).convert("RGB"), "cpu")
        rows.append((i, r.digits, r.confidence))
    def rate(sel): return f"{sum(d == i['digits'] for i, d, _ in sel)}/{len(sel)} = {round(100*sum(d == i['digits'] for i, d, _ in sel)/max(1,len(sel)))}%"
    print(f"[{label}] digits exact on {len(items_)} plates: {rate(rows)}")
    for b in ("sharp", "medium", "blurry"):
        sel = [r for r in rows if blur_bucket(r[0]["edge"]) == b]
        if sel: print(f"    {b:<7}: {rate(sel)}")
    for thr in (0.9, 0.8, 0.6):
        sure = [r for r in rows if r[2] >= thr]
        if sure: print(f"    sure >= {thr}: {len(sure)} reads, {rate(sure)} right")
    return rows

dev = torch.device(a.device if a.device != "mps" or torch.backends.mps.is_available() else "cpu")
cpu_model = load_oman_lp_digit_model(WEIGHTS, "cpu")
evaluate(cpu_model, golden, "OLD reader on golden")
evaluate(cpu_model, val, "OLD reader on val")
if a.baseline_only: sys.exit()


import os
golden_digits = {i["digits"] for i in golden}
if os.path.exists("/tmp/ft/weak_labeled.json"):
    weak = json.load(open("/tmp/ft/weak_labeled.json"))
else:
    raw = json.load(open("/tmp/ft/weak.json")); weak = []
    for n, w in enumerate(raw):
        if not 3 <= len(w["device_digits"]) <= 5: continue
        r = recognize_oman_lp_digits_with_confidence(cpu_model, Image.open(w["file"]).convert("RGB"), "cpu")
        if r.digits == w["device_digits"] and r.confidence >= 0.9: weak.append({**w, "digits": r.digits})
        if n % 300 == 0: print("labelling", n, len(weak), flush=True)
    json.dump(weak, open("/tmp/ft/weak_labeled.json", "w"))
weak = [w for w in weak if w["digits"] not in golden_digits and w["group"] not in {i["group"] for i in []}]
print(f"agreed pseudo-labelled plates (not sharing digits with a golden plate): {len(weak)} | typed train {len(train)}", flush=True)

model = load_oman_lp_digit_model(WEIGHTS, dev); model.train()
opt = torch.optim.AdamW(model.parameters(), lr=a.lr, weight_decay=1e-4)
total = a.steps; sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=a.lr, total_steps=total, pct_start=0.1)
pics_h, pics_w = tensor(train), tensor(weak); step = 0; t0 = time.time()
n_w = int(a.batch * a.weak_share); n_h = a.batch - n_w
for step in range(total):
    ih = torch.randint(0, len(train), (n_h,), generator=gen).tolist(); iw = torch.randint(0, len(weak), (n_w,), generator=gen).tolist()
    strength = min(a.aug, step / (0.3 * total) * a.aug)
    x = torch.cat([augment(pics_h[ih], gen, strength), augment(pics_w[iw], gen, strength)])
    labels = [train[j]["digits"] for j in ih] + [weak[j]["digits"] for j in iw]
    logits, length_logits, aux_logits = model(to_model(x).to(dev)); B = len(labels)
    lp = logits.log_softmax(-1).transpose(0, 1).cpu()
    tgt = torch.tensor([int(c) for s_ in labels for c in s_]); tl = torch.tensor([len(s_) for s_ in labels])
    ctc = F.ctc_loss(lp, tgt, torch.full((B,), lp.shape[0], dtype=torch.long), tl, blank=BLANK_INDEX, zero_infinity=True)
    length_ce = F.cross_entropy(length_logits.cpu(), tl - 3); aux = 0.0
    for p in range(5):
        m = [k for k, s_ in enumerate(labels) if len(s_) > p]
        if m: aux = aux + F.cross_entropy(aux_logits.cpu()[m, p], torch.tensor([int(labels[k][p]) for k in m]))
    loss = ctc + 0.3 * length_ce + 0.2 * aux
    opt.zero_grad(); loss.backward(); torch.nn.utils.clip_grad_norm_(model.parameters(), 5.0); opt.step(); sched.step()
    if (step + 1) % 100 == 0: print(f"step {step+1}/{total} loss {loss.item():.3f} ({time.time()-t0:.0f}s)", flush=True)
torch.save({k: v.detach().cpu() for k, v in model.state_dict().items()}, a.out)   # the final weights: nothing is picked by looking at a score
tuned = load_oman_lp_digit_model(a.out, "cpu")
evaluate(tuned, golden, "TUNED reader on golden (final checkpoint)")
evaluate(tuned, val, "TUNED reader on val")
