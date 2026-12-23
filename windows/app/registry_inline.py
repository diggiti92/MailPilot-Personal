"""Read-only, in-place timeline for a drawing set in the register."""
from html import escape
import json
import sqlite3

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QPushButton, QWidget

from design_ui import ui_icon
from presentation import mail_timestamp
from registry_topic import topic_lines
from review_history import build_review_history


class HistorySource:
    """Load mail references lazily, without caching message content or touching mail."""
    _stamp = None

    def read(self, owner, identity, code):
        db = owner.store.db
        stamp = (id(db), db.total_changes, db.execute('PRAGMA data_version').fetchone()[0])
        if self._stamp != stamp:
            headers = {}
            for key, raw in db.execute('SELECT id,payload FROM original_headers'):
                try:
                    data = json.loads(raw)
                except (TypeError, ValueError):
                    continue
                if isinstance(data, dict):
                    headers[key] = {k: data.get(k) for k in ('message_id', 'in_reply_to', 'references')}
            self._headers = headers
            self._links = ()
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='review_history_links'").fetchone():
                self._links = tuple(db.execute('SELECT anchor_id,other_id,code FROM review_history_links'))
            self._stamp = stamp
        records = getattr(owner,'registry_index',None) or owner.records
        return build_review_history(records.values(), identity, code, headers=self._headers, links=self._links)


def _line(painter, rect, value, color, size, bold=False):
    font = QFont(painter.font())
    font.setPixelSize(size)
    font.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
    painter.setFont(font)
    painter.setPen(QColor(color))
    label = painter.fontMetrics().elidedText(' '.join(value.split()), Qt.TextElideMode.ElideRight, rect.width())
    painter.drawText(rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, label)


class TimelineEntry(QAbstractButton):
    """One keyboard- and mouse-accessible message on the timeline."""
    def __init__(self, parent):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.clicked.connect(lambda: parent.openRequested.emit(self.identity))

    def bind(self, event, record, anchor, continued):
        self.identity = event['id']
        self.continued = continued
        self.tone = 'accent' if self.identity == anchor else (
            'amber' if event['direction'] == 'Исходящее' else 'blue')
        number = event['outgoing_number'].lstrip('№').strip()
        self.stamp = '  ·  '.join(filter(None, (mail_timestamp(event['date']), '№ ' + number if number else '')))
        self.title, extra = topic_lines(record)
        if extra in ('РД на проверку', 'РД утверждена'):
            self.title = extra
        revisions = ', '.join(event['revisions'])
        self.info = '  ·  '.join(filter(None, ('Ревизия ' + revisions if revisions else '',
                                             event['organization'] or event['direction'])))
        details = '\n'.join(dict.fromkeys(filter(None, (self.stamp, event['direction'], self.title,
                                                        self.info, event['subject'], event['reason']))))
        self.setAccessibleName('Открыть письмо. ' + details)
        self.setToolTip('<div>' + escape(details).replace('\n', '<br>') + '</div>')
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = self.parent().colors
        if self.underMouse() or self.hasFocus():
            p.setBrush(QColor(c['hover']))
            p.setPen(QPen(QColor(c['accent'])) if self.hasFocus() else Qt.PenStyle.NoPen)
            p.drawRoundedRect(self.rect().adjusted(0,0,-1,-1), 8, 8)
        shade = QColor(c[self.tone])
        p.setPen(Qt.PenStyle.NoPen)
        if self.continued:
            p.fillRect(23, 27, self.width()-23, 2, QColor(c['line']))
        halo = QColor(shade)
        halo.setAlpha(40)
        p.setBrush(halo)
        p.drawEllipse(QPoint(12,28), 9, 9)
        p.setBrush(shade)
        p.drawEllipse(QPoint(12,28), 5, 5)
        width = self.width()-34
        _line(p, QRect(29,1,width,23), self.stamp, c['muted'], 13, True)
        _line(p, QRect(29,34,width,24), self.title, c['ink'], 15, True)
        _line(p, QRect(29,59,width,22), self.info, shade, 13)
        p.end()


class InlineHistory(QWidget):
    HEIGHT = 150
    openRequested = Signal(str)
    closeRequested = Signal()
    fullRequested = Signal()

    def __init__(self, viewport, colors):
        super().__init__(viewport)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setAccessibleName('История комплекта')
        self.hide()
        self.events = []
        self.code = ''
        self.first = 0
        self.source = HistorySource()
        self.entries = [TimelineEntry(self) for _ in range(3)]

        def control(text, label, slot):
            button = QPushButton(text, self)
            button.setAccessibleName(label)
            button.setToolTip(label)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(slot)
            return button
        self.previous = control('‹', 'Предыдущие письма', lambda: self.step(-1))
        self.next = control('›', 'Следующие письма', lambda: self.step(1))
        self.full = control('Подробнее', 'История комплекта и связь писем', self.fullRequested.emit)
        self.dismiss = control('', 'Свернуть историю (Esc)', self.closeRequested.emit)
        self.apply_theme(colors)

    def apply_theme(self, colors):
        self.colors = colors
        self.setStyleSheet('''
            QPushButton {{background:transparent;color:{accent};border:1px solid transparent;
                         padding:0px;font-size:15px;font-weight:600;border-radius:6px;}}
            QPushButton:hover {{background:{hover};}}
            QPushButton:focus {{border-color:{accent};}}
            QPushButton:disabled {{color:{line};}}
        '''.format(**colors))
        self.full.setStyleSheet('font-size:13px;')
        self.dismiss.setIcon(ui_icon('close', colors['muted'], 17))
        self.update()

    def load(self, owner, identity, code):
        self.code, self.anchor = code, identity
        self.message = 'Для этого шифра нет подтверждённой истории'
        try:
            self.events = self.source.read(owner, identity, code)
        except sqlite3.Error:
            self.events = []
            self.message = 'Историю не удалось прочитать. Попробуйте открыть шифр ещё раз.'
        self.records = getattr(owner,'registry_index',None) or owner.records
        index = next((i for i, e in enumerate(self.events) if e['id'] == identity), 0)
        self.first = max(0, index - self.capacity() + 1)
        self.arrange()

    def clear(self):
        self.hide()
        self.records = None
        self.events = []
        self.code = ''

    def capacity(self):
        return min(len(self.entries), max(1, (self.parent().width() - 50) // 230))

    def step(self, direction):
        self.first += direction * self.capacity()
        self.arrange()

    def arrange(self):
        count = self.capacity()
        n = len(self.events)
        self.first = max(0, min(self.first, n-count))
        self.dismiss.setGeometry(self.width()-50, 16, 28, 27)
        self.full.setGeometry(self.width()-142, 16, 89, 27)
        self.previous.setGeometry(self.width()-270, 16, 27, 27)
        self.next.setGeometry(self.width()-174, 16, 27, 27)
        self.previous.setVisible(n > count)
        self.next.setVisible(n > count)
        self.previous.setEnabled(self.first > 0)
        self.next.setEnabled(self.first + count < n)
        width = (self.width()-46) // count
        for i, button in enumerate(self.entries):
            pos = self.first + i
            active = i < count and pos < n
            if active:
                entry = self.events[pos]
                button.bind(entry, self.records[entry['id']], self.anchor, i+1 < count and pos+1 < n)
                button.setGeometry(23 + i*width, 47, width, 86)
            button.setVisible(active)
        self.update()

    def resizeEvent(self, event):
        if event.oldSize().width() != self.width():
            self.arrange()

    def paintEvent(self, event):
        p = QPainter(self)
        c = self.colors
        p.fillRect(self.rect(), QColor(c['surface']))
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QColor(c['line']))
        p.setBrush(QColor(c['faint']))
        p.drawRoundedRect(10, 7, self.width()-20, self.HEIGHT-14, 11, 11)
        _line(p, QRect(29,15,168,28), 'История комплекта', c['ink'], 16, True)
        end = self.full.x()
        if len(self.events) > self.capacity():
            end = self.previous.x()
            _line(p, QRect(end+30,15,66,28), f'{self.first+1}–{self.first+self.capacity()} / {len(self.events)}',
                  c['muted'], 12)
        _line(p, QRect(200,15,max(0,end-206),28), self.code, c['accent'], 15, True)
        if not self.events:
            _line(p, QRect(29,60,self.width()-58,42), self.message, c['muted'], 14)
        p.end()
