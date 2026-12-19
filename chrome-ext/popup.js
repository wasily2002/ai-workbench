chrome.storage.local.get('token').then(r => { if (r.token) document.getElementById('token').value = r.token; });
document.getElementById('save').onclick = async () => {
  await chrome.storage.local.set({token: document.getElementById('token').value.trim()});
  document.getElementById('msg').textContent = '已保存';
};
