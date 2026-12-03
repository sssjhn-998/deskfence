"""分类规则：
- 软件（普通）：直接放在桌面左侧无框区自动补位
- AI 软件：单独聚在一起
- 文件夹：所有文件夹（及指向文件夹的快捷方式）
- 文件：所有其他文件（文档、图片、压缩包、代码、安装包等统一放一起）

规则保存在 %APPDATA%\\DeskFence\\rules.json，修改后在托盘菜单点“重新加载规则”。
"""
import os
import struct

from config import RULES_FILE, load_json, save_json

RULES_VERSION = 2

GROUP_SOFTWARE = "软件"
GROUP_AI = "AI 软件"
GROUP_FOLDERS = "文件夹"
GROUP_FILES = "文件"

BUILTIN_GROUPS = (GROUP_SOFTWARE, GROUP_AI, GROUP_FOLDERS, GROUP_FILES)

DEFAULT_RULES = {
    "version": RULES_VERSION,
    "_说明": "普通软件自动排在桌面左侧无框区自动补位；命中 ai_keywords 的软件归入“AI 软件”；文件夹归入“文件夹”；其余全部文件归入“文件”。修改后在托盘菜单点“重新加载规则”。",
    "software_exts": [".lnk", ".exe", ".url", ".appref-ms"],
    "installer_keywords": ["setup", "install", "安装", "installer", "unins"],
    "ai_keywords": [
        "chatgpt", "openai", "gemini", "deepseek", "claude", "kimi", "豆包", "doubao",
        "通义", "qwen", "文心", "copilot", "perplexity", "hermes", "cc switch",
        "cherry studio", "ollama", "lm studio", "元宝", "智谱", "chatglm", "codex", "grok",
    ],
    "ignore_names": ["desktop.ini", "thumbs.db"],
}

SHORTCUT_EXTS = {".lnk", ".url", ".appref-ms"}
RUNNABLE_TARGET_EXTS = {".exe", ".bat", ".cmd", ".com", ".msc", ".cpl", ".lnk", ".url", ".appref-ms"}


def load_rules():
    rules = load_json(RULES_FILE, DEFAULT_RULES)
    if rules.get("version") != RULES_VERSION:
        # 旧版细分规则自动备份并迁移到精简版规则
        if os.path.exists(RULES_FILE):
            try:
                os.replace(RULES_FILE, RULES_FILE + ".v1.bak")
            except OSError:
                pass
        rules = load_json(RULES_FILE, DEFAULT_RULES)
        save_json(RULES_FILE, rules)
    elif not os.path.exists(RULES_FILE):
        save_json(RULES_FILE, rules)
    return rules


def display_name(path):
    name = os.path.basename(path.rstrip("\\/")) or path
    stem, ext = os.path.splitext(name)
    if ext.lower() in SHORTCUT_EXTS and stem:
        return stem
    return name


# ---------------------------------------------------------------- 快捷方式解析
def resolve_lnk(path):
    """解析 .lnk 的目标路径（纯 Python 读取二进制格式，失败返回空串）。"""
    try:
        with open(path, "rb") as f:
            data = f.read(1 << 16)
        if len(data) < 0x4C or struct.unpack_from("<I", data, 0)[0] != 0x4C:
            return ""
        flags = struct.unpack_from("<I", data, 0x14)[0]
        pos = 0x4C
        if flags & 0x1:  # HasLinkTargetIDList
            pos += 2 + struct.unpack_from("<H", data, pos)[0]
        if not flags & 0x2:  # HasLinkInfo
            return ""
        li = pos
        _size, hdr_size, li_flags, _vol, base_off, _net, suffix_off = struct.unpack_from("<7I", data, li)
        if not li_flags & 0x1:
            return ""

        def cstr(off, wide):
            if wide:
                end = off
                while end + 1 < len(data) and data[end:end + 2] != b"\0\0":
                    end += 2
                return data[off:end].decode("utf-16-le", "ignore")
            end = data.find(b"\0", off)
            return data[off:end if end >= 0 else len(data)].decode("mbcs", "ignore")

        if hdr_size >= 0x24:
            base_u, suffix_u = struct.unpack_from("<2I", data, li + 0x1C)
            base = cstr(li + base_u, True)
            suffix = cstr(li + suffix_u, True) if suffix_u else ""
        else:
            base = cstr(li + base_off, False)
            suffix = cstr(li + suffix_off, False) if suffix_off else ""
        if suffix and not base.endswith("\\"):
            base += "\\"
        return base + suffix
    except Exception:
        return ""


def resolve_url(path):
    try:
        with open(path, "rb") as f:
            text = f.read(8192).decode("mbcs", "ignore")
        for line in text.splitlines():
            if line.strip().lower().startswith("url="):
                return line.split("=", 1)[1].strip()
    except Exception:
        pass
    return ""


# ---------------------------------------------------------------- 分类器
class Classifier:
    def __init__(self, rules):
        self.set_rules(rules)

    def set_rules(self, rules):
        self.rules = rules
        self.sw_exts = {e.lower() for e in rules.get("software_exts", [])}
        self.installer_kws = [k.lower() for k in rules.get("installer_keywords", [])]
        self.ai_kws = [k.lower() for k in rules.get("ai_keywords", [])]
        self.ignore_names = {n.lower() for n in rules.get("ignore_names", [])}

    def group_order(self):
        """所有自动分组的显示顺序。"""
        return list(BUILTIN_GROUPS)

    def is_ignored(self, name):
        n = name.lower()
        return n in self.ignore_names or n.startswith("~$")

    def classify(self, path):
        name = os.path.basename(path)
        stem, ext = os.path.splitext(name.lower())
        if os.path.isdir(path):
            return GROUP_FOLDERS

        if ext in self.sw_exts:
            if ext == ".exe" and any(k in stem for k in self.installer_kws):
                return GROUP_FILES
            target = ""
            if ext == ".lnk":
                target = resolve_lnk(path)
                group = self._file_like_target(target)
                if group:
                    return group
            elif ext == ".url":
                target = resolve_url(path)

            # 名称或目标路径命中 AI 关键词 -> 归入 AI 软件
            for text in (stem, target.lower()):
                if text and any(k in text for k in self.ai_kws):
                    return GROUP_AI
            return GROUP_SOFTWARE

        return GROUP_FILES

    def _file_like_target(self, target):
        """快捷方式指向文件夹或普通文件时，归入文件夹或文件。"""
        if not target or len(target) < 3 or target[1] != ":":
            return None
        t_ext = os.path.splitext(target)[1].lower()
        if t_ext in self.sw_exts or t_ext in RUNNABLE_TARGET_EXTS:
            return None
        try:
            if os.path.isdir(target):
                return GROUP_FOLDERS
            if t_ext:
                return GROUP_FILES
        except OSError:
            pass
        return None
