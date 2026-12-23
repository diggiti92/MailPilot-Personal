"""Qt task lists and paper-note painting for the desktop board."""

from datetime import date
from email.utils import parseaddr

from PySide6.QtCore import QMimeData, QPoint, QPointF, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import (QColor, QDrag, QFont, QLinearGradient, QPainter, QPainterPath,
                           QPen, QPixmap, QPolygonF, QTextLayout, QTextOption)
from PySide6.QtWidgets import QListWidget, QStyledItemDelegate, QStyle, QWidget
from themes import palette


TASK_ROLE = Qt.ItemDataRole.UserRole
MIME = 'application/x-mailpilot-task'
NOTE_HEIGHT = 171
NOTE_COLORS = {
    'Информация': (('#fff1aa', '#ecd076', '#d2a730'), ('#493d22', '#71633a', '#bd9341')),
    'В работе': (('#d2ebff', '#a8d1ef', '#548ed5'), ('#233e5d', '#406382', '#719adb')),
    'Ожидаю ответ': (('#ffe1d6', '#f4beaa', '#db876d'), ('#4e3335', '#865954', '#d79182')),
    'Завершено': (('#d4f5e6', '#9cdac2', '#3bad8d'), ('#1c413e', '#38685a', '#63b59c')),
}


def _mix(base, tint, amount):
    a, b = QColor(base), QColor(tint)
    return QColor(*(round(x + (y - x) * amount) for x, y in zip(a.getRgb(), b.getRgb()))).name()


def _note_colors(theme, state):
    """Keep the paper's status hue while softening it towards the chosen palette."""
    fill, edge, tape = NOTE_COLORS[state][theme.dark]
    surface = {'Информация': theme.amber_bg, 'В работе': theme.blue_bg,
               'Ожидаю ответ': theme.card, 'Завершено': theme.selected}[state]
    return (_mix(fill, surface, .35 if state == 'Ожидаю ответ' else .6),
            _mix(edge, theme.line, .36), tape)


class BoardSurface(QWidget):
    """A single tiled background behind the transparent task columns."""
    def __init__(self, dark):
        super().__init__()
        self.setObjectName('taskBoardBody')
        self.theme = palette(dark)
        self.tile = QPixmap(36, 36)
        self.tile.setDevicePixelRatio(2)
        self.tile.fill(QColor(self.theme.card))
        painter = QPainter(self.tile)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self.theme.line))
        painter.drawEllipse(QPointF(9, 9), .85, .85)
        painter.end()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(.5,.5,-.5,-.5), 12, 12)
        painter.setClipPath(path)
        painter.drawTiledPixmap(self.rect(), self.tile)
        painter.setClipping(False)
        painter.setPen(QPen(QColor(self.theme.line), 1))
        painter.drawPath(path)
        painter.end()


def _paper(painter, rect, colors, theme, *, selected=False, lifted=False, angle=-4):
    """Paint the same raised paper and torn tape on the board and while dragging."""
    color, edge, tape = colors
    painter.save()
    painter.setPen(Qt.PenStyle.NoPen)
    for spread, offset, alpha in ((2, 3, 10), (1, 2, 14), (0, 1, 18)):
        painter.setBrush(QColor(13, 30, 55, alpha * (2 if lifted else 1)))
        shadow = rect.adjusted(-spread, -spread, spread, spread)
        painter.drawRoundedRect(shadow.translated(0, offset + (2 if lifted else 0)), 4, 4)
    paper = QLinearGradient(rect.topLeft(), rect.bottomRight())
    paper.setColorAt(0, QColor(color).lighter(106 if theme.dark else 103))
    paper.setColorAt(1, QColor(color))
    painter.setBrush(paper)
    painter.setPen(QPen(QColor(theme.accent if selected else edge), 2 if selected else 1))
    painter.drawRoundedRect(rect, 4, 4)
    painter.translate(rect.center().x(), rect.top())
    painter.rotate(angle)
    strip = QColor(tape)
    strip.setAlpha(160)
    painter.setBrush(strip)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawPolygon(QPolygonF([QPointF(x,y) for x,y in (
        (-22,-5), (22,-5), (20,-2), (22,0), (20,2), (22,5),
        (-22,5), (-20,2), (-22,0), (-20,-2),
    )]))
    painter.restore()


def _tick(painter, x, y, radius, color):
    painter.setPen(QPen(QColor(color), radius / 5, Qt.PenStyle.SolidLine,
                        Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.drawPolyline(QPolygonF([QPointF(x-radius*.62,y), QPointF(x-radius*.15,y+radius*.42),
                                    QPointF(x+radius*.66,y-radius*.46)]))


class CompletionFeedback(QWidget):
    """A short, click-through confirmation on the refreshed board after a successful save."""

    def __init__(self, board, target, preview):
        super().__init__(board)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setGeometry(board.rect())
        self.target = QRectF(target)
        self.preview = preview
        self.theme = board.theme
        self.motion = QVariantAnimation(self)
        self.motion.setStartValue(0.)
        self.motion.setEndValue(1.2)
        self.motion.setDuration(1200)
        self.motion.valueChanged.connect(self.update_frame)
        self.motion.finished.connect(self.deleteLater)
        self.show()
        self.motion.start()

    def update_frame(self, seconds):
        if self.preview:
            if seconds > .24:
                self.preview = None
            self.update()
        elif seconds < .67 or seconds >= 1.:
            # Only the confirmation changes once the sticker has settled.
            self.update(self.target.toAlignedRect())

    def paintEvent(self, event):
        t = self.motion.currentValue()
        theme = self.theme
        panel = self.target.adjusted(.5, .5, -.5, -.5)
        center = QPointF(panel.center().x(), panel.top() + 51)
        accent = QColor(theme.accent)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setOpacity(min(1., (1.2 - t) / .2))
        p.setBrush(QColor(theme.selected))
        p.setPen(QPen(accent, 1, Qt.PenStyle.DashLine))
        p.drawRoundedRect(panel, 9, 9)
        if t < .63:
            pulse = t / .63
            ring = QColor(accent)
            ring.setAlphaF(.9 * (1 - pulse))
            p.setPen(QPen(ring, 2))
            p.drawEllipse(center, 28 + 18 * pulse, 28 + 18 * pulse)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(accent)
        p.drawEllipse(center, 26, 26)
        _tick(p, center.x(), center.y(), 21, theme.on_accent)
        font = p.font()
        font.setPixelSize(13)
        font.setWeight(QFont.Weight.DemiBold)
        p.setFont(font)
        p.setPen(accent)
        p.drawText(panel.adjusted(0, 80, 0, -13), Qt.AlignmentFlag.AlignCenter, 'Задача выполнена')

        if self.preview:
            image, hotspot, release = self.preview
            progress = 1 - (1 - min(t / .24, 1.))**3
            scale = 1 - .75 * progress
            size = image.deviceIndependentSize()
            origin = QPointF(release - hotspot) + QPointF(size.width()/2, size.height()/2)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.setOpacity(1 - progress)
            p.translate(origin * (1 - progress) + center * progress)
            p.rotate(-3 * progress)
            p.scale(scale, scale)
            p.drawPixmap(QPointF(-size.width()/2, -size.height()/2), image)
        p.end()


def board_symbol(dark, *, drop=False):
    """A modest inline illustration for the empty board and the completion area."""
    theme = palette(dark)
    width, height = (56, 56) if drop else (152, 100)
    symbol = QPixmap(width * 2, height * 2)
    symbol.setDevicePixelRatio(2)
    symbol.fill(Qt.GlobalColor.transparent)
    p = QPainter(symbol)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    if not drop:
        for state, x, y, rotation in (('Информация', 50, 46, -12), ('В работе', 91, 52, 10)):
            p.save()
            p.translate(x, y)
            p.rotate(rotation)
            _paper(p, QRectF(-32, -30, 64, 60), _note_colors(theme, state), theme)
            ink = QColor(theme.fg)
            ink.setAlpha(100)
            p.setPen(QPen(ink, 3,
                          Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            for idx, length in enumerate((38, 42, 26)):
                p.drawLine(-20, idx*9 - 10, -20 + length, idx*9 - 10)
            p.restore()
    x,y,r = (28,28,24) if drop else (118,74,18)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(_mix(theme.selected, theme.accent, .12) if drop else theme.accent))
    p.drawEllipse(QPointF(x,y), r, r)
    _tick(p,x,y,r*.84,theme.accent if drop else theme.on_accent)
    p.end()
    return symbol


def event_action(task):
    updates = task.get('event_updates')
    return updates[-1]['action'] if updates else ''


def event_status(task):
    return {'move': 'Перенесено', 'cancel': 'Отменено'}.get(event_action(task), '')


def event_slot(day, time):
    try:
        label = date.fromisoformat(day).strftime('%d.%m.%Y') if day else 'Дата уточняется'
    except ValueError:
        label = 'Дата уточняется'
    return label + (' · ' + time if time else '')


def task_date_label(task, today):
    invitation = task.get('invitation', {})
    # A custom task deadline may differ from the actual rescheduled meeting.
    if event_action(task):
        return event_slot(invitation.get('date'), invitation.get('time')), False
    if task['state'] == 'Завершено' and not invitation.get('date'):
        return 'Выполнено', False
    due = task['due']
    if not due:
        return ('Дата уточняется' if invitation else 'Без срока'), False
    try:
        value = date.fromisoformat(due)
    except ValueError:
        return 'Проверьте срок', False
    overdue = not invitation and value < today
    label = ('Просрочено · ' if overdue else '' if invitation else 'До ') + value.strftime('%d.%m.%Y')
    if invitation.get('date') == due and invitation.get('time'):
        label += ' · ' + invitation['time']
    return label, overdue


class TaskDelegate(QStyledItemDelegate):
    def __init__(self, today, dark, parent):
        super().__init__(parent)
        self.today = today
        self.theme = palette(dark)
        self.dark = self.theme.dark
        self.paper_colors = {state: _note_colors(self.theme, state) for state in NOTE_COLORS}
        self.note_muted = _mix(self.theme.muted, self.theme.fg, .3)
        self.lifted_id = None

    def sizeHint(self, option, index):
        grid = self.parent().gridSize() if isinstance(self.parent(), QListWidget) else QSize()
        return grid if grid.isValid() else QSize(185, NOTE_HEIGHT)

    def paint(self, painter, option, index):
        task = index.data(TASK_ROLE)
        if task:
            if task['id'] == self.lifted_id:
                # The actual note is attached to the pointer until the drop or cancellation.
                return
            selected = bool(option.state & QStyle.StateFlag.State_Selected)
            self.draw_note(painter, QRectF(option.rect), QFont(option.font), task, selected)
        else:
            super().paint(painter, option, index)

    @staticmethod
    def text_line(painter, rect, text, color, size, bold=False):
        font = painter.font()
        font.setPixelSize(size)
        font.setBold(bold)
        painter.setFont(font)
        painter.setPen(QColor(color))
        elided = painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, int(rect.width()))
        painter.drawText(rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)

    @staticmethod
    def title_lines(painter, rect, text, color):
        font = painter.font()
        font.setPixelSize(14)
        font.setWeight(QFont.Weight.DemiBold)
        layout = QTextLayout(text, font)
        options = QTextOption()
        options.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(options)
        layout.beginLayout()
        top = 0
        for _ in range(2):
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(rect.width())
            line.setPosition(QPointF(0, top))
            top += line.height()
        layout.endLayout()
        painter.setPen(QColor(color))
        if layout.lineCount() > 0:
            first = layout.lineAt(0)
            first.draw(painter, rect.topLeft())
        if layout.lineCount() == 2:
            second = layout.lineAt(1)
            # Qt offsets into a string use UTF-16 code units.
            remainder = text.encode('utf-16-le')[2 * second.textStart():].decode('utf-16-le')
            painter.setFont(font)
            tail = painter.fontMetrics().elidedText(remainder, Qt.TextElideMode.ElideRight, int(rect.width()))
            painter.drawText(QPointF(rect.left(), rect.top() + second.y() + second.ascent()), tail)

    def draw_note(self, painter, rect, font, task, selected=False, lifted=False):
        colors = self.paper_colors[task['state']]
        ink, muted = self.theme.fg, self.note_muted
        paper = rect.adjusted(6, 11, -6, -7)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(font)
        angle = -4 if ord(str(task['id'])[-1]) % 2 else 4
        _paper(painter, paper, colors, self.theme, selected=selected, lifted=lifted, angle=angle)

        left, top, width = paper.left() + 10, paper.top(), paper.width() - 20
        self.text_line(painter, QRectF(left, top + 11, width, 16), task['project'] + ' · ' + task['kind'], muted, 11, True)
        self.title_lines(painter, QRectF(left, top + 31, width, 38), ' '.join(task['title'].split()), ink)
        codes = ' · '.join(task.get('review_sets', ()))
        status = event_status(task)
        if status:
            cancelled = event_action(task) == 'cancel'
            accent = (('#ffb4a8' if self.dark else '#8a312c') if cancelled
                      else self.theme.amber)
            self.text_line(painter, QRectF(left, top + 71, width, 16), status, accent, 12, True)
        elif task.get('event_ids'):
            self.text_line(painter, QRectF(left, top + 71, width, 16),
                           f"Писем по встрече · {len(task['messages'])}", ink, 12, True)
        elif codes:
            self.text_line(painter, QRectF(left, top + 71, width, 16), codes, ink, 12, True)
        sender = parseaddr(task['sender'])[0] or task['sender']
        self.text_line(painter, QRectF(left, top + 91, width, 16), sender, muted, 12)
        label, overdue = task_date_label(task, self.today)
        if task['conflicts']:
            label += ' · проверить'
        status_color = ('#ffb4a8' if self.dark else '#912c27') if overdue else ink
        y = paper.bottom() - 26
        painter.setPen(QPen(QColor(colors[1]), 1))
        painter.drawLine(QPointF(left,y-8), QPointF(left+width,y-8))
        # Reserve the date before the icon on a small laptop or a narrow lane.
        font.setPixelSize(12)
        font.setBold(True)
        painter.setFont(font)
        needed = painter.fontMetrics().horizontalAdvance(label)
        if width >= needed + 20:
            painter.setPen(QPen(QColor(status_color), 1.25))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(left+1,y+3,12,11), 2, 2)
            painter.drawLine(QPointF(left+1,y+7), QPointF(left+13,y+7))
            for dx in (4,10):
                painter.drawLine(QPointF(left+dx,y+1), QPointF(left+dx,y+5))
            left, width = left+20, width-20
        if width < needed and overdue:
            label = 'Просрочено · ' + date.fromisoformat(task['due']).strftime('%d.%m.%y')
        self.text_line(painter, QRectF(left, y, width, 17), label, status_color, 11 if width < needed else 12, True)
        painter.restore()


class TaskList(QListWidget):
    taskDropped = Signal(str, str)
    draggingChanged = Signal(bool)
    targetHighlighted = Signal(bool)

    def __init__(self, today, dark, state='', parent=None):
        super().__init__(parent)
        self.target_state = state
        self.grid = False
        self.press_pos = QPoint()
        self.drag_image = None
        self.setObjectName('taskColumn')
        self.setItemDelegate(TaskDelegate(today, dark, self))
        self.setUniformItemSizes(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setDragDropMode(self.DragDropMode.DragDrop if state else self.DragDropMode.NoDragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setDropIndicatorShown(False)
        self.viewport().setAutoFillBackground(False)
        if state and state != 'Завершено':
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)

    def show_grid(self):
        """Use all available space when only one deadline bucket has results."""
        self.grid = True
        self.setFlow(self.Flow.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(self.ResizeMode.Adjust)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.grid:
            width = self.viewport().width()
            columns = max(1, width // 240)
            self.setGridSize(QSize(max(1, width // columns), NOTE_HEIGHT))

    def mousePressEvent(self, event):
        self.press_pos = event.position().toPoint()
        super().mousePressEvent(event)

    def drag_preview(self, item):
        rect = self.visualItemRect(item)
        dpr = self.devicePixelRatioF()
        # Leave room for a rotation about the grip point, even when held by the corner.
        padding = 6 + round(max(rect.width(), rect.height()) * .08)
        size = rect.size() + QSize(2 * padding, 2 * padding)
        image = QPixmap(round(size.width() * dpr), round(size.height() * dpr))
        image.setDevicePixelRatio(dpr)
        image.fill(Qt.GlobalColor.transparent)
        hotspot = self.press_pos - rect.topLeft() + QPoint(padding, padding)
        if not rect.contains(self.press_pos):
            hotspot = QPoint(size.width() // 2, size.height() // 2)
        painter = QPainter(image)
        painter.translate(hotspot)
        painter.rotate(3)
        painter.scale(1.035, 1.035)
        painter.translate(-hotspot)
        self.itemDelegate().draw_note(
            painter, QRectF(padding, padding, rect.width(), rect.height()), QFont(self.font()),
            item.data(TASK_ROLE), lifted=True,
        )
        painter.end()
        return image, hotspot

    def startDrag(self, actions):
        item = self.currentItem()
        if not item or not self.target_state or not self.isEnabled():
            return
        mime = QMimeData()
        mime.setData(MIME, item.data(TASK_ROLE)['id'].encode())
        drag = QDrag(self)
        drag.setMimeData(mime)
        pixmap, hotspot = self.drag_preview(item)
        drag.setPixmap(pixmap)
        drag.setHotSpot(hotspot)
        self.drag_image = (pixmap, hotspot)
        self.itemDelegate().lifted_id = item.data(TASK_ROLE)['id']
        self.viewport().update(self.visualItemRect(item))
        self.draggingChanged.emit(True)
        try:
            drag.exec(Qt.DropAction.MoveAction)
        finally:
            self.drag_image = None
            self.itemDelegate().lifted_id = None
            self.viewport().update()
            self.draggingChanged.emit(False)

    def accepts_task_drop(self, event):
        source = event.source()
        return (self.isEnabled() and bool(self.target_state)
                and isinstance(source, TaskList) and source.window() is self.window()
                and source.target_state != self.target_state and event.mimeData().hasFormat(MIME))

    def dragEnterEvent(self, event):
        self.dragMoveEvent(event)

    def dragMoveEvent(self, event):
        if self.accepts_task_drop(event):
            self.targetHighlighted.emit(True)
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self.targetHighlighted.emit(False)
        event.accept()

    def dropEvent(self, event):
        self.targetHighlighted.emit(False)
        if not self.accepts_task_drop(event):
            event.ignore()
            return
        identity = bytes(event.mimeData().data(MIME)).decode(errors='replace')
        self.taskDropped.emit(identity, self.target_state)
        event.setDropAction(Qt.DropAction.MoveAction)
        event.accept()
