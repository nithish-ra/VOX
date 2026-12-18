"""Comic-style speech bubble from the pet: summaries, reply suggestions (click to paste), smart-copy offers.

It never takes keyboard focus, so a clicked reply is pasted back into the app you were using.
"""
import math

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from .. import winutil
from . import theme
from .placement import place_beside
from .widgets import ChipGroup, button, label

MARGIN = 16          # room for the tail + shadow around the bubble body
WIDTH = 400
SOURCE_TEXT = {"selection": "from your selection", "window": "from this window", "snip": "from your snip",
               "copied": "from what you copied"}


class ReplyCard(QFrame):
    clicked = Signal(str)
    copy = Signal(str)

    def __init__(self, text, n):
        super().__init__(objectName="replycard")
        self.text = text
        self.setAttribute(Qt.WA_Hover)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("Click to paste this into your app")
        self.setStyleSheet(
            f"QFrame#replycard {{ background: {theme.SURFACE2}; border: 1px solid transparent; border-radius: 12px; }}"
            f"QFrame#replycard:hover {{ border: 1px solid {theme.ACCENT}; background: {theme.HOVER}; }}")
        h = QHBoxLayout(self)
        h.setContentsMargins(12, 10, 8, 10)
        h.setSpacing(8)
        num = QLabel(str(n))
        num.setFixedWidth(14)
        num.setStyleSheet(f"color: {theme.ACCENT}; font-weight: 700;")
        h.addWidget(num, 0, Qt.AlignTop)
        t = QLabel(text)
        t.setWordWrap(True)
        t.setStyleSheet(f"color: {theme.TEXT}; font-size: 10pt;")
        t.setAttribute(Qt.WA_TransparentForMouseEvents)
        h.addWidget(t, 1)
        cp = button("Copy", "ghost", lambda: self.copy.emit(self.text))
        cp.setToolTip("Copy without pasting")
        h.addWidget(cp, 0, Qt.AlignTop)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit(self.text)


class AssistBubble(QWidget):
    pasteRequested = Signal(str)
    copyRequested = Signal(str)
    switchRequested = Signal(str)        # "summary" | "reply" — same content, other mode
    toneRequested = Signal(str)
    moreRequested = Signal()
    sayIdeaRequested = Signal()
    offerChosen = Signal(str)            # smart-copy offer: "summary" | "reply"
    replaceRequested = Signal(str)       # change-by-voice preview: put this text in place of the selection
    speakRequested = Signal(str)         # 🔊 read this bubble aloud
    followUpRequested = Signal()         # ask mode: ask another question about the same thing
    reminderAction = Signal(str)         # wellbeing reminder button: "done" | "start" | "snooze" | "skip" | "end"
    closed = Signal()

    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setFixedWidth(WIDTH + 2 * MARGIN)
        self.accent = QColor(theme.ACCENT)
        self.anchor = None               # global QRect of the pet: the tail points at it
        self.kind = None
        self.read_text = ""              # what 🔊 / Ctrl+Alt+T reads when this bubble is open
        self._noact = False
        self.auto_close = QTimer(self, singleShot=True, timeout=self.dismiss)

        root = QVBoxLayout(self)
        root.setContentsMargins(MARGIN + 14, MARGIN + 12, MARGIN + 14, MARGIN + 12)
        root.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(8)
        self.title = label("", "h2")
        self.title.setWordWrap(True)
        head.addWidget(self.title, 1)
        x = button("✕", "ghost", self.dismiss)
        x.setFixedWidth(30)
        x.setToolTip("Close (Esc)")
        head.addWidget(x, 0, Qt.AlignTop)
        root.addLayout(head)
        self.meta = label("", "hint")
        self.meta.setWordWrap(True)
        root.addWidget(self.meta)

        self.body_host = QWidget()
        self.body = QVBoxLayout(self.body_host)
        self.body.setContentsMargins(0, 0, 4, 0)
        self.body.setSpacing(8)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setWidget(self.body_host)
        self.scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        root.addWidget(self.scroll)

        self.tones = ChipGroup([("casual", "Casual"), ("friendly", "Friendly"), ("formal", "Formal")])
        self.tones.clicked.connect(self.toneRequested.emit)
        root.addWidget(self.tones)

        self.foot = QHBoxLayout()
        self.foot.setSpacing(8)
        root.addLayout(self.foot)
        self.status = label("", "hint")
        root.addWidget(self.status)

    # ---------- content ----------
    def _clear(self):
        # detach old widgets right away (not just deleteLater) so they can't affect the new size
        for lay in (self.body, self.foot):
            while lay.count():
                it = lay.takeAt(0)
                w = it.widget()
                if w:
                    w.hide()
                    w.setParent(None)
                    w.deleteLater()
        self.status.setText("")
        self.tones.hide()
        self.meta.show()                 # (a reminder hides an empty meta line)
        self.read_text = ""

    def _speak_btn(self):
        b = button("🔊", "ghost", lambda: self.speakRequested.emit(self.read_text))
        b.setFixedWidth(40)
        b.setToolTip("Read aloud (press again to stop)")
        return b

    def _foot(self, *buttons):
        for b in buttons:
            self.foot.addWidget(b)
        self.foot.addStretch(1)

    def show_loading(self, kind, source, anchor):
        self._clear()
        self.kind = kind
        self.title.setText("Reading…" if kind == "summary" else "Thinking of replies…")
        self.meta.setText(SOURCE_TEXT.get(source, ""))
        self.body.addWidget(label("One moment — Esc to cancel.", "muted"))
        self._present(anchor)

    def show_result(self, res, anchor, tone=None):
        self._clear()
        self.kind = res.kind
        self.auto_close.stop()
        meta = SOURCE_TEXT.get(res.source, "")
        if res.kind == "summary":
            self.title.setText(res.title or "Summary")
            self.meta.setText(f"Summary {meta} · {res.seconds:.1f}s" + (f" · {res.note}" if res.note else ""))
            txt = QLabel(_html(res.summary))
            txt.setWordWrap(True)
            txt.setTextFormat(Qt.RichText)
            txt.setTextInteractionFlags(Qt.TextSelectableByMouse)
            txt.setStyleSheet(f"color: {theme.TEXT}; font-size: 10pt;")
            self.body.addWidget(txt)
            if res.actions:
                head = QLabel("To do")
                head.setStyleSheet(f"color: {theme.ACCENT}; font-weight: 700; font-size: 9pt; margin-top: 4px;")
                self.body.addWidget(head)
                todo = QLabel(_html("\n".join(f"- {a}" for a in res.actions)))
                todo.setWordWrap(True)
                todo.setTextFormat(Qt.RichText)
                todo.setStyleSheet(f"color: {theme.TEXT}; font-size: 10pt;")
                self.body.addWidget(todo)
            full = res.summary + ("\n\nTo do:\n" + "\n".join(f"- {a}" for a in res.actions) if res.actions else "")
            self.read_text = full
            self._foot(button("Copy", None, lambda: self.copyRequested.emit(full)),
                       button("Reply ideas", "primary", lambda: self.switchRequested.emit("reply")),
                       self._speak_btn())
        else:
            self.title.setText("Reply ideas")
            self.meta.setText((res.context + " · " if res.context else "") + "click one to paste it"
                              + (f" · {res.note}" if res.note else ""))
            for i, r in enumerate(res.replies, 1):
                card = ReplyCard(r, i)
                card.clicked.connect(self.pasteRequested.emit)
                card.copy.connect(self.copyRequested.emit)
                self.body.addWidget(card)
            self.tones.show()
            if tone:
                self.tones.setValue(tone)
            self.read_text = ". ".join(f"Option {i}: {r}" for i, r in enumerate(res.replies, 1))
            self._foot(button("🎤 Say your idea", "primary", self.sayIdeaRequested.emit),
                       button("More", None, self.moreRequested.emit),
                       button("Summarize", "ghost", lambda: self.switchRequested.emit("summary")),
                       self._speak_btn())
        self._present(anchor)

    def show_note(self, title, msg, anchor, extra=""):
        """A simple message bubble (e.g. 'Say what to change…')."""
        self._clear()
        self.kind = "note"
        self.title.setText(title)
        self.meta.setText(extra)
        self.body.addWidget(label(msg, "muted", wrap=True))
        self._present(anchor)

    def show_edit_preview(self, new_text, instruction, seconds, anchor):
        """Change-by-voice with preview on: show the new text, Replace / Copy / Cancel."""
        self._clear()
        self.kind = "edit"
        self.title.setText("Changed text")
        self.meta.setText(f"“{instruction}” · {seconds:.1f}s")
        txt = QLabel(new_text)
        txt.setWordWrap(True)
        txt.setTextInteractionFlags(Qt.TextSelectableByMouse)
        txt.setStyleSheet(f"color: {theme.TEXT}; font-size: 10pt; background: {theme.SURFACE2};"
                          f"border-radius: 10px; padding: 10px;")
        self.body.addWidget(txt)
        self.read_text = new_text
        self._foot(button("Replace", "primary", lambda: self.replaceRequested.emit(new_text)),
                   button("Copy", None, lambda: self.copyRequested.emit(new_text)),
                   button("Cancel", "ghost", self.dismiss), self._speak_btn())
        self._present(anchor)

    def show_answer(self, question, answer, seconds, anchor, context_chars=0):
        """Ask mode: the answer, with Paste / Copy / Ask follow-up / 🔊."""
        self._clear()
        self.kind = "ask"
        self.auto_close.stop()
        self.title.setText(f"“{question}”" if len(question) <= 90 else f"“{question[:87]}…”")
        self.meta.setText((f"about your selection ({context_chars:,} characters) · " if context_chars else "")
                          + f"{seconds:.1f}s")
        txt = QLabel(_html(answer))
        txt.setWordWrap(True)
        txt.setTextFormat(Qt.RichText)
        txt.setTextInteractionFlags(Qt.TextSelectableByMouse)
        txt.setStyleSheet(f"color: {theme.TEXT}; font-size: 10pt;")
        self.body.addWidget(txt)
        self.read_text = answer
        paste = button("Paste", None, lambda: self.pasteRequested.emit(answer))
        paste.setToolTip("Paste the answer into your app")
        self._foot(button("🎤 Ask follow-up", "primary", self.followUpRequested.emit), paste,
                   button("Copy", "ghost", lambda: self.copyRequested.emit(answer)), self._speak_btn())
        self._present(anchor)

    def show_reminder(self, emoji, title, msg, buttons, anchor, meta="", auto_close_ms=45000):
        """Wellbeing reminder. buttons: [(label, kind, action)] -> reminderAction(action)."""
        self._clear()
        self.kind = "reminder"
        self.title.setText(f"{emoji}  {title}")
        self.meta.setText(meta)
        self.meta.setVisible(bool(meta))
        self.body.addWidget(label(msg, "muted", wrap=True))
        self._foot(*[button(text, kind, lambda _=False, a=action: self.reminderAction.emit(a))
                     for text, kind, action in buttons])
        self._present(anchor)
        self.auto_close.start(auto_close_ms)            # ignored -> it just goes away (and is rescheduled)

    def show_countdown(self, emoji, title, msg, anchor):
        """A break / eye-rest timer. Update it with set_countdown()."""
        self._clear()
        self.kind = "countdown"
        self.auto_close.stop()
        self.title.setText(f"{emoji}  {title}")
        self.meta.setText(msg)
        self._clock = QLabel("")
        self._clock.setAlignment(Qt.AlignCenter)
        self._clock.setStyleSheet(f"color: {theme.ACCENT}; font-size: 26pt; font-weight: 700;")
        self.body.addWidget(self._clock)
        self._foot(button("End early", "ghost", lambda: self.reminderAction.emit("end")))
        self._present(anchor)

    def set_countdown(self, seconds):
        if self.kind == "countdown":
            m, s = divmod(max(0, math.ceil(seconds)), 60)     # round up: shows 5:00 at the start, 0:00 only at the end
            self._clock.setText(f"{m}:{s:02d}")

    def show_listening(self, msg="say what you want to reply"):
        """While you dictate your reply idea (or a follow-up question)."""
        self.status.setText(f"<span style='color:{theme.REC}'>● Listening — {msg}, "
                            f"then press the talk key again</span>")

    def show_busy(self, msg):
        self.status.setText(msg)

    def show_error(self, msg, anchor):
        self._clear()
        self.title.setText("Couldn't do that")
        self.meta.setText("")
        self.body.addWidget(label(msg, "muted", wrap=True))
        self._foot(button("Close", None, self.dismiss))
        self._present(anchor)
        self.auto_close.start(8000)

    def show_offer(self, chars, anchor):
        """Smart copy: a small, polite offer after you copy a long text."""
        self._clear()
        self.kind = "offer"
        self.title.setText("Want help with that?")
        self.meta.setText(f"You copied {chars:,} characters.")
        self._foot(button("Summarize", "primary", lambda: self.offerChosen.emit("summary")),
                   button("Reply ideas", None, lambda: self.offerChosen.emit("reply")),
                   button("No thanks", "ghost", self.dismiss))
        self._present(anchor)
        self.auto_close.start(8000)

    def flash(self, msg):
        self.status.setText(msg)

    def dismiss(self):
        self.auto_close.stop()
        was = self.isVisible()
        self.hide()
        if was:
            self.closed.emit()

    # ---------- placement + painting ----------
    def _fit(self):
        """Size the scrolling area to its content (wrapped text needs the real width to measure)."""
        self.body.activate()
        width = WIDTH - 28 - 6                       # bubble inner width minus scrollbar room
        lay = self.body_host.layout()
        h = lay.totalHeightForWidth(width) if lay.hasHeightForWidth() else lay.totalSizeHint().height()
        h = max(h, lay.totalSizeHint().height() if not lay.hasHeightForWidth() else 0)
        self.scroll.setFixedHeight(max(40, min(h + 6, 340)))
        self.adjustSize()

    def _present(self, anchor):
        if anchor is not None:
            self.anchor = anchor
        self._fit()
        if self.anchor is not None:
            place_beside(self, self.anchor, ("above", "left", "right", "below"), gap=2)
        self.show()
        self.raise_()
        self.update()
        QTimer.singleShot(0, self._refit)            # once laid out on screen, measure again

    def _refit(self):
        before = self.height()
        self._fit()
        if self.height() != before and self.anchor is not None:
            place_beside(self, self.anchor, ("above", "left", "right", "below"), gap=2)
        self.update()

    def showEvent(self, e):
        super().showEvent(e)
        if not self._noact:
            try:
                winutil.no_activate(int(self.winId()))
                self._noact = True
            except Exception:
                pass

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        body = QRectF(self.rect()).adjusted(MARGIN, MARGIN, -MARGIN, -MARGIN)
        path = QPainterPath()
        path.addRoundedRect(body, 18, 18)
        tail = self._tail(body)
        if tail is not None:
            t = QPainterPath()
            t.addPolygon(tail)
            path = path.united(t)
        for i in range(1, 6):                           # soft shadow
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, max(0, 26 - i * 5)))
            p.drawPath(path.translated(0, i * 0.8))
        p.setBrush(QColor(theme.SURFACE))
        pen = QPen(self.accent, 2.2)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        p.drawPath(path)

    def _tail(self, body):
        """Comic tail from the bubble edge toward the pet."""
        if self.anchor is None:
            return None
        a = self.anchor.center() - self.pos()            # pet centre in our coordinates
        ax, ay = a.x(), a.y()
        w = 12
        if ay > body.bottom():                           # pet below -> tail on bottom edge
            x = min(max(ax, body.left() + 30), body.right() - 30)
            return QPolygonF([QPointF(x - w, body.bottom() - 1), QPointF(x + w, body.bottom() - 1),
                              QPointF(x + 4, body.bottom() + MARGIN - 2)])
        if ay < body.top():
            x = min(max(ax, body.left() + 30), body.right() - 30)
            return QPolygonF([QPointF(x - w, body.top() + 1), QPointF(x + w, body.top() + 1),
                              QPointF(x + 4, body.top() - MARGIN + 2)])
        y = min(max(ay, body.top() + 30), body.bottom() - 30)
        if ax > body.right():
            return QPolygonF([QPointF(body.right() - 1, y - w), QPointF(body.right() - 1, y + w),
                              QPointF(body.right() + MARGIN - 2, y + 4)])
        if ax < body.left():
            return QPolygonF([QPointF(body.left() + 1, y - w), QPointF(body.left() + 1, y + w),
                              QPointF(body.left() - MARGIN + 2, y + 4)])
        return None


def _html(text):
    """Plain text with '- ' bullets -> simple rich text."""
    import html
    lines, out, in_list = text.splitlines(), [], False
    for ln in lines:
        s = ln.strip()
        if s.startswith(("- ", "• ", "* ")):
            if not in_list:
                out.append("<ul style='margin:0 0 0 -22px;'>")
                in_list = True
            out.append(f"<li style='margin-bottom:4px'>{html.escape(s[2:])}</li>")
        else:
            if in_list:
                out.append("</ul>")
                in_list = False
            if s:
                out.append(f"<p style='margin:0 0 6px 0'>{html.escape(s)}</p>")
    if in_list:
        out.append("</ul>")
    return "".join(out)
