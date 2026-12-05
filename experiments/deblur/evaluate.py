import sys, json, os, re, hashlib, cv2, numpy as np, torch
sys.path.insert(0, "/tmp/deblur")
from lib import *
# rebuild the network definition from train.py without running the training
src = open("/tmp/deblur/train2.py").read()
ns = {}
exec("import torch, torch.nn as nn, torch.nn.functional as F\n" + "def block" + src.split("def block")[1].split("dev = ")[0], ns)
net = ns["UNet"](); net.load_state_dict(torch.load("/tmp/deblur/unet2.pt", map_location="cpu")); net.eval()
def deblur(c):
    x = torch.from_numpy(cv2.cvtColor(c, cv2.COLOR_BGR2RGB)).permute(2, 0, 1)[None].float() / 255
    with torch.no_grad(): y = net(x)[0].permute(1, 2, 0).numpy()
    return cv2.cvtColor((y * 255).astype(np.uint8), cv2.COLOR_RGB2BGR)
rows = json.load(open("/tmp/deblur/sample.json"))
def is_test(g): return int(hashlib.sha1(("dbl2:" + g).encode()).hexdigest()[:6], 16) % 100 < 30
def plate_key(r): return re.sub(r"\D", "", os.path.basename(r["uri"]).split("_")[3]) or r["group"]
pool = [(r, c) for r, c in load_crops(rows) if is_test(plate_key(r)) and sharp_score(c) >= 1.3]
verified = []
for r, c in pool:
    dev_digits = re.sub(r"\D", "", os.path.basename(r["uri"]).split("_")[3])
    if dev_digits and read_digits(c)[0] == dev_digits: verified.append((dev_digits, c))
print(f"held-out sharp plates {len(pool)}; digits known for sure (reader and device agree): {len(verified)}")
rng = np.random.default_rng(123)
print("blur length | blurred reads right | deblurred reads right | deblurred reads WRONG with high confidence (>0.8)")
best = {}
for L in (9, 17, 25, 33, 41):
    ok_b = ok_d = wrong_conf = wrong_conf_b = 0
    for truth, c in verified:
        b = blur(c, rng, length=L); d = deblur(b)
        pb, cb = read_digits(b); pd, cd = read_digits(d)
        ok_b += pb == truth; ok_d += pd == truth; wrong_conf += (pd != truth and cd > 0.8); wrong_conf_b += (pb != truth and cb > 0.8)
    n = len(verified)
    print(f"   {L:>3} px    | {ok_b:>3}/{n} = {round(100*ok_b/n):>3}%     | {ok_d:>3}/{n} = {round(100*ok_d/n):>3}%       | {wrong_conf} (blurred alone: {wrong_conf_b})")
# contact sheet: blurred / deblurred / sharp at a heavy blur, 6 examples
rows_img = []
for truth, c in verified[:6]:
    b = blur(c, rng, length=29); rows_img.append(np.hstack([b, deblur(b), c]))
cv2.imwrite("/tmp/deblur/synthetic2.png", np.vstack(rows_img))
