"""Browse and maintain local correspondence links for a drawing set."""

from html import escape
import json
import sqlite3

from PySide6.QtCore import QLineF, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import (
    QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem,
    QSplitter, QStyle, QStyledItemDelegate, QTextBrowser, QVBoxLayout, QWidget,
)

from mail_client import normal_search
from presentation import mail_timestamp
from registry_export import registry_value
from review_history import build_review_history, review_codes, review_history_candidates
from themes import palette


_ID_ROLE = Qt.ItemDataRole.UserRole
_EVENT_ROLE = int(_ID_ROLE) + 1


def _receipt(record):
    return mail_timestamp(record.get('date'))


def _timeline_stamp(record):
    value = _receipt(record)
    return value + ' МСК' if ' ' in value else value


def _letter_label(record):
    return ' · '.join(value for value in (
        _receipt(record), record.get('direction'), record.get('project'),
        registry_value(record, 'organization'), record.get('outgoing_number'),
        registry_value(record, 'review_sets'), record.get('subject'),
    ) if value)


class HistoryTimelineDelegate(QStyledItemDelegate):
    """Paint the existing separate letters as a compact chronological sequence."""

    def __init__(self, colors, parent):
        super().__init__(parent)
        self.colors = colors

    def paint(self, painter, option, index):
        event = index.data(_EVENT_ROLE)
        if not event:
            super().paint(painter, option, index)
            return

        stamp, subject, info = event
        colors = self.colors
        rect = QRectF(option.rect)
        center = rect.top() + 21
        rail = rect.left() + 14
        content = rect.adjusted(27, 4, -5, -4)
        selected = option.state & QStyle.StateFlag.State_Selected
        hovered = option.state & QStyle.StateFlag.State_MouseOver

        painter.save()
        painter.setClipRect(rect)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(rect, QColor(colors['surface']))
        painter.setPen(QColor(colors['line']))
        top = rect.top() if index.row() else center
        bottom = rect.bottom() if index.row() + 1 < index.model().rowCount() else center
        painter.drawLine(QLineF(rail, top, rail, bottom))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colors['accent']))
        painter.drawEllipse(QPointF(rail, center), 4, 4)

        if selected or hovered:
            painter.setBrush(QColor(colors['selection' if selected else 'hover']))
            if selected and option.state & QStyle.StateFlag.State_HasFocus:
                painter.setPen(QColor(colors['accent']))
            painter.drawRoundedRect(content, 5, 5)

        text_left = content.left() + 9
        text_width = content.width() - 18
        align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        font = QFont(option.font)
        for value, top, size, weight, color in (
            (stamp, 5, 12, QFont.Weight.DemiBold, 'accent'),
            (subject, 25, 14, QFont.Weight.DemiBold, 'ink'),
            (info, 46, 12, QFont.Weight.Normal, 'muted'),
        ):
            font.setPixelSize(size)
            font.setWeight(weight)
            painter.setFont(font)
            painter.setPen(QColor(colors[color]))
            elided = painter.fontMetrics().elidedText(
                value, Qt.TextElideMode.ElideRight, max(0, int(text_width)),
            )
            painter.drawText(QRectF(text_left, content.top() + top, text_width, 18), align, elided)
        painter.restore()


class HistoryLetterPicker(QDialog):
    def __init__(self, parent, records, *, link=False, query=''):
        super().__init__(parent)
        self.setObjectName('reviewHistoryLetterPicker')
        self.setWindowTitle('Связать письмо' if link else 'Найти письмо для истории')
        self.resize(810, 440)
        self.identity = None

        layout = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setObjectName('reviewHistoryLetterSearch')
        prompt = 'Шифр комплекта, исх. № или тема'
        self.search.setPlaceholderText(prompt)
        self.search.setAccessibleName(prompt)
        layout.addWidget(self.search)
        self.results = QListWidget()
        self.results.setObjectName('reviewHistoryLetterResults')
        layout.addWidget(self.results)
        self.status = QLabel()
        layout.addWidget(self.status)

        buttons = QHBoxLayout()
        buttons.addStretch()
        self.confirm = QPushButton('Связать письмо' if link else 'Выбрать письмо')
        self.confirm.setObjectName('reviewHistoryConfirmLetter')
        self.confirm.setDefault(True)
        self.confirm.clicked.connect(self.choose)
        buttons.addWidget(self.confirm)
        cancel = QPushButton('Отмена')
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)
        self.results.currentItemChanged.connect(self.update_controls)
        if not link:
            self.results.itemActivated.connect(self.choose)

        ordered = sorted(records, key=lambda item: (item.get('date') or '', item['id']), reverse=True)
        self.indexed = tuple(
            (record['id'], label, normal_search(' '.join((
                label, 'исх. №', registry_value(record, 'outgoing_number'),
            ))))
            for record in ordered
            if (label := _letter_label(record))
        )
        self.search.textChanged.connect(self.populate)
        self.search.setText(query)
        self.populate()
        self.search.setFocus()
        self.search.selectAll()

    def update_controls(self):
        self.confirm.setEnabled(self.results.currentItem() is not None)

    def populate(self):
        terms = normal_search(self.search.text()).replace('№', ' ').split()
        selected = self.results.currentItem()
        identity = selected.data(_ID_ROLE) if selected is not None else None
        self.results.clear()
        if terms:
            for row_id, label, searchable in self.indexed:
                if all(term in searchable for term in terms):
                    item = QListWidgetItem(label)
                    item.setData(_ID_ROLE, row_id)
                    item.setToolTip(label)
                    self.results.addItem(item)
                    if row_id == identity:
                        self.results.setCurrentItem(item)
        count = self.results.count()
        self.status.setText(f'Найдено писем: {count}' if terms else 'Введите запрос для поиска письма.')
        if count == 1:
            self.results.setCurrentRow(0)
        self.update_controls()

    def choose(self):
        selected = self.results.currentItem()
        if selected is not None:
            self.identity = selected.data(_ID_ROLE)
            self.accept()


class ReviewHistoryDialog(QDialog):
    def __init__(self, parent, records, database, anchor_id, query=''):
        super().__init__(parent)
        self.setObjectName('reviewHistoryDialog')
        self.setWindowTitle('История комплекта')
        self.resize(1040, 620)
        self.colors = {}
        self.db = database
        self.records = {record['id']: record for record in records}
        self.query = query
        self.open_identity = None
        self.anchor_id = None
        self.history = []
        self.headers = {}
        for identity, raw in database.execute('SELECT id,payload FROM original_headers'):
            if identity not in self.records:
                continue
            try:
                header = json.loads(raw)
            except (TypeError, ValueError):
                continue
            if isinstance(header, dict):
                self.headers[identity] = header
        with database:
            database.execute('''CREATE TABLE IF NOT EXISTS review_history_links (
              anchor_id TEXT NOT NULL, other_id TEXT NOT NULL, code TEXT NOT NULL,
              PRIMARY KEY (anchor_id, other_id, code)
            )''')
        self.links = set(database.execute('SELECT anchor_id,other_id,code FROM review_history_links'))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)
        heading = QLabel('История комплекта')
        heading.setObjectName('historyHeading')
        layout.addWidget(heading)
        controls = QHBoxLayout()
        choose = QPushButton('Найти письмо…')
        choose.setObjectName('reviewHistoryFindLetter')
        choose.clicked.connect(self.find_anchor)
        controls.addWidget(choose)
        controls.addWidget(QLabel('Шифр комплекта'))
        self.code = QComboBox()
        self.code.setObjectName('reviewHistoryCode')
        self.code.setAccessibleName('Шифр комплекта')
        self.code.setPlaceholderText('Выберите шифр')
        self.code.setMinimumContentsLength(18)
        self.code.currentTextChanged.connect(self.populate)
        controls.addWidget(self.code)
        controls.addStretch()
        layout.addLayout(controls)
        self.anchor = QLabel()
        self.anchor.setObjectName('historyMuted')
        self.anchor.setTextFormat(Qt.TextFormat.PlainText)
        self.anchor.setWordWrap(True)
        layout.addWidget(self.anchor)

        sections = QSplitter(Qt.Orientation.Horizontal)
        sections.setChildrenCollapsible(False)
        layout.addWidget(sections, 1)

        chronology_panel = QWidget()
        chronology_layout = QVBoxLayout(chronology_panel)
        chronology_layout.setContentsMargins(0, 0, 6, 0)
        chronology_layout.setSpacing(7)
        self.timeline_title = QLabel('Хронология')
        self.timeline_title.setTextFormat(Qt.TextFormat.PlainText)
        self.timeline_title.setObjectName('historySectionHeading')
        self.timeline_title.setWordWrap(True)
        chronology_layout.addWidget(self.timeline_title)

        self.table = QTableWidget(0, 1)
        self.table.setObjectName('reviewHistoryLetters')
        self.table.setAccessibleName('Хронология писем по комплекту')
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setMouseTracking(True)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setItemDelegate(HistoryTimelineDelegate(self.colors, self.table))
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().hide()
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.table.verticalHeader().setDefaultSectionSize(77)
        self.table.verticalHeader().hide()
        self.table.itemSelectionChanged.connect(self.update_controls)
        self.table.cellActivated.connect(lambda row, column: self.open_letter(row))
        chronology_layout.addWidget(self.table, 1)
        self.status = QLabel()
        self.status.setObjectName('historyMuted')
        chronology_layout.addWidget(self.status)
        sections.addWidget(chronology_panel)

        preview_panel = QWidget()
        preview_layout = QVBoxLayout(preview_panel)
        preview_layout.setContentsMargins(6, 0, 0, 0)
        preview_layout.setSpacing(7)
        preview_heading = QLabel('Сведения о письме')
        preview_heading.setObjectName('historySectionHeading')
        preview_layout.addWidget(preview_heading)
        self.preview = QTextBrowser()
        self.preview.setObjectName('historyPreview')
        self.preview.setAccessibleName('Сведения о выбранном письме')
        self.preview.setOpenLinks(False)
        self.preview.document().setDocumentMargin(12)
        preview_layout.addWidget(self.preview, 1)
        sections.addWidget(preview_panel)
        sections.setStretchFactor(0, 3)
        sections.setStretchFactor(1, 2)
        sections.setSizes([590, 390])

        buttons = QHBoxLayout()
        self.attach = QPushButton('Связать письмо')
        self.attach.setObjectName('reviewHistoryAttachLetter')
        self.attach.clicked.connect(self.attach_letter)
        self.detach = QPushButton('Убрать связь')
        self.detach.setObjectName('reviewHistoryDetachLetter')
        self.detach.clicked.connect(self.detach_letter)
        self.open = QPushButton('Открыть письмо')
        self.open.setObjectName('reviewHistoryOpenLetter')
        self.open.clicked.connect(lambda: self.open_letter(self.table.currentRow()))
        for button in (self.open, self.attach, self.detach):
            buttons.addWidget(button)
        buttons.addStretch()
        close = QPushButton('Закрыть')
        close.clicked.connect(self.reject)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        self.apply_theme()
        self.set_anchor(anchor_id)

    def apply_theme(self):
        t = palette(getattr(self.parentWidget(), 'settings', {}).get('theme'))
        # The timeline delegate shares this mapping, including after a theme switch.
        self.colors.update(bg=t.bg, surface=t.card, panel=t.subtle, ink=t.fg, muted=t.muted,
                           line=t.line, accent=t.accent, selection=t.selected, hover=t.hover)
        self.setStyleSheet('''
            QDialog#reviewHistoryDialog, QDialog#reviewHistoryLetterPicker {{ background: {bg}; }}
            QLabel#historyHeading {{ color: {ink}; font-size: 22px; font-weight: 650; }}
            QLabel#historySectionHeading {{ color: {ink}; font-size: 15px; font-weight: 650; }}
            QLabel#historyMuted {{ color: {muted}; }}
            QTableWidget#reviewHistoryLetters, QTextBrowser#historyPreview, QListWidget#reviewHistoryLetterResults {{
                background: {surface}; color: {ink}; border: 1px solid {line}; border-radius: 6px;
                selection-background-color: {selection}; selection-color: {ink};
            }}
            QListWidget#reviewHistoryLetterResults::item:selected {{ background: {selection}; color: {ink}; }}
            QPushButton#reviewHistoryOpenLetter {{
                background: {selection}; border: 1px solid {line}; color: {accent};
                padding: 8px 12px; font-weight: 650;
            }}
            QPushButton#reviewHistoryOpenLetter:hover {{ border-color: {accent}; }}
            QPushButton#reviewHistoryOpenLetter:focus {{ border-color: {accent}; }}
            QPushButton#reviewHistoryOpenLetter:disabled {{ background: {panel}; color: {muted}; }}
        '''.format(**self.colors))
        self.table.viewport().update()
        if self.table.currentRow() >= 0:
            self.show_preview()

    def codes_for(self, record):
        codes = list(review_codes(record))
        identity = record['id']
        codes.extend(code for code in sorted({code for left, right, code in self.links
                                              if identity in (left, right)}) if code not in codes)
        return codes

    def set_anchor(self, identity):
        self.anchor_id = identity if identity in self.records else None
        record = self.records.get(self.anchor_id)
        codes = self.codes_for(record) if record else []
        if codes:
            label = (f"Исх. № {record['outgoing_number']}" if record.get('outgoing_number')
                     else ' '.join((record.get('subject') or 'Без темы').split()))
            self.anchor.setText('Опорное письмо · ' + label)
        else:
            self.anchor.setText('Найдите письмо с комплектом РД по шифру, исходящему номеру или теме.')
        query = normal_search(self.query).strip()
        matched = [i for i, code in enumerate(codes) if code.casefold()==self.query.strip().casefold()]
        if not matched:
            matched = [i for i, code in enumerate(codes) if query and normal_search(code) == query]
        index = matched[0] if len(matched) == 1 else 0 if len(codes) == 1 else -1
        self.code.blockSignals(True)
        self.code.clear()
        self.code.addItems(codes)
        self.code.setCurrentIndex(index)
        self.code.setEnabled(bool(codes))
        self.code.blockSignals(False)
        self.populate()

    def find_anchor(self):
        picker = HistoryLetterPicker(
            self, [record for record in self.records.values() if self.codes_for(record)], query=self.query,
        )
        if picker.exec() == QDialog.DialogCode.Accepted:
            self.query = picker.search.text()
            self.set_anchor(picker.identity)

    def populate(self):
        previous = self.selected_id()
        code = self.code.currentText()
        self.history = build_review_history(
            self.records.values(), self.anchor_id, code, headers=self.headers, links=self.links,
        ) if code else []
        self.timeline_title.setText(f'Хронология · {code}' if code else 'Хронология')
        self.table.blockSignals(True)
        self.table.clearContents()
        self.table.setRowCount(len(self.history))
        selected_row = next(
            (number for number, record in enumerate(self.history) if record['id'] == self.anchor_id),
            -1,
        )
        for row_number, record in enumerate(self.history):
            stamp = _timeline_stamp(record) or 'Дата неизвестна'
            subject = ' '.join(record['subject'].split()) or 'Без темы'
            number = f"Исх. № {record['outgoing_number']}" if record['outgoing_number'] else ''
            info = ' · '.join(filter(None, (record['direction'], record['organization'], number)))
            item = QTableWidgetItem(' · '.join(filter(None, (stamp, subject, info))))
            item.setData(_EVENT_ROLE, (stamp, subject, info))
            item.setToolTip(item.text())
            self.table.setItem(row_number, 0, item)
            if record['id'] == previous:
                selected_row = row_number
        if selected_row >= 0:
            self.table.setCurrentCell(selected_row, 0)
        self.table.blockSignals(False)
        self.status.setText(f'Писем в истории: {len(self.history)}' if code else 'Выберите комплект')
        self.update_controls()

    def show_preview(self):
        row = self.table.currentRow()
        if not 0 <= row < len(self.history):
            self.preview.setPlainText('Выберите письмо в хронологии.')
            return
        record = self.history[row]
        subject = escape(record['subject'] or 'Без темы')
        stamp = escape(_timeline_stamp(record))
        pairs = (
            ('Направление', record['direction']),
            ('От кого', record['organization']),
            ('Объект', record['project']),
            ('Ревизия', ', '.join(record['revisions'])),
            ('Исх. №', record['outgoing_number']),
            ('Дата оригинала', mail_timestamp(record['original_date'])),
            ('Связь с комплектом', record['reason']),
        )
        ink = self.colors['ink']
        muted = self.colors['muted']
        accent = self.colors['accent']
        details = ''.join(
            f'<p style="margin: 0 0 9px; color: {ink};">'
            f'<span style="color: {muted};">{label}</span><br><b>{escape(value)}</b></p>'
            for label, value in pairs if value
        )
        self.preview.setHtml(
            f'<p style="margin: 0 0 8px; color: {accent}; font-size: 14px;"><b>{stamp}</b></p>'
            f'<p style="margin: 0 0 14px; color: {ink}; font-size: 16px;"><b>{subject}</b></p>'
            + details
        )

    def selected_id(self):
        row = self.table.currentRow()
        return self.history[row]['id'] if 0 <= row < len(self.history) else None

    def link_to(self, identity):
        left, right = sorted((self.anchor_id, identity))
        return left, right, self.code.currentText()

    def update_controls(self):
        selected = self.selected_id()
        active = bool(self.anchor_id and self.code.currentText())
        self.attach.setEnabled(active)
        self.open.setEnabled(selected is not None)
        self.detach.setEnabled(active and selected is not None and self.link_to(selected) in self.links)
        self.show_preview()

    def open_letter(self, row):
        if 0 <= row < len(self.history):
            self.open_identity = self.history[row]['id']
            self.accept()

    def attach_letter(self):
        candidates = review_history_candidates(
            self.records.values(), self.anchor_id, self.code.currentText(),
            headers=self.headers, links=self.links,
        )
        if not candidates:
            QMessageBox.information(self, 'История комплекта', 'Подходящих писем для связи нет.')
            return
        picker = HistoryLetterPicker(self, candidates, link=True, query=self.code.currentText())
        if picker.exec() != QDialog.DialogCode.Accepted:
            return
        relation = self.link_to(picker.identity)
        try:
            with self.db:
                self.db.execute('INSERT OR IGNORE INTO review_history_links VALUES (?,?,?)', relation)
        except sqlite3.Error as error:
            QMessageBox.warning(self, 'История комплекта', f'Не удалось сохранить связь.\n{error}')
            return
        self.links.add(relation)
        self.populate()

    def detach_letter(self):
        identity = self.selected_id()
        if identity is None:
            return
        relation = self.link_to(identity)
        if relation not in self.links:
            return
        try:
            with self.db:
                self.db.execute('DELETE FROM review_history_links WHERE anchor_id=? AND other_id=? AND code=?',
                                relation)
        except sqlite3.Error as error:
            QMessageBox.warning(self, 'История комплекта', f'Не удалось убрать связь.\n{error}')
            return
        self.links.remove(relation)
        self.populate()
