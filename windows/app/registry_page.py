"""A mail register with a code and its revision in adjacent columns."""
import re
from email.utils import getaddresses, parseaddr
from functools import lru_cache
from html import escape

from PySide6.QtCore import QDate, QEasingCurve, QRect, QSize, Qt, QSignalBlocker, QStringListModel, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QPen
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QCompleter, QDateEdit, QGridLayout, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QPushButton, QSizePolicy,
    QStackedWidget, QStyle, QStyledItemDelegate, QTableView, QToolTip, QVBoxLayout, QWidget,
)

from design_ui import ui_icon
from mail_client import displayed_review_set, normal_search
from original_mail import sender_source
from presentation import mail_timestamp
from registry_export import REGISTRY_COLUMNS, registry_value
from registry_inline import InlineHistory
from registry_topic import topic_lines
from review_set import REVISION_SEPARATOR
from themes import palette


# Keep the original logical indexes for selection and history. Only the view
# changes order and combines certain fields in narrow windows.
_CAPTIONS = {'date': 'Дата', 'organization': 'От кого / кому', 'review_sets': 'Шифр РД'}
TABLE_COLUMNS = tuple((name, _CAPTIONS.get(name, caption), width)
                      for name, caption, width, *_ in REGISTRY_COLUMNS) + (
    ('revision', 'Ревизия', 100), ('time', 'Время', 85))
_COLUMN = {spec[0]: i for i, spec in enumerate(TABLE_COLUMNS)}
_COMPACT = ('date','time','organization','outgoing_number','review_sets','revision','project','subject')
_FULL = _COMPACT + ('direction','original_date','summary')


def _register_colors(owner):
    t = palette(getattr(owner, 'settings', {}).get('theme'))
    return dict(surface=t.card, faint=t.subtle, ink=t.fg, muted=t.muted, line=t.line,
                accent=t.accent, selected=t.selected, hover=t.hover, blue=t.blue, blue_bg=t.blue_bg,
                amber=t.amber)


@lru_cache(maxsize=1024)
def _party(value, outgoing):
    if outgoing and ('@' in value or '<' in value):
        people = [(name or address).strip() for name,address in getaddresses([value]) if name or address]
        if people:
            return people[0] + (f'  +{len(people)-1}' if len(people)>1 else '')
    return (parseaddr(value)[0] or value) if '<' in value else value


def correspondent(record):
    outgoing = record.get('direction') == 'Исходящее'
    if not outgoing:
        from original_mail import displayed_sender
        return displayed_sender(record) or 'Отправитель не указан'
    value = (record.get('recipients') or '').strip()
    return _party(value, outgoing) or ('Адресат не указан' if outgoing else 'Отправитель не указан')


def reference(record):
    number = (record.get('outgoing_number') or '').strip().lstrip('№').strip()
    original = mail_timestamp(record.get('original_date')).partition(' ')[0]
    if number:
        return 'Исх. № ' + number + (' от ' + original if original else '')
    if original and original != mail_timestamp(record.get('date')).partition(' ')[0]:
        return ('Оригинал от ' if record.get('direction')=='Исходящее' else 'Письмо от ') + original
    return ''


def project_label(record):
    project = record.get('project') or ''
    return {'Проверить': '', 'Общий объект':'Общий', 'Смешанное':'Несколько объектов'}.get(project, project)


def _sets(record):
    labels = record.get('review_sets') or ()
    return (labels,) if isinstance(labels, str) else labels


def visible_set(record, query='', filters=None):
    """Always display and sort the two parts of the same matching set."""
    labels = filters.matching_sets(record) if filters else _sets(record)
    label = displayed_review_set(labels, query)
    code, _, revision = label.partition(REVISION_SEPARATOR)
    return code, revision


def _natural(value):
    return tuple((0, int(p)) if p.isdecimal() and len(p) < 100 else (1, p.casefold())
                 for p in re.split(r'(\d+)', value) if p)


@lru_cache(maxsize=8192)
def register_stamp(value):
    day, _, clock = mail_timestamp(value).partition(' ')
    return day or value, clock


_MONTHS = ('Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь',
           'Июль', 'Август', 'Сентябрь', 'Октябрь', 'Ноябрь', 'Декабрь')


@lru_cache(maxsize=8192)
def _date_key(value):
    day, _ = register_stamp(value)
    if re.fullmatch(r'\d{2}\.(0[1-9]|1[012])\.\d{4}', day):
        return day[6:] + '-' + day[3:5] + '-' + day[:2]
    return ''


def _month(value):
    return _date_key(value)[:7]


def _fold(value):
    return ' '.join(str(value or '').casefold().replace('ё','е').split())


_QUOTES = str.maketrans('', '', '«»„“”"')


def _number(value):
    value = re.sub(r'^(?:исх(?:одящий)?\.?\s*)?[№#]?\s*', '', _fold(value))
    return normal_search(value).replace(' ', '')


def _code(value):
    # Short codes such as НВ.3 are also typed as НВ3. Keep numeric sections
    # distinct, e.g. НВ1.2 must not become НВ12.
    return re.sub(r'(?<=[a-zа-я])\.(?=\d)', '', normal_search(value).replace(' ', ''))


def _revision(value):
    value = _fold(value).lstrip('№# ')
    return (value.lstrip('0') or '0') if value.isdecimal() else value


class RegisterFilters:
    def __init__(self, *, start='', end='', party='', number='', subject='', code='', revision=''):
        self.start, self.end = start, end
        token = _code(code)
        # A partial prefix is useful. A numbered ending should not also return
        # НВ.30 when looking up НВ.3.
        suffix = r'(?!\d|\.\d)' if token[-1:].isdigit() else ''
        self._code_pattern = re.compile(re.escape(token) + suffix) if token else None
        self._party = _fold(party).translate(_QUOTES).split()
        self._subject = _fold(subject).split()
        self._number = _number(number)
        self._revision = _revision(revision)

    def matching_sets(self, record):
        labels = _sets(record)
        if not (self._revision or self._code_pattern):
            return labels
        matched = []
        for label in labels:
            code, _, revision = label.partition(REVISION_SEPARATOR)
            if self._revision and self._revision != _revision(revision):
                continue
            if not self._code_pattern or self._code_pattern.search(_code(code)):
                matched.append(label)
        return matched

    def accepts(self, record):
        if self.start or self.end:
            day = _date_key(record.get('date') or '')
            if not day or day < self.start or (self.end and day > self.end):
                return False
        if self._number and self._number not in _number(record.get('outgoing_number')):
            return False
        if self._subject:
            subject = _fold(record.get('subject'))
            if not all(word in subject for word in self._subject):
                return False
        if self._party:
            parties = ((record.get('recipients'),) if record.get('direction') == 'Исходящее' else
                       (registry_value(record, 'organization'), sender_source(record)))
            candidates = (_fold(name).translate(_QUOTES) for name in (correspondent(record), *parties))
            if not any(all(word in name for word in self._party) for name in candidates):
                return False
        return not (self._code_pattern or self._revision) or bool(self.matching_sets(record))


def _lines(record, field, compact, query='', stack_time=False, stack_project=False):
    if field in ('review_sets','revision'):
        code, revision = visible_set(record,query)
        return (revision if field == 'revision' else code), ''
    if field in ('date','time'):
        day, clock = register_stamp(record.get('date') or '')
        return (day, clock if stack_time else '') if field == 'date' else (clock, '')
    if field == 'organization':
        return correspondent(record), project_label(record) if stack_project else ''
    if field == 'subject' and compact:
        return topic_lines(record)
    value = registry_value(record, field)
    if field == 'original_date':
        return mail_timestamp(value) or value, ''
    if field == 'project' and value == 'Общий объект':
        return 'Общий', ''
    if field == 'outgoing_number':
        return value.strip().lstrip('№').strip(), ''
    return value, ''


class RegisterHeader(QHeaderView):
    def initStyleOptionForIndex(self, option, section):
        super().initStyleOptionForIndex(option, section)
        table = self.parent()
        field = TABLE_COLUMNS[section][0]
        if table.sort_field == field:
            option.text += '  ↓' if table.descending else '  ↑'


class RegisterDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        table = self.parent()
        colors = table.colors
        selected = option.state & QStyle.StateFlag.State_Selected
        hover = option.state & QStyle.StateFlag.State_MouseOver
        rect = QRect(option.rect)
        if index.row() == table.history_row:
            rect.setHeight(table.verticalHeader().defaultSectionSize())
        field = TABLE_COLUMNS[index.column()][0]
        record = index.model().rows[index.row()]
        if field in ('review_sets', 'revision'):
            first, second = index.data(), ''
        else:
            first, second = _lines(record, field, table.compact, table.owner.search.text().strip(),
                                   table.stack_time, table.stack_project)
        painter.save()
        painter.setClipRect(rect)
        surface = 'selected' if selected else 'hover' if hover else 'surface'
        painter.fillRect(rect, QColor(colors[surface]))
        painter.fillRect(rect.left(), rect.bottom(), rect.width(), 1, QColor(colors['line']))
        if selected and field == 'date':
            painter.fillRect(rect.left(), rect.top(), 3, rect.height(), QColor(colors['accent']))

        font = QFont(option.font)
        def line(value, area, tone='ink', strong=False, size=14, link=False):
            if not value or area.width() < 4:
                return
            font.setPixelSize(size)
            font.setWeight(QFont.Weight.DemiBold if strong else QFont.Weight.Normal)
            font.setUnderline(bool(link and hover))
            painter.setFont(font)
            painter.setPen(QColor(colors[tone]))
            label = ' '.join(value.split())
            text = painter.fontMetrics().elidedText(label, Qt.TextElideMode.ElideRight, area.width())
            painter.drawText(area, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)

        def project_badge(label, area):
            line(label, area, 'muted' if label=='Без объекта' else 'accent', size=12)

        area = rect.adjusted(10, 0, -8, 0)
        upper, lower = area.adjusted(0,0,0,-20), area.adjusted(0,20,0,0)
        if field == 'organization':
            outgoing = record.get('direction') == 'Исходящее'
            name_area = upper if second else area
            if outgoing or record.get('direction') == 'Входящее':
                tone = 'blue' if outgoing else 'accent'
                x, y = name_area.x()+5, name_area.center().y()
                sign = 1 if outgoing else -1
                painter.setRenderHint(painter.RenderHint.Antialiasing)
                painter.setPen(QPen(QColor(colors[tone]), 1.5))
                painter.drawLine(x-4,y+4,x+4,y-4)
                painter.drawLine(x+4*sign,y-4*sign,x-2*sign,y-4*sign)
                painter.drawLine(x+4*sign,y-4*sign,x+4*sign,y+2*sign)
                name_area = name_area.adjusted(16,0,0,0)
            line(first, name_area, strong=True, size=13)
            if second:
                project_badge(second, lower.adjusted(16,0,0,0))
        elif field in ('review_sets','revision'):
            labels = record.get('review_sets')
            more = max(0, len(labels) - 1) if isinstance(labels, (list, tuple)) else 0
            code = field == 'review_sets'
            tone = ('accent' if code else 'ink') if first else 'muted'
            line(first or '—', upper if more else area, tone, bool(first), 13 if code else 14, code and bool(first))
            if more and code:
                suffix = 'ов' if 11 <= more % 100 <= 14 else {1:'',2:'а',3:'а',4:'а'}.get(more % 10,'ов')
                line(f'Ещё {more} шифр{suffix}', lower, 'muted', size=12)
        elif field == 'project':
            project_badge(first or '—', area)
        else:
            strong = field in ('date','time')
            line(first or '—', upper if second else area, 'ink' if first else 'muted',
                 strong and bool(first), 13)
            if second:
                line(second, lower, 'muted', field=='date', 13 if field=='date' else 12)
        painter.restore()

    def helpEvent(self, event, view, option, index):
        if index.isValid():
            record = index.model().rows[index.row()]
            field = TABLE_COLUMNS[index.column()][0]
            label = index.data(Qt.ItemDataRole.ToolTipRole) or ''
            if field in ('review_sets','revision'):
                labels = record.get('review_sets') or []
                if labels:
                    label = '\n'.join(labels) if not isinstance(labels,str) else labels
                    if field == 'review_sets':
                        label += ('\nСвернуть историю комплекта' if view.history_row == index.row()
                                  else '\nНажмите на шифр, чтобы открыть историю комплекта')
            elif field == 'organization':
                party = (record.get('recipients') if record.get('direction') == 'Исходящее'
                         else registry_value(record,'organization'))
                label = '\n'.join(filter(None,(record.get('direction'), party, reference(record))))
            elif field == 'outgoing_number':
                label = reference(record)
            elif field in ('date','time'):
                label = ' · '.join(filter(None,(record.get('direction'),label,'МСК' if register_stamp(record.get('date') or '')[1] else '')))
            elif view.compact and field == 'subject':
                label = '\n'.join(dict.fromkeys(filter(None, (*topic_lines(record),label))))
            if label:
                QToolTip.showText(event.globalPos(), '<div>' + escape(label[:1200]).replace('\n','<br>') + '</div>', view)
                return True
        return super().helpEvent(event, view, option, index)


class RegisterTable(QTableView):
    """Rearrange only the view. Logical column indices and export order stay stable."""
    compact = True
    stack_time = stack_project = False
    sort_field = 'date'
    descending = True
    history_row = -1

    def __init__(self, owner, model_type):
        super().__init__()
        self.owner = owner
        self.colors = _register_colors(owner)
        self.setAccessibleName('Реестр переписки')
        self.setObjectName('registerTable')
        self.setHorizontalHeader(RegisterHeader(Qt.Orientation.Horizontal, self))
        self.setModel(model_type(self))
        self.setItemDelegate(RegisterDelegate(self))
        self.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QTableView.SelectionMode.SingleSelection)
        self.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        self.setHorizontalScrollMode(QTableView.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollMode(QTableView.ScrollMode.ScrollPerPixel)
        self.setMouseTracking(True)
        self.setShowGrid(False)
        self.verticalHeader().hide()
        self.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.horizontalHeader().setHighlightSections(False)
        self.horizontalHeader().setSectionsClickable(True)
        self.horizontalHeader().setToolTip('Время указано по Москве. Нажмите на заголовок для сортировки.')
        self.horizontalHeader().sectionClicked.connect(self.change_order)
        self.horizontalHeader().setMinimumSectionSize(64)
        owner.search.textChanged.connect(lambda: self.viewport().update())
        self.timeline = InlineHistory(self.viewport(), self.colors)
        self.timeline.openRequested.connect(lambda identity: owner.open_task_message(identity))
        self.timeline.closeRequested.connect(lambda: self.close_history(animated=True))
        self.timeline.fullRequested.connect(self.full_history)
        self.expand = QVariantAnimation(self)
        self.expand.setDuration(220)
        self.expand.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.expand.valueChanged.connect(self._set_height)
        self._restore_anchor = None
        self.model().modelAboutToBeReset.connect(self._before_reset)
        self.model().modelReset.connect(self._after_reset)
        owner.search.textChanged.connect(lambda: self.close_history())
        self.set_full(False)
        self.clicked.connect(self.open_code)
        self.activated.connect(lambda index: owner.open_registry_row(index.row())
                               if index.column() != _COLUMN['review_sets'] or not index.data() else None)

    def change_order(self, section):
        field = TABLE_COLUMNS[section][0]
        self.descending = not self.descending if self.sort_field == field else field in ('date','original_date')
        self.sort_field = field
        self.horizontalHeader().viewport().update()
        self.owner.render_current_view()
        self.scrollToTop()

    def current_set(self, record):
        return visible_set(record, self.owner.search.text().strip(), self.owner.registry_page.conditions)

    def ordered(self, rows):
        field = self.sort_field
        if field == 'date':
            return sorted(rows, key=lambda row: row.get('date') or '', reverse=self.descending)
        # Within each group show the newest correspondence first. Blank values follow the named groups.
        def key(row):
            if field == 'organization':
                return correspondent(row).casefold()
            if self.compact and field == 'subject':
                return topic_lines(row)[0].casefold()
            if field in ('review_sets','revision'):
                code, revision = self.current_set(row)
                return _natural(code if field == 'review_sets' else revision)
            if field == 'outgoing_number':
                return _natural((row.get(field) or '').lstrip('№').strip())
            if field == 'time':
                return register_stamp(row.get('date') or '')[1]
            return registry_value(row,field).casefold()
        records = sorted(rows,key=lambda row:row.get('date') or '',reverse=True)
        filled, missing = [], []
        for record in records:
            value = key(record)
            if value:
                filled.append((value,record))
            else:
                missing.append(record)
        filled.sort(key=lambda pair:pair[0], reverse=self.descending)
        return [r for _,r in filled] + missing

    def open_code(self, index):
        if index.column() != _COLUMN['review_sets'] or not index.data():
            return
        self.setCurrentIndex(index)
        if not getattr(self.owner, 'store', None):
            self.owner.open_registry_history()
            return
        if self.history_row == index.row():
            self.close_history(animated=True)
            return
        self.close_history()
        self.history_row = index.row()
        self.refresh_history()
        self.timeline.resize(self.viewport().width(), 0)
        self.timeline.show()
        self.timeline.raise_()
        self._animate(0, self.timeline.HEIGHT)

    def _before_reset(self):
        # A mailbox refresh replaces the entire record map. A user sort/filter
        # simply rebuilds the visible rows and should collapse the previous view.
        if (self.history_row >= 0 and self.timeline.records is not (getattr(self.owner,'registry_index',None) or self.owner.records)
                and self.expand.endValue()):
            self._restore_anchor = (self.timeline.anchor, self.timeline.code)
        self.close_history()

    def _after_reset(self):
        if self._restore_anchor is None:
            return
        (identity, code), self._restore_anchor = self._restore_anchor, None
        for row, record in enumerate(self.model().rows):
            if record['id'] == identity and self.model().index(row, _COLUMN['review_sets']).data() == code:
                self.history_row = row
                self.refresh_history()
                self.setRowHeight(row, self.verticalHeader().defaultSectionSize()+self.timeline.HEIGHT)
                self._position_history()
                self.timeline.show()
                self.timeline.raise_()
                break

    def show_history_for(self, identity):
        """Navigate from the reader without toggling an already expanded row shut."""
        for row, record in enumerate(self.model().rows):
            if record['id'] != identity:
                continue
            index = self.model().index(row, _COLUMN['review_sets'])
            if not index.data() or not getattr(self.owner, 'store', None):
                return False
            self.setCurrentIndex(index)
            self.scrollTo(index, QTableView.ScrollHint.PositionAtCenter)
            if self.history_row != row:
                self.open_code(index)
            elif self.expand.endValue() == 0:
                self._animate(self.timeline.height(), self.timeline.HEIGHT)
            return True
        return False

    def full_history(self):
        if self.history_row >= 0:
            self.setCurrentIndex(self.model().index(self.history_row, _COLUMN['review_sets']))
            self.owner.open_registry_history()

    def refresh_history(self):
        if self.history_row >= 0:
            record = self.model().rows[self.history_row]
            code = self.current_set(record)[0]
            self.timeline.load(self.owner, record['id'], code)

    def _animate(self, start, end):
        self.expand.stop()
        with QSignalBlocker(self.expand):
            self.expand.setCurrentTime(0)
            self.expand.setStartValue(start)
            self.expand.setEndValue(end)
        self.expand.start()

    def close_history(self, animated=False):
        if self.history_row < 0:
            return
        if animated and self.timeline.height():
            self._animate(self.timeline.height(), 0)
            return
        self.expand.stop()
        row, self.history_row = self.history_row, -1
        self.timeline.clear()
        self.setRowHeight(row, self.verticalHeader().defaultSectionSize())

    def _set_height(self, height):
        if self.history_row < 0:
            return
        if not height and self.expand.endValue() == 0:
            self.close_history()
            return
        self.setRowHeight(self.history_row, self.verticalHeader().defaultSectionSize()+height)
        self._position_history()
        if self.expand.endValue() and self.timeline.geometry().bottom() >= self.viewport().height():
            bar = self.verticalScrollBar()
            bar.setValue(bar.value() + self.timeline.geometry().bottom() + 1 - self.viewport().height())

    def _position_history(self):
        if self.history_row >= 0:
            base = self.verticalHeader().defaultSectionSize()
            self.timeline.setGeometry(0, self.rowViewportPosition(self.history_row)+base,
                                      self.viewport().width(), self.rowHeight(self.history_row)-base)

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        self._position_history()

    def keyPressEvent(self, event):
        index = self.currentIndex()
        if event.key() == Qt.Key.Key_Escape and self.history_row >= 0:
            self.close_history(animated=True)
        elif (event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space)
              and index.column() == _COLUMN['review_sets'] and index.data()):
            self.open_code(index)
        else:
            super().keyPressEvent(event)

    def selected_code(self):
        index = self.currentIndex()
        if index.isValid() and index.column() in (_COLUMN['review_sets'],_COLUMN['revision']):
            record = self.model().rows[index.row()]
            return self.current_set(record)[0]
        return ''

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        index = self.indexAt(event.position().toPoint())
        link = index.column() == _COLUMN['review_sets'] and index.data()
        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if link else Qt.CursorShape.ArrowCursor)

    def set_full(self, full):
        changed = self.compact == full
        self.compact = not full
        header = self.horizontalHeader()
        header.setStretchLastSection(False)
        for i, (name, _, width) in enumerate(TABLE_COLUMNS):
            self.setColumnHidden(i, self.compact and name not in _COMPACT)
            if full:
                self.setColumnWidth(i, width)
        for pos, name in enumerate(_FULL):
            header.moveSection(header.visualIndex(_COLUMN[name]), pos)
        self.fit_columns()
        header.setStretchLastSection(True)
        self.model().headerDataChanged.emit(Qt.Orientation.Horizontal, 0, len(TABLE_COLUMNS)-1)
        self.horizontalScrollBar().setValue(0)
        self.viewport().update()
        if changed and self.sort_field != 'date':
            if self.compact and self.sort_field not in _COMPACT:
                self.sort_field, self.descending = 'date', True
            self.owner.render_current_view()

    def fit_columns(self):
        width = self.viewport().width()
        self.stack_time = self.compact and width < 1000
        self.stack_project = self.compact and width < 886
        self.verticalHeader().setDefaultSectionSize(54 if self.stack_time else 48)
        if self.history_row >= 0:
            self.setRowHeight(self.history_row, self.verticalHeader().defaultSectionSize()+self.timeline.height())
            self._position_history()
        if not self.compact:
            return
        self.setColumnHidden(_COLUMN['time'], self.stack_time)
        self.setColumnHidden(_COLUMN['project'], self.stack_project)
        base = 760 if self.stack_project else 860 if self.stack_time else 948
        extra = max(0, width - base)
        widths = (103, 80, 154 + extra * 23 // 100, 104 + extra * 14 // 100,
                  174 + extra * 22 // 100, 92, 94, 129)
        for name, size in zip(_COMPACT, widths):
            col = _COLUMN[name]
            if not self.isColumnHidden(col):
                self.setColumnWidth(col, size)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_columns()


class DirectionFilter(QWidget):
    currentIndexChanged = Signal(int)
    values = ('', 'Входящее', 'Исходящее')

    def __init__(self):
        super().__init__()
        self.setObjectName('registerDirections')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setAccessibleName('Направление переписки')
        self.group = QButtonGroup(self)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(3,3,3,3)
        layout.setSpacing(2)
        for i, label in enumerate(('Все','Входящие','Исходящие')):
            button = QPushButton(label)
            button.setCheckable(True)
            button.setObjectName('registerSegment')
            self.group.addButton(button, i)
            layout.addWidget(button)
        self.group.button(0).setChecked(True)
        self.group.idToggled.connect(self.toggled)

    def toggled(self, index, active):
        if active:
            self.currentIndexChanged.emit(index)

    def currentIndex(self):
        return self.group.checkedId()

    def currentText(self):
        return self.values[self.currentIndex()]

    def setCurrentIndex(self, index):
        self.group.button(index).setChecked(True)


class FilterPanel(QWidget):
    """Keep the saved register intact and narrow the view by individual fields."""
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName('registerFilters')
        grid = QGridLayout(self)
        grid.setContentsMargins(14, 1, 14, 12)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(7)
        grid.setColumnStretch(1, 3)
        grid.setColumnStretch(3, 2)
        self.inputs = {}
        self.delay = QTimer(self)
        self.delay.setSingleShot(True)
        self.delay.setInterval(130)
        self.delay.timeout.connect(self.changed)
        for key, title, hint, row, col, span in (
                ('party', 'От кого / кому', 'Имя, организация или адрес', 0, 0, 1),
                ('number', 'Исх. №', 'Номер письма', 0, 2, 1),
                ('subject', 'Тема', 'Слова из темы письма', 1, 0, 1),
                ('code', 'Шифр РД', 'Полный шифр или его часть', 1, 2, 3),
                ('revision', 'Ревизия', 'Номер', 1, 6, 1)):
            text = self.inputs[key] = QLineEdit()
            text.setAccessibleName(title)
            text.setClearButtonEnabled(True)
            text.setMaxLength(200)
            text.setPlaceholderText(hint)
            text.setToolTip(hint)
            label = QLabel(title)
            label.setBuddy(text)
            grid.addWidget(label, row, col)
            grid.addWidget(text, row, col + 1, 1, span)
            text.textChanged.connect(self._edited)
            text.editingFinished.connect(self.flush)
        self.suggestions = QStringListModel(self)
        completer = QCompleter(self.suggestions, self)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.inputs['party'].setCompleter(completer)
        self.dates = {}
        today = QDate.currentDate()
        for key, label, col, default in (('start','С',4,today.addMonths(-1)), ('end','По',6,today)):
            check = QCheckBox(label)
            field = QDateEdit(default)
            field.setDisplayFormat('dd.MM.yyyy')
            field.setCalendarPopup(True)
            field.setKeyboardTracking(False)
            field.setEnabled(False)
            field.setAccessibleName('Начало периода' if key == 'start' else 'Конец периода')
            check.setAccessibleName('Указать дату начала' if key == 'start' else 'Указать дату окончания')
            field.setToolTip('Дата письма по Москве, включительно')
            check.setToolTip(field.toolTip())
            check.toggled.connect(field.setEnabled)
            check.toggled.connect(self.changed)
            field.dateChanged.connect(self.changed)
            grid.addWidget(check, 0, col)
            grid.addWidget(field, 0, col + 1)
            self.dates[key] = check, field
        self.hide()

    def _edited(self):
        if self.sender().hasFocus():
            self.delay.start()
        else:
            self.changed.emit()

    def flush(self):
        if self.delay.isActive():
            self.delay.stop()
            self.changed.emit()

    def read(self):
        self.delay.stop()
        values = {key: field.text().strip() for key, field in self.inputs.items()}
        values.update({key: field.date().toString('yyyy-MM-dd') for key, (check, field) in self.dates.items()
                       if check.isChecked()})
        return RegisterFilters(**values)

    def active_labels(self):
        labels = [check.text() + ' ' + field.text() for check, field in self.dates.values() if check.isChecked()]
        labels.extend(field.accessibleName() + '  ' + field.text().strip() for field in self.inputs.values()
                      if field.text().strip())
        return labels

    def reset(self):
        with QSignalBlocker(self):
            for field in self.inputs.values():
                field.clear()
            for check, field in self.dates.values():
                check.setChecked(False)
        self.delay.stop()


class RegistryPage(QWidget):
    def __init__(self, owner, model_type):
        super().__init__()
        self.owner = owner
        self.conditions = RegisterFilters()
        self.setObjectName('registryPage')
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 16, 20, 16)
        outer.setSpacing(14)
        title = QHBoxLayout()
        title.setSpacing(10)
        heading = QLabel('Реестр переписки')
        heading.setObjectName('registerTitle')
        title.addWidget(heading)
        owner.counters = QLabel('Писем: 0')
        owner.counters.setObjectName('registerCount')
        title.addWidget(owner.counters)
        title.addStretch()
        self.more = QPushButton('Фильтры')
        self.more.setAccessibleName('Фильтры реестра')
        self.more.setCheckable(True)
        self.more.toggled.connect(self.toggle_filters)
        title.addWidget(self.more)
        owner.review_history_button = QPushButton('История комплекта')
        owner.review_history_button.setObjectName('reviewHistoryButton')
        owner.review_history_button.clicked.connect(owner.open_registry_history)
        owner.export_button = QPushButton('Экспорт в Excel')
        owner.export_button.setProperty('primary', True)
        owner.export_button.clicked.connect(owner.export)
        title.addWidget(owner.review_history_button)
        from profile_runtime import policy
        if policy:
            policy.history_button(owner, title)
        title.addWidget(owner.export_button)
        outer.addLayout(title)

        card = QWidget()
        card.setObjectName('registryCard')
        outer.addWidget(card, 1)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(1,1,1,1)
        layout.setSpacing(0)
        filters = QHBoxLayout()
        filters.setContentsMargins(10,12,10,12)
        filters.setSpacing(6)
        kinds = QWidget()
        kinds.setObjectName('registerKinds')
        kinds.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        buttons = QHBoxLayout(kinds)
        buttons.setContentsMargins(3,3,3,3)
        buttons.setSpacing(2)
        self.all_kinds = QPushButton('Все письма')
        owner.registry_rd_only = QPushButton('РД')
        owner.registry_rd_only.setToolTip('Оставить письма с распознанным шифром комплекта РД')
        owner.registry_meetings = QPushButton('Встречи')
        owner.registry_meetings.setToolTip('Приглашения на совещания, комиссии и встречи')
        for button in (self.all_kinds, owner.registry_rd_only, owner.registry_meetings):
            button.setCheckable(True)
            button.clicked.connect(self.change_kind)
            buttons.addWidget(button)
        self.all_kinds.setChecked(True)
        filters.addWidget(kinds)
        owner.registry_direction = DirectionFilter()
        filters.addWidget(owner.registry_direction)
        filters.addStretch()
        owner.registry_month = QComboBox()
        owner.registry_month.setAccessibleName('Месяц переписки')
        owner.registry_month.setToolTip('Месяц получения или отправки письма по московскому времени')
        owner.registry_month.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self._months_key = None
        self.update_months()
        owner.registry_project = QComboBox()
        owner.registry_project.setAccessibleName('Объект')
        owner.registry_project.addItems(['Все объекты','Без объекта'])
        owner.registry_direction.currentIndexChanged.connect(owner.render_current_view)
        for combo in (owner.registry_month,owner.registry_project):
            combo.currentIndexChanged.connect(owner.render_current_view)
            filters.addWidget(combo)
        self.reset = QPushButton()
        self.reset.setFixedSize(31,32)
        self.reset.setAccessibleName('Сбросить фильтры')
        self.reset.setObjectName('registerReset')
        self.reset.setToolTip('Очистить поиск и фильтры реестра')
        self.reset.clicked.connect(self.reset_filters)
        filters.addWidget(self.reset)
        self.full = QPushButton()
        self.full.setObjectName('registerColumns')
        self.full.setFixedSize(35,34)
        self.full.setAccessibleName('Все столбцы')
        self.full.setCheckable(True)
        self.full.setToolTip('Все столбцы')
        self.full.toggled.connect(lambda full: self.full.setToolTip('Основные столбцы' if full else 'Все столбцы'))
        filters.addWidget(self.full)
        layout.addLayout(filters)

        self.panel = FilterPanel()
        self.panel.changed.connect(self.apply_filters)
        layout.addWidget(self.panel)
        self.summary = QLabel()
        self.summary.setObjectName('registerFilterSummary')
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)

        self.content = QStackedWidget()
        owner.table = RegisterTable(owner, model_type)
        owner.registry_model = owner.table.model()
        self.full.toggled.connect(owner.table.set_full)
        self.content.addWidget(owner.table)
        empty = QWidget()
        empty.setObjectName('emptyRegistry')
        center = QVBoxLayout(empty)
        center.addStretch()
        self.empty_icon = QLabel()
        self.empty_title = QLabel()
        self.empty_title.setObjectName('emptyTitle')
        self.empty_text = QLabel()
        for widget in (self.empty_icon,self.empty_title,self.empty_text):
            widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
            center.addWidget(widget)
        center.addStretch()
        self.content.addWidget(empty)
        layout.addWidget(self.content,1)

        self.footer = QWidget()
        self.footer.setObjectName('registerFooter')
        bottom = QHBoxLayout(self.footer)
        bottom.setContentsMargins(16, 10, 14, 10)
        self.detail = QLabel()
        self.detail.setMinimumHeight(36)
        self.detail.setTextFormat(Qt.TextFormat.PlainText)
        self.detail.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        bottom.addWidget(self.detail,1)
        self.open_mail = QPushButton('Открыть письмо')
        self.open_mail.clicked.connect(lambda: owner.open_registry_row(owner.table.currentIndex().row()))
        bottom.addWidget(self.open_mail)
        layout.addWidget(self.footer)
        owner.table.selectionModel().currentRowChanged.connect(self.show_selection)
        owner.registry_model.modelReset.connect(self.refresh)
        for combo in (owner.registry_direction,owner.registry_month,owner.registry_project):
            combo.currentIndexChanged.connect(self.refresh_filters)
        owner.search.textChanged.connect(self.refresh_filters)
        self.refresh()
        self.apply_theme()

    def toggle_filters(self, showing):
        self.panel.setVisible(showing)
        if showing:
            o = self.owner
            records = getattr(o, 'registry_index', None) or o.records
            parties = {correspondent(r) for r in records.values()}
            self.panel.suggestions.setStringList(sorted(parties, key=str.casefold))
            self.panel.inputs['party'].setFocus()
        else:
            self.panel.flush()
        self.refresh_filters()

    def apply_filters(self):
        self.conditions = self.panel.read()
        self.refresh_filters()
        self.owner.table.close_history()
        self.owner.render_current_view()
        self.owner.table.viewport().update()

    def change_kind(self):
        o = self.owner
        button = self.sender()
        for other in (o.registry_rd_only, o.registry_meetings):
            if other is not button:
                other.setChecked(False)
        self.all_kinds.setChecked(not o.registry_rd_only.isChecked() and not o.registry_meetings.isChecked())
        self.refresh_filters()
        o.render_current_view()

    def update_months(self):
        o = self.owner
        combo = o.registry_month
        key = (id(o.records), len(o.records))
        if self._months_key == key:
            return
        self._months_key = key
        selected = combo.currentData() or ''
        months = {_month(r.get('date') or '') for r in o.records.values()}
        with QSignalBlocker(combo):
            combo.clear()
            combo.addItem('Все месяцы', '')
            # Keep the active month selected even when the last matching letter disappears.
            for value in sorted((months | {selected}) - {''}, reverse=True):
                combo.addItem(f'{_MONTHS[int(value[5:])-1]} {value[:4]}', value)
            combo.setCurrentIndex(combo.findData(selected))

    def record_filter(self):
        self.update_months()
        month = self.owner.registry_month.currentData()
        meetings = self.owner.registry_meetings.isChecked()
        conditions = self.conditions
        return lambda r: ((not meetings or bool(r.get('invitation')))
                          and (not month or _month(r.get('date') or '') == month)
                          and conditions.accepts(r))

    def refresh_filters(self):
        o = self.owner
        labels = self.panel.active_labels()
        self.more.setText('Фильтры' + (f' · {len(labels)}' if labels else ''))
        self.more.setToolTip('По периоду, корреспонденту, номеру, теме, шифру РД и ревизии')
        summary = '    ·    '.join(labels)
        self.summary.setText('    ·    '.join(label if len(label) <= 38 else label[:37]+'…' for label in labels))
        self.summary.setToolTip('<div>'+escape(summary)+'</div>')
        self.summary.setVisible(bool(labels) and not self.more.isChecked())
        filtered = bool(o.registry_direction.currentIndex() or o.registry_project.currentIndex()
                        or o.registry_month.currentIndex() or o.registry_meetings.isChecked()
                        or o.registry_rd_only.isChecked() or o.search.text().strip() or labels)
        self.reset.setVisible(filtered)
        if self.conditions.end and self.conditions.start > self.conditions.end:
            self.empty_title.setText('Проверьте даты')
            self.empty_text.setText('Начало периода должно быть раньше или совпадать с датой окончания.')
            return
        self.empty_title.setText('Писем не найдено' if filtered else 'Реестр пока пуст')
        self.empty_text.setText('Измените запрос или сбросьте фильтры.' if filtered else
                                'Письма появятся после обновления почты.')

    def reset_filters(self):
        o = self.owner
        self.panel.reset()
        self.conditions = RegisterFilters()
        o.table.close_history()
        o.table.viewport().update()
        with QSignalBlocker(o.registry_direction), QSignalBlocker(o.registry_project), QSignalBlocker(o.registry_month):
            o.registry_direction.setCurrentIndex(0)
            o.registry_project.setCurrentIndex(0)
            o.registry_month.setCurrentIndex(0)
            o.registry_rd_only.setChecked(False)
            o.registry_meetings.setChecked(False)
            self.all_kinds.setChecked(True)
        if o.search.text():
            o.search.clear()
        else:
            o.render_current_view()
        self.refresh_filters()

    def refresh(self):
        self.refresh_filters()
        count = self.owner.registry_model.rowCount()
        self.content.setCurrentIndex(0 if count else 1)
        self.footer.setVisible(bool(count))
        self.show_selection()

    def show_selection(self):
        index = self.owner.table.currentIndex()
        active = 0 <= index.row() < self.owner.registry_model.rowCount()
        self.open_mail.setEnabled(active)
        if not active:
            self.detail.setText('Двойной щелчок по строке открывает письмо. Щелчок по шифру открывает историю РД.')
            self.detail.setToolTip('')
            return
        record = self.owner.registry_model.rows[index.row()]
        info = '   ·   '.join(filter(None, (mail_timestamp(record.get('date')),record.get('direction'), correspondent(record), reference(record),
                                           project_label(record), registry_value(record,'review_sets'))))
        label = ' '.join((record.get('subject') or topic_lines(record)[0]).split())
        text = info + '\n' + label if info else label
        self.detail.setText(text)
        self.detail.setToolTip('<div>'+escape(text).replace('\n','<br>')+'</div>')

    def apply_theme(self):
        o = self.owner
        c = _register_colors(o)
        o.table.colors = c
        o.table.timeline.apply_theme(c)
        self.setStyleSheet('''
            QLabel#registerTitle {{font-size:23px;font-weight:650;color:{ink};}}
            QLabel#registerCount {{font-size:13px;color:{muted};padding:6px 0 0 2px;}}
            QWidget#registryCard {{background:{surface};border:1px solid {line};border-radius:11px;}}
            QWidget#registryCard QPushButton:checked {{background:{selected};border-color:{accent};color:{accent};}}
            QWidget#registerDirections, QWidget#registerKinds {{background:{faint};border:1px solid {line};border-radius:8px;}}
            QWidget#registerKinds QPushButton {{background:transparent;color:{muted};font-size:13px;
                padding:5px 10px;border:1px solid transparent;border-radius:5px;}}
            QWidget#registerKinds QPushButton:hover {{background:{hover};color:{ink};}}
            QWidget#registerKinds QPushButton:checked {{background:{accent};color:{on_accent};font-weight:600;}}
            QWidget#registerKinds QPushButton:focus {{border-color:{line};}}
            QWidget#registerDirections QPushButton#registerSegment {{border:1px solid transparent;
                color:{muted};background:transparent;padding:5px 8px;font-size:13px;border-radius:5px;}}
            QWidget#registerDirections QPushButton#registerSegment:hover {{background:{hover};color:{ink};}}
            QWidget#registerDirections QPushButton#registerSegment:checked {{
                background:{surface};color:{accent};font-weight:650;border-color:{line};}}
            QWidget#registerDirections QPushButton#registerSegment:focus {{border-color:{accent};}}
            QPushButton#registerColumns {{padding:5px;}}
            QPushButton#registerReset {{background:transparent;color:{accent};border:0;padding:4px;}}
            QPushButton#registerReset:hover {{background:{hover};}}
            QWidget#registerFilters QLabel {{color:{muted};font-size:12px;}}
            QWidget#registerFilters QDateEdit:disabled {{color:{muted};background:{faint};}}
            QLabel#registerFilterSummary {{color:{accent};padding:0 14px 10px 14px;font-size:13px;}}
            QTableView#registerTable {{background:{surface};color:{ink};border:none;border-radius:0;
                selection-background-color:{selected};selection-color:{ink};}}
            QTableView#registerTable QHeaderView::section {{background:{faint};border:none;
                border-top:1px solid {line};border-bottom:1px solid {line};padding:10px 10px;
                color:{muted};font-weight:650;font-size:13px;}}
            QTableView#registerTable QHeaderView::section:hover {{color:{accent};background:{hover};}}
            QWidget#registerFooter {{border-top:1px solid {line};}}
            QWidget#registerFooter QLabel, QWidget#emptyRegistry QLabel {{color:{muted};font-size:12px;}}
            QWidget#emptyRegistry {{background:{surface};border-top:1px solid {line};
                                  border-bottom-left-radius:10px;border-bottom-right-radius:10px;}}
            QWidget#emptyRegistry QLabel#emptyTitle {{font-size:18px;font-weight:600;color:{ink};}}
        '''.format(**c, on_accent=palette(o.settings.get('theme')).on_accent))
        self.empty_icon.setPixmap(ui_icon('inbox', c['accent'], 40).pixmap(40,40))
        for widget, name in ((o.review_history_button,'history'), (self.open_mail,'mail'),
                             (self.full,'grid'), (self.reset,'close'), (self.more,'settings')):
            widget.setIcon(ui_icon(name,c['accent'] if widget == self.open_mail else c['muted'],16))
            widget.setIconSize(QSize(16,16))
        o.table.viewport().update()
        o.table.horizontalHeader().viewport().update()


def build_registry(owner, model_type):
    owner.registry_page = RegistryPage(owner, model_type)
    owner.pages.addWidget(owner.registry_page)
