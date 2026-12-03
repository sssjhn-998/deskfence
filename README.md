# 桌面管理器 DeskFence

DeskFence 是一款 Windows 桌面整理工具。它将桌面快捷方式、文件夹和文件按规则归类，在桌面上显示可拖动的分组。

- 常用软件快捷方式自动在左侧补位，AI 软件、文件夹和文件显示在右侧分组框。
- 分组框可缩放、折叠和磁吸对齐，支持图标和详细列表视图，以及文件筛选和排序。
- 按 `Ctrl+Alt+F` 搜索桌面项目，双击桌面空白处隐藏或恢复分组。
- 双击系统托盘图标打开设置，管理自定义分组、分类规则、外观和登录自启动。

自动归类只改变显示方式。将项目拖到资源管理器文件夹会移动文件，按 `Delete` 会将选中的文件移到回收站。配置保存在 `%APPDATA%\DeskFence`。从托盘菜单退出时，程序会恢复 Windows 桌面图标。

## 从源码运行

在 Windows 10 或 11 的 PowerShell 中运行。以下命令使用 64 位 Python 3.12。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

## 构建便携版

```powershell
.\.venv\Scripts\python.exe -m pip install PyInstaller
.\.venv\Scripts\python.exe build_icon.py DeskFence.ico
.\.venv\Scripts\python.exe -m PyInstaller --noconsole --onefile --name DeskFence --icon DeskFence.ico main.py
```

构建输出为 `dist\DeskFence.exe`。

## 许可证

本项目采用 [GNU GPL v3.0](LICENSE)。图形界面使用 [PyQt6](https://www.riverbankcomputing.com/software/pyqt)。
