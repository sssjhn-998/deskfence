import sys
import uuid
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMenu, QMessageBox

from classifier import GROUP_FILES
from config import ensure_dir
from fence import ROLE_PATH
from manager import DeskManager


def select(window, paths):
    window.list.clearSelection()
    for row in range(window.list.count()):
        item = window.list.item(row)
        item.setSelected(Path(item.data(ROLE_PATH)) in paths)


def main():
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    ensure_dir()
    folder = Path(sys.argv[1])
    unique = uuid.uuid4().hex
    first, second, third, kept = [folder / f"回收测试-{unique}-{index}.txt" for index in range(4)]
    for path in (first, second, third, kept):
        path.write_text("test fixture", encoding="utf-8")

    with patch("winutil.desktop_dirs", return_value=[str(folder)]):
        manager = DeskManager()
    manager.refresh()
    window = manager.fences[GROUP_FILES]
    select(window, {first})
    with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel) as question:
        QTest.keyClick(window.list, Qt.Key.Key_Delete, Qt.KeyboardModifier.ShiftModifier)
        question.assert_not_called()
    assert first.exists()

    with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel) as question, \
            patch.object(QMessageBox, "warning") as warning:
        QTest.keyClick(window.list, Qt.Key.Key_Delete)
        question.assert_not_called()
        app.processEvents()
        assert not first.exists() and str(first) not in manager.items
        warning.assert_not_called()

        window.set_view_mode("list")
        app.processEvents()
        select(window, {second, third})
        index = next(row for row in range(window.list.count())
                     if Path(window.list.item(row).data(ROLE_PATH)) == second)
        point = window.list.visualItemRect(window.list.item(index)).center()

        def run_menu(menu, position):
            action = next(a for a in menu.actions() if a.text() == "移到回收站\tDelete")
            action.trigger()

        with patch.object(QMenu, "exec", run_menu):
            window.show_context_menu(point)
            question.assert_called_once()
            assert second.exists() and third.exists()
            question.return_value = QMessageBox.StandardButton.Yes
            window.show_context_menu(point)
        app.processEvents()
        assert not second.exists() and not third.exists() and kept.exists()
        assert set(manager.items) == {str(kept)}
        warning.assert_not_called()

    print("QT_RESULT=direct Delete without prompt, context menu confirm and cancel, multiselect, refresh")
    print("RECYCLED=" + "|".join(path.name for path in (first, second, third)))


if __name__ == "__main__":
    main()
