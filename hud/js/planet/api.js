// api.js —— 世界/图书馆数据访问（只读，复用现有接口）
const TOKEN_KEY = 'wb_token';
const TENANT_KEY = 'wb_tenant';

export function token() { return localStorage.getItem(TOKEN_KEY) || ''; }
export function tenant() { return localStorage.getItem(TENANT_KEY) || ''; }

// 深链注入：?token=&tenant=
(() => {
  const q = new URLSearchParams(location.search);
  if (q.get('token')) localStorage.setItem(TOKEN_KEY, q.get('token'));
  if (q.get('tenant')) localStorage.setItem(TENANT_KEY, q.get('tenant'));
})();

export function authHeaders(json) {
  const h = {};
  if (token()) h['Authorization'] = 'Bearer ' + token();
  if (tenant()) h['X-Tenant-Id'] = tenant();
  if (json) h['Content-Type'] = 'application/json';
  return h;
}

export async function getJson(url) {
  const r = await fetch(url, { headers: authHeaders(false) });
  if (!r.ok) throw new Error(`${r.status} ${url}`);
  return r.json();
}

export async function postJson(url, body) {
  const r = await fetch(url, { method: 'POST', headers: authHeaders(true), body: JSON.stringify(body) });
  if (!r.ok) throw new Error(`${r.status} ${url}`);
  return r.json();
}

/** 解析目标世界：URL ?world_id= → 本租户默认图书馆 → /api/library/default */
export async function resolveWorldId() {
  const q = new URLSearchParams(location.search);
  const direct = q.get('world_id');
  if (direct) return direct;
  const worlds = await getJson('/api/worlds?limit=200').catch(() => []);
  const list = Array.isArray(worlds) ? worlds : [];
  const t = tenant();
  const mine = list.find(w => w.is_default_library && (!t || w.tenant_id === t))
            || list.find(w => w.is_default_library);
  if (mine) return mine.world_id;
  const def = await getJson('/api/library/default').catch(() => null);
  return (def && def.world_id) || null;
}

export async function getLibrary(worldId) {
  return getJson(`/api/worlds/${encodeURIComponent(worldId)}/library`);
}

export async function getLibraryFiles(worldId, limit = 200) {
  const r = await getJson(`/api/worlds/${encodeURIComponent(worldId)}/library/files?limit=${limit}`).catch(() => []);
  const list = Array.isArray(r) ? r : (r && Array.isArray(r.files) ? r.files : []);
  if (list.length) return list;
  // 兜底：本机工作台全部文件（演示用，不写任何数据）
  const all = await getJson('/api/files/list?limit=200').catch(() => []);
  return Array.isArray(all) ? all : [];
}

export async function searchLibrary(worldId, query, limit = 20) {
  try {
    const j = await postJson(`/api/worlds/${encodeURIComponent(worldId)}/library/search`, { query, limit });
    return (j && j.hits) || [];
  } catch (e) { return []; }
}

export async function askLibrary(worldId, question) {
  const j = await postJson(`/api/worlds/${encodeURIComponent(worldId)}/library/ask`, { question });
  return j || {};
}

// L3 插件：当前租户在该世界可用的插件（用于 view 插件切视角）
export async function listPlugins(worldId) {
  const j = await getJson(`/api/plugins?world_id=${encodeURIComponent(worldId)}`).catch(() => null);
  return (j && Array.isArray(j.plugins)) ? j.plugins : [];
}

