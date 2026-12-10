"""One call to Vertex AI Gemini to see which model and location answer."""
import base64, json, sys
import google.auth.transport.requests
from google.oauth2 import service_account
import urllib.request

creds = service_account.Credentials.from_service_account_file(
    ".creds/gcp.json", scopes=["https://www.googleapis.com/auth/cloud-platform"])
creds.refresh(google.auth.transport.requests.Request())
model = sys.argv[1]
url = f"https://aiplatform.googleapis.com/v1/projects/lh-jss/locations/global/publishers/google/models/{model}:generateContent"
body = {"contents": [{"role": "user", "parts": [{"text": "Say ok."}]}]}
req = urllib.request.Request(url, json.dumps(body).encode(), {"Authorization": f"Bearer {creds.token}", "Content-Type": "application/json"})
try:
    print(urllib.request.urlopen(req, timeout=30).read().decode()[:400])
except urllib.error.HTTPError as e:
    print(e.code, e.read().decode()[:400])
