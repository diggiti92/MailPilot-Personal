"""First import is a deliberate action. A timer may only follow a successful import."""
import json
from datetime import datetime, timedelta

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel,
                               QPushButton, QVBoxLayout)
from client_ui import DateField
from core import MSK
from mail_providers import normalize


def source_key(settings):
    profile=normalize(settings.get('mail_profile'))
    return json.dumps([settings['account'].casefold(),settings['inbox'],
                       profile['imap_host'],profile['imap_port'],profile['imap_security'],
                       profile['login']],ensure_ascii=False)


def completed(store,settings):
    account=settings.get('account','').casefold()
    if not account or not store or not store.meta('last_mail_sync'):
        return False
    if (store.meta('account') or '').casefold()!=account:
        return False
    try:
        source=store.meta('last_mail_source')
        if source:
            return source==source_key(settings)
        # 0.8.3 and older recorded successful syncs per mailbox and inbox.
        return (normalize(settings.get('mail_profile'))['provider']=='mailru'
                and bool(store.meta(f"mail_notification_baseline:{account}:{settings['inbox']}")))
    except ValueError:
        return False


def background_start(since,baseline):
    # Use the start of the last successful pass, not the end of the download.
    # A one-day overlap covers differences between server and Moscow dates.
    if not baseline:
        return since
    try:
        previous=datetime.fromisoformat(baseline).astimezone(MSK).date()
        if previous>datetime.now(MSK).date():return since
        return max(since,(previous-timedelta(days=1)).isoformat())
    except (ValueError,TypeError,OverflowError):
        return since


class InitialMailDialog(QDialog):
    def __init__(self,parent,selected,automatic):
        super().__init__(parent)
        self.setWindowTitle('Первая загрузка почты')
        self.setMinimumWidth(440)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(22,18,22,18)
        layout.setSpacing(12)
        title=QLabel('С какой даты загрузить письма?')
        title.setStyleSheet('font-size:18px;font-weight:600;')
        layout.addWidget(title)
        address=QLabel()
        address.setTextFormat(Qt.TextFormat.PlainText)
        address.setText(parent.settings['account'])
        address.setWordWrap(True)
        layout.addWidget(address)
        period=QHBoxLayout()
        self.since=DateField(selected)
        self.since.setAccessibleName('Начало первой загрузки')
        today=datetime.now(MSK).date()
        self.since.setMaximumDate(QDate(today.year,today.month,today.day))
        period.addWidget(self.since,1)
        for days,label in [(1,'Сегодня'),(7,'7 дней'),(30,'30 дней')]:
            shortcut=QPushButton(label)
            shortcut.setAutoDefault(False)
            shortcut.clicked.connect(lambda _,n=days:self.since.setText((today-timedelta(days=n-1)).isoformat()))
            period.addWidget(shortcut)
        layout.addLayout(period)
        info=QLabel('Загрузим письма с выбранной даты включительно. До запуска почта останется на сервере.')
        info.setWordWrap(True)
        layout.addWidget(info)
        self.automatic=QCheckBox('После загрузки проверять новые письма каждые 5 минут')
        self.automatic.setChecked(automatic)
        layout.addWidget(self.automatic)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText('Загрузить письма')
        buttons.button(QDialogButtonBox.StandardButton.Ok).setProperty('primary',True)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('Позже')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
