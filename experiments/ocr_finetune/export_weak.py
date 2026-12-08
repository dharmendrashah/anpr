import os, sys, importlib, json, re, time
from pathlib import Path
sys.path.insert(0, "apps/ml/src"); sys.path.insert(0, "/Users/soni/work/linqhaul/jss/anpr-detections/vendor/anpr")
from concurrent.futures import ThreadPoolExecutor
from anpr_gcp.clients import create_repositories, create_object_store
from anpr_core.records import ReviewStatus, suggest_plate
from anpr_core.ocr import split_plate
from anpr_ml.ocr_dataset import cut_plate, edge_strength
cred = importlib.import_module("google.oauth2.credentials").Credentials(token=os.environ["ANPR_GCP_TOKEN"])
records, _, _ = create_repositories("lh-jss", "anpr-hub", cred)
store = create_object_store("lh-jss", cred)
typed = {i["id"] for i in json.load(open("/tmp/ft/items.json"))}
out = Path("/tmp/ft/weak"); out.mkdir(exist_ok=True)
todo = [r for r in records.list() if r.id not in typed and not r.golden and not r.plate_unreadable
        and r.status in (ReviewStatus.REVIEWED, ReviewStatus.AUTO_ACCEPTED) and any(a.class_id == 0 for a in r.annotations)]
print("candidates", len(todo), flush=True)
def work(r):
    try:
        plate = cut_plate(store.read_bytes(r.uri), r); f = out / f"{r.id}.png"; plate.save(f)
        s = suggest_plate(r.uri)
        return {"id": r.id, "file": str(f), "device_digits": split_plate(s)[0] if s else "", "edge": edge_strength(plate), "group": r.group}
    except Exception: return None
t0 = time.time(); rows = []
with ThreadPoolExecutor(6) as pool:
    for n, res in enumerate(pool.map(work, todo)):
        if res: rows.append(res)
        if n % 200 == 0: print(n, f"{time.time()-t0:.0f}s", flush=True)
json.dump(rows, open("/tmp/ft/weak.json", "w")); print("done", len(rows))
