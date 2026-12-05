import sys, json, os, re, time, hashlib, cv2, numpy as np, torch, torch.nn as nn, torch.nn.functional as F
sys.path.insert(0, "/tmp/deblur")
from lib import *
torch.manual_seed(0); rng = np.random.default_rng(0)
rows = json.load(open("/tmp/deblur/sample.json"))
crops = [(r, c) for r, c in load_crops(rows)]
def is_test(group): return int(hashlib.sha1(("dbl2:"+group).encode()).hexdigest()[:6], 16) % 100 < 30
def plate_key(r): return re.sub(r"\D", "", os.path.basename(r["uri"]).split("_")[3]) or r["group"]  # split by plate number: no plate is on both sides
train = [c for r, c in crops if not is_test(plate_key(r)) and sharp_score(c) >= 1.3]
test_pool = [(r, c) for r, c in crops if is_test(plate_key(r)) and sharp_score(c) >= 1.3]
print("sharp training plates", len(train), "| held-out sharp plates", len(test_pool), flush=True)

def block(i, o): return nn.Sequential(nn.Conv2d(i, o, 3, padding=1), nn.GroupNorm(8, o), nn.SiLU(), nn.Conv2d(o, o, 3, padding=1), nn.GroupNorm(8, o), nn.SiLU())
class UNet(nn.Module):
    def __init__(s, ch=(32, 64, 128, 256)):
        super().__init__()
        s.e = nn.ModuleList([block(3, ch[0]), block(ch[0], ch[1]), block(ch[1], ch[2]), block(ch[2], ch[3])])
        s.d = nn.ModuleList([block(ch[3] + ch[2], ch[2]), block(ch[2] + ch[1], ch[1]), block(ch[1] + ch[0], ch[0])])
        s.out = nn.Conv2d(ch[0], 3, 1)
    def forward(s, x):
        f = []; h = x
        for i, b in enumerate(s.e):
            h = b(h); f.append(h)
            if i < 3: h = F.max_pool2d(h, 2)
        for i, b in enumerate(s.d):
            h = F.interpolate(h, size=f[2 - i].shape[-2:], mode="bilinear", align_corners=False)
            h = b(torch.cat([h, f[2 - i]], 1))
        return (x + s.out(h)).clamp(0, 1)

dev = "mps" if torch.backends.mps.is_available() else "cpu"
net = UNet().to(dev); print("params", sum(p.numel() for p in net.parameters()) // 1000, "k, device", dev, flush=True)
opt = torch.optim.Adam(net.parameters(), 2e-4)
def tens(a): return torch.from_numpy(np.stack([cv2.cvtColor(x, cv2.COLOR_BGR2RGB) for x in a])).permute(0, 3, 1, 2).float() / 255
def sobel(x):
    k = torch.tensor([[1, 0, -1], [2, 0, -2], [1, 0, -1]], dtype=torch.float32, device=x.device).view(1, 1, 3, 3).repeat(3, 1, 1, 1)
    return F.conv2d(x, k, padding=1, groups=3)
steps, bs = int(sys.argv[1]) if len(sys.argv) > 1 else 3000, 24
t0 = time.time()
for step in range(1, steps + 1):
    idx = rng.integers(0, len(train), bs)
    sharp = [train[i] for i in idx]
    blurred = [blur(c, rng) for c in sharp]
    x, y = tens(blurred).to(dev), tens(sharp).to(dev)
    p = net(x)
    loss = F.l1_loss(p, y) + 0.5 * F.l1_loss(sobel(p), sobel(y))
    opt.zero_grad(); loss.backward(); opt.step()
    if step % 250 == 0: print(f"step {step}/{steps} loss {loss.item():.4f} {time.time()-t0:.0f}s", flush=True)
torch.save(net.state_dict(), "/tmp/deblur/unet2.pt")
print("saved", flush=True)
