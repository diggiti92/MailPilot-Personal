"""Full-page overview. Read only the desktop's in-memory mail and task projections."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from email.utils import parseaddr
from heapq import nlargest
from html import escape
from math import ceil

from PySide6.QtCore import Qt, QPointF, QRectF, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractButton, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from core import MSK
from design_ui import ui_icon
from presentation import mail_timestamp
from reader_ui import reader_header, reader_badge_colors
from task_board import event_status
from task_model import deadline_bucket
from themes import palette
from workspace_ui import MONTHS, WEEKDAYS, avatar_colors, initials


@dataclass(frozen=True)
class DaySummary:
    days: tuple
    incoming: tuple
    outgoing: tuple
    counts: tuple
    overdue: int
    recent: tuple
    today: tuple
    upcoming: tuple


def summarize(owner, day):
    """Keep archived history and off-project mail out of the work dashboard."""
    days = tuple(day - timedelta(days=i) for i in range(6, -1, -1))
    by_day = {d.isoformat(): i for i, d in enumerate(days)}
    incoming, outgoing = [0]*7, [0]*7
    latest = []
    # Record timestamps are normalized to Moscow time in core before storage.
    for record in owner.records.values():
        if not owner.in_work_period(record) or (hasattr(owner,'outside_work') and owner.outside_work(record)):
            continue
        stamp = record.get('date') or ''
        index = by_day.get(stamp[:10])
        if record.get('direction') == 'Входящее':
            if index is not None:
                incoming[index] += 1
            latest.append(record)
        elif index is not None and record.get('direction') == 'Исходящее':
            outgoing[index] += 1
    recent = nlargest(3, latest, key=lambda r: r.get('date') or '')

    # Count grouped tasks, not the individual emails that generated them.
    reviews = meetings = other = late = 0
    now = day.isoformat()
    today, upcoming = [], []
    for task in owner.tasks_page.tasks:
        if task['state'] == 'Завершено':
            continue
        if task['kind'] == 'Проверка РД':
            reviews += 1
        elif task['kind'] in ('Комиссия', 'Совещание'):
            meetings += 1
        else:
            other += 1
        event = task.get('invitation') or {}
        due = task.get('due') or ''
        if due and deadline_bucket(task, day) == 'Просрочены':
            late += 1
        when = event.get('date') or due
        try:
            date.fromisoformat(when)
        except ValueError:
            continue
        if when == now:
            today.append(task)
        elif when > now:
            upcoming.append(task)

    def order(task):
        event = task.get('invitation') or {}
        return (event.get('date') or task['due'], event.get('time') or '99:99', task['title'])

    return DaySummary(days, tuple(incoming), tuple(outgoing), (reviews, meetings, other), late,
                      tuple(recent), tuple(sorted(today, key=order)), tuple(sorted(upcoming, key=order)))


def _text(p, x, y, width, value, size, color, bold=False, align=Qt.AlignmentFlag.AlignLeft):
    font = QFont('Segoe UI')
    font.setPixelSize(size)
    if bold:
        font.setWeight(QFont.Weight.DemiBold)
    p.setFont(font)
    p.setPen(QColor(color))
    label = p.fontMetrics().elidedText(str(value), Qt.TextElideMode.ElideRight, max(0, int(width)))
    p.drawText(QRectF(x, y-size, width, size*2), Qt.AlignmentFlag.AlignVCenter | align, label)


def _dot(p, x, y, radius, color):
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(QPointF(x, y), radius, radius)


def _box(p, rect, color, radius=7):
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawRoundedRect(rect, radius, radius)


def _ease(fraction):
    return 1 - (1 - min(1.0, max(0.0, fraction)))**3


def _mail_count(n):
    word = 'писем'
    if not 11 <= n % 100 <= 14:
        if n % 10 == 1:
            word = 'письмо'
        elif 2 <= n % 10 <= 4:
            word = 'письма'
    return f'{n} {word}'


def _sent_color(theme):
    # The fog palette's two blues are indistinguishable as adjacent thin strokes.
    return '#117461' if theme.name == 'fog' else theme.blue


_CENTER = Qt.AlignmentFlag.AlignHCenter
_RIGHT = Qt.AlignmentFlag.AlignRight


class _FlowChart(QWidget):
    """One scale and seven fixed positions for both mail directions."""
    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleDescription('Стрелки влево и вправо переключают дни недели')
        self.point = None
        self.progress = 1.0
        self.data = None
        self.setMinimumSize(420, 160)

    def refresh(self, data, theme):
        self.data, self.theme = data, theme
        self.setAccessibleName('Поток писем. ' + '. '.join(
            f'{d:%d.%m} входящих {n}, исходящих {s}'
            for d, n, s in zip(data.days, data.incoming, data.outgoing)))
        self.update()

    def _plot(self):
        left = max(40, len(str(max(self.data.incoming+self.data.outgoing))) * 9 + 17)
        return QRectF(left, 31, self.width()-left-32, self.height()-68)

    def mouseMoveEvent(self, event):
        if not self.data:
            return
        rect = self._plot()
        self.point = max(0, min(6, round(6*(event.position().x()-rect.left())/rect.width())))
        self.update()

    def leaveEvent(self, event):
        self.point = None
        self.update()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            current = self.point if self.point is not None else 6
            self.point = max(0, min(6, current + (1 if event.key() == Qt.Key.Key_Right else -1)))
            self.update()
        else:
            super().keyPressEvent(event)

    def focusOutEvent(self, event):
        self.point = None
        self.update()

    def _line(self, p, rect, points, color):
        path = QPainterPath(points[0])
        for a,b in zip(points,points[1:]):
            middle = (b.x()-a.x())*.42
            path.cubicTo(a.x()+middle, a.y(), b.x()-middle, b.y(), b.x(), b.y())
        area = QPainterPath(path)
        area.lineTo(rect.bottomRight())
        area.lineTo(rect.bottomLeft())
        area.closeSubpath()
        gradient = QLinearGradient(0,rect.top(),0,rect.bottom())
        tint = QColor(color)
        tint.setAlpha(63)
        gradient.setColorAt(0,tint)
        tint.setAlpha(3)
        gradient.setColorAt(1,tint)
        p.fillPath(area,gradient)
        p.setPen(QPen(QColor(color), 2.8))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        for pos in points:
            _dot(p,pos.x(),pos.y(),4.3,color)
            _dot(p,pos.x(),pos.y(),2.2,self.theme.card)

    def paintEvent(self, event):
        if not self.data:
            return
        t, d = self.theme, self.data
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self._plot()
        peak = max(d.incoming+d.outgoing)
        tick = max(1, ceil(peak / 4))
        for i in range(5):
            y = r.bottom()-r.height()*i/4
            p.setPen(QPen(QColor(t.line), .8))
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            _text(p,0,y,r.left()-12,tick*i,13,t.muted,align=_RIGHT)
        step = r.width()/6
        for i, date in enumerate(d.days):
            month = MONTHS[date.month-1]
            label = f'{date.day} {month[:3]}'
            _text(p, r.left()+step*i-31, r.bottom()+21, 62, label,
                  14, t.fg if i==6 else t.muted, i==6, _CENTER)
        if peak == 0:
            _box(p,QRectF(r.center().x()-135,r.center().y()-19,270,38),t.card)
            _text(p,r.center().x()-135,r.center().y(),270,'За семь дней писем нет',15,t.muted,align=_CENTER)
        else:
            for series, ink in ((d.outgoing,_sent_color(t)),(d.incoming,t.accent)):
                points = [QPointF(r.left()+i*step,r.bottom()-r.height()*n/(tick*4)) for i,n in enumerate(series)]
                p.save()
                p.setClipRect(QRectF(r.left()-6,r.top()-7,(r.width()+12)*self.progress,r.height()+14))
                self._line(p,r,points,ink)
                p.restore()

            if self.progress > .97:
                i = self.point
                if i is None:
                    i = (d.incoming if peak in d.incoming else d.outgoing).index(peak)
                x = r.left()+i*step
                incoming, outgoing = d.incoming[i], d.outgoing[i]
                y = r.bottom() - r.height()*max(incoming,outgoing)/(tick*4)
                p.setPen(QPen(QColor(t.muted),1,Qt.PenStyle.DotLine))
                p.drawLine(QPointF(x,y),QPointF(x,r.bottom()))
                color = t.accent if incoming >= outgoing else _sent_color(t)
                halo = QColor(color)
                halo.setAlpha(38)
                _dot(p,x,y,10,halo)
                _dot(p,x,y,6,color)
                _dot(p,x,y,3,t.card)
                if self.point is None:
                    label = _mail_count(peak)
                    width = max(80, 14+8*len(label))
                else:
                    label = f'{d.days[i]:%d.%m}   Входящие {incoming}   Исходящие {outgoing}'
                    width = 270+9*max(0,len(str(incoming))+len(str(outgoing))-4)
                left = min(self.width()-width-3,max(3,x-width/2))
                _box(p,QRectF(left,y-31,width,24),color,6)
                _text(p,left,y-19,width,label,13,t.on_accent,True,_CENTER)
        if self.hasFocus() and self.point is not None:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(t.accent),1))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1,1,-1,-1),7,7)
        p.end()


class _TaskRing(QAbstractButton):
    labels = ('Проверка РД','Встречи','Прочие')

    def __init__(self):
        super().__init__()
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumSize(289,125)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
        self.progress = 1.0
        self.data = None

    def refresh(self, data, theme):
        self.data, self.theme = data, theme
        self.setAccessibleName('Открыть задачи. ' + ', '.join(
            f'{s} {n}' for s,n in zip(self.labels,data.counts)))
        self.setToolTip('Открыть доску задач')
        self.update()

    def paintEvent(self, event):
        if not self.data:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t, counts = self.theme, self.data.counts
        w, h = self.width(),self.height()
        if self.underMouse() or self.hasFocus():
            _box(p,QRectF(self.rect()),t.hover,10)
        left = min(w*.49, w-166)
        center = QPointF(left/2,h/2)
        radius = min(left/2-13,h/2-12,96)
        ring = QRectF(center.x()-radius,center.y()-radius,2*radius,2*radius)
        thickness = min(radius*.20,16)
        p.setPen(QPen(QColor(t.line),thickness))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(ring)
        total = sum(counts)
        cursor = 0
        for i, (n, label, color) in enumerate(zip(counts,self.labels,(t.accent,_sent_color(t),'#e2a53a'))):
            if n:
                span = 360*n/total
                gap = min(13,span*.3) if n!=total else 0
                sweep = int(max(0,min(self.progress*360-cursor,span-gap))*16)
                pen = QPen(QColor(color),thickness,Qt.PenStyle.SolidLine,
                           Qt.PenCapStyle.RoundCap if gap>=12 or n==total else Qt.PenCapStyle.FlatCap)
                p.setPen(pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                if sweep:
                    p.drawArc(ring,int((90-cursor-gap/2)*16),-sweep)
                cursor += span
            y = center.y()+(i-1)*min(48,h*.27)
            _dot(p,left+13,y,4.6,color)
            _text(p,left+25,y,w-left-70,label,15 if w>325 else 14,t.fg)
            _text(p,w-49,y,44,n,16,t.fg,True,_RIGHT)
        size = min(42,int(2.35*radius/max(4,len(str(total))+1)))
        _text(p,0,h/2-9,left,round(total*self.progress),size,t.fg,True,_CENTER)
        _text(p,0,h/2+size*.5,left,'всего',14,t.muted,align=_CENTER)
        p.end()


class _Entry(QAbstractButton):
    """A keyboard-navigable row, with the whole subject available even when elided."""
    def __init__(self, owner, agenda):
        super().__init__()
        self.owner = owner
        self.agenda = agenda
        self.progress = 1.0
        self.item = None
        self.setMinimumHeight(68 if agenda else 50)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
        self.clicked.connect(self.open_item)
        self.hide()

    def open_item(self):
        if self.item:
            if self.agenda:
                self.owner.tasks_page.open_task(self.item)
            else:
                self.owner.open_task_message(self.item['id'])

    def refresh(self, item, theme, today):
        self.item, self.theme = item, theme
        self.setVisible(item is not None)
        if not item:
            return
        if self.agenda:
            event = item.get('invitation') or {}
            day = event.get('date') or item.get('due')
            time = event.get('time') or ('Срок' if not event else 'Время не указано')
            self.when = time if day == today.isoformat() else '.'.join(reversed(day[5:].split('-'))) + '  ·  ' + time
            self.title = item['title']
            origin = item.get('sender') or ''
            self.sender = parseaddr(origin)[0] or origin
            project = item.get('project')
            if project == 'Проверить':
                project = ''
            self.tag = '  ·  '.join(v for v in (project,event_status(item),self.sender or item['kind']) if v)
        else:
            header = reader_header(item)
            self.sender = header.sender
            self.title, self.tag = header.title, header.status or header.project
            self.when = mail_timestamp(item.get('date'), with_year=False)
            if self.when.startswith(today.strftime('%d.%m')+' ') and item['date'][:10]==today.isoformat():
                self.when = self.when[-5:]
        self.setAccessibleName('  ·  '.join(s for s in
            (self.when, '' if self.agenda else self.sender, self.title, self.tag) if s))
        # Mail subjects and display names must remain plain text in Qt tooltips.
        self.setToolTip('<span>' + escape(self.accessibleName()) + '</span>')
        self.update()

    def paintEvent(self, event):
        if not self.item:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setOpacity(self.progress)
        p.translate(0, (1-self.progress)*6)
        t = self.theme
        w, h = self.width(),self.height()
        y = h/2
        if self.underMouse() or self.hasFocus():
            _box(p,QRectF(self.rect()),t.hover,9)
        else:
            p.setPen(QColor(t.line))
            p.drawLine(7,0,w-7,0)
        if self.agenda:
            color = _sent_color(t) if self.item.get('invitation') else t.accent
            _dot(p,21,y-20,10,t.blue_bg if self.item.get('invitation') else t.selected)
            _dot(p,21,y-20,6,color)
            _dot(p,21,y-20,3,t.card)
            _text(p,40,y-20,w-48,self.when,16,color,True)
            _text(p,40,y+1,w-48,self.title,16,t.fg,True)
            _text(p,40,y+22,w-48,self.tag,14,t.muted)
        else:
            fill, ink = avatar_colors(self.sender,t)
            _dot(p,27,y,19,fill)
            _text(p,8,y,38,initials(self.sender) or '•',14,ink,True,_CENTER)
            date_width = 108
            badge_width = min(142, 20 + len(self.tag)*8) if self.tag else 0
            right = w-10-date_width
            _text(p,59,y-10,right-73-badge_width,self.sender,14,t.muted)
            _text(p,59,y+11,right-73-badge_width,self.title,16,t.fg,True)
            if badge_width:
                badge_x = right-badge_width
                color,bg = reader_badge_colors(self.tag,t)
                _box(p,QRectF(badge_x,y-13,badge_width,26),bg)
                _text(p,badge_x+4,y,badge_width-8,self.tag,13,color,True,_CENTER)
            _text(p,right,y,date_width,self.when,15,t.fg,True,_RIGHT)
        p.end()


class _Panel(QFrame):
    def __init__(self, heading):
        super().__init__()
        self.setObjectName('overviewPanel')
        self.column = QVBoxLayout(self)
        self.column.setContentsMargins(15,10,15,10)
        self.column.setSpacing(4)
        self.header = QHBoxLayout()
        self.header.setContentsMargins(5,0,4,0)
        self.header.setSpacing(13)
        self.title = QLabel(heading)
        self.title.setObjectName('overviewHeading')
        self.title.setMinimumHeight(38)
        self.header.addWidget(self.title,1)
        self.column.addLayout(self.header)

    def link(self, text, slot):
        button = QPushButton(text)
        button.setObjectName('overviewLink')
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(slot)
        self.header.addWidget(button)
        return button


class _ListPanel(_Panel):
    def __init__(self, heading, owner, agenda):
        super().__init__(heading)
        self.entries = [_Entry(owner, agenda) for _ in range(2 if agenda else 3)]
        for row in self.entries:
            self.column.addWidget(row,1)
        self.empty = QLabel()
        self.empty.setObjectName('mutedLabel')
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.column.addWidget(self.empty,1)

    def refresh(self, items, theme, day, empty_text):
        self.empty.setVisible(not items)
        self.empty.setText(empty_text)
        for i, row in enumerate(self.entries):
            row.refresh(items[i] if i<len(items) else None, theme, day)


class DayDashboard(QWidget):
    """Top-level desktop view. Navigation and synchronization belong to App."""
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.setObjectName('dayDashboard')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.theme = None
        self.summary = None
        grid = QGridLayout(self)
        grid.setContentsMargins(16, 11, 16, 13)
        grid.setHorizontalSpacing(15)
        grid.setVerticalSpacing(13)
        grid.setColumnStretch(0,63)
        grid.setColumnStretch(1,37)
        grid.setRowStretch(1,51)
        grid.setRowStretch(2,49)
        heading = QHBoxLayout()
        heading.setContentsMargins(3,0,5,0)
        heading.setSpacing(9)
        title = QLabel('Обзор дня')
        title.setObjectName('overviewTitle')
        title.setMinimumHeight(39)
        heading.addWidget(title,1)
        self.calendar = QLabel()
        self.date_label = QLabel()
        self.date_label.setObjectName('overviewDate')
        heading.addWidget(self.calendar)
        heading.addWidget(self.date_label)
        grid.addLayout(heading,0,0,1,2)

        flow = _Panel('Поток писем')
        flow.title.setToolTip('Все входящие и исходящие за последние семь дней в выбранном периоде.')
        self.incoming, self.outgoing = QLabel(), QLabel()
        flow.header.addWidget(self.incoming)
        flow.header.addWidget(self.outgoing)
        self.chart = _FlowChart()
        flow.column.addWidget(self.chart,1)
        grid.addWidget(flow,1,0)

        tasks = _Panel('Открытые задачи')
        self.task_icon = QLabel()
        tasks.header.addWidget(self.task_icon)
        self.ring = _TaskRing()
        self.ring.clicked.connect(self._all_tasks)
        tasks.column.addWidget(self.ring,1)
        self.late = QLabel()
        self.late.setContentsMargins(5,4,0,2)
        tasks.column.addWidget(self.late)
        grid.addWidget(tasks,1,1)

        self.recent = _ListPanel('Последние письма',owner,False)
        self.recent.title.setToolTip('Три последних входящих за выбранный период.')
        self.mail_link = self.recent.link('Все входящие  →', owner.show_all_mail)
        self.mail_link.setToolTip('Открыть все входящие')
        grid.addWidget(self.recent,2,0)
        self.agenda = _ListPanel('Сегодня',owner,True)
        self.agenda_offset = 0
        self.agenda_items = ()
        self.agenda_prev = self.agenda.link('‹',lambda:self._turn_agenda(-1))
        self.agenda_next = self.agenda.link('›',lambda:self._turn_agenda(1))
        for control, label in ((self.agenda_prev,'Предыдущие события'),(self.agenda_next,'Следующие события')):
            control.setFixedSize(26,30)
            control.setAccessibleName(label)
            control.setToolTip(label)
            control.hide()
        self.tasks_link = self.agenda.link('Все задачи  →', self._all_tasks)
        grid.addWidget(self.agenda,2,1)

        self.animation = QVariantAnimation(self)
        self.animation.setStartValue(0.)
        self.animation.setEndValue(1.)
        self.animation.setDuration(860)
        self.animation.valueChanged.connect(self._step)

    def _all_tasks(self):
        self.owner.tasks_page.reset_filters()
        self.owner.open_section(8)

    def _turn_agenda(self, direction):
        size = len(self.agenda.entries)
        count = len(self.agenda_items)
        self.agenda_offset = max(0, min(self.agenda_offset + size*direction, (count-1)//size*size))
        self.agenda_prev.setEnabled(self.agenda_offset>0)
        self.agenda_next.setEnabled(self.agenda_offset+size<count)
        self.agenda_prev.setVisible(count>size)
        self.agenda_next.setVisible(count>size)
        self.agenda.refresh(self.agenda_items[self.agenda_offset:],self.theme,self.agenda_day,self.agenda_empty)

    def _apply_theme(self,t):
        self.theme = t
        self.calendar.setPixmap(ui_icon('calendar',t.accent,20).pixmap(20,20))
        self.task_icon.setPixmap(ui_icon('tasks',t.accent,22).pixmap(22,22))
        self.setStyleSheet(f'''
            QWidget#dayDashboard {{background:{t.bg};}}
            QFrame#overviewPanel {{background:{t.card};border:1px solid {t.line};border-radius:15px;}}
            QLabel#overviewHeading {{font-weight:650;font-size:19px;color:{t.fg};}}
            QLabel#overviewTitle {{font-weight:700;font-size:26px;color:{t.fg};}}
            QLabel#overviewDate {{font-weight:600;font-size:16px;color:{t.fg};}}
            QPushButton#overviewLink {{background:transparent;color:{t.accent};font-size:14px;
                padding:6px;border:1px solid transparent;font-weight:600;}}
            QPushButton#overviewLink:hover {{background:{t.selected};}}
            QPushButton#overviewLink:disabled {{color:{t.line};}}
            QPushButton#overviewLink:focus {{border-color:{t.accent};}}
        ''')

    def refresh(self):
        owner = self.owner
        t = palette(owner.settings.get('theme'))
        if t != self.theme:
            self._apply_theme(t)
        day = datetime.now(MSK).date()
        self.date_label.setText(f'{WEEKDAYS[day.weekday()]}, {day.day} {MONTHS[day.month-1]}')
        data = self.summary = summarize(owner, day)
        self.chart.refresh(data,t)
        for label, name, counts, color in ((self.incoming,'Входящие',data.incoming,t.accent),
                                           (self.outgoing,'Исходящие',data.outgoing,_sent_color(t))):
            label.setText(f'<span style="color:{color}">●</span>  {name}  <b>{sum(counts)}</b>')
        self.ring.refresh(data,t)
        self.late.setStyleSheet(f'color:{t.amber if data.overdue else t.accent};border-top:1px solid {t.line};')
        self.late.setText(f'Просрочено задач: {data.overdue}' if data.overdue else 'Нет просроченных задач')
        pending = 'Открываем почту…' if getattr(owner,'startup_loading',False) else ''
        if getattr(owner,'startup_failed',False):
            pending = 'Не удалось открыть почту'
        if pending:
            self.late.setText(pending)
        self.recent.refresh(data.recent,t,day,pending or 'Входящих писем за этот период пока нет')
        items = data.today or data.upcoming
        label = 'Ближайшие' if data.upcoming and not data.today else 'Сегодня'
        self.agenda.title.setText(label + (f'  ·  {len(items)}' if items else ''))
        self.agenda.title.setToolTip('Встречи и сроки по порядку. Все записи доступны на доске задач.')
        if self.agenda_items != items:
            self.agenda_offset = 0
        self.agenda_items, self.agenda_day = items, day
        self.agenda_empty = pending or 'Нет запланированных встреч и сроков'
        self._turn_agenda(0)

    def _step(self, progress):
        self.chart.progress = _ease(progress)
        self.ring.progress = _ease(progress)
        self.chart.update()
        self.ring.update()
        for panel in (self.recent,self.agenda):
            for i, row in enumerate(panel.entries):
                row.progress = _ease((progress-.06*i)*2.5)
                row.update()

    def animate(self):
        self.animation.stop()
        self._step(0.)
        self.animation.start()

    def hideEvent(self, event):
        self.animation.stop()
        self._step(1.)
        super().hideEvent(event)
