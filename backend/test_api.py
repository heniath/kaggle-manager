"""
Get full quota JSON and understand auth flow for multi-account
"""
import os, json, tempfile, pathlib, requests

# Show full quota response
token_path = pathlib.Path.home() / ".kaggle" / "access_token"
token = token_path.read_text().strip()

r = requests.get("https://api.kaggle.com/v1/kernels/quota",
                 headers={"Authorization": f"Bearer {token}"}, timeout=15)
print("=== Quota Full Response ===")
print(json.dumps(r.json(), indent=2))

# Now test: can we get an access_token via the API key (KGAT_ key)?
# The kaggle package exchanges the API key for an OAuth token via IntrospectToken
# Let's see if we can call the same endpoint with our KGAT_ key to get access_token
print("\n=== Token exchange test ===")
# Try introspecting the KGAT_ key directly as Bearer
r2 = requests.get("https://api.kaggle.com/v1/kernels/quota",
                  headers={"Authorization": "Bearer KGAT_88200572f598f92c7650f92c862e0d7f"}, timeout=15)
print("KGAT_ as Bearer:", r2.status_code, r2.text[:200])

# Try with kaggle.json config dir to get the token
tmpdir = pathlib.Path(tempfile.mkdtemp())
creds = {"username": "ohmahler91", "key": "KGAT_88200572f598f92c7650f92c862e0d7f"}
(tmpdir / "kaggle.json").write_text(json.dumps(creds))
os.environ['KAGGLE_CONFIG_DIR'] = str(tmpdir)

from kaggle.api.kaggle_api_extended import KaggleApi
api = KaggleApi()
api.authenticate()

# After auth, check what token was created
token_file = tmpdir / "access_token"
print("\naccess_token created in tmpdir?", token_file.exists())
if token_file.exists():
    tok = token_file.read_text().strip()
    print(f"Token: {tok[:25]}... ({len(tok)} chars)")
    # Try quota with this per-account token
    r3 = requests.get("https://api.kaggle.com/v1/kernels/quota",
                      headers={"Authorization": f"Bearer {tok}"}, timeout=15)
    print("Per-account quota:", r3.status_code, r3.text[:200])
