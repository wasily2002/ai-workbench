"""群消息的进程内广播（R56）。

一个群就是一个主题：谁发完一条消息就 `publish(gid, ev)`，所有正在看这个群的页面
（`subscribe(gid)` 出来的队列）都会收到。意义在于「别人发的消息我能立刻看到」——
没有它，群里第二个人（另一个标签页、另一台机器、另一个同事）只能刷新。

这是单进程实现：够本机/单机部署用，也够测试用。多进程/多机的做法是换成 Redis pub/sub
或消息队列，接口保持不变即可（`publish` / `subscribe` 两个函数就是那条缝）。
"""

from __future__ import annotations

import queue
import threading

_LOCK = threading.Lock()
_SUBS: dict[int, set["queue.Queue"]] = {}
MAX_QUEUE = 256


def subscribe(gid: int) -> "queue.Queue":
    q: queue.Queue = queue.Queue(maxsize=MAX_QUEUE)
    with _LOCK:
        _SUBS.setdefault(int(gid), set()).add(q)
    return q


def unsubscribe(gid: int, q: "queue.Queue") -> None:
    with _LOCK:
        s = _SUBS.get(int(gid))
        if not s:
            return
        s.discard(q)
        if not s:
            _SUBS.pop(int(gid), None)


def publish(gid: int, ev: dict) -> int:
    """广播一条事件，返回收到它的订阅者数量（0 表示这个群现在没人在看）。"""
    with _LOCK:
        subs = list(_SUBS.get(int(gid), ()))
    n = 0
    for q in subs:
        try:
            q.put_nowait(ev)
            n += 1
        except queue.Full:
            # 订阅者太慢（页面卡死）：这条就丢了，别把发消息的人拖住
            continue
    return n


def subscriber_count(gid: int) -> int:
    with _LOCK:
        return len(_SUBS.get(int(gid), ()))
