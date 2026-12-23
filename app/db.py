import os, re, sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = os.path.expanduser(
    os.getenv("WORKBENCH_WORKSPACE", "~/.ai-workbench") + "/index/metadata.db")
MIG_DIR = Path(__file__).parent / "migrations"


def _conn():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    # R86：WAL 不是性能玄学，是正确性前提——本进程有后台投递线程在写，请求线程也在写，
    # 回滚日志模式下两者互斥，一个长事务就能把另一个饿到 "database is locked"
    # （R86 实测：串行投 8 条死边时事务开了 12 s，同进程的登录请求 500）。
    # WAL 下读不被写阻塞；写仍然串行，这是 SQLite 的语义，不需要也不该绕开。
    # 测试里用 DELETE：conftest 靠"每模块还原一份基线库文件"隔离状态，-wal/-shm 旁挂文件
    # 在 Windows 上会被未关闭的句柄锁住，反而让基线还原失败（R86 踩到）。
    if os.getenv("WORKBENCH_JOURNAL", "WAL").upper() != "DELETE":
        try:
            conn.execute("PRAGMA journal_mode = WAL")
        except sqlite3.DatabaseError:
            pass
    return conn


def get_conn():
    return _conn()


def _ensure_migrations_table(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS schema_migrations (
        version TEXT PRIMARY KEY, applied_at TEXT DEFAULT (datetime('now')))""")
    conn.commit()


def _list_migration_files():
    files = []
    if not MIG_DIR.exists():
        return files
    for p in sorted(MIG_DIR.glob("*.sql")):
        m = re.match(r"^(\d+)_.*\.sql$", p.name)
        if m:
            files.append((m.group(1), p))
    files.sort(key=lambda x: int(x[0]))
    return files


def _split_statements(sql):
    stmts, buf, in_str = [], [], None
    i = 0
    while i < len(sql):
        ch = sql[i]
        if in_str:
            buf.append(ch)
            if ch == in_str and (i == 0 or sql[i-1] != "\\"):
                in_str = None
            i += 1
            continue
        if ch in ("'", '"'):
            in_str = ch; buf.append(ch); i += 1; continue
        if ch == "-" and i+1 < len(sql) and sql[i+1] == "-":
            while i < len(sql) and sql[i] != "\n": i += 1
            continue
        if ch == ";":
            s = "".join(buf).strip()
            if s: stmts.append(s)
            buf = []; i += 1; continue
        buf.append(ch); i += 1
    s = "".join(buf).strip()
    if s: stmts.append(s)
    return stmts


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _record_run(conn, version, started_at, duration_ms, ok, error=None):
    """迁移耗时记录（064 起）。表不存在时静默跳过，保证旧库也能跑。"""
    try:
        conn.execute(
            """INSERT INTO migration_runs(version, started_at, finished_at, duration_ms, ok, error)
               VALUES (?,?,?,?,?,?)""",
            (version, started_at, _now_iso(), int(duration_ms), 1 if ok else 0, error))
        conn.commit()
    except sqlite3.Error:
        pass


def apply_migrations(dry_run=False, verbose=True):
    conn = _conn()
    _ensure_migrations_table(conn)
    done = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
    files = _list_migration_files()
    applied, skipped, failed = [], [], []
    for version, path in files:
        if version in done:
            skipped.append(version); continue
        sql = path.read_text(encoding="utf-8")
        stmts = _split_statements(sql)
        if verbose:
            print(f"[mig {version}] {path.name} ({len(stmts)} stmts)"
                  + (" [dry-run]" if dry_run else ""))
        if dry_run:
            applied.append(version); continue
        started_at = _now_iso()
        t0 = time.perf_counter()
        try:
            for s in stmts:
                try:
                    conn.execute(s)
                except sqlite3.OperationalError as e:
                    msg = str(e).lower()
                    if "duplicate column name" in msg or "already exists" in msg:
                        if verbose: print(f"   [skip] {e}")
                        continue
                    raise
            conn.execute("INSERT INTO schema_migrations(version) VALUES (?)", (version,))
            conn.commit()
            applied.append(version)
            _record_run(conn, version, started_at, (time.perf_counter() - t0) * 1000, True)
        except Exception as e:
            conn.rollback()
            failed.append((version, str(e)))
            _record_run(conn, version, started_at, (time.perf_counter() - t0) * 1000, False, str(e))
            if verbose: print(f"   [FAIL] {version}: {e}")
    conn.close()
    return {"applied": applied, "skipped": skipped, "failed": failed, "db": DB_PATH}


def migration_status():
    conn = _conn()
    _ensure_migrations_table(conn)
    done = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
    all_versions = {v for v, _ in _list_migration_files()}
    pending = sorted(all_versions - done, key=int)
    conn.close()
    return {"applied": sorted(done, key=int), "pending": pending, "db": DB_PATH}
