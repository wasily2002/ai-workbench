// popup：capture 当前页 + 最近 10 条
const $ = (id) => document.getElementById(id);
const statusEl = $("status");

function setStatus(text, ok) {
  statusEl.textContent = text;
  statusEl.style.color = ok ? "#16a34a" : "#dc2626";
}

async function loadRecent() {
  chrome.runtime.sendMessage({ type: "recent" }, (res) => {
    const ul = $("recent");
    ul.innerHTML = "";
    const items = (res && res.items) || [];
    if (!items.length) {
      const li = document.createElement("li");
      li.textContent = "暂无 capture";
      ul.appendChild(li);
      return;
    }
    for (const it of items) {
      const li = document.createElement("li");
      const a = document.createElement("a");
      a.href = it.url || "#";
      a.target = "_blank";
      a.textContent = it.title || it.url || "(无标题)";
      const span = document.createElement("span");
      span.className = "url";
      span.textContent = it.url || "";
      li.appendChild(a);
      li.appendChild(span);
      ul.appendChild(li);
    }
  });
}

$("capture").addEventListener("click", async () => {
  $("capture").disabled = true;
  setStatus("抓取中…", true);
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const [{ result }] = await chrome.scripting.executeScript({
    target: { tabId: tab.id },
    func: () => ({ md: document.body.innerText.slice(0, 20000) }),
  });
  chrome.runtime.sendMessage(
    { type: "capture", payload: { url: tab.url, title: tab.title, content_md: result.md } },
    (res) => {
      $("capture").disabled = false;
      if (res && !res.error) {
        setStatus(`已保存 #${res.id ?? res.capture_id ?? ""}`, true);
        loadRecent();
      } else {
        setStatus(`失败：${(res && res.error) || "未知错误"}`, false);
      }
    }
  );
});

$("open-options").addEventListener("click", () => chrome.runtime.openOptionsPage());
loadRecent();
