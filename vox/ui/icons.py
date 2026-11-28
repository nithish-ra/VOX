"""Vector icons drawn with QPainter, so they stay crisp at any DPI."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap

from . import theme


def _pen(color, w):
    return QPen(QColor(color), w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)


def mic(p, c: QPointF, s, color):
    p.save()
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawRoundedRect(QRectF(c.x() - s * .17, c.y() - s * .46, s * .34, s * .57), s * .17, s * .17)
    p.setPen(_pen(color, s * .1))
    p.setBrush(Qt.NoBrush)
    p.drawArc(QRectF(c.x() - s * .32, c.y() - s * .30, s * .64, s * .56), 200 * 16, 140 * 16)
    p.drawLine(QPointF(c.x(), c.y() + s * .27), QPointF(c.x(), c.y() + s * .43))
    p.restore()


def stop(p, c, s, color):
    p.save()
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    h = s * .26
    p.drawRoundedRect(QRectF(c.x() - h, c.y() - h, 2 * h, 2 * h), s * .07, s * .07)
    p.restore()


def check(p, c, s, color):
    p.save()
    p.setPen(_pen(color, s * .11))
    path = QPainterPath(QPointF(c.x() - s * .26, c.y() + s * .01))
    path.lineTo(c.x() - s * .07, c.y() + s * .2)
    path.lineTo(c.x() + s * .28, c.y() - s * .19)
    p.drawPath(path)
    p.restore()


def cross(p, c, s, color, w=None):
    p.save()
    p.setPen(_pen(color, w or s * .1))
    d = s * .2
    p.drawLine(QPointF(c.x() - d, c.y() - d), QPointF(c.x() + d, c.y() + d))
    p.drawLine(QPointF(c.x() + d, c.y() - d), QPointF(c.x() - d, c.y() + d))
    p.restore()


def bang(p, c, s, color):
    p.save()
    p.setPen(_pen(color, s * .11))
    p.drawLine(QPointF(c.x(), c.y() - s * .24), QPointF(c.x(), c.y() + s * .06))
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    r = s * .065
    p.drawEllipse(QPointF(c.x(), c.y() + s * .23), r, r)
    p.restore()


def dots(p, c, s, color):
    p.save()
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    r = s * .06
    for dx in (-s * .2, 0, s * .2):
        p.drawEllipse(QPointF(c.x() + dx, c.y()), r, r)
    p.restore()


def chevron(p, c, s, color):
    p.save()
    p.setPen(_pen(color, s * .13))
    path = QPainterPath(QPointF(c.x() - s * .22, c.y() - s * .1))
    path.lineTo(c.x(), c.y() + s * .12)
    path.lineTo(c.x() + s * .22, c.y() - s * .1)
    p.drawPath(path)
    p.restore()


def app_pixmap(size=256, color=theme.ACCENT, glyph="mic"):
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    g = QLinearGradient(0, 0, size, size)
    base = QColor(color)
    g.setColorAt(0, base.lighter(125))
    g.setColorAt(1, base.darker(115))
    p.setPen(Qt.NoPen)
    p.setBrush(g)
    m = size * .04
    p.drawEllipse(QRectF(m, m, size - 2 * m, size - 2 * m))
    c = QPointF(size / 2, size / 2)
    {"mic": mic, "stop": stop}[glyph](p, c, size * .56, "#FFFFFF")
    p.end()
    return pm


def app_icon(color=theme.ACCENT, glyph="mic"):
    icon = QIcon()
    for s in (16, 20, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(app_pixmap(s, color, glyph))
    return icon
