"""Small reusable widgets: toggle switch, segmented control, styled menus, setting rows."""
from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton,
                               QVBoxLayout, QWidget)

from . import theme


class Toggle(QCheckBox):
    def __init__(self, checked=False, parent=None):
        super().__init__(parent)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)

    def sizeHint(self):
        return QSize(42, 24)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        track = QRectF(1, (self.height() - 22) / 2, 40, 22)
        p.setPen(Qt.NoPen)
        on = self.isChecked()
        p.setBrush(QColor(theme.ACCENT if on else "#3A3A46"))
        p.drawRoundedRect(track, 11, 11)
        knob = QRectF(track.right() - 19 if on else track.left() + 3, track.top() + 3, 16, 16)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(knob)


class Segmented(QFrame):
    changed = Signal(str)

    def __init__(self, options, value=None, parent=None):
        super().__init__(parent)
        self.setObjectName("seg")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(2)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.btns = {}
        for val, label in options:
            b = QPushButton(label)
            b.setCheckable(True)
            b.setProperty("kind", "seg")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, v=val: self.changed.emit(v))
            self.group.addButton(b)
            lay.addWidget(b)
            self.btns[val] = b
        self.setValue(value)

    def value(self):
        for v, b in self.btns.items():
            if b.isChecked():
                return v
        return None

    def setValue(self, v):
        if v in self.btns:
            self.btns[v].setChecked(True)


class ChipGroup(QWidget):
    """Row of pill-shaped exclusive buttons."""
    clicked = Signal(str)

    def __init__(self, options, value=None, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.group = QButtonGroup(self)
        self.btns = {}
        for val, label in options:
            b = QPushButton(label)
            b.setCheckable(True)
            b.setProperty("kind", "chip")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, v=val: self.clicked.emit(v))
            self.group.addButton(b)
            lay.addWidget(b)
            self.btns[val] = b
        lay.addStretch(1)
        self.setValue(value)

    def setValue(self, v):
        if v in self.btns:
            self.btns[v].setChecked(True)

    def value(self):
        for v, b in self.btns.items():
            if b.isChecked():
                return v

    def setEnabled(self, on):
        for b in self.btns.values():
            b.setEnabled(on)


class Menu(QMenu):
    """QMenu where actions marked keep_open run without closing the menu (for trying looks one after another)."""

    def _sticky(self, a):
        return a is not None and a.isEnabled() and a.property("keep_open") and not a.menu()

    def mouseReleaseEvent(self, e):
        a = self.actionAt(e.position().toPoint())
        if self._sticky(a):
            a.trigger()
            return
        super().mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        a = self.activeAction()
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space) and self._sticky(a):
            a.trigger()
            return
        super().keyPressEvent(e)


def keep_open(action):
    action.setProperty("keep_open", True)
    return action


def make_menu(parent=None, title=None):
    m = Menu(title, parent) if title else Menu(parent)
    m.setWindowFlags(m.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
    m.setAttribute(Qt.WA_TranslucentBackground)
    return m


def label(text, role=None, wrap=False):
    lb = QLabel(text)
    if role:
        lb.setProperty("role", role)
    lb.setWordWrap(wrap)
    return lb


def button(text, kind=None, on_click=None):
    b = QPushButton(text)
    if kind:
        b.setProperty("kind", kind)
    b.setCursor(Qt.PointingHandCursor)
    if on_click:
        b.clicked.connect(on_click)
    return b


def divider():
    f = QFrame()
    f.setObjectName("divider")
    return f


def setting_row(title, desc, control):
    """Title + description on the left, control on the right."""
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(16, 12, 16, 12)
    h.setSpacing(16)
    text = QVBoxLayout()
    text.setSpacing(2)
    text.addWidget(label(title, "h2"))
    if desc:
        text.addWidget(label(desc, "hint", wrap=True))
    h.addLayout(text, 1)
    h.addWidget(control, 0, Qt.AlignVCenter)
    return w


def group(*rows):
    """Rounded container with dividers between rows."""
    f = QFrame()
    f.setObjectName("group")
    v = QVBoxLayout(f)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(0)
    for i, r in enumerate(rows):
        if i:
            v.addWidget(divider())
        v.addWidget(r)
    return f
