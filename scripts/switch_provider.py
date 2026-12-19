import argparse, os, re, sys

ENV = ".env"

PROVIDERS = ["alipay", "wechat", "esign", "invoice", "realname", "settlement",
             "registration", "notary"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("provider", choices=PROVIDERS)
    ap.add_argument("mode", choices=["mock", "real"])
    a = ap.parse_args()
    key = f"{a.provider.upper()}_PROVIDER"
    lines = []
    found = False
    if os.path.exists(ENV):
        for line in open(ENV, encoding="utf-8"):
            if line.strip().startswith(key + "="):
                lines.append(f"{key}={a.mode}\n")
                found = True
            else:
                lines.append(line)
    if not found:
        lines.append(f"{key}={a.mode}\n")
    open(ENV, "w", encoding="utf-8").writelines(lines)
    print(f"{key}={a.mode} 已写入 {ENV}（重启服务生效）")

if __name__ == "__main__":
    main()
