// 选项页：读写 chrome.storage.sync
const $ = (id) => document.getElementById(id);

document.addEventListener("DOMContentLoaded", async () => {
  const cfg = await chrome.storage.sync.get(["endpoint", "token", "tenant"]);
  $("endpoint").value = cfg.endpoint || "";
  $("token").value = cfg.token || "";
  $("tenant").value = cfg.tenant || "";
});

$("save").addEventListener("click", async () => {
  const endpoint = $("endpoint").value.trim();
  if (endpoint && !/^https?:\/\//.test(endpoint)) {
    $("msg").textContent = "地址需以 http:// 或 https:// 开头";
    $("msg").style.color = "#dc2626";
    return;
  }
  await chrome.storage.sync.set({
    endpoint,
    token: $("token").value.trim(),
    tenant: $("tenant").value.trim(),
  });
  $("msg").style.color = "#16a34a";
  $("msg").textContent = "已保存";
  setTimeout(() => ($("msg").textContent = ""), 2000);
});
