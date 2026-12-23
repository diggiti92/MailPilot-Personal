"""Local overview and reusable controls for the desktop mail workspace."""
from datetime import timedelta
from email.utils import parseaddr
import re

from PySide6.QtCore import Qt, QByteArray, QRectF, QSize
from PySide6.QtGui import QPainter, QPainterPath, QColor, QFont
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QWidget, QScrollArea, QPushButton, QHBoxLayout, QLabel,
                               QVBoxLayout, QSizePolicy)

from brand import plane_pixmap
from design_ui import ui_icon
from task_board import event_status
from themes import palette

MONTHS = 'января февраля марта апреля мая июня июля августа сентября октября ноября декабря'.split()
WEEKDAYS = 'Понедельник Вторник Среда Четверг Пятница Суббота Воскресенье'.split()
SHORT = 'пн вт ср чт пт сб вс'.split()


def initials(name):
    name = parseaddr(name)[0] or name
    parts = [s for s in re.findall(r'[а-яёА-ЯЁA-Za-z0-9]+', name.partition('@')[0])
             if s.upper() not in ('ООО','АО','ЗАО','ПАО','ОАО','ИП')]
    return (''.join(p[0] for p in parts[:2]) or name[:1] or '?').upper()


def avatar_colors(sender, dark):
    t = palette(dark)
    pairs = ((t.selected, t.accent), (t.amber_bg, t.amber), ('#e3e7fb','#434998'),
             (t.blue_bg, t.blue), ('#f8dfeb','#953461'), ('#e6efd9','#456428'))
    i = sum(map(ord,sender.casefold())) % len(pairs)
    return pairs[i][::-1] if t.dark and i in (2, 4, 5) else pairs[i]


def _tint(base, ink, amount):
    a, b = QColor(base), QColor(ink)
    return QColor.fromRgbF(*(x + (y - x) * amount for x, y in zip(a.getRgbF(), b.getRgbF()))).name()


def plane_mark():
    mark = QLabel()
    mark.setFixedSize(38,38)
    pixmap = plane_pixmap(76)
    pixmap.setDevicePixelRatio(2)
    mark.setPixmap(pixmap)
    return mark


class ElidedLabel(QLabel):
    """Keep long mail and folder names from setting the minimum window width."""
    def __init__(self, value=''):
        super().__init__(value)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(16)

    def paintEvent(self, event):
        rect = self.contentsRect()
        text = self.fontMetrics().elidedText(self.text(),Qt.TextElideMode.ElideRight,rect.width())
        painter = QPainter(self)
        painter.setPen(self.palette().windowText().color())
        painter.drawText(rect,Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,text)
        painter.end()


class DayBanner(QWidget):
    """A small, scalable Baltic cityscape drawn directly by Qt."""
    def __init__(self):
        super().__init__()
        self.setFixedHeight(132)
        self.theme = None
        self.day = None

    def refresh(self, today, dark):
        self.day = today
        t = palette(dark)
        if t != self.theme:
            self.theme = t
            # The right-hand drawing is independent of the label width.
            cable = t.accent
            far, near, sea = (_tint(t.selected, cable, alpha) for alpha in (.18, .42, .27))
            white = t.fg if t.dark else t.card
            skyline = ''.join(f'<rect x="{x}" y="{95-h}" width="{w}" height="{h}" />'
                              for x,w,h in [(4,14,9),(20,13,16),(35,18,11),(54,14,15),(70,10,24),
                                            (81,8,15),(90,13,9),(105,15,12),(125,22,17),(154,10,10),
                                            (179,13,13),(195,23,17),(219,12,22),(232,14,25),
                                            (247,19,17),(268,26,10),(305,17,14),(325,10,23),(340,17,12)])
            span = ''.join(f'<path d="M{x} {y} L{x+d} 95"/>' for x,y in [(126,51),(260,28)]
                           for d in (-64,-52,-40,-28,-16,16,28,40,52,64))
            svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 346 132">
              <circle cx="207" cy="58" r="30" fill="#ffca78"/>
              <g fill="{far}">{skyline}
                <path d="M40 89L47 36 53 89 M159 90V65H162V60L165 45 168 60V65H171V90Z"/>
              </g>
              <path d="M0 104Q60 97 120 102T260 94L346 96V132H0Z" fill="{sea}"/>
              <path d="M45 99L90 99V110H45Z M269 98H346V112H269Z" fill="{near}"/>
              <g stroke="{cable}" fill="none" stroke-width="1">{span}</g>
              <path d="M118 110L125 48H128L135 110H129L126 65 123 110Z M249 110L258 25H262L271 110H264L260 46 256 110Z" fill="{cable}"/>
              <path d="M33 95H346" stroke="{cable}" fill="none" stroke-width="4"/>
              <path d="M0 116H50 M84 110H108 M130 120H192 M199 112H241 M273 116H334 M204 126H270" stroke="{white}" opacity=".72" stroke-width="2" stroke-linecap="round"/>
              <path d="M6 60C51 32 87 58 99 33C106 17 77 17 83 32C91 51 115 26 145 22" fill="none" stroke="{cable}" stroke-dasharray="4 4" stroke-width="1.5"/>
              <path d="M135 19 177 9 155 38 151 25Z" fill="{cable}"/>
              <path d="M149 24 177 9 151 28 148 34Z" fill="{white}"/>
              <path d="M286 45q5 -5 10 0q5 -5 10 0 M309 35q4 -4 8 0q4 -4 8 0" fill="none" stroke="{cable}" stroke-width="1.6"/>
            </svg>'''
            self.art = QSvgRenderer(QByteArray(svg.encode()))
        self.setAccessibleName(self.caption())
        self.update()

    def caption(self):
        return f'{self.day.day} {MONTHS[self.day.month-1]}, {WEEKDAYS[self.day.weekday()].lower()}'

    def paintEvent(self, event):
        if not self.day:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()),12,12)
        painter.setClipPath(path)
        painter.fillPath(path,QColor(self.theme.selected))
        width = min(346, max(152, self.width()-198))
        height = width * 132 / 346
        self.art.render(painter, QRectF(self.width()-width, self.height()-height, width, height))
        font = QFont('Segoe UI')
        font.setPixelSize(12)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(self.theme.accent))
        painter.drawText(20,32,'ОБЗОР ДНЯ')
        font.setPixelSize(25)
        font.setWeight(QFont.Weight.Bold)
        painter.setFont(font)
        painter.setPen(QColor(self.theme.fg))
        painter.drawText(19,69, f'{self.day.day} {MONTHS[self.day.month-1]}')
        font.setPixelSize(15)
        font.setWeight(QFont.Weight.Normal)
        painter.setFont(font)
        painter.drawText(20,96,WEEKDAYS[self.day.weekday()])
        painter.end()


class WeekChart(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(112)
        self.data = []

    def refresh(self, today, counts, dark):
        self.theme = palette(dark)
        self.previous_fill = _tint(self.theme.selected, self.theme.accent, .30)
        self.data = [(today - timedelta(days=i), n) for i,n in zip(range(6,-1,-1),counts)]
        self.setAccessibleName(', '.join(f'{day:%d.%m} — {n}' for day,n in self.data))
        self.update()

    def paintEvent(self, event):
        if not self.data:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = QFont('Segoe UI')
        f.setPixelSize(12)
        p.setFont(f)
        step = self.width()/7
        max_value = max(1,max(n for day,n in self.data))
        for i,(day,n) in enumerate(self.data):
            h = max(3,62*n/max_value)
            w = min(46,step*0.52)
            x = step*(i+0.5)
            p.setPen(Qt.PenStyle.NoPen)
            fill = self.theme.accent if i == 6 else self.previous_fill
            p.setBrush(QColor(fill if n else self.theme.line))
            p.drawRoundedRect(QRectF(x-w/2,85-h,w,h),min(5,h/2),min(5,h/2))
            p.setPen(QColor(self.theme.muted))
            p.drawText(QRectF(step*i,64-h,step,20),Qt.AlignmentFlag.AlignCenter,str(n))
            p.drawText(QRectF(step*i,87,step,22),Qt.AlignmentFlag.AlignCenter,
                       'Сегодня' if i == 6 else f'{SHORT[day.weekday()]} {day.day}')
        p.end()


class DayView(QScrollArea):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.setObjectName('dayView')
        self.setWidgetResizable(True)
        body = QWidget()
        body.setObjectName('dayContent')
        layout = QVBoxLayout(body)
        layout.setContentsMargins(17,17,17,11)
        layout.setSpacing(12)
        self.banner = DayBanner()
        layout.addWidget(self.banner)
        controls = QHBoxLayout()
        heading = QLabel('События и сроки')
        heading.setObjectName('dayHeading')
        controls.addWidget(heading)
        controls.addStretch()
        link = QPushButton('Все задачи  →')
        link.setObjectName('dayLink')
        link.clicked.connect(lambda: owner.open_section(8))
        controls.addWidget(link)
        layout.addLayout(controls)
        self.rows = QVBoxLayout()
        self.rows.setSpacing(4)
        layout.addLayout(self.rows)
        chart_row = QHBoxLayout()
        label = QLabel('Входящие за 7 дней')
        label.setObjectName('dayHeading')
        chart_row.addWidget(label)
        self.total = QLabel()
        self.total.setObjectName('mutedLabel')
        chart_row.addStretch()
        chart_row.addWidget(self.total)
        layout.addSpacing(6)
        layout.addLayout(chart_row)
        self.chart = WeekChart()
        layout.addWidget(self.chart)
        layout.addStretch()
        self.setWidget(body)

    def refresh(self, today, tasks, counts, dark):
        t = palette(dark)
        self.banner.refresh(today, t)
        self.chart.refresh(today, counts, t)
        self.total.setText(f'Всего  {sum(counts)}')
        while self.rows.count():
            widget = self.rows.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        schedule = []
        for task in tasks:
            if task['state'] == 'Завершено':
                continue
            event = task.get('invitation',{})
            day = event.get('date') or task.get('due')
            if not day or (event and day < today.isoformat()):
                continue
            schedule.append((day, event.get('time') or '99:99',task))
        schedule.sort(key=lambda t:(t[0], t[1]))
        # Don't allow a backlog of overdue RD to hide upcoming invitations.
        upcoming = [item for item in schedule if item[0] >= today.isoformat()]
        overdue = [item for item in schedule if item[0] < today.isoformat()]
        visible = (upcoming + overdue)[:3]
        if not visible:
            empty = QLabel('На ближайшее время нет встреч и задач со сроком.')
            empty.setObjectName('dayEmpty')
            empty.setWordWrap(True)
            self.rows.addWidget(empty)
        for day,clock,task in visible:
            event = task.get('invitation', {})
            late = day < today.isoformat()
            label = 'Сегодня' if day == today.isoformat() else '.'.join(reversed(day[5:].split('-')))
            if clock != '99:99':
                label += '  ·  ' + clock
            row = QPushButton()
            row.setObjectName('agendaRow')
            row.setCursor(Qt.CursorShape.PointingHandCursor)
            row.setFixedHeight(58)
            row.clicked.connect(lambda checked=False,t=task: self.owner.tasks_page.open_task(t))
            content = QHBoxLayout(row)
            content.setContentsMargins(8,4,8,4)
            content.setSpacing(10)
            icon = QLabel()
            color = ('#ef9685' if t.dark else '#ab4634') if late else t.accent
            icon.setPixmap(ui_icon('calendar' if event else 'file',color,20).pixmap(20,20))
            content.addWidget(icon)
            info = QVBoxLayout()
            info.setSpacing(1)
            what = ElidedLabel(task['title'])
            what.setObjectName('agendaTitle')
            detail = ElidedLabel('  ·  '.join(x for x in (task['project'],event_status(task) or task['kind'],
                                 'Просрочено' if late else '') if x))
            detail.setObjectName('mutedLabel')
            info.addWidget(what)
            info.addWidget(detail)
            content.addLayout(info,1)
            slot = QLabel(label)
            slot.setStyleSheet(f'color:{color};font-weight:600;')
            content.addWidget(slot)
            row.setAccessibleName(' '.join((what.text(),detail.text(),label)))
            row.setToolTip(row.accessibleName())
            self.rows.addWidget(row)
