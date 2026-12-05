import sys, json, os, re, cv2, numpy as np, torch
sys.path.insert(0, "/tmp/deblur")
from lib import *
which = sys.argv[1]; srcfile = sys.argv[2]
src = open(srcfile).read(); ns = {}
exec("import torch, torch.nn as nn, torch.nn.functional as F\n" + "def block" + src.split("def block")[1].split("dev = ")[0], ns)
net = ns["UNet"](); net.load_state_dict(torch.load(which, map_location="cpu")); net.eval()
def deblur(c):
    x = torch.from_numpy(cv2.cvtColor(c, cv2.COLOR_BGR2RGB)).permute(2, 0, 1)[None].float() / 255
    with torch.no_grad(): y = net(x)[0].permute(1, 2, 0).numpy()
    return cv2.cvtColor((y * 255).astype(np.uint8), cv2.COLOR_RGB2BGR)
rows = json.load(open("/tmp/deblur/sample.json"))
cs = load_crops(rows)
scored = sorted([(sharp_score(c), r, c) for r, c in cs], key=lambda t: t[0])
blurry = [t for t in scored if t[0] < 0.65]
print("real crops", len(cs), "| with heavy blur (score<0.65):", len(blurry), "=", round(100*len(blurry)/len(cs)), "%")
sheet = []
for s, r, c in blurry[:60:5][:10]:
    d = deblur(c)
    pc = read_digits(c); pd = read_digits(d)
    print(f"{os.path.basename(r['uri']).split('_')[3]:>8} (device read) | blurred -> {pc[0]!r:>8} conf {pc[1]:.2f} | deblurred -> {pd[0]!r:>8} conf {pd[1]:.2f}")
    sheet.append(np.hstack([c, d]))
cv2.imwrite(sys.argv[3], np.vstack(sheet))
