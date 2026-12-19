/**
 * 串流引导：会话 token -> WebSocket 中继（无 WebRTC 时的降级通道）。
 */
export async function bootstrapStream({ worldId, token, canvas }) {
  const cap = await fetch('/api/stream/webrtc/capability').then(r => r.json()).catch(() => ({}));
  const base = location.protocol === 'https:' ? 'wss://' : 'ws://';
  const fallback = cap.fallback ? `${base}${location.host}/ws/world/${worldId}?token=${encodeURIComponent(token || '')}` : null;
  if (!cap.webrtc_available && fallback) {
    return { mode: 'websocket_relay', connect: (onState) => {
      const ws = new WebSocket(fallback);
      ws.addEventListener('message', (ev) => { try { onState(JSON.parse(ev.data)); } catch (_) {} });
      return ws;
    } };
  }
  return { mode: cap.webrtc_available ? 'webrtc' : 'offline', connect: () => null, canvas };
}
export default bootstrapStream;
