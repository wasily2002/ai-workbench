"""去中心化插件市场（P4）：registry 拉取、sha256 校验、Ed25519 验签、解包安装。

registry.json 结构：
{
  "name": "...", "updated_at": "...",
  "public_key": "<ed25519 hex>",        # 可选；存在则验签
  "require_signature": true,
  "plugins": [{
    "id": "sim.demo", "name": "...", "type": "sim",
    "versions": [{ "version": "0.1.0", "url": "plugins/sim.demo-0.1.0.zip",
                   "sha256": "...", "signature": "<hex>",
                   "author": "...", "license": "Apache-2.0",
                   "min_wb_version": "0.5.0" }]
  }]
}

签名内容：f"{id}@{version}:{sha256}" 的 UTF-8 字节，Ed25519。
安装：拉 registry → 校验 sha256 → 验签 → 下载 → 解包 → 校验 manifest/入口 → 注册 → 启用。
"""
import hashlib
import io
import json
import logging
import os
import shutil
import tempfile
import zipfile

logger = logging.getLogger("workbench.plugin_registry")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INSTALL_ROOT = os.path.join(os.path.expanduser("~"), ".ai-workbench", "plugins")
MAX_ZIP_BYTES = 8 * 1024 * 1024


class RegistryError(Exception):
    def __init__(self, code, detail=""):
        super().__init__(code)
        self.code = code
        self.detail = detail


def _read_source(source):
    """source: 本地路径 / http(s) URL → bytes。"""
    if source.startswith("http://") or source.startswith("https://"):
        import urllib.request
        req = urllib.request.Request(source, headers={"User-Agent": "ai-workbench/0.5"})
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.read()
    with open(source, "rb") as f:
        return f.read()


def _resolve_url(base, url):
    if url.startswith("http://") or url.startswith("https://") or os.path.isabs(url):
        return url
    if base.startswith("http"):
        from urllib.parse import urljoin
        return urljoin(base, url)
    return os.path.join(os.path.dirname(os.path.abspath(base)), url)


def load_registry(source):
    raw = _read_source(source)
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception as e:
        raise RegistryError("registry_bad_json", str(e))
    if not isinstance(data, dict) or not isinstance(data.get("plugins"), list):
        raise RegistryError("registry_bad_shape")
    data["_source"] = source
    data["_raw_sha256"] = hashlib.sha256(raw).hexdigest()
    return data


def pick_version(entry, version=None):
    versions = entry.get("versions") or []
    if not versions:
        raise RegistryError("no_versions")
    if version:
        for v in versions:
            if v.get("version") == version:
                return v
        raise RegistryError("version_not_found", version)
    return sorted(versions, key=lambda v: [int(x) for x in (v.get("version") or "0").split(".") if x.isdigit()])[-1]


def signature_payload(plugin_id, version, sha256):
    return f"{plugin_id}@{version}:{sha256}".encode("utf-8")


def verify_signature(plugin_id, version, sha256, signature_hex, public_key_hex):
    if not public_key_hex:
        raise RegistryError("public_key_missing")
    if not signature_hex:
        raise RegistryError("signature_missing")
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key_hex))
        key.verify(bytes.fromhex(signature_hex), signature_payload(plugin_id, version, sha256))
        return True
    except Exception as e:
        raise RegistryError("signature_invalid", str(e))


def _safe_extract(zip_bytes, dest):
    if len(zip_bytes) > MAX_ZIP_BYTES:
        raise RegistryError("package_too_large", str(len(zip_bytes)))
    os.makedirs(dest, exist_ok=True)
    try:
        zf = zipfile.ZipFile(io.BytesIO(zip_bytes))
    except zipfile.BadZipFile as e:
        raise RegistryError("package_bad_zip", str(e))
    for info in zf.infolist():
        name = info.filename.replace("\\", "/")
        if name.startswith("/") or ".." in name.split("/") or ":" in name:
            raise RegistryError("package_unsafe_path", name)
        target = os.path.join(dest, name)
        if info.is_dir():
            os.makedirs(target, exist_ok=True)
            continue
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with zf.open(info) as src, open(target, "wb") as out:
            shutil.copyfileobj(src, out)
    return dest


def _rewrite_paths(manifest, base_dir):
    m = dict(manifest)
    for k in ("entry", "client_entry"):
        v = m.get(k)
        if v and not os.path.isabs(v):
            m[k] = os.path.join(base_dir, v)
    return m


def install_package(conn, tenant_id, plugin_id, version=None, registry_source=None,
                    user_id=None, registry_data=None):
    """执行完整安装流程。返回 {ok, plugin_id, version, sha256, signed, errors?}。"""
    from app import plugins as P
    from app.plugin_sandbox import validate_source

    source = registry_source or default_registry_source()
    try:
        reg = registry_data or load_registry(source)
        entry = next((p for p in reg["plugins"] if p.get("id") == plugin_id), None)
        if not entry:
            raise RegistryError("plugin_not_in_registry", plugin_id)
        ver = pick_version(entry, version)
        url = _resolve_url(reg.get("_source", source), ver.get("url") or "")
        raw = _read_source(url)
        sha = hashlib.sha256(raw).hexdigest()
        if sha != (ver.get("sha256") or "").lower():
            raise RegistryError("sha256_mismatch", f"expected={ver.get('sha256')} actual={sha}")
        signed = False
        if reg.get("require_signature") or ver.get("signature"):
            verify_signature(plugin_id, ver["version"], sha, ver.get("signature"), reg.get("public_key"))
            signed = True
        dest = os.path.join(INSTALL_ROOT, plugin_id.replace("/", "_"), ver["version"])
        if os.path.isdir(dest):
            shutil.rmtree(dest, ignore_errors=True)
        _safe_extract(raw, dest)
        mpath = os.path.join(dest, "manifest.json")
        if not os.path.exists(mpath):
            raise RegistryError("manifest_missing")
        manifest = json.load(open(mpath, encoding="utf-8"))
        manifest = _rewrite_paths(manifest, dest)
        errs = P.validate_manifest(manifest)
        if errs:
            raise RegistryError("manifest_invalid", ",".join(errs))
        if manifest.get("type") in ("sim", "tool"):
            errs = validate_source(manifest["entry"])
            if errs:
                raise RegistryError("entry_banned_api", ",".join(errs))
        if manifest.get("type") in ("view", "asset") and manifest.get("client_entry"):
            if not os.path.exists(manifest["client_entry"]):
                raise RegistryError("client_entry_not_found")
        res = P.install(conn, tenant_id, plugin_id, version=manifest["version"],
                        manifest=manifest, source=f"registry:{reg.get('name') or source}",
                        user_id=user_id)
        if not res.get("ok"):
            raise RegistryError("install_failed", ",".join(res.get("errors") or []))
        P.audit(conn, manifest["plugin_id"], "registry_install", tenant_id=tenant_id,
                payload={"version": manifest["version"], "sha256": sha, "signed": signed,
                         "registry": reg.get("name") or source})
        conn.commit()
        return {"ok": True, "plugin_id": manifest["plugin_id"], "version": manifest["version"],
                "sha256": sha, "signed": signed}
    except RegistryError as e:
        return {"ok": False, "error": e.code, "detail": e.detail}


def default_registry_source():
    env = os.environ.get("WORKBENCH_PLUGIN_REGISTRY")
    if env:
        return env
    return os.path.join(ROOT, "workbench-registry", "registry.json")


def list_registry(registry_source=None):
    src = registry_source or default_registry_source()
    try:
        reg = load_registry(src)
    except Exception as e:
        return {"ok": False, "error": str(e), "items": []}
    items = []
    for p in reg["plugins"]:
        items.append({
            "id": p.get("id"), "name": p.get("name") or p.get("id"),
            "type": p.get("type"), "author": p.get("author"),
            "license": p.get("license"), "latest": (pick_version(p).get("version")),
            "versions": [{"version": v.get("version"), "sha256": v.get("sha256"),
                          "signed": bool(v.get("signature")), "url": v.get("url"),
                          "min_wb_version": v.get("min_wb_version")} for v in p.get("versions") or []],
        })
    return {"ok": True, "name": reg.get("name"), "source": src,
            "require_signature": bool(reg.get("require_signature")),
            "public_key": reg.get("public_key"), "items": items}
