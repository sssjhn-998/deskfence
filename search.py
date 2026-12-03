"""搜索窗口：按名称/分组模糊搜索桌面上的所有项目。"""
from PyQt6.QtCore import QEvent, QSize, Qt
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import QLabel, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

import winutil
from classifier import display_name
from fence import ROLE_PATH


class SearchWindow(QWidget):
    def __init__(self, manager):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint)
        self.manager = manager
        self.setWindowTitle("搜索桌面文件")
        self.resize(560, 440)
        lay = QVBoxLayout(self)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("输入名称或分组名搜索，空格分隔多个关键词")
        self.edit.setClearButtonEnabled(True)
        self.edit.setStyleSheet("font-size: 15px; padding: 6px;")
        self.list = QListWidget()
        self.list.setIconSize(QSize(24, 24))
        hint = QLabel("Enter 打开 · Ctrl+Enter 打开所在位置 · ↑↓ 选择 · Esc 关闭")
        hint.setStyleSheet("color: gray;")
        lay.addWidget(self.edit)
        lay.addWidget(self.list, 1)
        lay.addWidget(hint)

        self.edit.textChanged.connect(self.refresh)
        self.edit.installEventFilter(self)
        self.list.itemActivated.connect(lambda it: self._open(it, reveal=False))

    def refresh(self):
        terms = self.edit.text().casefold().split()
        self.list.clear()
        entries = sorted(self.manager.items.items(), key=lambda kv: display_name(kv[0]).casefold())
        for path, group in entries:
            name = display_name(path)
            hay = f"{name} {group} {path}".casefold()
            if all(t in hay for t in terms):
                it = QListWidgetItem(self.manager.icon_for(path), f"{name}      〔{group}〕")
                it.setData(ROLE_PATH, path)
                it.setToolTip(path)
                self.list.addItem(it)
        if self.list.count():
            self.list.setCurrentRow(0)

    def _open(self, item, reveal):
        if item is None:
            return
        path = item.data(ROLE_PATH)
        (winutil.reveal if reveal else winutil.open_path)(path)
        self.hide()

    def eventFilter(self, obj, e):
        if obj is self.edit and e.type() == QEvent.Type.KeyPress:
            key = e.key()
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                ctrl = bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier)
                self._open(self.list.currentItem(), reveal=ctrl)
                return True
            if key in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                row = self.list.currentRow() + (1 if key == Qt.Key.Key_Down else -1)
                if 0 <= row < self.list.count():
                    self.list.setCurrentRow(row)
                return True
        return super().eventFilter(obj, e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.hide()
        else:
            super().keyPressEvent(e)

    def show_search(self):
        self.edit.clear()
        self.refresh()
        area = QGuiApplication.primaryScreen().availableGeometry()
        self.move(area.center().x() - self.width() // 2, area.top() + area.height() // 5)
        self.show()
        self.raise_()
        self.activateWindow()
        self.edit.setFocus()
