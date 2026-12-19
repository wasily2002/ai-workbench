import logging, os, time
logger = logging.getLogger("workbench.watcher")


def start_watcher(workspace, extra_roots):
    try:
        from watchdog.observers import Observer
        from watchdog.events import FileSystemEventHandler
    except ImportError:
        logger.warning("watchdog not installed"); return None

    class Handler(FileSystemEventHandler):
        def on_created(self, event):
            if event.is_directory: return
            time.sleep(1)
            try:
                from app.importer import import_file
                import_file(event.src_path, source_type="drop")
            except Exception as e:
                logger.exception("drop import failed: %s", e)

    observer = Observer()
    inbox_dir = os.path.join(workspace, "inbox", "drops")
    os.makedirs(inbox_dir, exist_ok=True)
    observer.schedule(Handler(), inbox_dir, recursive=False)
    for root in extra_roots:
        if os.path.isdir(root):
            observer.schedule(Handler(), root, recursive=True)
    observer.start()
    return observer
