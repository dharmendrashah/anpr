"""Ask a Gemini model to read the golden plates and score it against what people typed.

Usage: uv run python experiments/vlm_read/run.py <model> [limit]
Reads only. Writes /tmp/vlm_read/<model>.json. Plate pictures are cut the way the gate cuts them.
"""
import base64, io, json, sys, time, urllib.error, urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import google.auth.transport.requests
from google.oauth2 import service_account

sys.path.insert(0, "apps/ml/src")
from anpr_core.ocr import blur_bucket, split_plate, is_readable_sample
from anpr_gcp.clients import create_object_store, create_repositories
from anpr_ml.ocr_dataset import cut_plate, edge_strength

PROMPT = (
    "This is a cropped vehicle number plate from a truck in Oman. Read it. "
    "Oman plates show digits and one or two Latin letters (and the same in Arabic, ignore the Arabic). "
    'Answer with JSON only: {"digits": "<the digits>", "letters": "<the Latin letters>", '
    '"readable": true|false, "confidence": <0 to 1>}. '
    "If you cannot read it, set readable false. Never guess characters you cannot see."
)

creds = service_account.Credentials.from_service_account_file(
    ".creds/gcp.json", scopes=["https://www.googleapis.com/auth/cloud-platform"])


def token() -> str:
    if not creds.valid:
        creds.refresh(google.auth.transport.requests.Request())
    return creds.token


def ask(model: str, png: bytes) -> dict:
    url = f"https://aiplatform.googleapis.com/v1/projects/lh-jss/locations/global/publishers/google/models/{model}:generateContent"
    body = {
        "contents": [{"role": "user", "parts": [
            {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(png).decode()}},
            {"text": PROMPT}]}],
        "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
    }
    for attempt in range(4):
        req = urllib.request.Request(url, json.dumps(body).encode(), {"Authorization": f"Bearer {token()}", "Content-Type": "application/json"})
        try:
            reply = json.load(urllib.request.urlopen(req, timeout=90))
            text = reply["candidates"][0]["content"]["parts"][-1]["text"]
            usage = reply.get("usageMetadata", {})
            return {"answer": json.loads(text), "tokens": usage.get("totalTokenCount", 0)}
        except urllib.error.HTTPError as e:
            if e.code in (429, 503) and attempt < 3:
                time.sleep(2 ** attempt * 3)
                continue
            return {"error": f"{e.code} {e.read().decode()[:200]}"}
        except (KeyError, json.JSONDecodeError, TimeoutError) as e:
            return {"error": repr(e)}
    return {"error": "gave up"}


def main() -> None:
    model = sys.argv[1]
    limit = int(sys.argv[2]) if len(sys.argv) > 2 else 10_000
    records, _, _ = create_repositories("lh-jss", "anpr-hub", creds)
    store = create_object_store("lh-jss", creds)
    golden = [r for r in records.list() if r.golden and is_readable_sample(r)][:limit]
    print("golden typed plates:", len(golden), flush=True)

    def one(r):
        plate = cut_plate(store.read_bytes(r.uri), r)
        sharp = edge_strength(plate)
        big = plate.resize((plate.width * 4, plate.height * 4))
        buf = io.BytesIO(); big.save(buf, "PNG")
        return {"id": r.id, "truth": r.plate_text, "bucket": blur_bucket(sharp), **ask(model, buf.getvalue())}

    with ThreadPoolExecutor(8) as pool:
        rows = list(pool.map(one, golden))
    out = Path("/tmp/vlm_read"); out.mkdir(exist_ok=True)
    json.dump(rows, open(out / f"{model}.json", "w"), indent=1)
    score(rows)


def score(rows: list[dict]) -> None:
    tally = defaultdict(lambda: defaultdict(int))
    for row in rows:
        for key in ("all", row["bucket"]):
            t = tally[key]; t["n"] += 1
            if "error" in row:
                t["error"] += 1; continue
            a = row["answer"]
            if isinstance(a, list):  # one model sometimes wraps the answer in a list
                a = a[0] if a and isinstance(a[0], dict) else {}
            td, tl = split_plate(row["truth"])
            d, l = str(a.get("digits", "")).upper().replace(" ", ""), str(a.get("letters", "")).upper().replace(" ", "")
            t["digits"] += d == td; t["letters"] += l == tl; t["plate"] += (d == td and l == tl)
            if not a.get("readable", True): t["says_unreadable"] += 1
            if a.get("confidence", 0) >= 0.9:
                t["sure"] += 1; t["sure_right"] += (d == td and l == tl)
    for key in ("all", "sharp", "medium", "blurry"):
        t = tally[key]
        if t["n"]:
            print(f"{key:7} n={t['n']:3} digits={t['digits']/t['n']:.0%} letters={t['letters']/t['n']:.0%} "
                  f"whole={t['plate']/t['n']:.0%} unreadable={t['says_unreadable']} errors={t['error']} "
                  f"sure>=0.9: {t['sure_right']}/{t['sure']}")
    print("tokens:", sum(r.get("tokens", 0) for r in rows))


if __name__ == "__main__":
    if sys.argv[1].endswith(".json"):
        score(json.load(open(sys.argv[1])))
    else:
        main()
