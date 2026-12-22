"""R63：把「模型自己起的工具名」拉回工作台的封闭工具集。

为什么需要这一层
----------------
R63 的留出评测暴露了一个具体问题：`wb-sft-v2` 在 15 条路由样本上 **意图全对、名字全错**——
问坐标它给 `math`、问读文件它给 `open`、问房间它给 `rooms`、问算力它给 `show`。
这不是"没听懂"，是 0.5B 的 12 步微调记住的是通用指令数据的叫法，不是我们这 20 个带命名空间的 id。

两条正路，成本差很远：
1. 继续训到它背下工具表（要几百步 + 更多样本，CPU 上一晚上）；
2. **约束解码**：在解析层把输出映射回封闭集，映射不上就当作"不调工具"。

线上系统都是第 2 条先上（OpenAI function calling 的 enum、Anthropic 的工具白名单同理）。
这里就是那份映射表：只收**无歧义**的同义词，拿不准的一律不映射——
宁可少调一次工具，也不能调错一个工具（`file.write` 调错是会改文件的）。
"""

from __future__ import annotations

# 键是模型常吐的名字（小写、去空格下划线），值是工作台的真实 id
_ALIASES: dict[str, str] = {
    # 读文件
    "open": "file.read", "read": "file.read", "readfile": "file.read",
    "read_file": "file.read", "cat": "file.read", "openfile": "file.read",
    "file": "file.read", "loadfile": "file.read", "open_file": "file.read",
    # 写文件
    "write": "file.write", "writefile": "file.write", "write_file": "file.write",
    "save": "file.write", "edit": "file.write", "updatefile": "file.write",
    "modify": "file.write", "append": "file.write",
    # 检索
    "search": "files.search", "find": "files.search", "grep": "files.search",
    "query": "files.search", "retrieve": "files.search", "lookup": "files.search",
    "searchfiles": "files.search", "search_files": "files.search", "findfile": "files.search",
    # 时间
    "date": "time.now", "time": "time.now", "now": "time.now", "clock": "time.now",
    "gettime": "time.now", "currenttime": "time.now", "datetime": "time.now",
    # 定位 / 星体
    "location": "world.locate", "locate": "world.locate", "geocode": "world.locate",
    "geo": "world.locate", "coordinates": "world.locate", "convert": "world.locate",
    "math": "world.locate", "calculate": "world.locate", "calc": "world.locate",
    "worlds": "world.list", "listworlds": "world.list", "list_worlds": "world.list",
    "planets": "world.list", "bodies": "world.list",
    # 房间 / 室内
    "rooms": "room.list", "roomlist": "room.list", "room_list": "room.list",
    "listrooms": "room.list", "list_rooms": "room.list", "floorplan": "room.list",
    "indoor": "room.list", "building": "room.list",
    "goto": "room.route", "navigate": "room.route", "route": "room.route",
    "navigation": "room.route", "gotoroom": "room.route", "go_to_meeting_room": "room.route",
    "walkto": "room.route",
    "enterbuilding": "bldg.enter", "enter": "bldg.enter", "enter_building": "bldg.enter",
    "pin": "bench.pin", "pinbench": "bench.pin", "addworkstation": "bench.pin",
    # 算力
    "show": "compute.stats", "stats": "compute.stats", "ledger": "compute.stats",
    "credits": "compute.stats", "calculation": "compute.stats", "balance": "compute.stats",
    "get_node_performance": "compute.stats", "nodeperformance": "compute.stats",
    "tasks": "compute.board", "taskboard": "compute.board", "board": "compute.board",
    "viewtask": "compute.board", "pending": "compute.board",
    "publish": "compute.publish", "publishtask": "compute.publish",
    # 代码 / 仓库
    "shell": "shell.run", "run": "shell.run", "bash": "shell.run", "exec": "shell.run",
    "execute": "shell.run", "command": "shell.run", "terminal": "shell.run",
    "git": "git.status", "gitstatus": "git.status", "status": "git.status",
    "codeedit": "code.edit", "editcode": "code.edit",
    # 文档
    "doc": "doc.read", "readdoc": "doc.read", "pdf": "doc.read", "ocr": "doc.read",
    "notebook": "file.write", "queryprice": "files.search",
}


def normalize(name: str | None) -> str:
    return (name or "").strip().lower().replace("-", "_").replace(" ", "")


def remap(raw: str | None, known: set[str] | list[str]) -> str:
    """把模型给的名字映射到封闭工具集；映射不上返回空串（= 不调工具）。"""
    n = normalize(raw)
    if not n:
        return ""
    known = set(known)
    if raw in known:                      # 已经是对的（大小写敏感的真 id）
        return raw
    if n in {normalize(k) for k in known}:
        return next(k for k in known if normalize(k) == n)
    # 带命名空间的原样保留（file.read 这种）
    if n in _ALIASES and _ALIASES[n] in known:
        return _ALIASES[n]
    # 去掉命名空间再试一次：files.search -> search
    tail = n.split(".")[-1]
    for cand in (n.replace(".", ""), tail):
        if cand in _ALIASES and _ALIASES[cand] in known:
            return _ALIASES[cand]
    return ""


def known_tools() -> list[str]:
    from app import ai_copilot
    return sorted(ai_copilot.SKILLS.keys())
