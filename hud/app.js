// HUD 公共脚本：fetch 封装（带 X-LAN-Token / X-Tenant-Id）+ toast + 小工具
const WB = {
  endpoint: localStorage.getItem("wb_endpoint") || "",
  token: localStorage.getItem("wb_token") || "",
  tenant: localStorage.getItem("wb_tenant") || "",
};

function headers(extra) {
  const h = { "Content-Type": "application/json" };
  if (WB.token) h["X-LAN-Token"] = WB.token;
  if (WB.tenant) h["X-Tenant-Id"] = WB.tenant;
  return Object.assign(h, extra || {});
}

async function api(method, path, body) {
  const res = await fetch((WB.endpoint || "") + path, {
    method,
    headers: headers(),
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await res.text();
  let data;
  try { data = text ? JSON.parse(text) : null; } catch (e) { data = text; }
  if (!res.ok) {
    toast(`HTTP ${res.status} ${typeof data === "string" ? data : JSON.stringify(data)}`, true);
    throw new Error(`HTTP ${res.status}`);
  }
  return data;
}

let toastTimer = null;
function toast(msg, bad) {
  let el = document.getElementById("toast");
  if (!el) {
    el = document.createElement("div");
    el.id = "toast";
    document.body.appendChild(el);
  }
  el.textContent = msg;
  el.className = "show" + (bad ? " bad" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (el.className = ""), 3200);
}

function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

function timeAgo(ts) {
  if (!ts) return "—";
  const t = Date.parse(ts.replace(" ", "T"));
  if (isNaN(t)) return ts;
  const d = Math.floor((Date.now() - t) / 1000);
  if (d < 60) return `${d}s 前`;
  if (d < 3600) return `${Math.floor(d / 60)}m 前`;
  if (d < 86400) return `${Math.floor(d / 3600)}h 前`;
  return `${Math.floor(d / 86400)}d 前`;
}

function activeNav() {
  const cur = location.pathname.split("/").pop() || "index.html";
  document.querySelectorAll(".top nav a").forEach((a) => {
    if (a.getAttribute("href") === cur) a.classList.add("active");
  });
}

document.addEventListener("DOMContentLoaded", activeNav);
