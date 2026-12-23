"""Choose the mail service independently of the address suffix."""
from hashlib import sha256
import json

from PySide6.QtCore import QThread, Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox,
                               QVBoxLayout, QWidget)
from mailbox import Mailbox
from mail_providers import PROVIDERS, defaults, detect_provider, normalize, password_for, sent_folder


def profile(settings):
    return normalize(settings.get('mail_profile'))


def connect_mail(factory, settings, account, password):
    config=profile(settings)
    if config['provider']=='mailru':
        return factory(account,password)
    return factory(account,password,config)


def credential_scope(config):
    """A new endpoint cannot reuse a password saved for another service."""
    config=normalize(config)
    if config['provider']=='mailru':return ()
    value=json.dumps(config,sort_keys=True).encode()
    return ('mail-'+sha256(value).hexdigest(),)


def validate_address(value):
    account=value.strip().lower()
    local,_,domain=account.partition('@')
    if not local or not domain or '@' in domain or any(c.isspace() or ord(c)<32 for c in account):
        raise ValueError('Укажите полный почтовый адрес, включая домен.')
    return account


class CheckLogin(QThread):
    """Only log in and list folders. Never read a letter, mark it or send a test message."""
    def __init__(self,parent,account,password,config):
        super().__init__(parent)
        self.account,self.password,self.config=account,password,config
        self.result=''
        self.ok=False

    def run(self):
        try:
            box=Mailbox(self.account,self.password,self.config)
            try:
                folders=box.list_folders()
                sent=sent_folder(folders)
                self.result='Вход по IMAP выполнен. '
                self.result+=('Папка отправленных — '+sent+'.' if any(f['name']==sent for f in folders)
                              else 'Проверьте имя папки отправленных в настройках.')
                self.ok=True
            finally:box.close()
        except (RuntimeError, ValueError) as e:
            self.result=str(e).replace(self.password,'[скрыто]')
        except Exception:
            self.result='Не удалось проверить вход. Проверьте адрес сервера и доступ по IMAP.'
        finally:
            self.password=''


class MailConnectionDialog(QDialog):
    def __init__(self, parent, account, password, remember):
        super().__init__(parent)
        self.setObjectName('mailConnectionDialog')
        self.setWindowTitle('Подключение почты')
        self.setMinimumWidth(512)
        self.check=None
        self.pinned=bool(account)
        try:
            config=profile(parent.settings)
        except ValueError:
            config=defaults('custom')
            password=''
        layout=QVBoxLayout(self)
        layout.setContentsMargins(22,18,22,18)
        layout.setSpacing(12)
        self.form=QWidget()
        form=QFormLayout(self.form)
        form.setContentsMargins(0,0,0,0)
        form.setVerticalSpacing(9)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.account=QLineEdit(account)
        self.account.setObjectName('mailAccount')
        self.account.setPlaceholderText('name@company.ru')
        form.addRow('Почтовый адрес',self.account)
        self.provider=QComboBox()
        self.provider.setObjectName('mailProvider')
        self.provider.addItem('Выберите почтовый сервис',None)
        for key,label in PROVIDERS.items():
            self.provider.addItem({'mailru':'Mail.ru / VK WorkSpace','yandex':'Яндекс / Яндекс 360',
                                   'custom':'Другой сервер · IMAP и SMTP'}.get(key,label),key)
        self.provider.setCurrentIndex(self.provider.findData(config['provider']) if account else 0)
        form.addRow('Почта',self.provider)
        self.hint=QLabel()
        self.hint.setWordWrap(True)
        self.hint.setMinimumWidth(325)
        form.addRow(self.hint)
        self.custom=QWidget()
        servers=QFormLayout(self.custom)
        servers.setContentsMargins(0,0,0,0)
        if config['provider']!='custom':
            config=defaults('custom')
        self.login=QLineEdit(config['login'])
        self.login.setPlaceholderText('Если отличается от почтового адреса')
        self.login.setObjectName('serverLogin')
        servers.addRow('Логин',self.login)
        self.options={'login':self.login}
        for name in ('imap','smtp'):
            row=QHBoxLayout()
            host=QLineEdit(config[name+'_host'])
            host.setMinimumWidth(150)
            host.setPlaceholderText(name+'.company.ru')
            port=QSpinBox()
            port.setRange(1,65535)
            port.setValue(config[name+'_port'])
            security=QComboBox()
            security.addItem('SSL/TLS','ssl')
            security.addItem('STARTTLS','starttls')
            security.setCurrentIndex(security.findData(config[name+'_security']))
            for suffix,field in [('host',host),('port',port),('security',security)]:
                field.setObjectName(name+'_'+suffix)
                field.setAccessibleName(name.upper()+' '+dict(host='сервер',port='порт',security='шифрование')[suffix])
                self.options[name+'_'+suffix]=field
                row.addWidget(field)
            security.currentIndexChanged.connect(lambda i,p=port,n=name:
                p.setValue(((993,143) if n=='imap' else (465,587))[i]))
            servers.addRow(name.upper(),row)
        form.addRow(self.custom)
        self.password=QLineEdit(password)
        self.password.setObjectName('mailAppPassword')
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.setClearButtonEnabled(True)
        form.addRow('Пароль приложения', self.password)
        show=QCheckBox('Показать пароль')
        show.setObjectName('showMailPassword')
        show.toggled.connect(lambda visible:self.password.setEchoMode(
            QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password))
        form.addRow('',show)
        self.remember=QCheckBox('Сохранять пароль на этом компьютере')
        self.remember.setObjectName('rememberMailPassword')
        self.remember.setChecked(remember)
        form.addRow('', self.remember)
        layout.addWidget(self.form)
        self.error=QLabel()
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setWordWrap(True)
        self.error.hide()
        layout.addWidget(self.error)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        self.buttons=buttons
        self.probe=buttons.addButton('Проверить вход', QDialogButtonBox.ButtonRole.ActionRole)
        self.probe.setObjectName('checkMailLogin')
        self.probe.setToolTip('Войти по IMAP и получить список папок без загрузки писем и без отправки')
        self.probe.clicked.connect(self.test_login)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText('Сохранить')
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('Отмена')
        buttons.accepted.connect(self.save_connection)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.password_account=account.strip().lower()
        self.account.textChanged.connect(self.account_changed)
        self.provider.activated.connect(self.pin)
        self.provider.currentIndexChanged.connect(self.provider_changed)
        for field in self.options.values():
            if isinstance(field,QSpinBox):signal=field.valueChanged
            elif isinstance(field,QComboBox):signal=field.currentIndexChanged
            else:signal=field.textChanged
            signal.connect(self.endpoint_changed)
        self.password.textChanged.connect(lambda *_: self.error.hide())
        self.refresh()
        (self.password if account and not password else self.account).setFocus()

    def pin(self,*_):self.pinned=True

    def provider_changed(self,*_):
        self.endpoint_changed()
        self.refresh()

    def endpoint_changed(self,*_):
        self.password.clear()
        self.error.hide()

    def account_changed(self,value):
        account=value.strip().lower()
        if account==self.password_account:return
        self.password_account=account
        self.endpoint_changed()
        if not self.pinned:
            key=detect_provider(account)
            # Unknown domains require an explicit choice of service.
            self.provider.setCurrentIndex(0 if key=='custom' else self.provider.findData(key))

    def refresh(self):
        provider=self.provider.currentData()
        self.custom.setVisible(provider=='custom')
        self.password.setEnabled(bool(provider))
        hints={
            None:'Введите почтовый адрес. Если сервис не определится, выберите его в списке. Для своего сервера выберите «Другой сервер».',
            'mailru':'Выбран Mail.ru / VK WorkSpace. Для другого сервера сначала смените сервис. Введите полный адрес и пароль для внешнего приложения. Доступ по IMAP должен быть разрешён.',
            'yandex':'Укажите полный адрес и пароль приложения Яндекса. Проверьте доступ почтовых программ в настройках ящика.',
            'gmail':'Используйте пароль приложения Google, если он доступен для этого аккаунта. Вход через браузер пока не поддерживается.',
            'custom':'Укажите серверы своей организации и разрешённый пароль. Проверьте имена серверов перед вводом пароля. Поддерживаются SSL/TLS и STARTTLS.',
        }
        self.hint.setText(hints[provider])
        self.adjustSize()

    def values(self):
        account=validate_address(self.account.text())
        self.parent().validate_mail_account(account)
        if not self.provider.currentData():raise ValueError('Выберите почтовый сервис для этого адреса.')
        config=defaults(self.provider.currentData())
        if config['provider']=='custom':
            for key,field in self.options.items():
                if isinstance(field,QComboBox):value=field.currentData()
                elif isinstance(field,QSpinBox):value=field.value()
                else:value=field.text()
                config[key]=value
        config=normalize(config)
        return account,password_for(config,self.password.text()),config

    def message(self,text):
        self.error.setText(text)
        self.error.show()

    def test_login(self):
        if self.check:return
        try:account,password,config=self.values()
        except ValueError as exc:
            self.message(str(exc))
            return
        self.form.setEnabled(False)
        self.buttons.setEnabled(False)
        self.message('Проверяем вход по IMAP…')
        self.check=CheckLogin(self,account,password,config)
        self.check.finished.connect(self.finished_check)
        self.check.start()

    def finished_check(self):
        job=self.check
        self.check=None
        self.form.setEnabled(True)
        self.buttons.setEnabled(True)
        self.message(job.result)
        job.deleteLater()

    def reject(self):
        if not self.check:super().reject()

    def save_connection(self):
        if self.check:return
        try:
            account,password,config=self.values()
            self.parent().save_mail_connection(account,password,self.remember.isChecked(),config)
        except Exception as error:
            secret=self.password.text()
            self.message(str(error).replace(secret,'[скрыто]') if secret else str(error))
            return
        self.accept()
