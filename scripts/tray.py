import logging, os
from logging.handlers import RotatingFileHandler

LOG_DIR = os.path.expanduser("~/.ai-workbench/logs")
os.makedirs(LOG_DIR, exist_ok=True)
handler = RotatingFileHandler(os.path.join(LOG_DIR, "tray.log"), maxBytes=5*1024*1024, backupCount=5, encoding="utf-8")
handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
logger = logging.getLogger("workbench.tray")
logger.setLevel(logging.INFO); logger.addHandler(handler); logger.propagate = False

def main():
    try:
        import pystray
        from PIL import Image
    except ImportError:
        logger.warning("pystray/Pillow not installed"); return
    img = Image.new("RGB", (64, 64), (37, 99, 235))
    def on_open(icon, item):
        import webbrowser; webbrowser.open("http://127.0.0.1:8000/static/app.html")
    def on_quit(icon, item): icon.stop()
    menu = pystray.Menu(pystray.MenuItem("打开工作台", on_open), pystray.MenuItem("退出", on_quit))
    pystray.Icon("ai-workbench", img, "AI Workbench", menu).run()

if __name__ == "__main__": main()
