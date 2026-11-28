"""History window: search, review and reuse past dictations."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPlainTextEdit, QVBoxLayout)

from .. import pipeline
from . import icons, theme
from .widgets import button, label

LANG = {"tanglish": "Tanglish", "english": "English", "tamil": "Tamil", "keep": "Keep"}


class HistoryDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("VOX History")
        self.setWindowIcon(icons.app_icon())
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.resize(900, 600)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 20)
        root.setSpacing(14)
        head = QHBoxLayout()
        head.addWidget(label("History", "h1"))
        self.count = label("", "muted")
        head.addWidget(self.count)
        head.addStretch(1)
        self.search = QLineEdit(placeholderText="Search your dictations…")
        self.search.setFixedWidth(300)
        self.search.textChanged.connect(self._filter)
        head.addWidget(self.search)
        root.addLayout(head)

        body = QHBoxLayout()
        body.setSpacing(16)
        self.list = QListWidget()
        self.list.setFixedWidth(340)
        self.list.currentItemChanged.connect(self._select)
        body.addWidget(self.list)

        detail = QFrame(objectName="group")
        dv = QVBoxLayout(detail)
        dv.setContentsMargins(18, 16, 18, 16)
        dv.setSpacing(8)
        self.meta = label("", "hint")
        dv.addWidget(self.meta)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setFont(theme.font(11))
        dv.addWidget(self.text, 3)
        dv.addWidget(label("WHAT VOX HEARD", "section"))
        self.heard = QPlainTextEdit()
        self.heard.setReadOnly(True)
        self.heard.setFont(theme.font(9.5))
        self.heard.setStyleSheet(f"color:{theme.MUTED};")
        dv.addWidget(self.heard, 1)
        row = QHBoxLayout()
        self.flash = label("", "hint")
        row.addWidget(self.flash)
        row.addStretch(1)
        row.addWidget(button("Delete", "danger", self._delete))
        row.addWidget(button("Copy text", "primary", self._copy))
        dv.addLayout(row)
        body.addWidget(detail, 1)
        root.addLayout(body, 1)

        foot = QHBoxLayout()
        foot.addStretch(1)
        foot.addWidget(button("Clear all history", "danger", self._clear))
        root.addLayout(foot)
        self.reload()

    def reload(self):
        self.entries = pipeline.load_history()
        self.list.clear()
        for idx in range(len(self.entries) - 1, -1, -1):
            e = self.entries[idx]
            snippet = (e.get("text") or "").replace("\n", " ")
            snippet = snippet[:70] + ("…" if len(snippet) > 70 else "")
            when = e.get("ts", "")[5:16].replace("-", "/")
            it = QListWidgetItem(f"{snippet}\n{when}  ·  {e.get('mode', '').title()}  ·  "
                                 f"{LANG.get(e.get('output_language', ''), '')}")
            it.setData(Qt.UserRole, idx)
            self.list.addItem(it)
        self.count.setText(f"{len(self.entries)} dictations")
        if self.list.count():
            self.list.setCurrentRow(0)
        else:
            self.text.setPlainText("Nothing here yet — your dictations will appear here.")
            self.heard.clear()
            self.meta.setText("")

    def _filter(self, q):
        q = q.lower().strip()
        for i in range(self.list.count()):
            it = self.list.item(i)
            e = self.entries[it.data(Qt.UserRole)]
            hay = f"{e.get('text', '')} {e.get('transcript', '')}".lower()
            it.setHidden(bool(q) and q not in hay)

    def _current(self):
        it = self.list.currentItem()
        return (it.data(Qt.UserRole), self.entries[it.data(Qt.UserRole)]) if it else (None, None)

    def _select(self, *_):
        _, e = self._current()
        if not e:
            return
        self.meta.setText(f"{e.get('ts', '')}   ·   {e.get('mode', '').title()}   ·   "
                          f"{LANG.get(e.get('output_language', ''), '')}")
        self.text.setPlainText(e.get("text", ""))
        self.heard.setPlainText(e.get("transcript", ""))
        self.flash.setText("")

    def _copy(self):
        _, e = self._current()
        if e:
            QGuiApplication.clipboard().setText(e.get("text", ""))
            self.flash.setText("Copied ✓")

    def _delete(self):
        idx, e = self._current()
        if e is None:
            return
        del self.entries[idx]
        pipeline.write_history(self.entries)
        self.reload()

    def _clear(self):
        if QMessageBox.question(self, "Clear history", "Delete all saved dictations? This can't be undone.") \
                == QMessageBox.Yes:
            pipeline.write_history([])
            self.reload()
