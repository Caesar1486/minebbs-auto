VERSION = "2.6.18"
BASE = "https://www.minebbs.com"

APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
HISTORY_PATH = os.path.join(APP_DIR, "history.jsonl")
STATE_PATH = os.path.join(APP_DIR, "state.json")
PID_PATH = os.path.join(APP_DIR, "daemon.pid")
LOG_PATH = os.path.join(APP_DIR, "daemon.log")
STOP_PATH = os.path.join(APP_DIR, "daemon.stop")

DEFAULT_UA = (
    "Mozilla/5.0 (Linux; Android 13; WDY-AN00) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/146.0.0.0 Mobile Safari/537.36"
)
