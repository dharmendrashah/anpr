import sys, json, hashlib
sys.path.insert(0, "/Users/soni/work/linqhaul/jss/anpr-detections/vendor/anpr"); sys.path.insert(0, "apps/ml/src")
from PIL import Image
from anpr_core.ocr import split_plate
from utils.ocr.oman_lp_ocr_digit_inference import load_oman_lp_digit_model, recognize_oman_lp_digits_with_confidence
items = json.load(open("/tmp/ft/items.json"))
for i in items: i["digits"] = split_plate(i["text"])[0]
ok = [i for i in items if 3 <= len(i["digits"]) <= 5]
golden = [i for i in ok if i["golden"]]; gt = {i["text"] for i in golden}
rest = [i for i in ok if not i["golden"] and i["text"] not in gt]
val = [i for i in rest if int(hashlib.sha1(("ft:"+i["text"]).encode()).hexdigest()[:6],16)%100 < 15]
train = [i for i in rest if i not in val]
weak = json.load(open("/tmp/ft/weak_labeled.json")); gd = {i["digits"] for i in golden}
weak = [w for w in weak if w["digits"] not in gd]
trained_digits = {i["digits"] for i in train} | {w["digits"] for w in weak}
clean = [i for i in golden if i["digits"] not in trained_digits]
print(f"golden plates {len(golden)}; with digits the model trained on: {len(golden)-len(clean)}; fully unseen digits: {len(clean)}")
for name, path in (("OLD", "/Users/soni/work/linqhaul/jss/anpr-detections/models/oman-lp-ocr-digit.pt"), ("TUNED seed0", "/tmp/ft/tuned_b.pt"), ("TUNED seed1", "/tmp/ft/tuned_c.pt")):
    m = load_oman_lp_digit_model(path, "cpu")
    for label, sel in (("all golden", golden), ("fully unseen digits", clean)):
        hit = sum(recognize_oman_lp_digits_with_confidence(m, Image.open(i["file"]).convert("RGB"), "cpu").digits == i["digits"] for i in sel)
        print(f"  {name:<5} {label:<20}: {hit}/{len(sel)} = {round(100*hit/len(sel))}%")
