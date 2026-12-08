import os, sys, importlib, json, shutil, time
from pathlib import Path
sys.path.insert(0, "apps/ml/src")
from anpr_gcp.clients import create_repositories, create_object_store
from anpr_core.ocr import is_readable_sample
from anpr_ml.ocr_dataset import cut_plate, edge_strength
cred = importlib.import_module("google.oauth2.credentials").Credentials(token=os.environ["ANPR_GCP_TOKEN"])
records, _, _ = create_repositories("lh-jss", "anpr-hub", cred)
store = create_object_store("lh-jss", cred)
out = Path("/tmp/ft/plates"); shutil.rmtree(out, ignore_errors=True); out.mkdir(parents=True)
items = []; t0 = time.time()
recs = [r for r in records.list() if is_readable_sample(r)]
print("typed readable plates:", len(recs), "golden:", sum(r.golden for r in recs), flush=True)
for n, r in enumerate(recs):
    try: plate = cut_plate(store.read_bytes(r.uri), r)
    except Exception as e: print("skip", r.id, e); continue
    f = out / f"{r.id}.png"; plate.save(f)
    items.append({"id": r.id, "text": r.plate_text, "golden": r.golden, "file": str(f), "edge": edge_strength(plate)})
    if n % 100 == 0: print(n, f"{time.time()-t0:.0f}s", flush=True)
json.dump(items, open("/tmp/ft/items.json", "w"))
print("done", len(items), f"{time.time()-t0:.0f}s")
