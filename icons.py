"""苹果风格矢量图标库：高 DPI 圆角超椭圆托盘图标、SF 风格侧边栏徽章与托盘菜单图标。"""
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (QColor, QIcon, QLinearGradient, QPainter, QPainterPath,
                         QPen, QPixmap, QRadialGradient)


def _squircle_path(rect: QRectF, ratio: float = 0.23) -> QPainterPath:
    """绘制接近 Apple App Icon 比例的平滑圆角矩形路径。"""
    p = QPainterPath()
    r = min(rect.width(), rect.height()) * ratio
    p.addRoundedRect(rect, r, r)
    return p


def render_app_icon(size: int) -> QPixmap:
    """macOS Big Sur / Sequoia 风格的圆角渐变桌面整理图标。"""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = float(size)

    pad = s * 0.055
    bg = QRectF(pad, pad, s - 2 * pad, s - 2 * pad)
    path = _squircle_path(bg, 0.24)

    # Apple SF Blue -> Deep Indigo 柔和渐变
    grad = QLinearGradient(bg.topLeft(), bg.bottomRight())
    grad.setColorAt(0.0, QColor("#38BDF8"))
    grad.setColorAt(0.48, QColor("#007AFF"))
    grad.setColorAt(1.0, QColor("#4F46E5"))
    p.setPen(Qt.PenStyle.NoPen)
    p.fillPath(path, grad)

    # 顶部苹果玻璃高光
    p.save()
    p.setClipPath(path)
    gloss = QRadialGradient(QPointF(s * 0.35, s * 0.08), s * 0.72)
    gloss.setColorAt(0.0, QColor(255, 255, 255, 115))
    gloss.setColorAt(0.55, QColor(255, 255, 255, 24))
    gloss.setColorAt(1.0, QColor(255, 255, 255, 0))
    p.fillRect(bg, gloss)
    p.restore()

    # 精致内描边
    p.setPen(QPen(QColor(255, 255, 255, 95), max(0.9, s * 0.03)))
    p.setBrush(Qt.BrushStyle.NoBrush)
    inset = pad + max(0.5, s * 0.018)
    p.drawPath(_squircle_path(QRectF(inset, inset, s - 2 * inset, s - 2 * inset), 0.23))

    # 内部 Bento 桌面分区图形：左侧 2 枚软件圆角块 + 右上金色文件夹块 + 右下白色文件块
    m = s * 0.21
    gap = s * 0.085
    iw = s - 2 * m
    ih = s - 2 * m
    lw = iw * 0.33
    rw = iw - lw - gap
    rx = m + lw + gap
    th = ih * 0.46
    bh = ih - th - gap
    tr = max(1.6, s * 0.085)

    p.setPen(Qt.PenStyle.NoPen)

    # 左侧软件列
    dh = (ih - gap) * 0.5
    p.setBrush(QColor(255, 255, 255, 240))
    p.drawRoundedRect(QRectF(m, m, lw, dh), tr, tr)
    p.setBrush(QColor(255, 255, 255, 185))
    p.drawRoundedRect(QRectF(m, m + dh + gap, lw, dh), tr, tr)

    # 右上：Apple Amber 文件夹卡片
    fg = QLinearGradient(rx, m, rx + rw, m + th)
    fg.setColorAt(0.0, QColor("#FFD60A"))
    fg.setColorAt(1.0, QColor("#FF9F0A"))
    p.setBrush(fg)
    p.drawRoundedRect(QRectF(rx, m, rw, th), tr, tr)

    # 右下：纯白文件卡片
    p.setBrush(QColor(255, 255, 255, 248))
    p.drawRoundedRect(QRectF(rx, m + th + gap, rw, bh), tr, tr)

    if size >= 24:
        ly = m + th + gap + bh * 0.5
        p.setPen(QPen(QColor("#007AFF"), max(1.3, s * 0.055), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(rx + rw * 0.23, ly), QPointF(rx + rw * 0.77, ly))

    p.end()
    return pm


def create_app_icon() -> QIcon:
    icon = QIcon()
    for sz in (16, 20, 24, 32, 48, 64, 128):
        icon.addPixmap(render_app_icon(sz))
    return icon


def _draw_symbol(p: QPainter, name: str, s: float, color: QColor):
    pen = QPen(color, max(1.3, s * 0.09), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    if name == "gear":
        c = s * 0.5
        r_in = s * 0.14
        r_out = s * 0.27
        p.drawEllipse(QPointF(c, c), r_in, r_in)
        p.drawEllipse(QPointF(c, c), r_out, r_out)
        import math
        for i in range(8):
            ang = i * math.pi / 4.0
            p.drawLine(
                QPointF(c + math.cos(ang) * (r_out + s * 0.01), c + math.sin(ang) * (r_out + s * 0.01)),
                QPointF(c + math.cos(ang) * (r_out + s * 0.09), c + math.sin(ang) * (r_out + s * 0.09)),
            )
    elif name == "appearance":
        # 调色板/布局三格
        m = s * 0.24
        g = s * 0.08
        w = (s - 2 * m - g) * 0.5
        h = s - 2 * m
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawRoundedRect(QRectF(m, m, w, h), s * 0.07, s * 0.07)
        h2 = (h - g) * 0.5
        p.drawRoundedRect(QRectF(m + w + g, m, w, h2), s * 0.07, s * 0.07)
        c2 = QColor(color)
        c2.setAlpha(175)
        p.setBrush(c2)
        p.drawRoundedRect(QRectF(m + w + g, m + h2 + g, w, h2), s * 0.07, s * 0.07)
    elif name == "groups":
        # 文件夹轮廓
        path = QPainterPath()
        x0, y0, x1, y1 = s * 0.20, s * 0.28, s * 0.80, s * 0.74
        path.moveTo(x0, y0 + s * 0.06)
        path.lineTo(x0, y0)
        path.lineTo(x0 + s * 0.22, y0)
        path.lineTo(x0 + s * 0.30, y0 + s * 0.08)
        path.lineTo(x1, y0 + s * 0.08)
        path.lineTo(x1, y1)
        path.lineTo(x0, y1)
        path.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawPath(path)
    elif name == "sparkles":
        # 四角星（AI 规则）
        def star(cx, cy, rad):
            path = QPainterPath()
            inner = rad * 0.32
            pts = [
                (cx, cy - rad), (cx + inner, cy - inner),
                (cx + rad, cy), (cx + inner, cy + inner),
                (cx, cy + rad), (cx - inner, cy + inner),
                (cx - rad, cy), (cx - inner, cy - inner),
            ]
            path.moveTo(*pts[0])
            for pt in pts[1:]:
                path.lineTo(*pt)
            path.closeSubpath()
            return path
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawPath(star(s * 0.45, s * 0.53, s * 0.27))
        c2 = QColor(color)
        c2.setAlpha(200)
        p.setBrush(c2)
        p.drawPath(star(s * 0.73, s * 0.29, s * 0.13))
    elif name == "search":
        c = s * 0.44
        r = s * 0.22
        p.drawEllipse(QPointF(c, c), r, r)
        p.drawLine(QPointF(c + r * 0.72, c + r * 0.72), QPointF(s * 0.80, s * 0.80))
    elif name == "eye":
        path = QPainterPath()
        path.moveTo(s * 0.14, s * 0.5)
        path.quadTo(s * 0.5, s * 0.18, s * 0.86, s * 0.5)
        path.quadTo(s * 0.5, s * 0.82, s * 0.14, s * 0.5)
        p.drawPath(path)
        p.drawEllipse(QPointF(s * 0.5, s * 0.5), s * 0.11, s * 0.11)
    elif name == "power":
        p.drawArc(QRectF(s * 0.22, s * 0.24, s * 0.56, s * 0.56), 130 * 16, 280 * 16)
        p.drawLine(QPointF(s * 0.5, s * 0.16), QPointF(s * 0.5, s * 0.48))


def create_sidebar_badge(symbol: str, color_top: str, color_bot: str, size: int = 24) -> QIcon:
    """macOS 系统设置侧边栏风格：彩色圆角方块徽章 + 居中白色图标。"""
    icon = QIcon()
    for scale in (1, 2):
        sz = size * scale
        pm = QPixmap(sz, sz)
        pm.fill(Qt.GlobalColor.transparent)
        pm.setDevicePixelRatio(scale)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(0.5, 0.5, size - 1.0, size - 1.0)
        grad = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        grad.setColorAt(0.0, QColor(color_top))
        grad.setColorAt(1.0, QColor(color_bot))
        p.setPen(Qt.PenStyle.NoPen)
        p.fillPath(_squircle_path(rect, 0.26), grad)
        _draw_symbol(p, symbol, float(size), QColor("#FFFFFF"))
        p.end()
        icon.addPixmap(pm)
    return icon


def create_menu_icon(symbol: str, color: str = "#3A3A3C", size: int = 16) -> QIcon:
    """macOS 托盘菜单细线条矢量图标。"""
    icon = QIcon()
    for scale in (1, 2):
        sz = size * scale
        pm = QPixmap(sz, sz)
        pm.fill(Qt.GlobalColor.transparent)
        pm.setDevicePixelRatio(scale)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        _draw_symbol(p, symbol, float(size), QColor(color))
        p.end()
        icon.addPixmap(pm)
    return icon
