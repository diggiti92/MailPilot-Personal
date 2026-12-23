"""Quick local refinements, independent of server folders, task rules and register."""
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLineEdit, QPushButton, QWidget

from original_mail import sender_source, sender_identity


def words(value):
    return ' '.join((value or '').casefold().replace('ё','е').split())


def predicate(project='', sender='', phrase='', area='both', outgoing=False):
    """Terms can appear in any order. Body search excludes attachment/PDF text."""
    who=words(sender).split()
    terms=words(phrase).split()
    if not (project or who or terms): return None
    def accept(record):
        if project and project!=record.get('project'):return False
        if who:
            if outgoing:
                candidates=[record.get('recipients')]
            else:
                candidates=[sender_source(record),sender_identity(record),record.get('sender')]
            if not any(all(term in value for term in who) for value in map(words,candidates)):return False
        if terms:
            text=words(record.get('subject')) if area!='body' else ''
            if area!='subject':text+=' '+words(record.get('body'))
            if not all(term in text for term in terms):return False
        return True
    return accept


class MailRefinements(QWidget):
    def __init__(self,owner,toggle):
        super().__init__()
        self.owner=owner
        self.toggle=toggle
        self.setObjectName('mailRefinements')
        row=QHBoxLayout(self)
        row.setSpacing(7)
        row.setContentsMargins(0,0,0,10)
        self.project=QComboBox()
        self.project.setAccessibleName('Объект письма')
        self.project.addItem('Все объекты','')
        self.project.addItem('Без объекта','Без объекта')
        row.addWidget(self.project)
        self.party=QLineEdit()
        self.outgoing=False
        self.phrase=QLineEdit()
        for edit,hint in ((self.party,'От кого · имя или адрес'),(self.phrase,'Слова в письме')):
            edit.setClearButtonEnabled(True)
            edit.setPlaceholderText(hint)
            edit.setAccessibleName(hint)
            edit.setMinimumWidth(95)
        row.addWidget(self.party,2)
        self.area=QComboBox()
        self.area.setAccessibleName('Где искать слова')
        for label,key in [('Тема и текст','both'),('Только тема','subject'),('Только текст','body')]:
            self.area.addItem(label,key)
        row.addWidget(self.area)
        row.addWidget(self.phrase,3)
        reset=QPushButton('Сбросить')
        reset.setToolTip('Снять условия отбора писем')
        row.addWidget(reset)
        reset.clicked.connect(self.reset)
        self.debounce=QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.setInterval(180)
        self.debounce.timeout.connect(self.changed)
        for edit in (self.party,self.phrase):
            edit.textChanged.connect(lambda *_:self.debounce.start())
            edit.returnPressed.connect(self.changed)
        for box in (self.project,self.area):
            box.currentIndexChanged.connect(self.changed)
        toggle.toggled.connect(self.setVisible)
        self.hide()

    def direction(self,sent):
        if self.outgoing==sent:return
        self.outgoing=sent
        # A filter on the sender must never silently become a filter on the recipient.
        self.party.blockSignals(True)
        self.party.clear()
        self.party.blockSignals(False)
        text='Кому · имя или адрес' if sent else 'От кого · имя или адрес'
        self.party.setPlaceholderText(text)
        self.party.setAccessibleName(text)
        self.indicate()

    def criteria(self):
        return predicate(self.project.currentData(),self.party.text(),self.phrase.text(),
                         self.area.currentData(),self.outgoing)

    def indicate(self):
        params=[self.project.currentData(),self.party.text().strip(),self.phrase.text().strip()]
        count=sum(bool(p) for p in params)
        self.toggle.setText('Фильтр'+(f' · {count}' if count else ''))
        self.toggle.setToolTip(' · '.join(p for p in params if p) or 'Объект, отправитель и слова в письме')

    def changed(self,*_):
        self.debounce.stop()
        self.indicate()
        self.owner.quick_filter_changed()

    def reset(self,*_,silent=False):
        self.debounce.stop()
        for field in (self.project,self.party,self.area,self.phrase):
            field.blockSignals(True)
            if isinstance(field,QComboBox):field.setCurrentIndex(0)
            else:field.clear()
            field.blockSignals(False)
        self.indicate()
        if not silent:self.changed()
