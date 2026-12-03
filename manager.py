"""核心管理器：扫描桌面、分类、维护分组框、Win+D Z序守护、双击桌面隐藏、保存配置。"""
import os

from PyQt6.QtCore import QFileInfo, QFileSystemWatcher, QObject, QPoint, QRect, QTimer, pyqtSignal
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import QFileIconProvider, QInputDialog, QMessageBox, QWidget

import winutil
from classifier import BUILTIN_GROUPS, GROUP_SOFTWARE, Classifier, display_name, load_rules
from config import APP_TITLE, CONFIG_FILE, DEFAULT_CONFIG, RULES_FILE, load_json, save_json
from fence import FenceWindow, FreeIconWindow, SnapGuideOverlay

DEFAULT_W, DEFAULT_H, GAP = 324, 240, 14
SNAP_DIST = 9
GROUP_PINNED = "桌面自由放置"


class DesktopClickMonitor(QWidget):
    """基于 Windows Raw Input 的零延迟双击桌面空白处检测器。"""
    double_clicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._last_ms = 0
        self._last_pos = (0, 0)
        self._registered = False
        self.setGeometry(0, 0, 1, 1)

    def start(self):
        if not self._registered:
            self._registered = winutil.register_raw_mouse(int(self.winId()))

    def nativeEvent(self, event_type, message):
        try:
            if winutil.is_raw_left_button_down(message):
                x, y = winutil.cursor_pos()
                now = winutil.tick_ms()
                dbl_ms, cx, cy = winutil.double_click_params()
                dx = abs(x - self._last_pos[0])
                dy = abs(y - self._last_pos[1])
                on_desktop = winutil.is_point_on_empty_desktop(x, y)
                if on_desktop and self._last_ms and (now - self._last_ms) <= dbl_ms and dx <= cx and dy <= cy:
                    self._last_ms = 0
                    QTimer.singleShot(0, self.double_clicked.emit)
                elif on_desktop:
                    self._last_ms = now
                    self._last_pos = (x, y)
                else:
                    self._last_ms = 0
        except Exception:
            pass
        return False, 0


class DeskManager(QObject):
    state_changed = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.config = load_json(CONFIG_FILE, DEFAULT_CONFIG)
        self.classifier = Classifier(load_rules())
        self.icon_provider = QFileIconProvider()
        self._icon_cache = {}
        self.fences = {}      # group -> FenceWindow
        self.free_icons = {}  # path -> FreeIconWindow
        self.items = {}       # path -> group
        self.desktop_hidden = False
        self.search_win = None
        self.settings_win = None
        self._snap_overlay = SnapGuideOverlay()
        self._snap_hide_timer = QTimer(self, singleShot=True, interval=260)
        self._snap_hide_timer.timeout.connect(self._snap_overlay.clear_guides)
        self.dirs = winutil.desktop_dirs()

        self._refresh_timer = QTimer(self, singleShot=True, interval=700)
        self._refresh_timer.timeout.connect(self.refresh)
        self._save_timer = QTimer(self, singleShot=True, interval=800)
        self._save_timer.timeout.connect(self.save_config)

        # Win+D 与桌面宿主极速守护（30ms 单次遍历，零体感延迟）
        self._zorder_timer = QTimer(self, interval=30)
        self._zorder_timer.timeout.connect(self._watchdog_tick)
        self._fg_hook = None
        self._last_host = None

        # 双击桌面空白处隐藏/显示监听
        self._click_monitor = DesktopClickMonitor()
        self._click_monitor.double_clicked.connect(self._on_desktop_double_click)

        self.watcher = QFileSystemWatcher(self.dirs, self)
        self.watcher.directoryChanged.connect(lambda _: self._refresh_timer.start())

    # ---------------------------------------------------------- 属性
    @property
    def overrides(self):
        return self.config["overrides"]

    @property
    def pinned(self):
        return self.config.setdefault("pinned", {})

    @property
    def custom_groups(self):
        return self.config["custom_groups"]

    @property
    def icon_size(self):
        return int(self.config.get("icon_size", 40))

    @property
    def opacity(self):
        return max(30, min(255, int(self.config.get("opacity", 150))))

    @property
    def double_click_hide(self):
        return bool(self.config.get("double_click_hide", True))

    # ---------------------------------------------------------- 生命周期
    def start(self):
        self._last_host = winutil.desktop_host()
        if self.config.get("hide_desktop_icons"):
            winutil.set_desktop_icons_visible(False)
        self.refresh()
        self._fg_hook = winutil.ForegroundHook(self._on_foreground_changed)
        self._zorder_timer.start()
        self._click_monitor.start()
        QTimer.singleShot(80, lambda: self.sync_zorder(force=True))

    def shutdown(self):
        self._zorder_timer.stop()
        if self._fg_hook:
            self._fg_hook.close()
            self._fg_hook = None
        self.save_config()
        if self.config.get("hide_desktop_icons") or self.desktop_hidden:
            winutil.set_desktop_icons_visible(True)  # 退出时恢复系统图标，避免桌面“空了”

    def schedule_save(self):
        self._save_timer.start()

    def save_config(self):
        for g, f in self.fences.items():
            if not f.borderless:
                self.config["fences"][g] = f.state()
        save_json(CONFIG_FILE, self.config)

    # ---------------------------------------------------------- Win+D 与 Z 序守护
    def _visible_fence_hwnds(self):
        if self.desktop_hidden:
            return []
        hwnds = [int(f.winId()) for f in self.fences.values() if f.isVisible()]
        hwnds += [int(w.winId()) for w in self.free_icons.values() if w.isVisible()]
        return hwnds

    def sync_zorder(self, force=False):
        hwnds = self._visible_fence_hwnds()
        if hwnds:
            winutil.sync_desktop_zorder(hwnds, force=force)

    def _on_foreground_changed(self, hwnd, ev=0):
        if self.desktop_hidden:
            return
        own = set(self._visible_fence_hwnds())
        if hwnd and hwnd in own:
            return
        # 通过单次异步事件队列立即同步 Z 序（避免在 WinEvent 回调栈内重入 SetWindowPos），并补 25ms / 60ms 帧
        QTimer.singleShot(0, lambda: self.sync_zorder(force=True))
        QTimer.singleShot(25, lambda: self.sync_zorder(force=True))
        QTimer.singleShot(60, lambda: self.sync_zorder(force=True))

    # ---------------------------------------------------------- 分组框对齐参考线与磁吸
    def _collect_snap_targets(self, moving_fence):
        screen = QGuiApplication.screenAt(moving_fence.geometry().center()) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        others = [
            f.geometry() for f in self.fences.values()
            if f is not moving_fence and f.isVisible() and not f.borderless
        ]
        return area, others

    def snap_fence_move(self, fence, raw_pos: QPoint) -> QPoint:
        """拖动分组框移动时进行磁吸对齐；仅在对齐时显示发光参考线。"""
        area, others = self._collect_snap_targets(fence)
        w, h = fence.width(), fence.height()
        x, y = raw_pos.x(), raw_pos.y()

        # X 方向候选（使用精确边界 x + w，避免 Qt QRect.right() 少 1px 误差）
        best_dx, snap_x = SNAP_DIST + 1, x
        x_cands = [
            area.left() + GAP,
            area.right() + 1 - GAP - w,
            area.center().x() - w // 2,
        ]
        for o in others:
            oright = o.right() + 1
            x_cands.extend([
                o.left(),                   # 左边对齐
                oright - w,                 # 右边对齐
                o.center().x() - w // 2,    # 水平居中对齐
                oright,                     # 紧贴右侧
                o.left() - w,               # 紧贴左侧
                oright + GAP,               # 等距右侧贴靠
                o.left() - GAP - w,         # 等距左侧贴靠
            ])
        for tx in x_cands:
            d = abs(tx - x)
            if d < best_dx:
                best_dx, snap_x = d, tx

        # Y 方向候选
        best_dy, snap_y = SNAP_DIST + 1, y
        y_cands = [
            area.top() + GAP,
            area.bottom() + 1 - GAP - h,
            area.center().y() - h // 2,
        ]
        for o in others:
            obot = o.bottom() + 1
            y_cands.extend([
                o.top(),                    # 顶边对齐
                obot - h,                   # 底边对齐
                o.center().y() - h // 2,    # 垂直居中对齐
                obot,                       # 紧贴下方
                o.top() - h,                # 紧贴上方
                obot + GAP,                 # 等距下方贴靠
                o.top() - GAP - h,          # 等距上方贴靠
            ])
        for ty in y_cands:
            d = abs(ty - y)
            if d < best_dy:
                best_dy, snap_y = d, ty

        # 仅在对齐时显示参考线，不对齐时立即隐藏
        rect = QRect(snap_x, snap_y, w, h)
        vlines, hlines = self._compute_aligned_lines(rect, area, others, tol=1)
        self._snap_hide_timer.stop()
        self._snap_overlay.show_guides(area, vlines, hlines)
        return QPoint(snap_x, snap_y)

    def show_resize_guides(self, fence):
        """拖动边框缩放期间，对齐到其他分组框或屏幕边缘时持续显示参考线。"""
        area, others = self._collect_snap_targets(fence)
        vlines, hlines = self._compute_aligned_lines(fence.geometry(), area, others, tol=2)
        self._snap_hide_timer.stop()
        self._snap_overlay.show_guides(area, vlines, hlines)

    def hide_snap_guides(self):
        self._snap_hide_timer.stop()
        self._snap_overlay.clear_guides()

    @staticmethod
    def _compute_aligned_lines(rect: QRect, area: QRect, others, tol=1):
        vlines, hlines = [], []
        seen_x, seen_y = set(), set()
        r_left, r_right, r_cx = rect.left(), rect.right() + 1, rect.center().x()
        r_top, r_bot, r_cy = rect.top(), rect.bottom() + 1, rect.center().y()

        # 屏幕安全边距与中轴
        for sx in (area.left() + GAP, area.right() + 1 - GAP, area.center().x()):
            if any(abs(ex - sx) <= tol for ex in (r_left, r_right, r_cx)):
                if sx not in seen_x:
                    seen_x.add(sx)
                    vlines.append((sx, area.top(), area.bottom()))
        for sy in (area.top() + GAP, area.bottom() + 1 - GAP, area.center().y()):
            if any(abs(ey - sy) <= tol for ey in (r_top, r_bot, r_cy)):
                if sy not in seen_y:
                    seen_y.add(sy)
                    hlines.append((sy, area.left(), area.right()))

        # 与其他分组框的左/右/顶/底/中心/紧贴/等距对齐
        for o in others:
            o_left, o_right, o_cx = o.left(), o.right() + 1, o.center().x()
            o_top, o_bot, o_cy = o.top(), o.bottom() + 1, o.center().y()

            y1, y2 = min(r_top, o_top) - 12, max(r_bot, o_bot) + 12
            for gx, my_edge in (
                (o_left, r_left),
                (o_right, r_right),
                (o_cx, r_cx),
                (o_left, r_right),
                (o_right, r_left),
                (o_right + GAP, r_left),
                (o_left - GAP, r_right),
            ):
                if abs(my_edge - gx) <= tol and gx not in seen_x:
                    seen_x.add(gx)
                    vlines.append((gx, y1, y2))

            x1, x2 = min(r_left, o_left) - 12, max(r_right, o_right) + 12
            for gy, my_edge in (
                (o_top, r_top),
                (o_bot, r_bot),
                (o_cy, r_cy),
                (o_top, r_bot),
                (o_bot, r_top),
                (o_bot + GAP, r_top),
                (o_top - GAP, r_bot),
            ):
                if abs(my_edge - gy) <= tol and gy not in seen_y:
                    seen_y.add(gy)
                    hlines.append((gy, x1, x2))

        return vlines, hlines

    def _watchdog_tick(self):
        host = winutil.desktop_host()
        if host and host != self._last_host:
            self._last_host = host
            if self.config.get("hide_desktop_icons") or self.desktop_hidden:
                winutil.set_desktop_icons_visible(False)
            self.sync_zorder(force=True)
            return
        if not self.desktop_hidden:
            self.sync_zorder(force=False)

    # ---------------------------------------------------------- 双击桌面快速隐藏/显示
    def _on_desktop_double_click(self):
        if self.double_click_hide:
            self.toggle_desktop_hidden()

    def toggle_desktop_hidden(self):
        self.set_desktop_hidden(not self.desktop_hidden)

    def set_desktop_hidden(self, hidden):
        hidden = bool(hidden)
        if hidden == self.desktop_hidden:
            return
        self.desktop_hidden = hidden
        if hidden:
            for f in self.fences.values():
                f.hide()
            for w in self.free_icons.values():
                w.hide()
            winutil.set_desktop_icons_visible(False)
        else:
            winutil.set_desktop_icons_visible(not self.config.get("hide_desktop_icons"))
            for f in self.fences.values():
                f.show()
            for w in self.free_icons.values():
                w.show()
            QTimer.singleShot(20, lambda: self.sync_zorder(force=True))
        self.state_changed.emit()

    # ---------------------------------------------------------- 扫描与分类
    def scan(self):
        paths = []
        for d in self.dirs:
            try:
                with os.scandir(d) as it:
                    for e in it:
                        if self.classifier.is_ignored(e.name) or winutil.is_hidden(e):
                            continue
                        paths.append(e.path)
            except OSError:
                continue
        return paths

    def _valid_group(self, g):
        return bool(g) and (g in self.custom_groups or g in BUILTIN_GROUPS)

    def refresh(self):
        for d in self.dirs:
            if os.path.isdir(d) and d not in self.watcher.directories():
                self.watcher.addPath(d)

        scanned = self.scan()
        scanned_set = set(scanned)
        for p in [p for p in self.pinned if p not in scanned_set and not os.path.exists(p)]:
            del self.pinned[p]

        groups = {}
        pinned_paths = []
        for p in scanned:
            if p in self.pinned:
                pinned_paths.append(p)
                continue
            g = self.overrides.get(p)
            if not self._valid_group(g):
                g = self.classifier.classify(p)
            groups.setdefault(g, []).append(p)
        for g in self.custom_groups:
            groups.setdefault(g, [])
        for g in groups:
            groups[g].sort(key=lambda p: (not os.path.isdir(p), display_name(p).casefold()))

        for p in [p for p in self.overrides if not os.path.exists(p)]:
            del self.overrides[p]

        for g in [g for g in self.fences if g not in groups]:
            f = self.fences.pop(g)
            if not f.borderless:
                self.config["fences"][g] = f.state()
            f.close()
            f.deleteLater()

        for g in self.ordered(groups):
            f = self.fences.get(g)
            is_new = f is None
            if is_new:
                f = FenceWindow(self, g, borderless=(g == GROUP_SOFTWARE))
                self.fences[g] = f
            f.set_items(groups[g], self.icon_for)
            if is_new:
                self._place(f)
                if not self.desktop_hidden:
                    f.show()

        # 同步拖出到桌面自由放置的独立图标
        pinned_set = set(pinned_paths)
        for p in [p for p in self.free_icons if p not in pinned_set]:
            w = self.free_icons.pop(p)
            w.close()
            w.deleteLater()
        for p in pinned_paths:
            w = self.free_icons.get(p)
            pos = self.pinned[p]
            if w is None:
                w = FreeIconWindow(self, p)
                self.free_icons[p] = w
                w.move(int(pos["x"]), int(pos["y"]))
                if not self.desktop_hidden:
                    w.show()
            else:
                w.refresh_appearance()
                if w.x() != int(pos["x"]) or w.y() != int(pos["y"]):
                    w.move(int(pos["x"]), int(pos["y"]))

        self.items = {p: g for g, ps in groups.items() for p in ps}
        for p in pinned_paths:
            self.items[p] = GROUP_PINNED
        if self.search_win and self.search_win.isVisible():
            self.search_win.refresh()
        self.state_changed.emit()
        self.schedule_save()

    def ordered(self, groups):
        order = self.classifier.group_order()
        known = [g for g in order if g in groups]
        custom = [g for g in self.custom_groups if g in groups and g not in known]
        rest = sorted(g for g in groups if g not in known and g not in custom)
        return known + custom + rest

    def group_names(self):
        all_groups = set(BUILTIN_GROUPS) | set(self.custom_groups) | set(self.fences.keys())
        return self.ordered(all_groups)

    def icon_for(self, path):
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            mtime = 0
        key = (path, mtime)
        icon = self._icon_cache.get(key)
        if icon is None:
            icon = self.icon_provider.icon(QFileInfo(path))
            self._icon_cache[key] = icon
        return icon

    # ---------------------------------------------------------- 布局
    def _on_screen(self, rect):
        return any(s.availableGeometry().intersects(rect) for s in QGuiApplication.screens())

    def _place(self, fence):
        if fence.borderless:
            fence.layout_borderless()
            return
        st = self.config["fences"].get(fence.group)
        if st and self._on_screen(QRect(st["x"], st["y"], st["w"], st["h"])):
            fence.apply_state(st)
        else:
            occupied = [f.geometry() for f in self.fences.values() if f is not fence and f.isVisible()]
            h = self._preferred_height(fence)
            rect = self._free_slot(occupied, h=h)
            fence.setGeometry(rect)
            fence.expanded_h = rect.height()

    def _preferred_height(self, fence):
        n = len(fence._paths or [])
        if fence.view_mode == "list":
            rows = max(4, min(10, n))
            return 44 + rows * 30 + (62 if fence.filter_open else 0)
        cell_h = max(84, fence.list.gridSize().height())
        rows = max(2, min(4, (n + 2) // 3))
        return 42 + rows * cell_h + (62 if fence.filter_open else 0)

    def _free_slot(self, occupied, w=DEFAULT_W, h=DEFAULT_H):
        """从屏幕右上角开始，按列自上而下寻找不重叠位置（左侧留给无框软件区）。"""
        area = QGuiApplication.primaryScreen().availableGeometry()
        cols = max(1, (area.width() - GAP) // (w + GAP))
        for c in range(cols):
            x = area.right() - GAP - w - c * (w + GAP)
            y = area.top() + GAP
            while y + h <= area.bottom() - GAP:
                rect = QRect(x, y, w, h)
                hit = next((o for o in occupied if rect.adjusted(-4, -4, 4, 4).intersects(o)), None)
                if hit is None:
                    return rect
                y = hit.bottom() + GAP
        n = len(occupied)
        return QRect(area.right() - GAP - w - 24 * n, area.top() + GAP + 24 * n, w, h)

    def reset_layout(self):
        self.config["fences"] = {}
        occupied = []
        for g in self.ordered(self.fences):
            f = self.fences[g]
            if f.borderless:
                f.layout_borderless()
                occupied.append(f.geometry())
                continue
            f.set_collapsed(False)
            rect = self._free_slot(occupied, h=self._preferred_height(f))
            f.setGeometry(rect)
            f.expanded_h = rect.height()
            occupied.append(rect)
        if not self.desktop_hidden:
            QTimer.singleShot(20, lambda: self.sync_zorder(force=True))
        self.schedule_save()

    def collapse_all(self, collapsed):
        for f in self.fences.values():
            f.set_collapsed(collapsed)

    def show_all(self):
        if self.desktop_hidden:
            self.set_desktop_hidden(False)
            return
        for f in self.fences.values():
            f.showNormal()
        for w in self.free_icons.values():
            w.showNormal()
        QTimer.singleShot(20, lambda: self.sync_zorder(force=True))

    # ---------------------------------------------------------- 分组操作与桌面自由放置
    def pin_to_desktop(self, paths, global_pos=None):
        """把分组框里的文件/图标移出到桌面空白处自由放置。"""
        s = self.icon_size
        cw, ch = max(92, s + 52), s + 48
        screen = (QGuiApplication.screenAt(global_pos) if global_pos is not None else None) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        if global_pos is None:
            bx = area.center().x() - cw // 2
            by = area.center().y() - ch // 2
        else:
            bx = global_pos.x() - cw // 2
            by = global_pos.y() - ch // 2

        for i, p in enumerate(paths):
            if not p or not os.path.exists(p):
                continue
            self.overrides.pop(p, None)
            x = max(area.left() + 6, min(area.right() - cw - 6, bx + i * (cw + 6)))
            y = max(area.top() + 6, min(area.bottom() - ch - 6, by))
            self.pinned[p] = {"x": int(x), "y": int(y)}
        self.refresh()
        QTimer.singleShot(30, lambda: self.sync_zorder(force=True))

    def assign_group(self, paths, group):
        if group == GROUP_PINNED:
            self.pin_to_desktop(paths)
            return
        for p in paths:
            self.pinned.pop(p, None)
            if group is None:
                self.overrides.pop(p, None)
            else:
                self.overrides[p] = group
        self.refresh()

    def create_custom_group(self, name):
        name = (name or "").strip()
        if not name:
            return False, "分组名不能为空。"
        if name in BUILTIN_GROUPS:
            return False, f"“{name}”是内置分组名称，请换一个名字。"
        if name in self.custom_groups:
            return False, f"分组“{name}”已存在。"
        self.custom_groups.append(name)
        self.refresh()
        return True, ""

    def new_group_dialog(self, paths=None):
        name, ok = QInputDialog.getText(None, "新建分组", "分组名称：")
        if not ok or not (name or "").strip():
            return
        ok, err = self.create_custom_group(name)
        if not ok:
            QMessageBox.warning(None, APP_TITLE, err)
            return
        if paths:
            self.assign_group(paths, name.strip())

    def delete_group(self, group):
        if group not in self.custom_groups:
            return
        self.custom_groups.remove(group)
        for p in [p for p, g in self.overrides.items() if g == group]:
            del self.overrides[p]
        self.config["fences"].pop(group, None)
        self.refresh()
        self.config["fences"].pop(group, None)

    # ---------------------------------------------------------- 设置
    def save_rules(self, rules):
        save_json(RULES_FILE, rules)
        self.classifier.set_rules(rules)
        self.refresh()

    def reload_rules(self):
        self.classifier.set_rules(load_rules())
        self.refresh()

    def set_icon_size(self, s):
        self.config["icon_size"] = int(s)
        for f in self.fences.values():
            f.set_icon_size(int(s))
        for w in self.free_icons.values():
            w.refresh_appearance()
        self.schedule_save()
        self.state_changed.emit()

    def set_opacity(self, v):
        self.config["opacity"] = max(30, min(255, int(v)))
        for f in self.fences.values():
            f.update()
        self.schedule_save()
        self.state_changed.emit()

    def set_hide_desktop_icons(self, hide):
        self.config["hide_desktop_icons"] = bool(hide)
        if not self.desktop_hidden:
            winutil.set_desktop_icons_visible(not hide)
        self.schedule_save()
        self.state_changed.emit()

    def set_double_click_hide(self, enabled):
        self.config["double_click_hide"] = bool(enabled)
        self.schedule_save()
        self.state_changed.emit()

    # ---------------------------------------------------------- 搜索与设置窗口
    def show_search(self):
        if self.search_win is None:
            from search import SearchWindow
            self.search_win = SearchWindow(self)
        self.search_win.show_search()

    def show_settings(self):
        if self.settings_win is None:
            from settings import SettingsWindow
            self.settings_win = SettingsWindow(self)
        self.settings_win.show_settings()
