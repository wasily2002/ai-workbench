"""wb-plugin：插件目录校验/哈希工具（P2）。

用法：
    python -m cli.wb_plugin validate <dir>
    python -m cli.wb_plugin hash <dir>
安装后可直接 `wb-plugin validate <dir>`（见 pyproject [project.scripts]）。
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def _load_manifest(d):
    p = os.path.join(d, "manifest.json")
    if not os.path.exists(p):
        return None, f"manifest_not_found:{p}"
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f), None
    except json.JSONDecodeError as e:
        return None, f"manifest_bad_json:{e}"


def cmd_validate(d, quiet=False):
    from app.plugins import validate_manifest, canonical_hash, resolve_id
    from app.plugin_sandbox import validate_source

    d = os.path.abspath(d)
    mf, err = _load_manifest(d)
    if err:
        print(f"FAIL {d}\n  - {err}")
        return 1
    errors = list(validate_manifest(mf))
    entry = mf.get("entry") or ""
    entry_path = entry if os.path.isabs(entry) else os.path.join(d, entry)
    if mf.get("type") in ("sim", "tool") and entry:
        if not os.path.exists(entry_path):
            errors.append(f"entry_not_found:{entry}")
        else:
            errors += [f"entry:{e}" for e in validate_source(entry_path)]
    client = mf.get("client_entry") or ""
    if mf.get("type") in ("view", "asset") and client:
        cp = client if os.path.isabs(client) else os.path.join(d, client)
        if not os.path.exists(cp):
            errors.append(f"client_entry_not_found:{client}")
        else:
            src = open(cp, encoding="utf-8", errors="replace").read()
            for bad in ("eval(", "new Function(", "document.write("):
                if bad in src:
                    errors.append(f"client_banned:{bad}")
    if errors:
        print(f"FAIL {d} ({mf.get('plugin_id')} v{mf.get('version')})")
        for e in errors:
            print("  -", e)
        return 1
    h = canonical_hash(mf)
    print(f"OK   {mf.get('plugin_id')} v{mf.get('version')} type={mf.get('type')} "
          f"alias={resolve_id(mf.get('plugin_id'))}")
    print(f"     content_hash={h}")
    if not quiet:
        print(f"     permissions={','.join(mf.get('permissions') or []) or '-'}")
    return 0


def cmd_hash(d, **_):
    from app.plugins import canonical_hash
    mf, err = _load_manifest(os.path.abspath(d))
    if err:
        print("FAIL", err)
        return 1
    print(canonical_hash(mf))
    return 0


def cmd_pack(d, out=None, **_):
    import hashlib
    import zipfile
    d = os.path.abspath(d)
    mf, err = _load_manifest(d)
    if err:
        print("FAIL", err)
        return 1
    out = out or os.path.join(os.getcwd(), f"{mf.get('plugin_id')}-{mf.get('version')}.zip")
    files = []
    for root, _dirs, names in os.walk(d):
        for n in names:
            p = os.path.join(root, n)
            rel = os.path.relpath(p, d).replace("\\", "/")
            if rel.startswith(".github/") or rel.endswith(".pyc"):
                continue
            files.append((p, rel))
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p, rel in sorted(files):
            z.write(p, rel)
    sha = hashlib.sha256(open(out, "rb").read()).hexdigest()
    print(f"PACK {out}")
    print(f"     bytes={os.path.getsize(out)} sha256={sha}")
    return 0


def cmd_sign(d, key, **_):
    import hashlib
    import zipfile
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    mf, err = _load_manifest(os.path.abspath(d))
    if err:
        print("FAIL", err)
        return 1
    zpath = os.path.join(os.getcwd(), f"{mf['plugin_id']}-{mf['version']}.zip")
    if not os.path.exists(zpath):
        zpath = d if d.endswith(".zip") else zpath
    if not os.path.exists(zpath):
        print("FAIL zip_not_found; run `wb-plugin pack <dir>` first")
        return 1
    sha = hashlib.sha256(open(zpath, "rb").read()).hexdigest()
    k = serialization.load_pem_private_key(open(key, "rb").read(), password=None)
    payload = f"{mf['plugin_id']}@{mf['version']}:{sha}".encode()
    sig = k.sign(payload).hex()
    pub = k.public_key().public_bytes(serialization.Encoding.Raw,
                                      serialization.PublicFormat.Raw).hex()
    print(f"sha256={sha}")
    print(f"signature={sig}")
    print(f"public_key={pub}")
    return 0

def main(argv=None):
    ap = argparse.ArgumentParser(prog="wb-plugin", description="Workbench 插件工具")
    sub = ap.add_subparsers(dest="cmd", required=True)

    v = sub.add_parser("validate", help="校验插件目录 manifest/权限/入口/客户端")
    v.add_argument("dir")
    v.add_argument("--quiet", action="store_true")

    h = sub.add_parser("hash", help="输出 manifest 规范化 sha256")
    h.add_argument("dir")

    pk = sub.add_parser("pack", help="打包插件目录为 zip 并输出 sha256")
    pk.add_argument("dir")
    pk.add_argument("-o", "--out")

    sg = sub.add_parser("sign", help="用 Ed25519 私钥对已打包 zip 签名")
    sg.add_argument("dir")
    sg.add_argument("--key", required=True)

    a = ap.parse_args(argv)
    if a.cmd == "pack":
        return cmd_pack(a.dir, a.out)
    if a.cmd == "sign":
        return cmd_sign(a.dir, a.key)
    if a.cmd == "validate":
        return cmd_validate(a.dir, a.quiet)
    if a.cmd == "hash":
        return cmd_hash(a.dir)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
