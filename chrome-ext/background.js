const API = 'http://127.0.0.1:8000';
chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({id: 'capture-page', title: '采集此页面到 Workbench', contexts: ['page']});
  chrome.contextMenus.create({id: 'capture-selection', title: '采集选中文本', contexts: ['selection']});
});
chrome.contextMenus.onClicked.addListener(async (info, tab) => {
  const body = info.menuItemId === 'capture-page'
    ? {url: tab.url, title: tab.title, content_md: tab.url, client_capture_id: crypto.randomUUID()}
    : {url: tab.url, title: tab.title, content_md: info.selectionText, client_capture_id: crypto.randomUUID()};
  const {token} = await chrome.storage.local.get('token');
  const headers = {'Content-Type': 'application/json'};
  if (token) headers['X-Workbench-Token'] = token;
  try { await fetch(`${API}/api/inbox/capture`, {method: 'POST', headers, body: JSON.stringify(body)}); }
  catch (e) { console.error(e); }
});
