// AI Workbench Capture —— 后台服务（MV3）
// 右键菜单：整页 capture / 选中文本 capture；popup 也可直接调用 capture。
async function getConfig() {
  return await chrome.storage.sync.get(["endpoint", "token", "tenant"]);
}

function withSlash(endpoint) {
  return (endpoint || "").replace(/\/+$/, "");
}

async function capture(payload) {
  const cfg = await getConfig();
  if (!cfg.endpoint) return { error: "endpoint_not_configured" };
  const headers = { "Content-Type": "application/json" };
  if (cfg.token) headers["X-LAN-Token"] = cfg.token;
  if (cfg.tenant) headers["X-Tenant-Id"] = cfg.tenant;
  try {
    const res = await fetch(`${withSlash(cfg.endpoint)}/api/inbox/capture`, {
      method: "POST",
      headers,
      body: JSON.stringify({
        url: payload.url,
        title: payload.title,
        content_md: payload.content_md || "",
        client_capture_id: crypto.randomUUID(),
      }),
    });
    const data = await res.json();
    // 徽标反馈：成功绿、失败红，3 秒后清空
    chrome.action.setBadgeText({ text: res.ok ? "✓" : "!" });
    chrome.action.setBadgeBackgroundColor({ color: res.ok ? "#16a34a" : "#dc2626" });
    setTimeout(() => chrome.action.setBadgeText({ text: "" }), 3000);
    return data;
  } catch (e) {
    chrome.action.setBadgeText({ text: "!" });
    return { error: String(e) };
  }
}

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({ id: "capture-page", title: "Capture 到 AI Workbench", contexts: ["page"] });
  chrome.contextMenus.create({
    id: "capture-selection",
    title: "Capture 选中文本到 AI Workbench",
    contexts: ["selection"],
  });
});

chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  if (info.menuItemId === "capture-page") {
    const [{ result }] = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: () => ({ md: document.body.innerText.slice(0, 20000) }),
    });
    await capture({ url: tab.url, title: tab.title, content_md: result.md });
  } else if (info.menuItemId === "capture-selection") {
    await capture({ url: tab.url, title: tab.title, content_md: info.selectionText });
  }
});

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.type === "capture") {
    capture(msg.payload).then(sendResponse);
    return true; // 异步响应
  }
  if (msg.type === "recent") {
    getConfig().then(async (cfg) => {
      if (!cfg.endpoint) return sendResponse({ items: [] });
      const headers = {};
      if (cfg.token) headers["X-LAN-Token"] = cfg.token;
      if (cfg.tenant) headers["X-Tenant-Id"] = cfg.tenant;
      try {
        const res = await fetch(`${withSlash(cfg.endpoint)}/api/inbox/list`, { headers });
        const data = await res.json();
        const items = Array.isArray(data) ? data : data.items || [];
        sendResponse({ items: items.slice(0, 10) });
      } catch (e) {
        sendResponse({ items: [], error: String(e) });
      }
    });
    return true;
  }
});
