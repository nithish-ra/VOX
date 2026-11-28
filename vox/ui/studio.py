"""Character Studio: import your own character images and assign them to every pet state."""
from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
                               QInputDialog, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox,
                               QScrollArea, QSpinBox, QVBoxLayout, QWidget)

from . import icons, skins, theme
from .pet import PetPreview
from .widgets import ChipGroup, Toggle, button, label

IMAGE_FILTER = "Images (*.png *.webp *.gif *.jpg *.jpeg *.bmp)"

GUIDE_HTML = f"""
<table width="100%" cellspacing="0" cellpadding="0"><tr>
<td width="50%" valign="top" style="padding-right:18px">
<p style="margin:0 0 4px 0"><b>The image</b></p>
<ul style="margin:0; padding-left:14px">
<li><b>PNG with a transparent background</b> — only the character, no box around it.
    Plain white / solid background? Right-click the frame → <i>Remove background</i>.</li>
<li><b>128–512 px</b> works best (bigger is shrunk to 512; tiny pixel art stays crisp).</li>
<li><b>Square-ish or a bit taller</b>, full body if possible. Empty space around it is trimmed for you.</li>
<li><b>One character, no text</b> or speech bubbles — VOX adds its own.</li>
</ul>
<p style="margin:8px 0 4px 0"><b>Keep a set consistent</b></p>
<ul style="margin:0; padding-left:14px">
<li>Same art style, size and position in every image — change only the face or pose.</li>
<li>Draw it facing right or the front (it's flipped when walking left).</li>
</ul>
</td>
<td width="50%" valign="top">
<p style="margin:0 0 4px 0"><b>How many?</b></p>
<ul style="margin:0; padding-left:14px">
<li><b>Start:</b> 1 image in <b>Idle</b> — VOX bounces, tilts and hops it (the face stays the same).</li>
<li><b>Good:</b> + <b>Talking</b> 2–3 images ordered <i>mouth closed → half → wide open</i>
    (they follow your voice) + <b>Happy</b>.</li>
<li><b>Great:</b> + Sleeping (eyes shut), Confused, Error (sad), Thinking.</li>
<li><b>Full:</b> 2–6 frames each for Running, Dancing, Jumping.</li>
</ul>
<p style="margin:8px 0 4px 0"><b>Need images?</b></p>
<ul style="margin:0; padding-left:14px">
<li>Draw them, or ask an AI image tool for e.g. <i>“cute chibi pixel-art [your idea], full body,
    front view, transparent background”</i> — then the same character smiling, mouth open, sleeping…</li>
<li>Images stay on this computer. Use pictures you're allowed to use.</li>
</ul>
</td></tr></table>
"""


def _icon(img, size):
    return QIcon(QPixmap.fromImage(img.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)))


class StateTile(QFrame):
    """One state: its images (drag to reorder, right-click for options), fps, add / clear. Accepts dropped files."""
    edited = Signal(str)          # state key
    preview = Signal(str)

    def __init__(self, key, title, desc):
        super().__init__(objectName="group")
        self.key, self.ch = key, None
        self.setAcceptDrops(True)
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(6)
        top = QHBoxLayout()
        t = label(title, "h2")
        t.setCursor(Qt.PointingHandCursor)
        t.mousePressEvent = lambda _e: self.preview.emit(self.key)
        top.addWidget(t)
        top.addStretch(1)
        self.status = label("", "hint")
        top.addWidget(self.status)
        v.addLayout(top)
        v.addWidget(label(desc, "hint", wrap=True))

        self.strip = QListWidget()
        self.strip.setViewMode(QListWidget.IconMode)
        self.strip.setFlow(QListWidget.LeftToRight)
        self.strip.setWrapping(False)
        self.strip.setIconSize(QSize(46, 46))
        self.strip.setFixedHeight(68)
        self.strip.setMovement(QListWidget.Snap)
        self.strip.setDragDropMode(QAbstractItemView.InternalMove)
        self.strip.setDefaultDropAction(Qt.MoveAction)
        self.strip.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.strip.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.strip.setContextMenuPolicy(Qt.CustomContextMenu)
        self.strip.customContextMenuRequested.connect(self._frame_menu)
        self.strip.model().rowsMoved.connect(self._reordered)
        self.strip.setToolTip("Drag to reorder · right-click a frame for options")
        v.addWidget(self.strip)

        row = QHBoxLayout()
        row.addWidget(button("Add images…", None, self._add))
        self.fps = QSpinBox()
        self.fps.setRange(1, 30)
        self.fps.setSuffix(" fps")
        self.fps.setToolTip("Frames per second for this animation")
        self.fps.valueChanged.connect(self._fps)
        row.addWidget(self.fps)
        row.addStretch(1)
        self.clear_btn = button("Clear", "ghost", self._clear)
        row.addWidget(self.clear_btn)
        v.addLayout(row)

    def bind(self, ch):
        self.ch = ch
        self.refresh()

    def refresh(self):
        ch, k = self.ch, self.key
        self.strip.blockSignals(True)
        self.strip.clear()
        frames = ch.frames(k) if ch else []
        for i, f in enumerate(frames):
            it = QListWidgetItem(_icon(ch.image(f), 46), "")
            it.setData(Qt.UserRole, f)
            it.setToolTip(f"Frame {i + 1}")
            self.strip.addItem(it)
        self.strip.blockSignals(False)
        self.fps.blockSignals(True)
        self.fps.setValue(ch.fps(k) if ch else skins.DEFAULT_FPS)
        self.fps.blockSignals(False)
        self.fps.setEnabled(len(frames) > 1)
        self.clear_btn.setEnabled(bool(frames))
        if frames:
            self.status.setText(f"<span style='color:{theme.OK}'>Your images · {len(frames)}</span>")
        elif ch:
            used = ch.resolve(k)
            src = f"shows {skins.STATE_LABEL[used]}" if used else "no images yet"
            self.status.setText(f"Motion only · {src}")
        else:
            self.status.setText("")

    def _add(self):
        paths, _ = QFileDialog.getOpenFileNames(self, f"Images for {skins.STATE_LABEL[self.key]}", "", IMAGE_FILTER)
        if paths:
            self._import(paths)

    def _import(self, paths):
        problems = self.ch.add_frames(self.key, paths)
        self.refresh()
        self.edited.emit(self.key)
        if problems:
            QMessageBox.information(self, "Imported with notes", "\n".join(problems))

    def _fps(self, v):
        if self.ch:
            self.ch.set_fps(self.key, v)
            self.edited.emit(self.key)

    def _clear(self):
        self.ch.clear_state(self.key)
        self.refresh()
        self.edited.emit(self.key)

    def _reordered(self, *_):
        order = [self.strip.item(i).data(Qt.UserRole) for i in range(self.strip.count())]
        self.ch.states[self.key]["frames"] = order
        self.ch.save()
        self.edited.emit(self.key)

    def _frame_menu(self, pt):
        it = self.strip.itemAt(pt)
        if not it:
            return
        idx = self.strip.row(it)
        m = QMenu(self)
        m.addAction("Remove background (solid colour)", lambda: self._do(lambda: self.ch.remove_background(self.key, idx)))
        m.addAction("Move left", lambda: self._do(lambda: self.ch.move_frame(self.key, idx, idx - 1))).setEnabled(idx > 0)
        m.addAction("Move right", lambda: self._do(lambda: self.ch.move_frame(self.key, idx, idx + 1))).setEnabled(
            idx < self.strip.count() - 1)
        m.addSeparator()
        m.addAction("Delete frame", lambda: self._do(lambda: self.ch.remove_frame(self.key, idx)))
        m.exec(self.strip.mapToGlobal(pt))

    def _do(self, fn):
        fn()
        self.refresh()
        self.edited.emit(self.key)

    # drag & drop image files straight onto a tile
    def dragEnterEvent(self, e):
        if self.ch and e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            self._import(paths)


class CharacterStudio(QDialog):
    changed = Signal()            # characters or frames changed (live pet refreshes)
    activated = Signal(str)       # "use as my pet" — character id, or "" for the built-in pixel pet

    def __init__(self, active_id="", parent=None):
        super().__init__(parent)
        self.setWindowTitle("VOX Character Studio")
        self.setWindowIcon(icons.app_icon())
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.resize(1080, 720)
        self.active_id = active_id or ""
        self.ch = None

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        side = QFrame(objectName="sidebar")
        side.setFixedWidth(250)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(14, 20, 14, 16)
        sv.addWidget(label("Characters", "h1"))
        sv.addWidget(label("Your own images, stored only on this computer.", "hint", wrap=True))
        sv.addSpacing(8)
        self.list = QListWidget(objectName="nav")
        self.list.setIconSize(QSize(34, 34))
        self.list.currentRowChanged.connect(self._select)
        sv.addWidget(self.list, 1)
        b = QHBoxLayout()
        b.addWidget(button("New", "primary", self._new))
        b.addWidget(button("Copy", None, self._dup))
        b.addWidget(button("Delete", "danger", self._delete))
        sv.addLayout(b)
        self.example_btn = button("Add an example character…", "ghost", self._example_menu)
        self.example_btn.setVisible(bool(skins.list_examples()))
        sv.addWidget(self.example_btn)
        root.addWidget(side)

        right = QVBoxLayout()
        right.setContentsMargins(24, 20, 24, 16)
        right.setSpacing(12)

        head = QHBoxLayout()
        self.name = QLineEdit()
        self.name.setPlaceholderText("Character name")
        self.name.setMaxLength(32)
        self.name.setFixedWidth(260)
        self.name.editingFinished.connect(self._rename)
        head.addWidget(self.name)
        self.mirror = Toggle(True)
        self.mirror.toggled.connect(self._mirror)
        head.addSpacing(10)
        head.addWidget(self.mirror)
        head.addWidget(label("Flip when moving left", "hint"))
        head.addStretch(1)
        self.active_lbl = label("", "hint")
        head.addWidget(self.active_lbl)
        self.guide_btn = button("Image guide", "ghost", lambda: self._show_guide(not self.guide.isVisible()))
        self.guide_btn.setCheckable(True)
        head.addWidget(self.guide_btn)
        self.use_btn = button("Use as my pet", "primary", self._use)
        head.addWidget(self.use_btn)
        right.addLayout(head)

        self.guide = QFrame(objectName="group")
        gv = QVBoxLayout(self.guide)
        gv.setContentsMargins(18, 12, 18, 12)
        gh = QHBoxLayout()
        gh.addWidget(label("What images work best", "h2"))
        gh.addStretch(1)
        gh.addWidget(button("Hide", "ghost", lambda: self._show_guide(False)))
        gv.addLayout(gh)
        self.guide_text = label(GUIDE_HTML, "muted", wrap=True)
        self.guide_text.setTextFormat(Qt.RichText)
        gv.addWidget(self.guide_text)
        self.guide.hide()

        prev = QFrame(objectName="group")
        ph = QHBoxLayout(prev)
        ph.setContentsMargins(16, 10, 16, 10)
        ph.setSpacing(18)
        self.preview = PetPreview({}, size_px=6)
        ph.addWidget(self.preview)
        pv = QVBoxLayout()
        pv.addWidget(label("Preview every reaction", "h2"))
        self.state_chips = ChipGroup([(k, lbl) for k, lbl, _ in skins.STATES[:6]], "idle")
        self.state_chips2 = ChipGroup([(k, lbl) for k, lbl, _ in skins.STATES[6:]])
        for c in (self.state_chips, self.state_chips2):
            c.clicked.connect(self._preview_state)
            pv.addWidget(c)
        self.preview_note = label("", "hint", wrap=True)
        pv.addWidget(self.preview_note)
        pv.addStretch(1)
        ph.addLayout(pv, 1)
        right.addWidget(prev)

        hint = label("Drop images onto a state, or use Add images. Several images = an animation (drag to reorder). "
                     "States without images reuse another state's image and show only movement and effects — "
                     "a single image can't change its facial expression by itself. "
                     "Not sure what to upload? Click <b>Image guide</b>.", "hint", wrap=True)
        hint.setTextFormat(Qt.RichText)
        right.addWidget(hint)

        self.tiles = {}
        grid_host = QWidget()
        outer = QVBoxLayout(grid_host)
        outer.setContentsMargins(0, 0, 6, 0)
        outer.setSpacing(12)
        outer.addWidget(self.guide)               # scrolls with the tiles instead of squeezing them
        grid = QGridLayout()
        outer.addLayout(grid)
        outer.addStretch(1)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)
        for i, (k, title, desc) in enumerate(skins.STATES):
            tile = StateTile(k, title, desc)
            tile.edited.connect(self._edited)
            tile.preview.connect(self._preview_state)
            grid.addWidget(tile, i // 2, i % 2)
            self.tiles[k] = tile
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(grid_host)
        self.editor = scroll
        right.addWidget(scroll, 1)

        self.empty = QFrame(objectName="group")
        ev = QVBoxLayout(self.empty)
        ev.setContentsMargins(30, 40, 30, 40)
        ev.addWidget(label("Make your first character", "h1"), 0, Qt.AlignHCenter)
        ev.addWidget(label("Create a character, then add images for Idle, Talking, Happy… "
                           "Even one image is enough to start — VOX animates it.",
                           "muted", wrap=True), 0, Qt.AlignHCenter)
        nb = button("New character", "primary", self._new)
        nb.setFixedWidth(180)
        ev.addWidget(nb, 0, Qt.AlignHCenter)
        if skins.list_examples():
            eb = button("…or start from an example", "ghost", self._example_menu)
            ev.addWidget(eb, 0, Qt.AlignHCenter)
        ev.addSpacing(14)
        tips = label(GUIDE_HTML, "muted", wrap=True)
        tips.setTextFormat(Qt.RichText)
        ev.addWidget(tips)
        right.addWidget(self.empty, 1)

        foot = QHBoxLayout()
        self.foot = label("", "hint")
        foot.addWidget(self.foot)
        foot.addStretch(1)
        foot.addWidget(button("Close", None, self.close))
        right.addLayout(foot)
        root.addLayout(right, 1)

        self.reload(select=self.active_id)

    # ---------- list ----------
    def reload(self, select=None):
        chars = skins.list_characters()
        self.list.blockSignals(True)
        self.list.clear()
        for c in chars:
            img = c.thumbnail()
            it = QListWidgetItem(_icon(img, 34) if img else icons.app_icon(), f"{c.name}\n{c.summary()}")
            it.setData(Qt.UserRole, c.id)
            self.list.addItem(it)
        self.list.blockSignals(False)
        ids = [c.id for c in chars]
        row = ids.index(select) if select in ids else (0 if ids else -1)
        has = bool(ids)
        self.editor.setVisible(has)
        self.empty.setVisible(not has)
        for w in (self.name, self.mirror, self.use_btn, self.preview, self.guide_btn):
            w.setEnabled(has)
        if not has:
            self._show_guide(False)          # the empty screen already shows the tips
        if row >= 0:
            self.list.setCurrentRow(row)
            self._select(row)
        else:
            self.ch = None

    def _select(self, row):
        it = self.list.item(row) if row >= 0 else None
        self.ch = skins.get(it.data(Qt.UserRole)) if it else None
        if not self.ch:
            return
        self.name.setText(self.ch.name)
        self.mirror.blockSignals(True)
        self.mirror.setChecked(self.ch.mirror)
        self.mirror.blockSignals(False)
        for t in self.tiles.values():
            t.bind(self.ch)
        self.preview.set_look({"character": self.ch.id}, celebrate=False)
        self._preview_state("idle")
        self._update_active()
        self._show_guide(self.ch.resolve("idle") is None)   # open the guide until the first image is added

    def _show_guide(self, on):
        self.guide.setVisible(on)
        if on:
            self.editor.verticalScrollBar().setValue(0)
        self.guide_btn.setChecked(on)
        self.guide_btn.setText("Hide guide" if on else "Image guide")

    def _update_active(self):
        on = bool(self.ch) and self.ch.id == self.active_id
        self.active_lbl.setText(f"<span style='color:{theme.OK}'>✓ This is your pet</span>" if on else "")
        self.use_btn.setVisible(not on)

    def _refresh_row(self):
        it = self.list.currentItem()
        if it and self.ch:
            img = self.ch.thumbnail()
            it.setText(f"{self.ch.name}\n{self.ch.summary()}")
            if img:
                it.setIcon(_icon(img, 34))

    # ---------- actions ----------
    def _new(self):
        name, ok = QInputDialog.getText(self, "New character", "Name:")
        if ok and name.strip():
            c = skins.Character.create(name.strip())
            self.reload(select=c.id)
            self.foot.setText("Created. Add images to Idle first — every other state can fall back to it.")
            self.changed.emit()

    def _example_menu(self):
        m = QMenu(self)
        for folder, name in skins.list_examples():
            m.addAction(name, lambda f=folder: self._add_example(f))
        m.exec(self.cursor().pos())

    def _add_example(self, folder):
        c = skins.add_example(folder)
        self.reload(select=c.id)
        self.foot.setText(f"Added “{c.name}” — it's yours to edit. Click Use as my pet to try it.")
        self.changed.emit()

    def _dup(self):
        if not self.ch:
            return
        c = self.ch.duplicate(f"{self.ch.name} copy")
        self.reload(select=c.id)
        self.changed.emit()

    def _delete(self):
        if not self.ch:
            return
        if QMessageBox.question(self, "Delete character",
                                f"Delete “{self.ch.name}” and its images from this computer?") != QMessageBox.Yes:
            return
        cid = self.ch.id
        self.ch.delete()
        skins.forget(cid)
        if cid == self.active_id:
            self.active_id = ""
            self.activated.emit("")
        self.reload()
        self.changed.emit()

    def _rename(self):
        if self.ch and self.name.text().strip() and self.name.text().strip() != self.ch.name:
            self.ch.name = self.name.text().strip()
            self.ch.save()
            self._refresh_row()
            self.changed.emit()

    def _mirror(self, on):
        if self.ch:
            self.ch.mirror = on
            self.ch.save()
            self.changed.emit()

    def _use(self):
        if self.ch:
            if not self.ch.resolve("idle"):
                self.foot.setText("Add at least one image first.")
                return
            self.active_id = self.ch.id
            self._update_active()
            self.activated.emit(self.ch.id)
            self.foot.setText(f"{self.ch.name} is now your pet.")

    def _edited(self, key):
        for t in self.tiles.values():          # fallbacks of other states may have changed
            t.refresh()
        self._refresh_row()
        self.preview.pet._skin_cache.clear()
        self._preview_state(key)
        self.changed.emit()

    def _preview_state(self, key):
        if not self.ch:
            return
        for c in (self.state_chips, self.state_chips2):
            if key in c.btns:
                c.setValue(key)
            else:
                c.group.setExclusive(False)
                for b in c.btns.values():
                    b.setChecked(False)
                c.group.setExclusive(True)
        self.preview.show_state(key)
        used = self.ch.resolve(key)
        self.preview.setVisible(used is not None)     # no images yet: don't show a stand-in pet
        if self.ch.frames(key):
            note = f"{skins.STATE_LABEL[key]}: your {len(self.ch.frames(key))} image(s)"
            if key == "talking" and len(self.ch.frames(key)) > 1:
                note += " — frames follow your voice volume (simulated here)"
        elif used:
            note = (f"{skins.STATE_LABEL[key]}: no images, so it shows your {skins.STATE_LABEL[used]} image with "
                    f"{skins.STATE_LABEL[key].lower()} movement and effects (not a real expression change).")
        else:
            note = "No images yet — add one to Idle (below) and your character appears here."
        self.preview_note.setText(note)

    def closeEvent(self, e):
        self.changed.emit()
        super().closeEvent(e)
