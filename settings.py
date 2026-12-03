"""苹果 macOS Sequoia 系统设置风格的图形化设置窗口。"""
import copy
import os
import subprocess

from PyQt6.QtCore import QEasingCurve, QPointF, QRectF, QSize, Qt, QVariantAnimation, pyqtSignal
from PyQt6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PyQt6.QtWidgets import (QAbstractButton, QAbstractItemView, QComboBox, QFrame,
                             QGraphicsDropShadowEffect, QHBoxLayout, QHeaderView, QLabel,
                             QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
                             QScrollArea, QSlider, QStackedWidget, QTableWidget, QTableWidgetItem,
                             QVBoxLayout, QWidget)

import winutil
from classifier import BUILTIN_GROUPS, DEFAULT_RULES, GROUP_SOFTWARE, display_name
from config import APP_NAME, APP_TITLE, RULES_FILE
from icons import create_sidebar_badge, render_app_icon
from manager import GROUP_PINNED

ICON_SIZE_OPTIONS = [("小", 32), ("中", 40), ("大", 48), ("特大", 64)]


def _group_label(g):
    return "软件（左侧自动补位）" if g == GROUP_SOFTWARE else g


# ---------------------------------------------------------------- Apple 风格自定义控件
class AppleSwitch(QAbstractButton):
    """macOS / iOS 风格胶囊开关，带平滑滑动动画。"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setFixedSize(42, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pos = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(150)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim)
        self.toggled.connect(self._start_anim)

    def _on_anim(self, val):
        self._pos = float(val)
        self.update()

    def _start_anim(self, checked):
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def setCheckedSilent(self, checked):
        was = self.blockSignals(True)
        self.setChecked(bool(checked))
        self._pos = 1.0 if checked else 0.0
        self.blockSignals(was)
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = float(self.width()), float(self.height())
        t = self._pos

        # 轨道颜色插值：#D6D6DC -> #34C759 (Apple Green)
        r = int(214 + (52 - 214) * t)
        g = int(214 + (199 - 214) * t)
        b = int(220 + (89 - 220) * t)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(r, g, b))
        p.drawRoundedRect(QRectF(0, 0, w, h), h / 2, h / 2)

        # 白色滑块与柔和投影
        d = h - 4.0
        x = 2.0 + t * (w - d - 4.0)
        p.setBrush(QColor(0, 0, 0, 30))
        p.drawEllipse(QRectF(x, 2.8, d, d))
        p.setBrush(QColor("#FFFFFF"))
        p.setPen(QPen(QColor(0, 0, 0, 14), 0.6))
        p.drawEllipse(QRectF(x, 2.0, d, d))


class AppleSegmented(QFrame):
    """macOS 分段控制器。"""
    changed = pyqtSignal(object)

    def __init__(self, options, parent=None):
        super().__init__(parent)
        self._values = []
        self._buttons = []
        self.setObjectName("AppleSegmented")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(2)
        for label, val in options:
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setProperty("seg", True)
            btn.clicked.connect(lambda _=False, v=val: self._select(v, emit=True))
            lay.addWidget(btn)
            self._buttons.append(btn)
            self._values.append(val)

    def _select(self, value, emit=False):
        for btn, val in zip(self._buttons, self._values):
            btn.setChecked(val == value)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if emit:
            self.changed.emit(value)

    def setValue(self, value):
        self._select(value, emit=False)


class TrafficLights(QWidget):
    """macOS 左上角红/黄/绿三色窗口控制点。"""
    def __init__(self, on_close, on_minimize, parent=None):
        super().__init__(parent)
        self._on_close = on_close
        self._on_minimize = on_minimize
        self._hovered = False
        self.setFixedSize(62, 20)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def _circles(self):
        return [
            (QRectF(4, 4, 12, 12), QColor("#FF5F57"), QColor("#E0443E"), "close"),
            (QRectF(24, 4, 12, 12), QColor("#FEBC2E"), QColor("#D89E24"), "min"),
            (QRectF(44, 4, 12, 12), QColor("#28C840"), QColor("#1AAB29"), "none"),
        ]

    def enterEvent(self, e):
        self._hovered = True
        self.update()

    def leaveEvent(self, e):
        self._hovered = False
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        pt = e.position()
        for rect, _, _, act in self._circles():
            if rect.adjusted(-2, -2, 2, 2).contains(pt):
                if act == "close":
                    self._on_close()
                elif act == "min":
                    self._on_minimize()
                break

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for rect, fill, stroke, act in self._circles():
            p.setPen(QPen(stroke, 0.8))
            p.setBrush(fill)
            p.drawEllipse(rect)
            if self._hovered:
                p.setPen(QPen(QColor(0, 0, 0, 145), 1.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                cx, cy = rect.center().x(), rect.center().y()
                if act == "close":
                    p.drawLine(QPointF(cx - 2.6, cy - 2.6), QPointF(cx + 2.6, cy + 2.6))
                    p.drawLine(QPointF(cx + 2.6, cy - 2.6), QPointF(cx - 2.6, cy + 2.6))
                elif act == "min":
                    p.drawLine(QPointF(cx - 3.0, cy), QPointF(cx + 3.0, cy))


class SettingsCard(QFrame):
    """macOS 分组圆角白底卡片（内部行之间用 1px 浅灰细线分隔）。"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("AppleCard")
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(0)
        self._rows = 0

    def add_row(self, title: str, control: QWidget, subtitle: str = ""):
        if self._rows > 0:
            sep = QFrame()
            sep.setObjectName("CardDivider")
            sep.setFixedHeight(1)
            self._lay.addWidget(sep)
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(16, 12, 16, 12)
        rl.setSpacing(14)

        txt = QVBoxLayout()
        txt.setContentsMargins(0, 0, 0, 0)
        txt.setSpacing(2)
        lbl = QLabel(title)
        lbl.setObjectName("RowTitle")
        txt.addWidget(lbl)
        if subtitle:
            sub = QLabel(subtitle)
            sub.setObjectName("RowSub")
            sub.setWordWrap(True)
            txt.addWidget(sub)
        rl.addLayout(txt, 1)
        rl.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
        self._lay.addWidget(row)
        self._rows += 1
        return row

    def add_custom(self, widget: QWidget, margins=(16, 12, 16, 12)):
        if self._rows > 0:
            sep = QFrame()
            sep.setObjectName("CardDivider")
            sep.setFixedHeight(1)
            self._lay.addWidget(sep)
        wrap = QWidget()
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(*margins)
        wl.addWidget(widget)
        self._lay.addWidget(wrap)
        self._rows += 1


def _section_label(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName("SectionHeader")
    return lbl


def _page_header(title: str, subtitle: str) -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 4)
    lay.setSpacing(3)
    t = QLabel(title)
    t.setObjectName("PageTitle")
    s = QLabel(subtitle)
    s.setObjectName("PageSub")
    lay.addWidget(t)
    lay.addWidget(s)
    return w


APPLE_QSS = """
* {
    font-family: "SF Pro Text", "PingFang SC", "Microsoft YaHei UI", "Segoe UI", sans-serif;
    color: #1D1D1F;
}
QFrame#WindowShell {
    background-color: #F5F5F7;
    border-radius: 13px;
    border: 1px solid rgba(0, 0, 0, 34);
}
QFrame#Sidebar {
    background-color: #ECEEF2;
    border-top-left-radius: 12px;
    border-bottom-left-radius: 12px;
    border-right: 1px solid #DFDFE4;
}
QLabel#AppBrand {
    font-size: 14px;
    font-weight: 600;
    color: #1D1D1F;
}
QLabel#AppSub {
    font-size: 11px;
    color: #86868B;
}
QListWidget#SidebarNav {
    background: transparent;
    border: none;
    outline: none;
    font-size: 13px;
}
QListWidget#SidebarNav::item {
    padding: 7px 10px;
    margin: 2px 0px;
    border-radius: 7px;
    color: #1D1D1F;
}
QListWidget#SidebarNav::item:hover {
    background: rgba(0, 0, 0, 14);
}
QListWidget#SidebarNav::item:selected {
    background: #007AFF;
    color: #FFFFFF;
    font-weight: 600;
}
QLabel#PageTitle {
    font-size: 21px;
    font-weight: 600;
    color: #1D1D1F;
}
QLabel#PageSub {
    font-size: 12px;
    color: #86868B;
}
QLabel#SectionHeader {
    font-size: 12px;
    font-weight: 600;
    color: #6E6E73;
    padding-left: 6px;
    margin-top: 6px;
}
QFrame#AppleCard {
    background-color: #FFFFFF;
    border: 1px solid #E5E5EA;
    border-radius: 10px;
}
QFrame#CardDivider {
    background-color: #EFEFF4;
    margin-left: 16px;
    margin-right: 16px;
}
QLabel#RowTitle {
    font-size: 13px;
    color: #1D1D1F;
}
QLabel#RowSub {
    font-size: 11.5px;
    color: #86868B;
}
QFrame#AppleSegmented {
    background-color: #E5E5EA;
    border-radius: 8px;
}
QPushButton[seg="true"] {
    background: transparent;
    border: none;
    border-radius: 6px;
    padding: 4px 13px;
    font-size: 12.5px;
    color: #3A3A3C;
}
QPushButton[seg="true"]:checked {
    background: #FFFFFF;
    color: #1D1D1F;
    font-weight: 600;
    border: 1px solid rgba(0, 0, 0, 18);
}
QPushButton {
    background-color: #FFFFFF;
    border: 1px solid #D2D2D7;
    border-radius: 7px;
    padding: 6px 14px;
    font-size: 12.5px;
    color: #1D1D1F;
}
QPushButton:hover {
    background-color: #F2F2F7;
    border-color: #C7C7CC;
}
QPushButton:pressed {
    background-color: #E5E5EA;
}
QPushButton#ApplePrimary {
    background-color: #007AFF;
    border: 1px solid #0071EB;
    color: #FFFFFF;
    font-weight: 600;
}
QPushButton#ApplePrimary:hover {
    background-color: #006CE0;
}
QPushButton#AppleDanger {
    color: #FF3B30;
    border-color: #F5C2C0;
    background-color: #FFFFFF;
}
QPushButton#AppleDanger:hover {
    background-color: #FFF2F2;
    border-color: #FF3B30;
}
QLineEdit {
    background-color: #F2F2F7;
    border: 1px solid #E5E5EA;
    border-radius: 7px;
    padding: 6px 10px;
    font-size: 12.5px;
    color: #1D1D1F;
}
QLineEdit:focus {
    background-color: #FFFFFF;
    border: 1.5px solid #007AFF;
}
QComboBox {
    background-color: #F7F7FA;
    border: 1px solid #D2D2D7;
    border-radius: 7px;
    padding: 4px 10px;
    font-size: 12.5px;
    color: #1D1D1F;
}
QComboBox:hover {
    background-color: #FFFFFF;
    border-color: #AEAEB2;
}
QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 22px;
    border: none;
}
QComboBox QAbstractItemView {
    background: #FFFFFF;
    border: 1px solid #D2D2D7;
    border-radius: 8px;
    padding: 4px;
    selection-background-color: #007AFF;
    selection-color: #FFFFFF;
    outline: none;
}
QSlider::groove:horizontal {
    height: 4px;
    background: #D1D1D6;
    border-radius: 2px;
}
QSlider::sub-page:horizontal {
    background: #007AFF;
    border-radius: 2px;
}
QSlider::handle:horizontal {
    background: #FFFFFF;
    border: 1px solid #C7C7CC;
    width: 17px;
    height: 17px;
    margin: -7px 0;
    border-radius: 9px;
}
QSlider::handle:horizontal:hover {
    border-color: #007AFF;
}
QListWidget#AppleList {
    background: transparent;
    border: none;
    outline: none;
    font-size: 12.5px;
}
QListWidget#AppleList::item {
    padding: 6px 10px;
    border-radius: 6px;
}
QListWidget#AppleList::item:hover {
    background: #F2F2F7;
}
QListWidget#AppleList::item:selected {
    background: #E8F2FF;
    color: #007AFF;
    font-weight: 600;
}
QTableWidget#AppleTable {
    background: transparent;
    border: none;
    gridline-color: #F2F2F7;
    outline: none;
    font-size: 12.5px;
}
QTableWidget#AppleTable::item {
    padding: 2px 6px;
}
QTableWidget#AppleTable::item:selected {
    background: #F2F7FF;
    color: #1D1D1F;
}
QHeaderView::section {
    background: #FAFAFC;
    color: #86868B;
    font-size: 11.5px;
    font-weight: 600;
    padding: 6px 8px;
    border: none;
    border-bottom: 1px solid #EFEFF4;
}
QScrollArea {
    background: transparent;
    border: none;
}
QScrollBar:vertical {
    background: transparent;
    width: 6px;
    margin: 2px 0;
}
QScrollBar::handle:vertical {
    background: rgba(0, 0, 0, 48);
    border-radius: 3px;
    min-height: 24px;
}
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
"""


# ---------------------------------------------------------------- 设置主窗口
class SettingsWindow(QWidget):
    def __init__(self, manager):
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.manager = manager
        self._syncing = False
        self._drag_offset = None

        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle(f"{APP_TITLE} - 设置")
        self.resize(860, 610)
        self.setMinimumSize(780, 540)
        self.setStyleSheet(APPLE_QSS)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)

        self.shell = QFrame()
        self.shell.setObjectName("WindowShell")
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(28)
        shadow.setOffset(0, 6)
        shadow.setColor(QColor(0, 0, 0, 60))
        self.shell.setGraphicsEffect(shadow)
        outer.addWidget(self.shell)

        shell_lay = QHBoxLayout(self.shell)
        shell_lay.setContentsMargins(0, 0, 0, 0)
        shell_lay.setSpacing(0)

        # ---- 左侧 macOS 侧边栏
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(214)
        sb_lay = QVBoxLayout(sidebar)
        sb_lay.setContentsMargins(14, 14, 14, 14)
        sb_lay.setSpacing(12)

        self.lights = TrafficLights(self.hide, self.showMinimized)
        sb_lay.addWidget(self.lights, 0, Qt.AlignmentFlag.AlignLeft)

        # 应用标识头
        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(2, 4, 2, 4)
        brand_row.setSpacing(10)
        icon_lbl = QLabel()
        icon_lbl.setPixmap(render_app_icon(34))
        icon_lbl.setFixedSize(34, 34)
        b_txt = QVBoxLayout()
        b_txt.setSpacing(0)
        lbl_name = QLabel(APP_TITLE)
        lbl_name.setObjectName("AppBrand")
        lbl_sub = QLabel("DeskFence")
        lbl_sub.setObjectName("AppSub")
        b_txt.addWidget(lbl_name)
        b_txt.addWidget(lbl_sub)
        brand_row.addWidget(icon_lbl)
        brand_row.addLayout(b_txt, 1)
        sb_lay.addLayout(brand_row)

        # 导航菜单
        self.nav = QListWidget()
        self.nav.setObjectName("SidebarNav")
        self.nav.setIconSize(QSize(22, 22))
        nav_items = [
            ("通用", create_sidebar_badge("gear", "#3B9CFF", "#007AFF")),
            ("外观与布局", create_sidebar_badge("appearance", "#7C7AFF", "#5856D6")),
            ("分组管理", create_sidebar_badge("groups", "#FFB340", "#FF9500")),
            ("自动规则", create_sidebar_badge("sparkles", "#CC73F8", "#AF52DE")),
        ]
        for text, ic in nav_items:
            it = QListWidgetItem(ic, text)
            it.setSizeHint(QSize(180, 36))
            self.nav.addItem(it)
        self.nav.currentRowChanged.connect(self._on_nav_changed)
        sb_lay.addWidget(self.nav, 1)

        sb_tip = QLabel("Ctrl+Alt+F 全局搜索")
        sb_tip.setObjectName("AppSub")
        sb_tip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sb_lay.addWidget(sb_tip)

        # ---- 右侧内容区
        content_wrap = QWidget()
        cw_lay = QVBoxLayout(content_wrap)
        cw_lay.setContentsMargins(26, 22, 26, 18)
        cw_lay.setSpacing(0)

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_general_page())
        self.stack.addWidget(self._build_appearance_page())
        self.stack.addWidget(self._build_groups_page())
        self.stack.addWidget(self._build_rules_page())
        cw_lay.addWidget(self.stack, 1)

        shell_lay.addWidget(sidebar)
        shell_lay.addWidget(content_wrap, 1)

        self.nav.setCurrentRow(0)
        self.manager.state_changed.connect(self._on_manager_changed)

    # ---------------------------------------------------------- 窗口拖动
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and e.position().y() <= 68:
            self._drag_offset = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag_offset is not None and e.buttons() & Qt.MouseButton.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag_offset)

    def mouseReleaseEvent(self, e):
        self._drag_offset = None

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.hide()
        else:
            super().keyPressEvent(e)

    def _on_nav_changed(self, row):
        if row >= 0:
            self.stack.setCurrentIndex(row)

    # ---------------------------------------------------------- Page 0: 通用
    def _build_general_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        lay.addWidget(_page_header("通用", "控制启动方式、原生图标隐藏与桌面快捷交互"))

        lay.addWidget(_section_label("启动与系统"))
        card_sys = SettingsCard()
        self.sw_autostart = AppleSwitch()
        self.sw_autostart.toggled.connect(self._on_autostart_toggled)
        card_sys.add_row("开机自启动", self.sw_autostart, "登录 Windows 时自动在后台启动桌面管理器")

        self.sw_hide_native = AppleSwitch()
        self.sw_hide_native.toggled.connect(self._on_hide_native_toggled)
        card_sys.add_row(
            "隐藏系统原生桌面图标",
            self.sw_hide_native,
            "仅显示左侧软件区与右侧分组框；退出程序时自动恢复，文件位置不变",
        )
        lay.addWidget(card_sys)

        lay.addWidget(_section_label("桌面交互"))
        card_inter = SettingsCard()
        self.sw_dbl_hide = AppleSwitch()
        self.sw_dbl_hide.toggled.connect(self._on_dbl_hide_toggled)
        card_inter.add_row(
            "双击桌面空白处隐藏 / 显示",
            self.sw_dbl_hide,
            "在壁纸空白处双击鼠标左键，一键隐藏所有图标与分组框，再双击恢复",
        )
        self.btn_toggle_hide = QPushButton("立即隐藏桌面")
        self.btn_toggle_hide.clicked.connect(self.manager.toggle_desktop_hidden)
        card_inter.add_row("当前桌面显示状态", self.btn_toggle_hide, "也可通过系统托盘右键随时切换")
        lay.addWidget(card_inter)

        lay.addStretch(1)
        return page

    # ---------------------------------------------------------- Page 1: 外观与布局
    def _build_appearance_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        lay.addWidget(_page_header("外观与布局", "调整桌面图标尺寸、分组框背景毛玻璃深浅与排布"))

        lay.addWidget(_section_label("视觉样式"))
        card_ui = SettingsCard()
        self.seg_icon_size = AppleSegmented(ICON_SIZE_OPTIONS)
        self.seg_icon_size.changed.connect(self._on_icon_size_changed)
        card_ui.add_row("图标尺寸", self.seg_icon_size, "同时作用于左侧软件区与右侧图标视图")

        op_box = QWidget()
        op_l = QHBoxLayout(op_box)
        op_l.setContentsMargins(0, 0, 0, 0)
        op_l.setSpacing(10)
        self.sld_opacity = QSlider(Qt.Orientation.Horizontal)
        self.sld_opacity.setRange(30, 245)
        self.sld_opacity.setFixedWidth(180)
        self.sld_opacity.valueChanged.connect(self._on_opacity_changed)
        self.lbl_opacity = QLabel("59%")
        self.lbl_opacity.setFixedWidth(38)
        self.lbl_opacity.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.lbl_opacity.setStyleSheet("color: #6E6E73; font-weight: 600;")
        op_l.addWidget(self.sld_opacity)
        op_l.addWidget(self.lbl_opacity)
        card_ui.add_row("分组框背景不透明度", op_box, "向右拖动颜色更深、文字对比度更高")
        lay.addWidget(card_ui)

        lay.addWidget(_section_label("窗口布局操作"))
        card_act = SettingsCard()
        b_reset = QPushButton("重置布局")
        b_reset.clicked.connect(self.manager.reset_layout)
        card_act.add_row("恢复默认位置与尺寸", b_reset, "重新整齐排布左侧软件区与右侧所有分组框")

        fold_box = QWidget()
        fl = QHBoxLayout(fold_box)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(8)
        b_exp = QPushButton("全部展开")
        b_exp.clicked.connect(lambda: self.manager.collapse_all(False))
        b_col = QPushButton("全部折叠")
        b_col.clicked.connect(lambda: self.manager.collapse_all(True))
        fl.addWidget(b_exp)
        fl.addWidget(b_col)
        card_act.add_row("分组框折叠状态", fold_box, "也可双击单个分组框标题栏单独折叠")
        lay.addWidget(card_act)

        lay.addStretch(1)
        return page

    # ---------------------------------------------------------- Page 2: 分组管理
    def _build_groups_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        lay.addWidget(_page_header("分组管理", "自定义分组名称，或自由修改任意桌面软件与文件的所属分组"))

        # 上方：自定义分组卡片
        grp_card = SettingsCard()
        grp_inner = QWidget()
        gi_lay = QVBoxLayout(grp_inner)
        gi_lay.setContentsMargins(0, 0, 0, 0)
        gi_lay.setSpacing(8)

        add_row = QHBoxLayout()
        add_row.setSpacing(8)
        self.edt_new_group = QLineEdit()
        self.edt_new_group.setPlaceholderText("输入新分组名称（如：常用工具、课程资料）...")
        self.edt_new_group.returnPressed.connect(self._on_add_group)
        btn_add = QPushButton("新建分组")
        btn_add.setObjectName("ApplePrimary")
        btn_add.clicked.connect(self._on_add_group)
        btn_del = QPushButton("删除选中")
        btn_del.setObjectName("AppleDanger")
        btn_del.clicked.connect(self._on_del_group)
        add_row.addWidget(self.edt_new_group, 1)
        add_row.addWidget(btn_add)
        add_row.addWidget(btn_del)
        gi_lay.addLayout(add_row)

        self.lst_groups = QListWidget()
        self.lst_groups.setObjectName("AppleList")
        self.lst_groups.setFlow(QListWidget.Flow.LeftToRight)
        self.lst_groups.setWrapping(True)
        self.lst_groups.setFixedHeight(64)
        gi_lay.addWidget(self.lst_groups)
        grp_card.add_custom(grp_inner, margins=(14, 12, 14, 10))
        lay.addWidget(grp_card)

        # 下方：桌面项目归属卡片
        item_card = SettingsCard()
        item_inner = QWidget()
        ii_lay = QVBoxLayout(item_inner)
        ii_lay.setContentsMargins(0, 0, 0, 0)
        ii_lay.setSpacing(8)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.edt_item_filter = QLineEdit()
        self.edt_item_filter.setPlaceholderText("搜索桌面软件、文件夹或文件名...")
        self.edt_item_filter.setClearButtonEnabled(True)
        self.edt_item_filter.textChanged.connect(self._refresh_items_table)
        btn_auto = QPushButton("全部恢复自动分类")
        btn_auto.clicked.connect(self._on_clear_overrides)
        bar.addWidget(self.edt_item_filter, 1)
        bar.addWidget(btn_auto)
        ii_lay.addLayout(bar)

        self.tbl_items = QTableWidget(0, 3)
        self.tbl_items.setObjectName("AppleTable")
        self.tbl_items.setHorizontalHeaderLabels(["桌面项目", "方式", "所属分组"])
        self.tbl_items.verticalHeader().setVisible(False)
        self.tbl_items.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl_items.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl_items.setShowGrid(False)
        self.tbl_items.setIconSize(QSize(20, 20))
        hdr = self.tbl_items.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.tbl_items.setColumnWidth(2, 178)
        ii_lay.addWidget(self.tbl_items, 1)

        item_card.add_custom(item_inner, margins=(14, 12, 14, 12))
        lay.addWidget(item_card, 1)
        return page

    # ---------------------------------------------------------- Page 3: 自动规则
    def _build_rules_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        lay.addWidget(_page_header("自动规则", "配置“AI 软件”识别关键词与需要忽略的系统隐藏文件"))

        row = QHBoxLayout()
        row.setSpacing(12)

        # 左卡：AI 关键词
        ai_card = SettingsCard()
        ai_inner = QWidget()
        ai_l = QVBoxLayout(ai_inner)
        ai_l.setContentsMargins(0, 0, 0, 0)
        ai_l.setSpacing(8)
        t1 = QLabel("AI 软件识别关键词")
        t1.setObjectName("RowTitle")
        t1.setStyleSheet("font-weight: 600;")
        s1 = QLabel("名称或快捷方式路径包含以下词将自动归入“AI 软件”")
        s1.setObjectName("RowSub")
        s1.setWordWrap(True)
        ai_l.addWidget(t1)
        ai_l.addWidget(s1)

        self.lst_ai = QListWidget()
        self.lst_ai.setObjectName("AppleList")
        self.lst_ai.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        ai_l.addWidget(self.lst_ai, 1)

        ai_ctrl = QHBoxLayout()
        ai_ctrl.setSpacing(6)
        self.edt_ai = QLineEdit()
        self.edt_ai.setPlaceholderText("如 cursor / manus...")
        self.edt_ai.returnPressed.connect(lambda: self._add_list_kw(self.edt_ai, self.lst_ai))
        b_ai_add = QPushButton("添加")
        b_ai_add.clicked.connect(lambda: self._add_list_kw(self.edt_ai, self.lst_ai))
        b_ai_del = QPushButton("删除")
        b_ai_del.setObjectName("AppleDanger")
        b_ai_del.clicked.connect(lambda: self._del_list_kw(self.lst_ai))
        ai_ctrl.addWidget(self.edt_ai, 1)
        ai_ctrl.addWidget(b_ai_add)
        ai_ctrl.addWidget(b_ai_del)
        ai_l.addLayout(ai_ctrl)
        ai_card.add_custom(ai_inner, margins=(14, 12, 14, 12))

        # 右卡：忽略文件
        ign_card = SettingsCard()
        ign_inner = QWidget()
        ign_l = QVBoxLayout(ign_inner)
        ign_l.setContentsMargins(0, 0, 0, 0)
        ign_l.setSpacing(8)
        t2 = QLabel("忽略文件名")
        t2.setObjectName("RowTitle")
        t2.setStyleSheet("font-weight: 600;")
        s2 = QLabel("以下文件不会显示在软件区或分组框中")
        s2.setObjectName("RowSub")
        s2.setWordWrap(True)
        ign_l.addWidget(t2)
        ign_l.addWidget(s2)

        self.lst_ign = QListWidget()
        self.lst_ign.setObjectName("AppleList")
        self.lst_ign.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        ign_l.addWidget(self.lst_ign, 1)

        ign_ctrl = QHBoxLayout()
        ign_ctrl.setSpacing(6)
        self.edt_ign = QLineEdit()
        self.edt_ign.setPlaceholderText("如 desktop.ini")
        self.edt_ign.returnPressed.connect(lambda: self._add_list_kw(self.edt_ign, self.lst_ign))
        b_ign_add = QPushButton("添加")
        b_ign_add.clicked.connect(lambda: self._add_list_kw(self.edt_ign, self.lst_ign))
        b_ign_del = QPushButton("删除")
        b_ign_del.setObjectName("AppleDanger")
        b_ign_del.clicked.connect(lambda: self._del_list_kw(self.lst_ign))
        ign_ctrl.addWidget(self.edt_ign, 1)
        ign_ctrl.addWidget(b_ign_add)
        ign_ctrl.addWidget(b_ign_del)
        ign_l.addLayout(ign_ctrl)
        ign_card.add_custom(ign_inner, margins=(14, 12, 14, 12))

        row.addWidget(ai_card, 3)
        row.addWidget(ign_card, 2)
        lay.addLayout(row, 1)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        b_json = QPushButton("编辑 rules.json")
        b_json.clicked.connect(lambda: subprocess.Popen(["notepad.exe", RULES_FILE]))
        b_dir = QPushButton("打开配置目录")
        b_dir.clicked.connect(lambda: os.startfile(os.path.dirname(RULES_FILE)))
        b_def = QPushButton("恢复默认")
        b_def.clicked.connect(self._on_reset_rules)
        b_save = QPushButton("保存并重新分类")
        b_save.setObjectName("ApplePrimary")
        b_save.clicked.connect(self._on_save_rules)
        bar.addWidget(b_json)
        bar.addWidget(b_dir)
        bar.addStretch(1)
        bar.addWidget(b_def)
        bar.addWidget(b_save)
        lay.addLayout(bar)
        return page

    # ---------------------------------------------------------- 显示与数据同步
    def show_settings(self):
        self.sync_all()
        area = QGuiApplication.primaryScreen().availableGeometry()
        self.move(area.center().x() - self.width() // 2, area.center().y() - self.height() // 2)
        self.show()
        self.raise_()
        self.activateWindow()

    def _on_manager_changed(self):
        if self.isVisible() and not self._syncing:
            self.sync_general()
            self._refresh_groups_list()
            self._refresh_items_table()

    def sync_all(self):
        self.sync_general()
        self._refresh_groups_list()
        self._refresh_items_table()
        self._load_rules_ui()

    def sync_general(self):
        self._syncing = True
        try:
            self.sw_autostart.setCheckedSilent(winutil.is_autostart(APP_NAME))
            self.sw_hide_native.setCheckedSilent(bool(self.manager.config.get("hide_desktop_icons")))
            self.sw_dbl_hide.setCheckedSilent(self.manager.double_click_hide)
            self.seg_icon_size.setValue(self.manager.icon_size)

            op = self.manager.opacity
            self.sld_opacity.setValue(op)
            self.lbl_opacity.setText(f"{round(op * 100 / 255)}%")

            self.btn_toggle_hide.setText("恢复显示桌面" if self.manager.desktop_hidden else "立即隐藏桌面")
        finally:
            self._syncing = False

    def _refresh_groups_list(self):
        self.lst_groups.clear()
        counts = {}
        for g in self.manager.items.values():
            counts[g] = counts.get(g, 0) + 1
        for g in self.manager.group_names():
            tag = "" if g in BUILTIN_GROUPS else " · 自定义"
            it = QListWidgetItem(f"{_group_label(g)} ({counts.get(g, 0)}){tag}")
            it.setData(Qt.ItemDataRole.UserRole, g)
            self.lst_groups.addItem(it)

    def _refresh_items_table(self):
        self._syncing = True
        try:
            kw = self.edt_item_filter.text().strip().casefold()
            groups = self.manager.group_names()
            entries = sorted(self.manager.items.items(), key=lambda kv: (kv[1], display_name(kv[0]).casefold()))
            filtered = []
            for p, g in entries:
                name = display_name(p)
                if not kw or kw in name.casefold() or kw in g.casefold():
                    filtered.append((p, name, g))

            self.tbl_items.setRowCount(len(filtered))
            for row, (path, name, group) in enumerate(filtered):
                it_name = QTableWidgetItem(self.manager.icon_for(path), name)
                it_name.setToolTip(path)
                self.tbl_items.setItem(row, 0, it_name)

                is_manual = (path in self.manager.overrides) or (path in self.manager.pinned)
                it_mode = QTableWidgetItem("桌面自由" if path in self.manager.pinned else ("手动" if is_manual else "自动"))
                it_mode.setForeground(QColor("#007AFF" if is_manual else "#86868B"))
                it_mode.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.tbl_items.setItem(row, 1, it_mode)

                cmb = QComboBox()
                for g in groups:
                    cmb.addItem(_group_label(g), g)
                cmb.addItem(GROUP_PINNED, GROUP_PINNED)
                if is_manual:
                    cmb.addItem("↺ 恢复自动分类", None)
                sel = cmb.findData(group)
                if sel >= 0:
                    cmb.setCurrentIndex(sel)
                cmb.currentIndexChanged.connect(lambda _i, p=path, c=cmb: self._on_item_group_changed(p, c))
                self.tbl_items.setCellWidget(row, 2, cmb)
                self.tbl_items.setRowHeight(row, 36)
        finally:
            self._syncing = False

    def _load_rules_ui(self):
        rules = self.manager.classifier.rules
        self.lst_ai.clear()
        for k in rules.get("ai_keywords", []):
            self.lst_ai.addItem(k)
        self.lst_ign.clear()
        for k in rules.get("ignore_names", []):
            self.lst_ign.addItem(k)

    # ---------------------------------------------------------- 事件处理
    def _on_autostart_toggled(self, checked):
        if self._syncing:
            return
        try:
            winutil.set_autostart(APP_NAME, checked)
        except OSError as e:
            QMessageBox.warning(self, APP_TITLE, f"设置开机自启失败：{e}")
        self.sync_general()
        self.manager.state_changed.emit()

    def _on_hide_native_toggled(self, checked):
        if not self._syncing:
            self.manager.set_hide_desktop_icons(checked)

    def _on_dbl_hide_toggled(self, checked):
        if not self._syncing:
            self.manager.set_double_click_hide(checked)

    def _on_icon_size_changed(self, sz):
        if not self._syncing:
            self.manager.set_icon_size(int(sz))

    def _on_opacity_changed(self, val):
        self.lbl_opacity.setText(f"{round(val * 100 / 255)}%")
        if not self._syncing:
            self.manager.set_opacity(val)

    def _on_add_group(self):
        name = self.edt_new_group.text().strip()
        if not name:
            return
        ok, err = self.manager.create_custom_group(name)
        if not ok:
            QMessageBox.warning(self, APP_TITLE, err)
            return
        self.edt_new_group.clear()
        self._refresh_groups_list()
        self._refresh_items_table()

    def _on_del_group(self):
        it = self.lst_groups.currentItem()
        if not it:
            return
        g = it.data(Qt.ItemDataRole.UserRole)
        if g in BUILTIN_GROUPS:
            QMessageBox.information(self, APP_TITLE, "内置分组不能删除，仅支持删除自定义分组。")
            return
        self.manager.delete_group(g)
        self._refresh_groups_list()
        self._refresh_items_table()

    def _on_item_group_changed(self, path, cmb):
        if self._syncing:
            return
        target = cmb.currentData()
        self.manager.assign_group([path], target)
        self._refresh_groups_list()
        self._refresh_items_table()

    def _on_clear_overrides(self):
        if not self.manager.overrides and not self.manager.pinned:
            return
        self.manager.overrides.clear()
        self.manager.pinned.clear()
        self.manager.refresh()
        self._refresh_groups_list()
        self._refresh_items_table()

    def _add_list_kw(self, edit, lst):
        val = edit.text().strip()
        if not val:
            return
        existing = {lst.item(i).text().casefold() for i in range(lst.count())}
        if val.casefold() not in existing:
            lst.addItem(val)
        edit.clear()

    def _del_list_kw(self, lst):
        for it in lst.selectedItems():
            lst.takeItem(lst.row(it))

    def _on_save_rules(self):
        rules = copy.deepcopy(self.manager.classifier.rules)
        rules["ai_keywords"] = [self.lst_ai.item(i).text().strip() for i in range(self.lst_ai.count()) if self.lst_ai.item(i).text().strip()]
        rules["ignore_names"] = [self.lst_ign.item(i).text().strip() for i in range(self.lst_ign.count()) if self.lst_ign.item(i).text().strip()]
        self.manager.save_rules(rules)
        self._refresh_groups_list()
        self._refresh_items_table()
        QMessageBox.information(self, APP_TITLE, "规则已保存并立即重新分类。")

    def _on_reset_rules(self):
        self.manager.save_rules(copy.deepcopy(DEFAULT_RULES))
        self._load_rules_ui()
        self._refresh_groups_list()
        self._refresh_items_table()
        QMessageBox.information(self, APP_TITLE, "已恢复默认分类规则。")
