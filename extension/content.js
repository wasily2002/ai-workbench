// 内容脚本：目前只提供"取正文"能力，供 background 通过 executeScript 的 func 直接调用。
// 之所以不在这里常驻监听：减少对目标页面的侵入，避免与站点 CSP / 事件冲突。
window.__wb_extract = function () {
  const pick = (sel) => (document.querySelector(sel) || {}).innerText || "";
  return {
    title: document.title,
    url: location.href,
    md: (pick("article") || pick("main") || document.body.innerText || "").slice(0, 20000),
  };
};
