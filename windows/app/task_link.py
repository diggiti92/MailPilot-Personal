"""Keep mailbox I/O off the Qt thread and apply changes only on an idle, bound board."""
from datetime import datetime

from PySide6.QtCore import QObject, QThread, QTimer, Qt
from PySide6.QtWidgets import QApplication, QDialog, QVBoxLayout, QLabel, QPushButton, QMessageBox, QLineEdit
from core import MSK
import task_exchange
import task_replica

CODE_KIND='tasks-v2'
INTERVAL=60_000


class Transfer(QThread):
    """Only handles a detached snapshot. The database and widgets remain on the main thread."""
    def __init__(self, account, password, code, snapshot, cache, connect):
        super().__init__()
        self.account=account
        self.password=password
        self.code=code
        self.snapshot=snapshot
        self.cache=cache
        self.open_mailbox=connect
        self.result=None

    def run(self):
        try:
            box=self.open_mailbox(self.account,self.password)
            try:
                self.result=task_exchange.exchange(box.client,self.account,self.code,self.snapshot,self.cache)
            finally:box.close()
        except Exception:
            # Protocol exceptions may contain a server response. Keep it out of the UI/log.
            self.result=None
        finally:
            self.password=self.code=''


class TaskLink(QObject):
    def __init__(self,app,connect):
        super().__init__(app)
        self.app=app
        self.open_mailbox=connect
        self.cache=None
        self.transfer=None
        self.timer=QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.start)
        self.pending=False
        self.show_after_publish=False
        self.status()
        self.request(1800)

    def account(self):
        return self.app.settings.get('account','').strip().lower()

    def enabled(self):
        return bool(self.supported() and self.account() and self.app.settings.get('task_link_account')==self.account())

    def supported(self):
        return (self.app.settings.get('mail_profile') or {}).get('provider','mailru')=='mailru'

    def running(self):
        return self.transfer is not None

    def status(self, text=''):
        a=self.app
        active=self.enabled()
        a.task_sync_now.setVisible(active)
        a.task_sync_now.setEnabled(not self.running())
        a.task_pair.setText('Связь с телефоном' if active else 'Подключить телефон')
        a.task_pair.setEnabled(self.supported() and not self.running())
        if not self.supported():
            a.task_sync_status.setText('Связь с Android доступна с ящиком Mail.ru или VK WorkSpace.')
            self.timer.stop()
            return
        a.task_sync_status.setText(text or ('Ожидаем обмена с Mail.ru' if active else
            'Статусы, сроки и личные стикеры на ПК и Android'))

    def request(self, delay=800):
        if not self.enabled() or self.app.closing:return
        if self.running():
            self.pending=True
        elif not self.timer.isActive() or self.timer.remainingTime()>delay:
            self.timer.start(delay)

    def edited(self):
        if self.enabled():
            self.status('Изменения сохранены · ожидают отправки')
            self.request(1200)

    def busy(self):
        a=self.app
        return bool(a.worker or a.startup_loading or a.tasks_page.dragging or QApplication.activeModalWidget())

    def start(self):
        a=self.app
        if not self.enabled() or a.closing or self.running() or a.startup_failed:return
        if not a.store or self.busy():
            self.request(1500)
            return
        if not a.password.text():
            self.status('Подключите Mail.ru, чтобы продолжить обмен задачами')
            self.request(INTERVAL)
            return
        account=self.account()
        try:
            code=a.creds.load(account,CODE_KIND)
            if not task_exchange.CODE.fullmatch(code):raise ValueError()
            snapshot=task_replica.snapshot(a.store,account)
        except Exception:
            self.status('Не удалось подготовить обмен. Проверьте ящик и код подключения.')
            self.request(INTERVAL)
            return
        self.pending=False
        self.transfer=Transfer(account,a.password.text(),code,snapshot,self.cache,self.open_mailbox)
        self.transfer.finished.connect(self.finish)
        self.status('Проверяем изменения задач…')
        self.transfer.start()

    def finish(self):
        a=self.app
        job=self.transfer
        if not job:return
        if not a.closing and self.busy():
            QTimer.singleShot(500,self.finish)
            return
        self.transfer=None
        job.deleteLater()
        if a.closing:
            a.close()
            return
        if not self.enabled() or self.account()!=job.account:
            self.status()
            return
        try:
            if job.result is None:raise RuntimeError()
            cache,updates=job.result
            changed=task_replica.merge(a.store,job.account,updates)
            self.cache=cache
            if changed:
                a.refresh()
                a.note('Получены изменения задач с телефона')
            # A user can still move a sticker during a network operation.
            self.pending |= any(updates.get(key)!=entry for key,entry in
                                task_replica.snapshot(a.store,job.account).items())
            stamp=datetime.now(MSK).strftime('%H:%M МСК')
            text='Обмен выполнен · '+stamp if cache.latest.get('android') else 'Готово к подключению телефона · '+stamp
            self.status('Есть новые изменения · отправляем' if self.pending else text)
            if self.show_after_publish:
                self.show_after_publish=False
                self.manage()
        except Exception:
            self.status('Обмен отложен · изменения сохранены на ПК. Автоповтор через минуту.')
            if self.show_after_publish:
                self.show_after_publish=False
                QMessageBox.information(a,'Подключение телефона',
                    'Не удалось подготовить папку задач. Проверьте подключение Mail.ru и нажмите «Синхронизировать». '
                    'Код доступен в разделе «Связь с телефоном».')
        self.request(1000 if self.pending else INTERVAL)

    def manage(self):
        a=self.app
        if a.closing or self.running() or not self.supported():return
        if a.worker or not a.store or a.startup_loading:
            a.note('Дождитесь окончания обновления почты')
            return
        if not self.enabled():
            if not a.require_mail() or not self.supported():return
            if QMessageBox.question(a,'Подключить телефон?',
                f'MailPilot создаст в вашем ящике папку {task_exchange.TASK_FOLDER}. В неё будут записываться '
                'зашифрованные статусы и сроки задач, личные стикеры и заметки. Письма и вложения в неё не попадут. '
                'Сохраните эту папку для обмена между устройствами.',
                QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
            try:
                account=self.account()
                a.creds.save(account,task_exchange.new_code(),CODE_KIND)
                a.settings['task_link_account']=account
                a.write_settings()
            except Exception:
                a.settings.pop('task_link_account',None)
                QMessageBox.warning(a,'Синхронизация задач','Не удалось сохранить защищённый код на этом компьютере.')
                return
            self.cache=None
            self.show_after_publish=True
            self.status('Подготавливаем папку задач…')
            self.request(0)
            return
        try:
            code=a.creds.load(self.account(),CODE_KIND)
            if not task_exchange.CODE.fullmatch(code):raise ValueError()
        except Exception:code=''
        dialog=QDialog(a)
        dialog.setWindowTitle('Синхронизация задач')
        dialog.setMinimumWidth(435)
        form=QVBoxLayout(dialog)
        form.setContentsMargins(22,20,22,18)
        form.setSpacing(14)
        def label(value):
            prompt=QLabel(value)
            prompt.setTextFormat(Qt.TextFormat.PlainText)
            prompt.setWordWrap(True)
            form.addWidget(prompt)
        label('Откройте на Android «Ещё» → «Синхронизация задач» → «Подключить ПК». Используйте тот же ящик '+self.account()+'.')
        if code:
            field=QLineEdit(task_exchange.format_code(code))
            field.setReadOnly(True)
            field.setAlignment(Qt.AlignmentFlag.AlignCenter)
            field.setAccessibleName('Код подключения телефона')
            field.setStyleSheet('font-size:21px;font-weight:600;letter-spacing:1px;padding:10px;')
            form.addWidget(field)
            label('Введите код на своём телефоне. Держите его в секрете. После подключения повторять ввод не нужно.')
        else:label('Код недоступен. Отключите обмен на ПК и подключите телефон заново.')
        label('ПК проверяет задачи раз в минуту. При одновременных изменениях одного поля сохраняется более позднее.')
        done=QPushButton('Готово')
        done.setDefault(True)
        done.clicked.connect(dialog.accept)
        form.addWidget(done)
        stop=QPushButton('Отключить обмен на этом ПК')
        stop.setAutoDefault(False)
        stop.clicked.connect(lambda:dialog.done(2))
        form.addWidget(stop)
        result=dialog.exec()
        if code:field.clear()
        dialog.deleteLater()
        if result!=2:return
        if QMessageBox.question(a,'Отключить обмен?',
            'Стикеры на ПК и записи в Mail.ru сохранятся. Отключите обмен также на телефоне. '
            'При новом подключении понадобится другой код.')!=QMessageBox.StandardButton.Yes:return
        prior=a.settings.pop('task_link_account',None)
        try:a.write_settings()
        except OSError:
            a.settings['task_link_account']=prior
            QMessageBox.warning(a,'Синхронизация задач','Не удалось сохранить настройки.')
            return
        self.timer.stop()
        self.cache=None
        self.status()
        try:a.creds.forget(self.account(),CODE_KIND)
        except OSError:a.note('Обмен отключён. Windows не смогла удалить сохранённый код.')
