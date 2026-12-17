"""Print how one criterion is stored in a rule record in your backend, so we can see why it behaves as it does.

No OpenAI, no cost, no patient data. Run (with your .venv active):
    python inspect_leaf.py xolair__cigna__commercial__v2
    python inspect_leaf.py xolair__cigna__commercial__v3
    python inspect_leaf.py xolair__cigna__commercial        (Claude's old record, for comparison)
Optional: a second argument to look for different words, e.g.  python inspect_leaf.py xolair__cigna__commercial__v3 "skin test"
Password: demo123 unless you set DEMO_PASSWORD.
"""
import http.cookiejar
import json
import os
import sys
import urllib.request

record = sys.argv[1]
needle = (sys.argv[2] if len(sys.argv) > 2 else "consecutive months of combination").lower()
url = "http://localhost:8000"
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def call(method, path, body=None):
    req = urllib.request.Request(url + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    with op.open(req) as r:
        return json.loads(r.read())


call("POST", "/auth/login", {"username": "ayesha", "password": os.environ.get("DEMO_PASSWORD", "demo123")})
rec = call("GET", f"/rule-records/{record}")
print("top-level fields of the record detail:", sorted(rec.keys()), "\n")
found = 0


def walk(x, path=""):
    global found
    if isinstance(x, dict):
        for v in x.values():
            if isinstance(v, str) and needle in v.lower():
                found += 1
                print(f"--- match {found} at {path or '/'}")
                for k, val in x.items():
                    if isinstance(val, (dict, list)):
                        val = json.dumps(val)
                    print(f"   {k}: {str(val)[:500]}")
                print()
                return
        for k, v in x.items():
            walk(v, f"{path}/{k}")
    elif isinstance(x, list):
        for i, v in enumerate(x):
            walk(v, f"{path}[{i}]")


walk(rec)
if not found:
    print("nothing containing those words was found in this record")
