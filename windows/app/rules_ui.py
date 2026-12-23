# SPDX-License-Identifier: AGPL-3.0-only
"""Manage ordered inbox rules for the current account and preview them locally."""
from html import escape
from time import monotonic

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog,
                               QFormLayout, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QMessageBox, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

import mail_rules
from presentation import mail_timestamp
from project_picker import configure_entry, project_choices


CONDITIONS = {'sender': 'От', 'subject': 'Тема', 'contains': 'Текст'}


def _label(text, style='settingsHint'):
    label = QLabel(text)
    label.setObjectName(style)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    return label


def _button(text, slot, primary=False):
    button = QPushButton(text)
    button.setAutoDefault(False)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    if primary:
        button.setProperty('primary', True)
    button.clicked.connect(slot)
    return button


def _table(title, columns):
    table = QTableWidget(0, len(columns))
    table.setAccessibleName(title)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    table.setShowGrid(False)
    table.setAlternatingRowColors(True)
    table.setWordWrap(False)
    table.verticalHeader().hide()
    table.verticalHeader().setDefaultSectionSize(35)
    table.setHorizontalHeaderLabels([name for name, _ in columns])
    header = table.horizontalHeader()
    header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    for i, (_, width) in enumerate(columns):
        if width:
            header.setSectionResizeMode(i, QHeaderView.ResizeMode.Fixed)
            table.setColumnWidth(i, width)
    return table


def _append(table, *values):
    row = table.rowCount()
    table.insertRow(row)
    for col, value in enumerate(values):
        value = str(value or '')
        item = QTableWidgetItem(value)
        item.setToolTip('<qt>' + escape(value) + '</qt>')
        table.setItem(row, col, item)


def _conditions(rule):
    return '  ·  '.join(f'{label} «{rule[key]}»' for key, label in CONDITIONS.items() if rule.get(key))


def _actions(rule):
    result = []
    if rule.get('project'):
        result.append(f'Объект «{rule["project"]}»')
    if rule.get('important'):
        result.append('Отметить важным')
    if rule.get('read'):
        result.append('Отметить прочитанным')
    if rule.get('folder'):
        result.append(f'Перенести в «{rule["folder"]}»')
    return '  ·  '.join(result)


def _confirm(parent, title, detail, action):
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setIcon(QMessageBox.Icon.Question)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(detail)
    yes = box.addButton(action, QMessageBox.ButtonRole.AcceptRole)
    cancel = box.addButton('Отмена', QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(cancel)
    box.setEscapeButton(cancel)
    box.exec()
    return box.clickedButton() is yes


class RulePreview(QDialog):
    """Read only local records. Yield to Qt regularly, even with a large inbox."""
    LIMIT = 50

    def __init__(self, parent, app, rule, earlier):
        super().__init__(parent)
        self.setWindowTitle('Проверка правила')
        self.resize(880, 480)
        self.rule = dict(rule, enabled=True)
        self.earlier = [r for r in earlier if r.get('enabled')]
        records = [r for r in app.records.values() if r.get('direction') == 'Входящее']
        self.records = iter(sorted(records, key=lambda r: r.get('date') or '', reverse=True))
        self.total = len(records)
        self.count = self.matched = self.blocked = 0
        layout = QVBoxLayout(self)
        layout.addWidget(_label(rule['name'], 'settingsHeading'))
        layout.addWidget(_label('Проверяем только загруженные входящие и уже доступный текст. '
                                'Письма, отметки и папки останутся без изменений.'))
        layout.addWidget(_label(_conditions(rule) + '\n' + _actions(rule), 'settingsName'))
        self.status = _label('Проверяем письма…')
        layout.addWidget(self.status)
        self.table = _table('Письма, подходящие под условия',
                            [('Дата и время', 155), ('Отправитель', 0), ('Тема', 0), ('Результат', 0)])
        layout.addWidget(self.table, 1)
        layout.addWidget(_button('Закрыть', self.reject), 0, Qt.AlignmentFlag.AlignRight)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.scan)
        self.finished.connect(self.timer.stop)
        self.timer.start(0)

    def scan(self):
        stop = monotonic() + 0.015
        for record in self.records:
            self.count += 1
            if mail_rules.matches(self.rule, record):
                self.matched += 1
                first = next((r for r in self.earlier if mail_rules.matches(r, record)), None)
                if first:
                    self.blocked += 1
                if self.matched <= self.LIMIT:
                    result = f'Раньше сработает «{first["name"]}»' if first else 'Правило сработает'
                    _append(self.table, mail_timestamp(record.get('date')), record.get('sender'),
                            record.get('subject') or 'Без темы', result)
            if monotonic() > stop:
                self.status.setText(f'Проверено {self.count} из {self.total}')
                return
        self.timer.stop()
        text = f'Правило сработало бы для {self.matched - self.blocked} из {self.total} входящих.'
        if not self.total:
            text = 'Пока нет загруженных входящих для проверки.'
        if self.blocked:
            text += f' Более ранние правила сработали бы для {self.blocked}.'
        if self.matched > self.LIMIT:
            text += f' Показаны последние {self.LIMIT} совпадений.'
        self.status.setText(text)


class RuleEditor(QDialog):
    def __init__(self, panel, index):
        super().__init__(panel)
        self.panel = panel
        self.index = index
        self.original = panel.rules[index] if index < len(panel.rules) else {}
        self.setWindowTitle('Изменить правило' if self.original else 'Новое правило')
        self.resize(680, 530)
        box = QVBoxLayout(self)
        box.setContentsMargins(22, 18, 22, 18)
        box.setSpacing(10)
        head = QHBoxLayout()
        self.name = QLineEdit()
        self.name.setAccessibleName('Название правила')
        self.name.setMaxLength(80)
        self.name.setText(self.original.get('name', ''))
        self.name.setPlaceholderText('Название правила, например «Счета на оплату»')
        head.addWidget(self.name, 1)
        self.enabled = QCheckBox('Включено')
        self.enabled.setChecked(self.original.get('enabled', True))
        head.addWidget(self.enabled)
        box.addLayout(head)
        box.addWidget(_label('Условия', 'settingsHeading'))
        box.addWidget(_label('Заполните хотя бы одно поле. Все заполненные условия должны совпасть. '
                             'Ищем фрагмент текста без учёта регистра.'))
        conditions = QFormLayout()
        self.fields = {}
        for key, title, hint in (
                ('sender', 'От кого', 'Имя или адрес, в том числе автора пересланного письма'),
                ('subject', 'В теме', 'Например, счёт на оплату'),
                ('contains', 'В письме', 'Тема, текст, имя вложения или распознанный текст PDF')):
            field = self.fields[key] = QLineEdit()
            field.setMaxLength(200 if key == 'sender' else 300)
            field.setPlaceholderText(hint)
            field.setText(self.original.get(key, ''))
            conditions.addRow(title, field)
        box.addLayout(conditions)
        box.addWidget(_label('Действия', 'settingsHeading'))
        actions = QFormLayout()
        self.project = QComboBox()
        configure_entry(self.project, [''] + project_choices(panel.app)[1:])
        self.project.lineEdit().setPlaceholderText('Выберите или введите название, чтобы назначить объект')
        self.project.setEditText(self.original.get('project', ''))
        actions.addRow('Объект', self.project)
        self.folder = QComboBox()
        self.folder.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.folder.setMinimumContentsLength(16)
        self.folder.addItem('Оставить во входящих', '')
        folders = mail_rules.folder_choices(panel.app)
        for folder in folders:
            self.folder.addItem(folder, folder)
        folder = self.original.get('folder', '')
        if folder and folder not in folders:
            self.folder.addItem('Недоступная папка · ' + folder, None)
        self.folder.setCurrentIndex(self.folder.findData(folder) if folder in folders or not folder
                                    else self.folder.count() - 1)
        actions.addRow('Папка в почте', self.folder)
        box.addLayout(actions)
        if not folders:
            box.addWidget(_label('Для выбора папки обновите почту. Папка должна уже существовать в ящике.'))
        flags = QHBoxLayout()
        self.important = QCheckBox('Отметить важным')
        self.read = QCheckBox('Отметить прочитанным')
        self.important.setChecked(self.original.get('important', False))
        self.read.setChecked(self.original.get('read', False))
        flags.addWidget(self.important)
        flags.addWidget(self.read)
        flags.addStretch()
        box.addLayout(flags)
        self.hint = _label('')
        box.addWidget(self.hint)
        box.addStretch()
        footer = QHBoxLayout()
        self.preview = _button('Проверить на письмах', self.show_preview)
        footer.addWidget(self.preview)
        footer.addStretch()
        footer.addWidget(_button('Отмена', self.reject))
        self.save = _button('Сохранить правило', self.accept, True)
        footer.addWidget(self.save)
        box.addLayout(footer)
        for field in [self.name, *self.fields.values()]:
            field.textChanged.connect(self.validate)
        for flag in (self.enabled, self.important, self.read):
            flag.toggled.connect(self.validate)
        self.project.currentTextChanged.connect(self.validate)
        self.folder.currentIndexChanged.connect(self.validate)
        self.validate()

    def values(self):
        return dict(self.original, name=self.name.text().strip(), enabled=self.enabled.isChecked(),
                    project=self.project.currentText().strip(), folder=self.folder.currentData(),
                    important=self.important.isChecked(), read=self.read.isChecked(),
                    **{key: field.text().strip() for key, field in self.fields.items()})

    def validate(self):
        rule = self.values()
        if not rule['name']:
            hint = 'Укажите название правила.'
        elif not any(rule[key] for key in CONDITIONS):
            hint = 'Укажите отправителя, фрагмент темы или текст для поиска.'
        elif rule['folder'] is None:
            hint = 'Выберите доступную папку или оставьте письма во входящих.'
        elif not _actions(rule):
            hint = 'Выберите хотя бы одно действие.'
        elif not mail_rules.valid_rule(rule):
            hint = 'Проверьте название, условия и действия.'
        else:
            hint = ''
        self.hint.setText(hint or 'Проверка покажет примеры. При сохранении старые письма не изменятся.')
        self.save.setEnabled(not hint)
        self.preview.setEnabled(not hint)
        return not hint

    def show_preview(self):
        if self.validate():
            self.panel.preview_rule(self, self.index, self.values())

    def accept(self):
        if self.validate() and self.panel.replace(self.index, self.values(), self):
            super().accept()


class RulesPanel(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.rules = []
        self.account = None
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(10)
        top = QHBoxLayout()
        top.addWidget(_label('Правила для новых писем', 'settingsHeading'), 1)
        self.create = _button('Новое правило', lambda: self.edit(len(self.rules)), True)
        top.addWidget(self.create)
        box.addLayout(top)
        self.description = _label('')
        box.addWidget(self.description)
        self.table = _table('Правила в порядке применения',
                            [('№', 46), ('Правило', 0), ('Все условия', 0), ('Действия', 0), ('Статус', 120)])
        self.table.itemSelectionChanged.connect(self.selection_changed)
        self.table.cellDoubleClicked.connect(lambda row, col: self.edit(row))
        box.addWidget(self.table)
        self.controls = QWidget()
        buttons = QHBoxLayout(self.controls)
        buttons.setContentsMargins(0, 0, 0, 0)
        self.edit_button = _button('Изменить', lambda: self.edit(self.table.currentRow()))
        self.preview_button = _button('Проверить на письмах', self.preview_selected)
        self.toggle = _button('Выключить', self.switch)
        self.up = _button('Выше', lambda: self.move_rule(-1))
        self.down = _button('Ниже', lambda: self.move_rule(1))
        self.remove = _button('Удалить', self.delete)
        for button in (self.edit_button, self.preview_button, self.toggle):
            buttons.addWidget(button)
        buttons.addStretch()
        for button in (self.up, self.down, self.remove):
            buttons.addWidget(button)
        box.addWidget(self.controls)
        self.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def refresh(self, selected=None):
        account = self.app.settings.get('account', '').casefold()
        rules = mail_rules.get_rules(self.app)
        if selected is None and account == self.account and rules == self.rules:
            return
        self.account, self.rules = account, rules
        self.create.setEnabled(bool(account))
        description = ('Только новые входящие после первой загрузки. Срабатывает первое подходящее '
                       'включённое правило сверху вниз. Старые письма останутся без изменений.')
        if not account:
            description = 'Сначала подключите почту. Правила сохраняются отдельно для каждого ящика.'
        self.description.setText(description)
        self.table.setRowCount(0)
        for i, rule in enumerate(rules):
            _append(self.table, i + 1, rule['name'], _conditions(rule), _actions(rule),
                    'Включено' if rule.get('enabled') else 'Выключено')
        self.table.setVisible(bool(rules))
        self.controls.setVisible(bool(rules))
        if rules:
            self.table.setFixedHeight(46 + min(5, len(rules)) * self.table.verticalHeader().defaultSectionSize())
            self.table.setCurrentCell(min(selected or 0, len(rules) - 1), 1)
            self.selection_changed()

    def selection_changed(self):
        row = self.table.currentRow()
        valid = 0 <= row < len(self.rules)
        self.controls.setEnabled(valid)
        if valid:
            self.up.setEnabled(row > 0)
            self.down.setEnabled(row < len(self.rules) - 1)
            self.toggle.setText('Выключить' if self.rules[row].get('enabled') else 'Включить')

    def edit(self, index):
        dialog = RuleEditor(self, index)
        dialog.exec()
        dialog.deleteLater()

    def preview_rule(self, parent, index, rule):
        dialog = RulePreview(parent, self.app, rule, self.rules[:index])
        dialog.exec()
        dialog.deleteLater()

    def preview_selected(self):
        row = self.table.currentRow()
        self.preview_rule(self, row, self.rules[row])

    def persist(self, rules, index, parent, affected=()):
        server = [r for r in affected if r.get('enabled') and (r.get('folder') or r.get('read') or r.get('important'))]
        if server:
            details = '\n'.join(f'«{r["name"]}» · {_actions(r)}' for r in server)
            if not _confirm(parent, 'Разрешить действия в почте?',
                            f'Для новых входящих в ящике {self.account} будут выполняться действия\n\n'
                            f'{details}\n\nИзменения в почте будут видны и на других устройствах.',
                            'Разрешить и сохранить'):
                return False
        try:
            if self.app.worker:
                raise ValueError('Дождитесь окончания обновления почты.')
            if self.account != self.app.settings.get('account', '').casefold() or self.rules != mail_rules.get_rules(self.app):
                self.refresh()
                raise ValueError('Ящик или список правил изменился. Откройте настройки заново.')
            mail_rules.save_rules(self.app, rules)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(parent, 'Не удалось сохранить правило', str(exc))
            return False
        self.refresh(index)
        return True

    def replace(self, index, rule, parent):
        rules = list(self.rules)
        rules[index:index + 1] = [rule]
        return self.persist(rules, index, parent, [rule])

    def switch(self):
        row = self.table.currentRow()
        self.replace(row, dict(self.rules[row], enabled=not self.rules[row].get('enabled')), self)

    def move_rule(self, offset):
        row = self.table.currentRow()
        target = row + offset
        if not 0 <= target < len(self.rules):
            return
        rules = list(self.rules)
        rules[row], rules[target] = rules[target], rules[row]
        self.persist(rules, target, self, [rules[row], rules[target]])

    def delete(self):
        row = self.table.currentRow()
        if _confirm(self, 'Удалить правило?', f'Удалить «{self.rules[row]["name"]}»? '
                    'Уже обработанные письма останутся без изменений.', 'Удалить правило'):
            self.persist(self.rules[:row] + self.rules[row+1:], row, self)
