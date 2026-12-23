"""Personal stickers are separate from letters and the correspondence register."""
from datetime import datetime
import uuid

from PySide6.QtCore import QDate
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDateEdit, QDialog, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout)
from core import MSK
from task_model import STATES, STATE_LABELS


def sticker(identity, title, description, project, state, due, important):
    return dict(id=identity, personal=True, kind='Поручение', sender='Личная задача',
                title=title, description=description, project=project, state=state,
                due=due, manual_due=bool(due), due_source='Срок задачи' if due else '',
                important=bool(important), conflicts=[], invitation={}, review_sets=[])


def load(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='personal_tasks'").fetchone():
        return {}
    rows = db.execute('SELECT id,title,description,project,state,due,important FROM personal_tasks')
    return {row[0]: sticker(*row) for row in rows}


def save(db, identity, task):
    from task_replica import record_personal
    with db:
        write(db, identity, task)
        record_personal(db, identity, task)


def write(db, identity, task):
    """Write inside the caller's transaction, including during replication."""
    db.execute("""CREATE TABLE IF NOT EXISTS personal_tasks (
        id TEXT PRIMARY KEY, title TEXT NOT NULL, description TEXT NOT NULL,
        project TEXT NOT NULL, state TEXT NOT NULL, due TEXT NOT NULL, important INTEGER NOT NULL)""")
    if task is None:
        db.execute('DELETE FROM personal_tasks WHERE id=?', (identity,))
        return
    db.execute("""INSERT OR REPLACE INTO personal_tasks(id,title,description,project,state,due,important)
               VALUES(:id,:title,:description,:project,:state,:due,:important)""", task)


class StickerDialog(QDialog):
    def __init__(self, owner, task=None):
        super().__init__(owner)
        self.setWindowTitle('Личная задача' if task else 'Новая задача')
        self.setMinimumWidth(440)
        task = task or {}
        self.identity = task.get('id') or 'personal:'+uuid.uuid4().hex
        box = QVBoxLayout(self)
        box.setContentsMargins(22,18,22,18)
        box.setSpacing(14)
        heading = QLabel(self.windowTitle())
        heading.setObjectName('tasksTitle')
        box.addWidget(heading)
        self.title = QLineEdit(task.get('title',''))
        self.title.setMaxLength(220)
        self.title.setPlaceholderText('Что нужно сделать?')
        self.title.setAccessibleName('Название задачи')
        box.addWidget(self.title)
        self.notes = QPlainTextEdit(task.get('description',''))
        self.notes.setPlaceholderText('Подробности и заметки')
        self.notes.setAccessibleName('Подробности задачи')
        self.notes.setFixedHeight(106)
        box.addWidget(self.notes)
        form = QFormLayout()
        form.setSpacing(10)
        self.project = QComboBox()
        from project_picker import configure_entry, project_choices
        configure_entry(self.project, project_choices(owner))
        self.project.setCurrentText(task.get('project','Без объекта'))
        form.addRow('Объект', self.project)
        self.state = QComboBox()
        for state in STATES:
            self.state.addItem(STATE_LABELS[state],state)
        self.state.setCurrentIndex(self.state.findData(task.get('state',STATES[0])))
        form.addRow('Статус', self.state)
        self.scheduled = QCheckBox('Срок')
        self.scheduled.setChecked(bool(task.get('due')))
        initial = task.get('due') or datetime.now(MSK).date().isoformat()
        self.date = QDateEdit(QDate.fromString(initial,'yyyy-MM-dd'))
        self.date.setDisplayFormat('dd.MM.yyyy')
        self.date.setCalendarPopup(True)
        self.date.setEnabled(self.scheduled.isChecked())
        self.scheduled.toggled.connect(self.date.setEnabled)
        form.addRow(self.scheduled, self.date)
        self.important = QCheckBox('Важная задача')
        self.important.setChecked(task.get('important',False))
        form.addRow('',self.important)
        box.addLayout(form)
        buttons = QHBoxLayout()
        caption = QLabel()
        caption.setObjectName('mutedLabel')
        buttons.addWidget(caption,1)
        cancel = QPushButton('Отмена')
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.submit = QPushButton('Сохранить' if task else 'Создать')
        self.submit.setProperty('primary',True)
        self.submit.setDefault(True)
        def validate_sticker():
            remaining = 3000 - len(self.notes.toPlainText().strip().encode('utf-16-le')) // 2
            local = remaining < 0
            caption.setText('Только на этом ПК' if local else 'Личная задача')
            caption.setToolTip('Для синхронизации сократите заметку до 3000 знаков.' if remaining < 0 else '')
            from core import valid_project
            self.submit.setEnabled(bool(self.title.text().strip()) and valid_project(self.project.currentText().strip() or 'Без объекта'))
        self.title.textChanged.connect(validate_sticker)
        self.notes.textChanged.connect(validate_sticker)
        self.project.currentTextChanged.connect(validate_sticker)
        validate_sticker()
        self.submit.clicked.connect(self.accept)
        buttons.addWidget(self.submit)
        box.addLayout(buttons)

    def result_task(self):
        due = self.date.date().toString('yyyy-MM-dd') if self.scheduled.isChecked() else ''
        return sticker(self.identity, self.title.text().strip(), self.notes.toPlainText().strip(),
                       self.project.currentText().strip() or 'Без объекта', self.state.currentData(), due, self.important.isChecked())
