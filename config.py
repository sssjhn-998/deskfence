"""配置文件读写。所有配置保存在 %APPDATA%\\DeskFence 下。"""
import copy
import json
import os

APP_NAME = "DeskFence"
APP_TITLE = "桌面管理器"

CONFIG_DIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), APP_NAME)
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.json")
RULES_FILE = os.path.join(CONFIG_DIR, "rules.json")
LOCK_FILE = os.path.join(CONFIG_DIR, "app.lock")

DEFAULT_CONFIG = {
    # 每个分组框的位置/大小/折叠状态: {group: {x, y, w, h, collapsed}}
    "fences": {},
    # 用户手动指定的分组: {文件完整路径: 分组名}
    "overrides": {},
    # 拖出到桌面空白处自由放置的项目: {文件完整路径: {x, y}}
    "pinned": {},
    # 用户自建的分组名列表
    "custom_groups": [],
    "hide_desktop_icons": True,
    "double_click_hide": True,
    "icon_size": 40,
    "opacity": 150,  # 分组框背景不透明度 30~255
}


def ensure_dir():
    os.makedirs(CONFIG_DIR, exist_ok=True)


def load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return copy.deepcopy(default)
    except Exception:
        # 文件损坏：备份后使用默认值
        try:
            os.replace(path, path + ".broken")
        except OSError:
            pass
        return copy.deepcopy(default)
    if isinstance(default, dict) and isinstance(data, dict):
        merged = copy.deepcopy(default)
        merged.update(data)
        return merged
    return data


def save_json(path, data):
    ensure_dir()
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
