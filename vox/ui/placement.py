"""Open VOX windows next to the floating widget — never on top of it."""
from PySide6.QtCore import QRect
from PySide6.QtGui import QGuiApplication


def place_beside(win, avoid: QRect, prefer=("left", "right", "above", "below"), gap=14):
    """Move `win` (shown or about to be) so its frame sits beside `avoid` and on screen.

    Returns True if a non-overlapping spot was found, False if it had to overlap (screen too small).
    """
    fg = win.frameGeometry()
    fw, fh = max(fg.width(), win.width()), max(fg.height(), win.height())
    if fh == win.height() and not win.isVisible() and not (win.windowFlags() & 0x00000800):
        fh += 32  # native title bar not measured yet (0x800 = FramelessWindowHint)
    scr = (QGuiApplication.screenAt(avoid.center()) or QGuiApplication.primaryScreen()).availableGeometry()
    a = avoid.adjusted(-gap, -gap, gap, gap)

    def clamp(x, y):
        return (max(scr.left(), min(x, scr.right() - fw + 1)),
                max(scr.top(), min(y, scr.bottom() - fh + 1)))

    spots = {
        "left": (a.left() - fw, avoid.center().y() - fh // 2),
        "right": (a.right() + 1, avoid.center().y() - fh // 2),
        "above": (avoid.center().x() - fw // 2, a.top() - fh),
        "below": (avoid.center().x() - fw // 2, a.bottom() + 1),
    }
    for side in prefer:
        x, y = clamp(*spots[side])
        if not QRect(x, y, fw, fh).intersects(avoid):
            win.move(x, y)
            return True
    side = "left" if avoid.center().x() > scr.center().x() else "right"
    win.move(*clamp(*spots[side]))
    return False
