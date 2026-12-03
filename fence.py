"""分组框窗口：支持 8 边角拖动调大小、图标/列表视图切换、类型/大小/日期筛选与排序、无框自动补位软件区。"""
import datetime
import math
import os
import time

from PyQt6.QtCore import QDir, QFile, QMimeData, QPoint, QRect, QSize, Qt, QTimer, QUrl
from PyQt6.QtGui import (QColor, QDrag, QFontMetrics, QGuiApplication, QPainter, QPen,
                         QTextLayout, QTextOption)
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QHBoxLayout, QLabel,
                             QListView, QListWidget, QListWidgetItem, QMenu, QMessageBox, QSizeGrip, QStyle,
                             QStyledItemDelegate, QToolButton, QVBoxLayout, QWidget)

import winutil
from classifier import GROUP_FILES, display_name, resolve_lnk

ROLE_PATH = Qt.ItemDataRole.UserRole
ROLE_META = Qt.ItemDataRole.UserRole + 1
MIME_INTERNAL = "application/x-deskfence-items"
TITLE_H = 32
COLLAPSED_H = TITLE_H + 4
RUNNABLE_EXTS = {".exe", ".lnk", ".bat", ".cmd", ".msi"}

# 类型归类（用于分组框内按类型筛选与展示）
_TYPE_EXT_MAP = {}
for _tname, _exts in (
    ("文档", (".doc", ".docx", ".xls", ".xlsx", ".xlsm", ".ppt", ".pptx", ".pdf", ".txt", ".md",
            ".rtf", ".odt", ".ods", ".odp", ".wps", ".et", ".dps", ".csv", ".epub", ".mobi",
            ".xmind", ".one", ".caj", ".ofd")),
    ("图片", (".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg", ".ico", ".tif", ".tiff",
            ".heic", ".raw", ".psd", ".ai", ".cdr", ".dwg", ".dxf")),
    ("视频", (".mp4", ".mkv", ".avi", ".mov", ".wmv", ".flv", ".webm", ".m4v", ".rmvb", ".3gp")),
    ("音频", (".mp3", ".wav", ".flac", ".aac", ".ogg", ".m4a", ".wma", ".ape", ".opus")),
    ("压缩包", (".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".iso", ".tgz")),
    ("代码", (".py", ".js", ".ts", ".java", ".c", ".cpp", ".h", ".hpp", ".cs", ".go", ".rs",
            ".html", ".htm", ".css", ".json", ".xml", ".yml", ".yaml", ".sh", ".bat", ".cmd",
            ".ps1", ".sql", ".ipynb", ".php", ".rb", ".kt", ".swift", ".m", ".r", ".vue",
            ".jsx", ".tsx", ".toml", ".ini")),
    ("软件", (".lnk", ".exe", ".url", ".appref-ms")),
    ("安装包", (".msi", ".msix", ".appx", ".msixbundle", ".apk")),
):
    for _e in _exts:
        _TYPE_EXT_MAP[_e] = _tname

SIZE_FILTERS = [
    ("全部大小", "all"),
    ("< 100 KB", "lt100k"),
    ("100 KB - 1 MB", "100k_1m"),
    ("1 MB - 10 MB", "1m_10m"),
    ("> 10 MB", "gt10m"),
]

DATE_FILTERS = [
    ("全部日期", "all"),
    ("今天", "today"),
    ("近 7 天", "7d"),
    ("近 30 天", "30d"),
    ("今年", "year"),
    ("更早", "older"),
]

SORT_OPTIONS = [
    ("排序: 名称 ↑", "name:0"),
    ("排序: 名称 ↓", "name:1"),
    ("排序: 日期 新→旧", "date:1"),
    ("排序: 日期 旧→新", "date:0"),
    ("排序: 大小 大→小", "size:1"),
    ("排序: 大小 小→大", "size:0"),
    ("排序: 类型", "type:0"),
]


def _sort_key_str(sort_by, sort_desc):
    return f"{sort_by}:{1 if sort_desc else 0}"


def _parse_sort_key(key):
    if isinstance(key, str) and ":" in key:
        sb, sd = key.split(":", 1)
        return sb, (sd == "1")
    return "name", False


def add_action(menu, text, fn, checkable=False, checked=False):
    a = menu.addAction(text)
    if checkable:
        a.setCheckable(True)
        a.setChecked(checked)
    a.triggered.connect(lambda _=False: fn())
    return a


def fmt_size(n):
    if n < 0:
        return ""
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    if n < 1024 * 1024 * 1024:
        return f"{n / (1024 * 1024):.1f} MB"
    return f"{n / (1024 * 1024 * 1024):.2f} GB"


def fmt_date(ts):
    if not ts:
        return ""
    dt = datetime.datetime.fromtimestamp(ts)
    if dt.year == datetime.date.today().year:
        return dt.strftime("%m-%d")
    return dt.strftime("%Y-%m-%d")


def read_file_meta(path):
    """返回项目元数据字典，供列表视图显示以及类型/大小/日期筛选与排序使用。"""
    is_dir = os.path.isdir(path)
    ext = "" if is_dir else os.path.splitext(path)[1].lower()
    try:
        st = os.stat(path)
        size = -1 if is_dir else int(st.st_size)
        mtime = float(st.st_mtime)
    except OSError:
        size = -1
        mtime = 0.0
    if is_dir:
        tgroup, kind = "文件夹", "文件夹"
    elif ext == ".lnk":
        target = resolve_lnk(path)
        if target and len(target) >= 3 and target[1] == ":" and os.path.isdir(target):
            is_dir, size, tgroup, kind = True, -1, "文件夹", "文件夹"
        else:
            tgroup, kind = "软件", "软件"
    else:
        tgroup = _TYPE_EXT_MAP.get(ext, "其他")
        kind = "软件" if tgroup == "软件" else (ext[1:].upper() if ext else "文件")
    return {
        "is_dir": is_dir,
        "ext": ext,
        "type_group": tgroup,
        "kind": kind,
        "size": size,
        "size_text": "" if is_dir else fmt_size(size),
        "mtime": mtime,
        "date_text": fmt_date(mtime),
    }


# ---------------------------------------------------------------- 视图渲染器
class IconDelegate(QStyledItemDelegate):
    """图标网格绘制：居中图标 + 最多两行带阴影的精准省略文字。"""
    def __init__(self, list_widget):
        super().__init__(list_widget)
        self.lw = list_widget

    def sizeHint(self, option, index):
        return self.lw.gridSize()

    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = option.rect.adjusted(2, 2, -2, -2)

        if option.state & QStyle.StateFlag.State_Selected:
            painter.setPen(QPen(QColor(120, 180, 255, 160), 1))
            painter.setBrush(QColor(80, 150, 255, 110))
            painter.drawRoundedRect(r, 6, 6)
        elif option.state & QStyle.StateFlag.State_MouseOver:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 42))
            painter.drawRoundedRect(r, 6, 6)

        icon = index.data(Qt.ItemDataRole.DecorationRole)
        isz = self.lw.iconSize()
        top_pad = 5
        if icon is not None and not icon.isNull():
            ix = r.left() + (r.width() - isz.width()) // 2
            icon.paint(painter, QRect(ix, r.top() + top_pad, isz.width(), isz.height()))

        text = index.data(Qt.ItemDataRole.DisplayRole) or ""
        text_y = r.top() + top_pad + isz.height() + 4
        text_w = max(20, r.width() - 6)
        font = option.font
        painter.setFont(font)
        fm = QFontMetrics(font)
        lh = fm.height()

        for i, line in enumerate(self._wrap_two_lines(text, font, fm, text_w)):
            y = text_y + i * lh
            if y + lh > r.bottom() + 2:
                break
            line_rect = QRect(r.left() + 3, y, text_w, lh)
            painter.setPen(QColor(0, 0, 0, 160))
            painter.drawText(line_rect.translated(0, 1), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, line)
            painter.setPen(QColor(255, 255, 255))
            painter.drawText(line_rect, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, line)
        painter.restore()

    @staticmethod
    def _wrap_two_lines(text, font, fm, width):
        if fm.horizontalAdvance(text) <= width:
            return [text]
        opt = QTextOption()
        opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout = QTextLayout(text, font)
        layout.setTextOption(opt)
        layout.beginLayout()
        l1 = layout.createLine()
        if not l1.isValid():
            layout.endLayout()
            return [fm.elidedText(text, Qt.TextElideMode.ElideRight, width)]
        l1.setLineWidth(width)
        s1 = text[:l1.textLength()].rstrip()
        rest = text[l1.textLength():].lstrip()
        layout.endLayout()
        if not rest:
            return [s1]
        return [s1, fm.elidedText(rest, Qt.TextElideMode.ElideRight, width)]


class DetailDelegate(QStyledItemDelegate):
    """详细列表视图绘制：左侧小图标+文件名，右侧对齐显示类型 / 大小 / 修改日期。"""
    ROW_H = 30

    def __init__(self, list_widget):
        super().__init__(list_widget)
        self.lw = list_widget

    def sizeHint(self, option, index):
        w = max(160, self.lw.viewport().width() - 4)
        return QSize(w, self.ROW_H)

    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = option.rect.adjusted(2, 1, -2, -1)

        if option.state & QStyle.StateFlag.State_Selected:
            painter.setPen(QPen(QColor(120, 180, 255, 160), 1))
            painter.setBrush(QColor(80, 150, 255, 110))
            painter.drawRoundedRect(r, 5, 5)
        elif option.state & QStyle.StateFlag.State_MouseOver:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 36))
            painter.drawRoundedRect(r, 5, 5)

        icon = index.data(Qt.ItemDataRole.DecorationRole)
        isz = 20
        x = r.left() + 6
        if icon is not None and not icon.isNull():
            iy = r.top() + (r.height() - isz) // 2
            icon.paint(painter, QRect(x, iy, isz, isz))
        x += isz + 7

        meta = index.data(ROLE_META) or {}
        font = option.font
        painter.setFont(font)
        fm = QFontMetrics(font)

        # 右侧元信息（根据当前宽度自适应显示）
        info_font = option.font
        info_font.setPointSizeF(max(8.0, font.pointSizeF() - 1.0) if font.pointSizeF() > 0 else 8.5)
        ifm = QFontMetrics(info_font)
        parts = []
        if r.width() >= 255 and meta.get("kind"):
            parts.append(meta["kind"])
        if r.width() >= 215 and meta.get("size_text"):
            parts.append(meta["size_text"])
        if r.width() >= 180 and meta.get("date_text"):
            parts.append(meta["date_text"])
        info_str = " · ".join(parts)
        info_w = (ifm.horizontalAdvance(info_str) + 10) if info_str else 0

        # 左侧文件名
        name_w = max(40, r.right() - x - info_w - 6)
        name = fm.elidedText(index.data(Qt.ItemDataRole.DisplayRole) or "", Qt.TextElideMode.ElideRight, name_w)
        name_rect = QRect(x, r.top(), name_w, r.height())
        painter.setFont(font)
        painter.setPen(QColor(0, 0, 0, 140))
        painter.drawText(name_rect.translated(0, 1), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)
        painter.setPen(QColor(255, 255, 255))
        painter.drawText(name_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)

        if info_str:
            painter.setFont(info_font)
            painter.setPen(QColor(210, 222, 240, 200))
            info_rect = QRect(r.right() - info_w - 4, r.top(), info_w, r.height())
            painter.drawText(info_rect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, info_str)

        painter.restore()


# ---------------------------------------------------------------- 图标/列表容器
class FenceList(QListWidget):
    def __init__(self, fence):
        super().__init__(fence)
        self.fence = fence
        self._icon_delegate = IconDelegate(self)
        self._detail_delegate = DetailDelegate(self)
        self._base_icon_size = 40

        self.setViewMode(QListView.ViewMode.IconMode)
        self.setMovement(QListView.Movement.Static)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setFlow(QListView.Flow.LeftToRight)
        self.setWrapping(True)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setFrameShape(QListWidget.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setItemDelegate(self._icon_delegate)

        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDropIndicatorShown(False)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(fence.show_context_menu)
        self.itemActivated.connect(lambda it: winutil.open_path(it.data(ROLE_PATH)))
        self.setStyleSheet("""
            QListWidget { background: transparent; color: white; outline: none; font-size: 12px; }
            QScrollBar:vertical { background: transparent; width: 6px; }
            QScrollBar::handle:vertical { background: rgba(255,255,255,90); border-radius: 3px; min-height: 20px; }
            QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
            QToolTip { color: black; }
        """)

    def set_icon_size(self, s):
        self._base_icon_size = s
        if self.fence.view_mode == "icon":
            self.setIconSize(QSize(s, s))
            self.setGridSize(QSize(max(92, s + 52), s + 48))
            self.scheduleDelayedItemsLayout()

    def apply_view_mode(self, mode):
        if mode == "list":
            self.setViewMode(QListView.ViewMode.ListMode)
            self.setFlow(QListView.Flow.TopToBottom)
            self.setWrapping(False)
            self.setIconSize(QSize(20, 20))
            self.setGridSize(QSize())
            self.setItemDelegate(self._detail_delegate)
        else:
            self.setViewMode(QListView.ViewMode.IconMode)
            self.setFlow(QListView.Flow.TopToBottom if self.fence.borderless else QListView.Flow.LeftToRight)
            self.setWrapping(True)
            self.setItemDelegate(self._icon_delegate)
            self.set_icon_size(self._base_icon_size)
        # 切换视图后重新确保拖拽可用
        self.setMovement(QListView.Movement.Static)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.scheduleDelayedItemsLayout()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.fence.view_mode == "list":
            self.scheduleDelayedItemsLayout()

    def keyPressEvent(self, e):
        if (self.fence.group == GROUP_FILES and e.key() == Qt.Key.Key_Delete
                and e.modifiers() == Qt.KeyboardModifier.NoModifier):
            e.accept()
            if not e.isAutoRepeat():
                self.fence.move_to_recycle_bin(
                    [item.data(ROLE_PATH) for item in self.selectedItems()], confirm=False,
                )
            return
        super().keyPressEvent(e)

    def startDrag(self, actions):
        items = self.selectedItems()
        if not items:
            return
        paths = [os.path.normpath(it.data(ROLE_PATH)) for it in items]
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(p) for p in paths])
        md.setData(MIME_INTERNAL, "\n".join(paths).encode("utf-8"))
        drag = QDrag(self)
        drag.setMimeData(md)
        drag.setPixmap(items[0].icon().pixmap(self.iconSize()))
        mgr = self.fence.manager
        # 不铺设全屏遮罩层，保证拖入 AI 对话框、浏览器、微信或资源管理器畅通无阻
        result = drag.exec(
            Qt.DropAction.CopyAction | Qt.DropAction.MoveAction | Qt.DropAction.LinkAction,
            Qt.DropAction.CopyAction,
        )
        if result == Qt.DropAction.IgnoreAction:
            # 松手时若鼠标位于桌面空白处，自动移出为桌面自由图标
            x, y = winutil.cursor_pos()
            if winutil.is_point_on_empty_desktop(x, y):
                QTimer.singleShot(0, lambda: mgr.pin_to_desktop(paths, QPoint(x, y)))
                return
        elif result == Qt.DropAction.MoveAction:
            QTimer.singleShot(350, mgr.refresh)

    def _accept(self, e):
        if e.mimeData().hasFormat(MIME_INTERNAL) and e.source() is not self:
            e.setDropAction(Qt.DropAction.MoveAction)
            e.accept()
        else:
            e.ignore()

    def dragEnterEvent(self, e):
        self._accept(e)

    def dragMoveEvent(self, e):
        self._accept(e)

    def dropEvent(self, e):
        if not e.mimeData().hasFormat(MIME_INTERNAL) or e.source() is self:
            e.ignore()
            return
        paths = bytes(e.mimeData().data(MIME_INTERNAL)).decode("utf-8").split("\n")
        e.setDropAction(Qt.DropAction.MoveAction)
        e.accept()
        group = self.fence.group
        QTimer.singleShot(0, lambda: self.fence.manager.assign_group(paths, group))

    def mouseDoubleClickEvent(self, e):
        if (e.button() == Qt.MouseButton.LeftButton
                and self.fence.borderless
                and self.itemAt(e.position().toPoint()) is None
                and self.fence.manager.double_click_hide):
            self.fence.manager.toggle_desktop_hidden()
            e.accept()
            return
        super().mouseDoubleClickEvent(e)


# ---------------------------------------------------------------- 标题栏与筛选条
_BTN_STYLE = """
QToolButton { color: rgba(255,255,255,220); border: none; font-size: 13px;
              padding: 1px 5px; border-radius: 4px; background: transparent; }
QToolButton:hover { background: rgba(255,255,255,42); color: white; }
QToolButton:checked { background: rgba(56,189,248,90); color: #E0F2FE; }
"""

_FILTER_STYLE = """
QComboBox { background: rgba(255,255,255,26); color: white; border: 1px solid rgba(255,255,255,50);
            border-radius: 4px; padding: 2px 6px; font-size: 11px; min-height: 20px; }
QComboBox:hover { background: rgba(255,255,255,44); border-color: rgba(255,255,255,95); }
QComboBox::drop-down { subcontrol-origin: padding; subcontrol-position: top right; width: 16px; border: none; }
QComboBox::down-arrow { width: 0; height: 0; border-left: 4px solid transparent;
                        border-right: 4px solid transparent; border-top: 5px solid rgba(255,255,255,190); }
QComboBox QAbstractItemView { background: #1E2430; color: white; selection-background-color: #2563EB;
                              border: 1px solid #3B4252; outline: none; }
QToolButton { color: #FCA5A5; background: rgba(239,68,68,45); border: 1px solid rgba(252,165,165,80);
              border-radius: 4px; font-size: 11px; padding: 1px 6px; }
QToolButton:hover { background: rgba(239,68,68,95); color: white; }
"""


class TitleBar(QWidget):
    def __init__(self, fence):
        super().__init__(fence)
        self.fence = fence
        self._drag_offset = None
        self.setFixedHeight(TITLE_H)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 0, 5, 0)
        lay.setSpacing(2)

        self.label = QLabel()
        self.label.setStyleSheet("color: white; font-weight: bold; background: transparent;")

        self.btn_view = QToolButton()
        self.btn_view.setText("☰")
        self.btn_view.setAutoRaise(True)
        self.btn_view.setToolTip("切换 图标 / 列表视图")
        self.btn_view.setStyleSheet(_BTN_STYLE)
        self.btn_view.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_view.clicked.connect(fence.toggle_view_mode)

        self.btn_filter = QToolButton()
        self.btn_filter.setText("▽")
        self.btn_filter.setCheckable(True)
        self.btn_filter.setAutoRaise(True)
        self.btn_filter.setToolTip("筛选（类型 / 大小 / 日期）与排序")
        self.btn_filter.setStyleSheet(_BTN_STYLE)
        self.btn_filter.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_filter.clicked.connect(fence.toggle_filter_bar)

        self.btn = QToolButton()
        self.btn.setText("−")
        self.btn.setAutoRaise(True)
        self.btn.setToolTip("折叠 / 展开（也可双击标题栏）")
        self.btn.setStyleSheet(_BTN_STYLE + "QToolButton { font-size: 15px; font-weight: bold; }")
        self.btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn.clicked.connect(fence.toggle_collapsed)

        lay.addWidget(self.label, 1)
        lay.addWidget(self.btn_view)
        lay.addWidget(self.btn_filter)
        lay.addWidget(self.btn)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(fence.show_title_menu)
        self.setCursor(Qt.CursorShape.SizeAllCursor)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = e.globalPosition().toPoint() - self.fence.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag_offset is not None and e.buttons() & Qt.MouseButton.LeftButton:
            raw = e.globalPosition().toPoint() - self._drag_offset
            snapped = self.fence.manager.snap_fence_move(self.fence, raw)
            self.fence.move(snapped)

    def mouseReleaseEvent(self, e):
        self._drag_offset = None
        self.fence.manager.hide_snap_guides()

    def mouseDoubleClickEvent(self, e):
        self.fence.toggle_collapsed()


class FilterBar(QWidget):
    """分组框内可折叠的紧凑筛选与排序栏（类型 / 大小 / 日期 / 排序）。"""
    def __init__(self, fence):
        super().__init__(fence)
        self.fence = fence
        self._updating = False
        self.setStyleSheet(_FILTER_STYLE)

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 4, 6, 4)
        root.setSpacing(4)

        row1 = QHBoxLayout()
        row1.setSpacing(4)
        self.cmb_type = QComboBox()
        self.cmb_type.setToolTip("按文件类型或扩展名筛选")
        self.cmb_size = QComboBox()
        self.cmb_size.setToolTip("按文件大小筛选")
        for label, key in SIZE_FILTERS:
            self.cmb_size.addItem(label, key)
        self.cmb_date = QComboBox()
        self.cmb_date.setToolTip("按修改日期筛选")
        for label, key in DATE_FILTERS:
            self.cmb_date.addItem(label, key)
        row1.addWidget(self.cmb_type, 1)
        row1.addWidget(self.cmb_size, 1)
        row1.addWidget(self.cmb_date, 1)

        row2 = QHBoxLayout()
        row2.setSpacing(4)
        self.cmb_sort = QComboBox()
        self.cmb_sort.setToolTip("排序方式")
        for label, key in SORT_OPTIONS:
            self.cmb_sort.addItem(label, key)
        self.btn_clear = QToolButton()
        self.btn_clear.setText("重置筛选")
        self.btn_clear.setToolTip("清除所有筛选条件")
        self.btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_clear.clicked.connect(fence.clear_filters)
        self.btn_clear.hide()
        row2.addWidget(self.cmb_sort, 1)
        row2.addWidget(self.btn_clear)

        root.addLayout(row1)
        root.addLayout(row2)

        self.cmb_type.currentIndexChanged.connect(self._emit_changed)
        self.cmb_size.currentIndexChanged.connect(self._emit_changed)
        self.cmb_date.currentIndexChanged.connect(self._emit_changed)
        self.cmb_sort.currentIndexChanged.connect(self._emit_changed)

    def _emit_changed(self):
        if not self._updating:
            self.fence.on_filter_ui_changed()

    def rebuild_type_options(self, metas, selected_key):
        self._updating = True
        try:
            self.cmb_type.clear()
            self.cmb_type.addItem("全部类型", "all")
            groups = {}
            exts = {}
            for m in metas.values():
                tg = m["type_group"]
                groups[tg] = groups.get(tg, 0) + 1
                if m["ext"] and tg != "软件":
                    exts[m["ext"]] = exts.get(m["ext"], 0) + 1
            for tg in sorted(groups):
                self.cmb_type.addItem(f"{tg} ({groups[tg]})", f"group:{tg}")
            for ext in sorted(exts):
                self.cmb_type.addItem(f"{ext} ({exts[ext]})", f"ext:{ext}")
            idx = self.cmb_type.findData(selected_key)
            self.cmb_type.setCurrentIndex(idx if idx >= 0 else 0)
        finally:
            self._updating = False

    def sync_values(self, ftype, fsize, fdate, sort_by, sort_desc, has_filter):
        self._updating = True
        try:
            for cmb, val in (
                (self.cmb_type, ftype),
                (self.cmb_size, fsize),
                (self.cmb_date, fdate),
                (self.cmb_sort, _sort_key_str(sort_by, sort_desc)),
            ):
                idx = cmb.findData(val)
                if idx >= 0:
                    cmb.setCurrentIndex(idx)
            self.btn_clear.setVisible(has_filter)
        finally:
            self._updating = False


# ---------------------------------------------------------------- 分组框主窗口
class FenceWindow(QWidget):
    def __init__(self, manager, group, borderless=False):
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
        super().__init__(None, flags)
        self.manager = manager
        self.group = group
        self.borderless = borderless
        self.collapsed = False
        self.expanded_h = 236
        self._paths = []          # 原始全量路径
        self._visible_paths = []  # 经筛选排序后的显示路径
        self._metas = {}          # path -> meta dict
        self._icon_fn = None

        # 视图与筛选/排序状态
        self.view_mode = "icon"     # "icon" | "list"
        self.filter_open = False
        self.filter_type = "all"
        self.filter_size = "all"
        self.filter_date = "all"
        self.sort_by = "name"       # "name" | "date" | "size" | "type"
        self.sort_desc = False
        self._in_sizemove = False

        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle(group)

        lay = QVBoxLayout(self)
        self.title = TitleBar(self)
        self.filter_bar = FilterBar(self)
        self.filter_bar.hide()
        self.list = FenceList(self)
        self.grip = QSizeGrip(self)
        self.grip.setFixedSize(14, 14)

        if borderless:
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(0)
            self.title.hide()
            self.grip.hide()
            self.list.setFlow(QListView.Flow.TopToBottom)
            self.list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            lay.addWidget(self.list, 1)
        else:
            self.setMinimumSize(210, 100)
            lay.setContentsMargins(6, 2, 6, 6)
            lay.setSpacing(0)
            lay.addWidget(self.title)
            lay.addWidget(self.filter_bar)
            lay.addWidget(self.list, 1)

        self.list.set_icon_size(manager.icon_size)
        self._update_title()

    def layout_borderless(self):
        """无框左侧软件区：按屏幕高度从左上角纵向排布、自动补位，宽度自适应列数。"""
        if not self.borderless:
            return
        screen = QGuiApplication.primaryScreen()
        if not screen:
            return
        area = screen.availableGeometry()
        margin = 10
        g = self.list.gridSize()
        cell_w, cell_h = max(80, g.width()), max(80, g.height())
        avail_h = max(cell_h, area.height() - 2 * margin)
        rows = max(1, avail_h // cell_h)
        count = max(1, len(self._paths or []))
        cols = max(1, math.ceil(count / rows))
        max_cols = max(1, (area.width() // 2) // cell_w)
        cols = min(cols, max_cols)
        w = cols * cell_w + 12
        h = min(avail_h, rows * cell_h + 12)
        self.setGeometry(QRect(area.left() + margin, area.top() + margin, w, h))

    # ---------------------------------------------------------- 内容、筛选与排序
    def has_active_filter(self):
        return (self.filter_type != "all" or self.filter_size != "all" or self.filter_date != "all")

    def set_items(self, paths, icon_fn):
        self._icon_fn = icon_fn
        new_paths = list(paths)
        new_metas = {p: read_file_meta(p) for p in new_paths}
        same_paths = (new_paths == self._paths)
        same_metas = same_paths and all(
            new_metas[p]["size"] == self._metas.get(p, {}).get("size")
            and new_metas[p]["mtime"] == self._metas.get(p, {}).get("mtime")
            for p in new_paths
        )
        if same_metas and self._visible_paths is not None:
            return
        self._paths = new_paths
        self._metas = new_metas
        if not self.borderless:
            self.filter_bar.rebuild_type_options(self._metas, self.filter_type)
            if self.filter_bar.cmb_type.currentData() != self.filter_type:
                self.filter_type = "all"
        self._rebuild_list()

    def _match_filter(self, path, meta, now_ts, today_start, year_start):
        if self.filter_type != "all":
            if self.filter_type.startswith("group:"):
                if meta["type_group"] != self.filter_type[6:]:
                    return False
            elif self.filter_type.startswith("ext:"):
                if meta["ext"] != self.filter_type[4:]:
                    return False

        if self.filter_size != "all":
            sz = meta["size"]
            if sz < 0:  # 文件夹无字节大小，按大小筛选时排除
                return False
            if self.filter_size == "lt100k" and not (sz < 100 * 1024):
                return False
            if self.filter_size == "100k_1m" and not (100 * 1024 <= sz < 1024 * 1024):
                return False
            if self.filter_size == "1m_10m" and not (1024 * 1024 <= sz < 10 * 1024 * 1024):
                return False
            if self.filter_size == "gt10m" and not (sz >= 10 * 1024 * 1024):
                return False

        if self.filter_date != "all":
            mt = meta["mtime"]
            if not mt:
                return False
            if self.filter_date == "today" and mt < today_start:
                return False
            if self.filter_date == "7d" and mt < now_ts - 7 * 86400:
                return False
            if self.filter_date == "30d" and mt < now_ts - 30 * 86400:
                return False
            if self.filter_date == "year" and mt < year_start:
                return False
            if self.filter_date == "older" and mt >= year_start:
                return False

        return True

    def _sort_key(self, path):
        m = self._metas.get(path) or read_file_meta(path)
        nm = display_name(path).casefold()
        if self.sort_by == "date":
            return (m["mtime"], nm)
        if self.sort_by == "size":
            return (m["size"], nm)
        if self.sort_by == "type":
            return (m["type_group"], m["ext"], nm)
        return (not m["is_dir"], nm)

    def _rebuild_list(self):
        if self.borderless:
            shown = list(self._paths)
        else:
            now_ts = time.time()
            today = datetime.date.today()
            today_start = datetime.datetime(today.year, today.month, today.day).timestamp()
            year_start = datetime.datetime(today.year, 1, 1).timestamp()
            shown = [p for p in self._paths
                     if self._match_filter(p, self._metas[p], now_ts, today_start, year_start)]
            shown.sort(key=self._sort_key, reverse=self.sort_desc)

        self._visible_paths = shown
        self.list.clear()
        icon_fn = self._icon_fn or self.manager.icon_for
        for p in shown:
            meta = self._metas.get(p) or read_file_meta(p)
            it = QListWidgetItem(icon_fn(p), display_name(p))
            it.setData(ROLE_PATH, p)
            it.setData(ROLE_META, meta)
            tip_parts = [p]
            if meta["size_text"]:
                tip_parts.append(f"大小: {meta['size_text']}")
            if meta["date_text"]:
                tip_parts.append(f"修改日期: {meta['date_text']}")
            it.setToolTip("\n".join(tip_parts))
            it.setTextAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
            self.list.addItem(it)

        self._update_title()
        if not self.borderless:
            self.filter_bar.sync_values(
                self.filter_type, self.filter_size, self.filter_date,
                self.sort_by, self.sort_desc, self.has_active_filter(),
            )
            self._update_filter_btn_style()
        else:
            self.layout_borderless()

    def _update_title(self):
        total = len(self._paths)
        shown = len(self._visible_paths)
        if not self.borderless and self.has_active_filter():
            self.title.label.setText(f"{self.group}  ({shown}/{total})")
        else:
            self.title.label.setText(f"{self.group}  ({total})")

    def _update_filter_btn_style(self):
        active = self.has_active_filter()
        self.title.btn_filter.setChecked(self.filter_open or active)
        self.title.btn_filter.setText("▼" if active else "▽")

    def set_icon_size(self, s):
        self.list.set_icon_size(s)
        if self.borderless:
            self.layout_borderless()

    # ---------------------------------------------------------- 视图与筛选操作
    def toggle_view_mode(self):
        self.set_view_mode("list" if self.view_mode == "icon" else "icon")

    def set_view_mode(self, mode):
        if self.borderless:
            return
        mode = "list" if mode == "list" else "icon"
        self.view_mode = mode
        self.list.apply_view_mode(mode)
        self.title.btn_view.setText("⊞" if mode == "list" else "☰")
        self.title.btn_view.setToolTip("切换到图标视图" if mode == "list" else "切换到详细列表视图")
        self.manager.schedule_save()

    def toggle_filter_bar(self):
        if self.borderless:
            return
        self.set_filter_open(not self.filter_open)

    def set_filter_open(self, opened):
        if self.borderless:
            return
        self.filter_open = bool(opened)
        if not self.collapsed:
            self.filter_bar.setVisible(self.filter_open)
        self._update_filter_btn_style()
        self.manager.schedule_save()

    def on_filter_ui_changed(self):
        self.filter_type = self.filter_bar.cmb_type.currentData() or "all"
        self.filter_size = self.filter_bar.cmb_size.currentData() or "all"
        self.filter_date = self.filter_bar.cmb_date.currentData() or "all"
        self.sort_by, self.sort_desc = _parse_sort_key(self.filter_bar.cmb_sort.currentData())
        self._rebuild_list()
        self.manager.schedule_save()

    def set_sort(self, sort_by, sort_desc=False):
        self.sort_by = sort_by
        self.sort_desc = bool(sort_desc)
        self._rebuild_list()
        self.manager.schedule_save()

    def clear_filters(self):
        self.filter_type = "all"
        self.filter_size = "all"
        self.filter_date = "all"
        self._rebuild_list()
        self.manager.schedule_save()

    # ---------------------------------------------------------- 折叠
    def toggle_collapsed(self):
        if self.borderless:
            return
        self.set_collapsed(not self.collapsed)

    def set_collapsed(self, collapsed):
        if self.borderless or collapsed == self.collapsed:
            return
        if collapsed:
            self.expanded_h = self.height()
            self.filter_bar.hide()
            self.list.hide()
            self.grip.hide()
            self.setFixedHeight(COLLAPSED_H)
        else:
            self.setMinimumHeight(100)
            self.setMaximumHeight(16777215)
            self.filter_bar.setVisible(self.filter_open)
            self.list.show()
            self.grip.show()
            self.resize(self.width(), self.expanded_h)
        self.collapsed = collapsed
        self.title.btn.setText("+" if collapsed else "−")
        self.manager.schedule_save()

    # ---------------------------------------------------------- 状态持久化
    def state(self):
        g = self.geometry()
        return {
            "x": g.x(), "y": g.y(), "w": g.width(),
            "h": self.expanded_h if self.collapsed else g.height(),
            "collapsed": self.collapsed,
            "view_mode": self.view_mode,
            "filter_open": self.filter_open,
            "filter_type": self.filter_type,
            "filter_size": self.filter_size,
            "filter_date": self.filter_date,
            "sort_by": self.sort_by,
            "sort_desc": self.sort_desc,
        }

    def apply_state(self, st):
        self.setGeometry(QRect(st["x"], st["y"], st["w"], st["h"]))
        self.expanded_h = st["h"]
        if not self.borderless:
            self.filter_type = st.get("filter_type", "all")
            self.filter_size = st.get("filter_size", "all")
            self.filter_date = st.get("filter_date", "all")
            self.sort_by = st.get("sort_by", "name")
            self.sort_desc = bool(st.get("sort_desc", False))
            self.set_view_mode(st.get("view_mode", "icon"))
            self.set_filter_open(bool(st.get("filter_open", False)))
            if self._paths:
                self.filter_bar.rebuild_type_options(self._metas, self.filter_type)
                self._rebuild_list()
        if st.get("collapsed"):
            self.set_collapsed(True)

    # ---------------------------------------------------------- 菜单
    def show_context_menu(self, pos):
        menu = QMenu(self)
        item = self.list.itemAt(pos)
        if item:
            if not item.isSelected():
                self.list.clearSelection()
                item.setSelected(True)
            paths = [i.data(ROLE_PATH) for i in self.list.selectedItems()]
            p0 = item.data(ROLE_PATH)
            add_action(menu, "打开", lambda: [winutil.open_path(p) for p in paths])
            if os.path.splitext(p0)[1].lower() in RUNNABLE_EXTS:
                add_action(menu, "以管理员身份运行", lambda: winutil.run_as_admin(p0))
            add_action(menu, "打开文件所在位置", lambda: winutil.reveal(p0))
            if self.group == GROUP_FILES:
                add_action(menu, "移到回收站\tDelete", lambda: self.move_to_recycle_bin(paths))
            menu.addSeparator()
            sub = menu.addMenu("移动到分组")
            for g in self.manager.group_names():
                if g != self.group:
                    add_action(sub, g, lambda g=g: self.manager.assign_group(paths, g))
            sub.addSeparator()
            add_action(sub, "新建分组...", lambda: self.manager.new_group_dialog(paths))
            add_action(menu, "移出到桌面自由放置", lambda: self.manager.pin_to_desktop(paths))
            if any(p in self.manager.overrides for p in paths):
                add_action(menu, "恢复自动分类", lambda: self.manager.assign_group(paths, None))
            menu.addSeparator()
        self._add_common(menu)
        menu.exec(self.list.viewport().mapToGlobal(pos))

    def move_to_recycle_bin(self, paths, *, confirm=True):
        if not paths:
            return
        title = "移到回收站"
        if confirm:
            target = f"“{os.path.basename(paths[0])}”" if len(paths) == 1 else f"选中的 {len(paths)} 个项目"
            buttons = QMessageBox.StandardButton
            response = QMessageBox.question(self, title, f"将{target}移到回收站？",
                                            buttons.Yes | buttons.Cancel, buttons.Cancel)
            if response != buttons.Yes:
                return

        failed = []
        for path in paths:
            if os.path.lexists(path) and not QFile(QDir.fromNativeSeparators(path)).moveToTrash():
                failed.append(os.path.basename(path))

        if failed:
            QMessageBox.warning(self, title, f"有 {len(failed)} 个项目无法移到回收站。\n{failed[0]}")
        QTimer.singleShot(0, self.manager.refresh)

    def show_title_menu(self, pos):
        menu = QMenu(self)
        self._add_common(menu)
        menu.exec(self.title.mapToGlobal(pos))

    def _add_common(self, menu):
        if not self.borderless:
            view_sub = menu.addMenu("切换视图")
            add_action(view_sub, "图标视图", lambda: self.set_view_mode("icon"),
                       checkable=True, checked=(self.view_mode == "icon"))
            add_action(view_sub, "详细列表视图（显示类型/大小/日期）", lambda: self.set_view_mode("list"),
                       checkable=True, checked=(self.view_mode == "list"))
            sort_sub = menu.addMenu("排序方式")
            for label, skey in SORT_OPTIONS:
                sb, sd = _parse_sort_key(skey)
                add_action(sort_sub, label.replace("排序: ", ""),
                           lambda sb=sb, sd=sd: self.set_sort(sb, sd),
                           checkable=True, checked=(self.sort_by == sb and self.sort_desc == sd))
            add_action(menu, "隐藏筛选栏" if self.filter_open else "显示筛选栏（类型/大小/日期）",
                       self.toggle_filter_bar)
            if self.has_active_filter():
                add_action(menu, "清除当前筛选", self.clear_filters)
            add_action(menu, "展开" if self.collapsed else "折叠", self.toggle_collapsed)
            menu.addSeparator()
        add_action(menu, "搜索桌面文件", self.manager.show_search)
        add_action(menu, "设置...", self.manager.show_settings)
        add_action(menu, "新建分组...", lambda: self.manager.new_group_dialog())
        if self.group in self.manager.custom_groups:
            add_action(menu, "删除此分组（文件不受影响）", lambda: self.manager.delete_group(self.group))
        add_action(menu, "打开桌面文件夹", lambda: winutil.open_path(self.manager.dirs[0]))

    # ---------------------------------------------------------- 事件
    def paintEvent(self, e):
        if self.borderless:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.rect().adjusted(0, 0, -1, -1)
        p.setPen(QPen(QColor(255, 255, 255, 75), 1))
        p.setBrush(QColor(20, 22, 28, self.manager.opacity))
        p.drawRoundedRect(r, 8, 8)
        if not self.collapsed:
            p.setPen(QPen(QColor(255, 255, 255, 45), 1))
            p.drawLine(8, TITLE_H + 2, self.width() - 8, TITLE_H + 2)

    def resizeEvent(self, e):
        if not hasattr(self, "grip"):
            return super().resizeEvent(e)
        if not self.borderless:
            self.grip.move(self.width() - self.grip.width() - 2, self.height() - self.grip.height() - 2)
            self.grip.raise_()
        super().resizeEvent(e)
        if not self.borderless:
            if self.isVisible() and self._in_sizemove:
                self.manager.show_resize_guides(self)
            self.manager.schedule_save()

    def moveEvent(self, e):
        super().moveEvent(e)
        if not self.borderless:
            self.manager.schedule_save()

    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(0, lambda: self.manager.sync_zorder(force=True))

    def nativeEvent(self, event_type, message):
        try:
            if not self.borderless:
                dpr = self.devicePixelRatioF() or 1.0
                ht = winutil.resize_hit_test(message, border_px=max(6, int(7 * dpr)),
                                             horizontal_only=self.collapsed)
                if ht is not None:
                    return True, ht
                msg = winutil.wintypes.MSG.from_address(int(message))
                if msg.message == 0x0231:  # WM_ENTERSIZEMOVE
                    self._in_sizemove = True
                elif msg.message == 0x0214 and msg.lParam:  # WM_SIZING: 拖动边框缩放时也支持磁吸对齐
                    self._snap_sizing_rect(int(msg.wParam), msg.lParam, dpr)
                elif msg.message == 0x0232:  # WM_EXITSIZEMOVE
                    self._in_sizemove = False
                    self.manager.hide_snap_guides()
            winutil.keep_on_desktop(message)
        except Exception:
            pass
        return False, 0

    def _snap_sizing_rect(self, edge, lparam, dpr):
        rect = winutil.wintypes.RECT.from_address(lparam)
        area, others = self.manager._collect_snap_targets(self)
        snap_px = max(6, int(8 * dpr))
        # 收集所有目标边缘（物理像素）
        xs = [int(round((area.left() + 14) * dpr)), int(round((area.right() + 1 - 14) * dpr))]
        ys = [int(round((area.top() + 14) * dpr)), int(round((area.bottom() + 1 - 14) * dpr))]
        for o in others:
            xs.extend([int(round(o.left() * dpr)), int(round((o.right() + 1) * dpr))])
            ys.extend([int(round(o.top() * dpr)), int(round((o.bottom() + 1) * dpr))])

        # WMSZ_LEFT=1, RIGHT=2, TOP=3, TOPLEFT=4, TOPRIGHT=5, BOTTOM=6, BOTTOMLEFT=7, BOTTOMRIGHT=8
        if edge in (1, 4, 7):
            best = min(xs, key=lambda v: abs(v - rect.left), default=None)
            if best is not None and abs(best - rect.left) <= snap_px:
                rect.left = best
        if edge in (2, 5, 8):
            best = min(xs, key=lambda v: abs(v - rect.right), default=None)
            if best is not None and abs(best - rect.right) <= snap_px:
                rect.right = best
        if edge in (3, 4, 5):
            best = min(ys, key=lambda v: abs(v - rect.top), default=None)
            if best is not None and abs(best - rect.top) <= snap_px:
                rect.top = best
        if edge in (6, 7, 8):
            best = min(ys, key=lambda v: abs(v - rect.bottom), default=None)
            if best is not None and abs(best - rect.bottom) <= snap_px:
                rect.bottom = best


# ---------------------------------------------------------------- 分组框磁吸对齐参考线层
class SnapGuideOverlay(QWidget):
    """拖动或缩放分组框时，仅在与其他分组框或屏幕边缘对齐时显示的发光参考线（完全鼠标穿透）。"""
    def __init__(self):
        flags = (Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
                 | Qt.WindowType.WindowStaysOnTopHint
                 | Qt.WindowType.WindowTransparentForInput)
        super().__init__(None, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self._vlines = []  # 对齐竖线 [(x, y1, y2)]
        self._hlines = []  # 对齐横线 [(y, x1, x2)]
        self._origin = QPoint(0, 0)

    def show_guides(self, screen_rect, vlines, hlines):
        if not vlines and not hlines:
            self.clear_guides()
            return
        self._origin = screen_rect.topLeft()
        self._vlines = list(vlines)
        self._hlines = list(hlines)
        if self.geometry() != screen_rect:
            self.setGeometry(screen_rect)
        if not self.isVisible():
            self.show()
        winutil.ensure_overlay_topmost(int(self.winId()))
        self.update()

    def clear_guides(self):
        if self._vlines or self._hlines or self.isVisible():
            self._vlines = []
            self._hlines = []
            self.hide()

    def paintEvent(self, e):
        if not self._vlines and not self._hlines:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        ox, oy = self._origin.x(), self._origin.y()

        glow_pen = QPen(QColor(56, 189, 248, 110), 4.0)
        core_pen = QPen(QColor(125, 211, 252, 250), 1.5)
        dot_brush = QColor(224, 242, 254, 255)

        for x, y1, y2 in self._vlines:
            lx, ly1, ly2 = x - ox, y1 - oy, y2 - oy
            p.setPen(glow_pen)
            p.drawLine(lx, ly1, lx, ly2)
            p.setPen(core_pen)
            p.drawLine(lx, ly1, lx, ly2)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(dot_brush)
            p.drawEllipse(lx - 2, ly1 - 2, 5, 5)
            p.drawEllipse(lx - 2, ly2 - 2, 5, 5)

        for y, x1, x2 in self._hlines:
            ly, lx1, lx2 = y - ox, x1 - oy, x2 - oy
            p.setPen(glow_pen)
            p.drawLine(lx1, ly, lx2, ly)
            p.setPen(core_pen)
            p.drawLine(lx1, ly, lx2, ly)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(dot_brush)
            p.drawEllipse(lx1 - 2, ly - 2, 5, 5)
            p.drawEllipse(lx2 - 2, ly - 2, 5, 5)


# ---------------------------------------------------------------- 桌面自由图标
class FreeIconWindow(QWidget):
    """从分组框拖出到桌面空白处自由放置的独立无框图标（可随意拖动、双击打开、拖回分组框或资源管理器）。"""
    def __init__(self, manager, path):
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
        super().__init__(None, flags)
        self.manager = manager
        self.path = path
        self._hovered = False
        self._press_pos = None
        self._icon = None
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMouseTracking(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self.show_context_menu)
        self.refresh_appearance()

    def refresh_appearance(self):
        s = self.manager.icon_size
        self.setFixedSize(max(92, s + 52), s + 48)
        self._icon = self.manager.icon_for(self.path)
        meta = read_file_meta(self.path)
        tips = [self.path]
        if meta["size_text"]:
            tips.append(f"大小: {meta['size_text']}")
        if meta["date_text"]:
            tips.append(f"修改日期: {meta['date_text']}")
        self.setToolTip("\n".join(tips))
        self.update()

    def enterEvent(self, e):
        self._hovered = True
        self.update()

    def leaveEvent(self, e):
        self._hovered = False
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._press_pos = e.position().toPoint()

    def mouseMoveEvent(self, e):
        if self._press_pos is None or not (e.buttons() & Qt.MouseButton.LeftButton):
            return
        if (e.position().toPoint() - self._press_pos).manhattanLength() < QApplication.startDragDistance():
            return
        self._press_pos = None
        self._start_drag()

    def mouseReleaseEvent(self, e):
        self._press_pos = None

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            winutil.open_path(self.path)

    def _start_drag(self):
        p = os.path.normpath(self.path)
        md = QMimeData()
        md.setUrls([QUrl.fromLocalFile(p)])
        md.setData(MIME_INTERNAL, p.encode("utf-8"))
        drag = QDrag(self)
        drag.setMimeData(md)
        s = self.manager.icon_size
        if self._icon and not self._icon.isNull():
            drag.setPixmap(self._icon.pixmap(s, s))
        result = drag.exec(
            Qt.DropAction.CopyAction | Qt.DropAction.MoveAction | Qt.DropAction.LinkAction,
            Qt.DropAction.CopyAction,
        )
        if result == Qt.DropAction.IgnoreAction:
            x, y = winutil.cursor_pos()
            if winutil.is_point_on_empty_desktop(x, y, allow_hwnd=int(self.winId())):
                QTimer.singleShot(0, lambda: self.manager.pin_to_desktop([self.path], QPoint(x, y)))
        elif result == Qt.DropAction.MoveAction:
            QTimer.singleShot(350, self.manager.refresh)

    def show_context_menu(self, pos):
        menu = QMenu(self)
        p = self.path
        add_action(menu, "打开", lambda: winutil.open_path(p))
        if os.path.splitext(p)[1].lower() in RUNNABLE_EXTS:
            add_action(menu, "以管理员身份运行", lambda: winutil.run_as_admin(p))
        add_action(menu, "打开文件所在位置", lambda: winutil.reveal(p))
        menu.addSeparator()
        sub = menu.addMenu("放回分组")
        for g in self.manager.group_names():
            add_action(sub, g, lambda g=g: self.manager.assign_group([p], g))
        sub.addSeparator()
        add_action(sub, "新建分组...", lambda: self.manager.new_group_dialog([p]))
        add_action(menu, "恢复自动分类", lambda: self.manager.assign_group([p], None))
        menu.addSeparator()
        add_action(menu, "搜索桌面文件", self.manager.show_search)
        add_action(menu, "设置...", self.manager.show_settings)
        menu.exec(self.mapToGlobal(pos))

    def paintEvent(self, e):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.rect().adjusted(2, 2, -2, -2)
        if self._hovered:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 48))
            painter.drawRoundedRect(r, 6, 6)

        s = self.manager.icon_size
        top_pad = 5
        if self._icon and not self._icon.isNull():
            ix = r.left() + (r.width() - s) // 2
            self._icon.paint(painter, QRect(ix, r.top() + top_pad, s, s))

        text = display_name(self.path)
        text_y = r.top() + top_pad + s + 4
        text_w = max(20, r.width() - 6)
        font = self.font()
        font.setPointSize(9)
        painter.setFont(font)
        fm = QFontMetrics(font)
        lh = fm.height()
        for i, line in enumerate(IconDelegate._wrap_two_lines(text, font, fm, text_w)):
            y = text_y + i * lh
            if y + lh > r.bottom() + 2:
                break
            lr = QRect(r.left() + 3, y, text_w, lh)
            painter.setPen(QColor(0, 0, 0, 175))
            painter.drawText(lr.translated(0, 1), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, line)
            painter.setPen(QColor(255, 255, 255))
            painter.drawText(lr, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, line)

    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(0, lambda: self.manager.sync_zorder(force=True))

    def nativeEvent(self, event_type, message):
        try:
            winutil.keep_on_desktop(message)
        except Exception:
            pass
        return False, 0
