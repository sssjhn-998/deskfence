"""桌面管理器入口：苹果风格托盘图标与弹出菜单、图形化设置、全局热键、单实例。

运行：双击 start.bat 或 pythonw main.py
"""
import atexit
import sys

from PyQt6.QtCore import QAbstractNativeEventFilter, QLockFile, Qt, QTimer
from PyQt6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

import winutil
from config import APP_NAME, APP_TITLE, LOCK_FILE, ensure_dir
from fence import add_action
from icons import create_app_icon, create_menu_icon
from manager import DeskManager

HOTKEY_ID = 0xBF01
HOTKEY_TEXT = "Ctrl+Alt+F"

TRAY_MENU_QSS = """
QMenu {
    background-color: rgba(250, 250, 253, 248);
    border: 1px solid rgba(0, 0, 0, 32);
    border-radius: 10px;
    padding: 6px;
    font-family: "SF Pro Text", "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 13px;
    color: #1D1D1F;
}
QMenu::item {
    padding: 6px 22px 6px 10px;
    margin: 1px 0px;
    border-radius: 6px;
    background: transparent;
}
QMenu::item:selected {
    background-color: #007AFF;
    color: #FFFFFF;
}
QMenu::icon {
    padding-left: 4px;
    padding-right: 4px;
}
QMenu::separator {
    height: 1px;
    background: rgba(0, 0, 0, 22);
    margin: 5px 8px;
}
"""


class HotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, callback):
        super().__init__()
        self.callback = callback

    def nativeEventFilter(self, event_type, message):
        try:
            if winutil.parse_hotkey_message(message) == HOTKEY_ID:
                self.callback()
                return True, 0
        except Exception:
            pass
        return False, 0


def build_tray(app, mgr, icon):
    tray = QSystemTrayIcon(icon, app)
    tray.setToolTip(f"{APP_TITLE}（双击打开设置 · 单击搜索）")

    menu = QMenu()
    menu.setWindowFlags(
        menu.windowFlags()
        | Qt.WindowType.FramelessWindowHint
        | Qt.WindowType.NoDropShadowWindowHint
    )
    menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    menu.setStyleSheet(TRAY_MENU_QSS)

    act_settings = add_action(menu, "打开设置...", mgr.show_settings)
    act_settings.setIcon(create_menu_icon("gear", "#007AFF"))

    act_search = add_action(menu, f"搜索桌面文件\t{HOTKEY_TEXT}", mgr.show_search)
    act_search.setIcon(create_menu_icon("search", "#3A3A3C"))

    quick_hide_act = add_action(menu, "隐藏桌面图标", mgr.toggle_desktop_hidden)
    quick_hide_act.setIcon(create_menu_icon("eye", "#3A3A3C"))

    menu.addSeparator()

    act_quit = add_action(menu, "退出", app.quit)
    act_quit.setIcon(create_menu_icon("power", "#FF3B30"))

    def sync_menu():
        quick_hide_act.setText("恢复显示桌面图标" if mgr.desktop_hidden else "隐藏桌面图标")

    mgr.state_changed.connect(sync_menu)
    menu.aboutToShow.connect(sync_menu)

    # 区分单击（搜索）与双击（打开设置），避免双击时先闪出搜索框
    click_timer = QTimer(tray)
    click_timer.setSingleShot(True)
    click_timer.setInterval(260)
    click_timer.timeout.connect(mgr.show_search)

    def on_tray_activated(reason):
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            click_timer.stop()
            mgr.show_settings()
        elif reason == QSystemTrayIcon.ActivationReason.Trigger:
            click_timer.start()

    tray.setContextMenu(menu)
    tray.activated.connect(on_tray_activated)
    tray.show()
    tray._menu = menu  # 保持引用
    tray._click_timer = click_timer
    return tray


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName(APP_NAME)
    icon = create_app_icon()
    app.setWindowIcon(icon)
    ensure_dir()

    lock = QLockFile(LOCK_FILE)
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        QMessageBox.information(None, APP_TITLE, "桌面管理器已经在运行了（见右下角系统托盘）。")
        return 0

    mgr = DeskManager()
    tray = build_tray(app, mgr, icon)

    hotkey_filter = HotkeyFilter(mgr.show_search)
    app.installNativeEventFilter(hotkey_filter)
    if not winutil.register_hotkey(HOTKEY_ID, winutil.MOD_CONTROL | winutil.MOD_ALT, ord("F")):
        tray.showMessage(APP_TITLE, f"全局热键 {HOTKEY_TEXT} 被其他程序占用，可通过托盘图标打开搜索。")

    app.aboutToQuit.connect(mgr.shutdown)
    atexit.register(lambda: winutil.set_desktop_icons_visible(True)
                    if (mgr.config.get("hide_desktop_icons") or mgr.desktop_hidden) else None)
    mgr.start()
    box_cnt = sum(1 for f in mgr.fences.values() if not f.borderless)
    tray.showMessage(
        APP_TITLE,
        f"已就绪：左侧软件自动排布 + {box_cnt} 个分组框（共 {len(mgr.items)} 项）。\n"
        f"双击托盘打开设置 · 双击桌面空白处隐藏/恢复 · {HOTKEY_TEXT} 搜索。",
        QSystemTrayIcon.MessageIcon.Information,
        4000,
    )
    code = app.exec()
    winutil.unregister_hotkey(HOTKEY_ID)
    lock.unlock()
    return code


if __name__ == "__main__":
    sys.exit(main())
