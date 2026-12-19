import argparse, hashlib, hmac, os, sys, urllib.request
sys.path.insert(0, os.getcwd())
SECRET = os.getenv("MOCK_CALLBACK_SECRET", "dev-secret")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("type", choices=["payment", "esign"])
    ap.add_argument("payload")
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    args = ap.parse_args()
    sig = hmac.new(SECRET.encode(), args.payload.encode(), hashlib.sha256).hexdigest()
    url = f"{args.url}/api/payments/callback/alipay" if args.type == "payment" else f"{args.url}/api/esign/callback/mock"
    req = urllib.request.Request(url, data=args.payload.encode(),
        headers={"Content-Type": "application/json", "X-Mock-Signature": sig})
    try:
        with urllib.request.urlopen(req, timeout=10) as r: print(r.status, r.read().decode())
    except Exception as e: print("error:", e); sys.exit(1)

if __name__ == "__main__": main()
