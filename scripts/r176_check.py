import json
import urllib.request

B = "http://127.0.0.1:8013"


def get(p):
    return json.loads(urllib.request.urlopen(B + p, timeout=30).read().decode())


def post(p, body):
    req = urllib.request.Request(B + p, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=60).read().decode())


out = []
out.append("config accounts=" + str(len(get("/api/mail/config")["accounts"])))
out.append("sync-无账号: " + json.dumps(post("/api/mail/1/sync?limit=5", {}), ensure_ascii=False))
out.append("send-无账号: " + json.dumps(post("/api/mail/send", {"to": "a@b.com", "subject": "t", "body": "x"}),
                                       ensure_ascii=False))
# 假凭据：验证真的会连服务器并给出具体错误（不是假成功）
r = post("/api/mail/accounts", {"provider": "qq", "email": "selftest@qq.com", "secret": "bogus-code"})
out.append("add-fake: " + json.dumps({k: r.get(k) for k in ("ok", "id", "test")}, ensure_ascii=False))
if r.get("id"):
    out.append("list-after-add: " + json.dumps(get("/api/mail/list"), ensure_ascii=False))
    urllib.request.urlopen(urllib.request.Request(B + "/api/mail/accounts/%d" % r["id"], method="DELETE"),
                          timeout=20)
    out.append("cleaned; accounts=" + str(len(get("/api/mail/config")["accounts"])))
out.append("contacts: " + json.dumps(get("/api/mail/contacts"), ensure_ascii=False))
out.append("friends: " + json.dumps(get("/api/mail/friends?me=0"), ensure_ascii=False))
fr = post("/api/mail/friends/request", {"email": "nobody@example.com", "me": 0})
out.append("friend-req-未知邮箱: " + json.dumps(fr, ensure_ascii=False))
open(r"D:\wbshots\r176-check.txt", "w", encoding="utf-8").write("\n".join(out))
print("\n".join(out))
