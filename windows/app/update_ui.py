# SPDX-License-Identifier: AGPL-3.0-only
"""Update checks run independently from the mailbox and the Qt GUI thread."""
from datetime import datetime
import subprocess
import sys

from PySide6.QtCore import QObject, QSignalBlocker, QThread, QTimer, Signal, Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from personal_update import (InvalidUpdate, Cancelled, check_update, install_update,
                             verify_manifest, work_profile_exists)


class _Check(QThread):
    progress = Signal(str, int)

    def __init__(self, owner, cache, version, channel):
        super().__init__(owner)
        self.cache = cache
        self.version = version
        self.channel = channel
        self.envelope = None
        self.error = ''

    def run(self):
        try:
            self.envelope = check_update(self.cache, self.version, self.isInterruptionRequested,
                                         self.progress.emit, channel=self.channel)
        except Cancelled:
            self.error = 'Загрузка отменена.'
        except InvalidUpdate:
            self.error = 'Проверка подлинности обновления не пройдена. Установка отменена.'
        except Exception:
            self.error = 'Не удалось получить обновление. Проверьте доступ к GitHub и свободное место.'


class UpdateController(QObject):
    def __init__(self, app, data, version):
        super().__init__(app)
        self.app, self.version = app, version
        self.cache = data / 'updates'
        self.work = '--work' in sys.argv[1:]
        self.channel = 'beta' if app.settings.get('update_channel') == 'beta' else 'stable'
        app.update_channel.setCurrentIndex(app.update_channel.findData(self.channel))
        app.update_channel.currentIndexChanged.connect(self.change_channel)
        app.update_notes.setTextFormat(Qt.TextFormat.PlainText)
        app.update_notes.setWordWrap(True)
        app.update_notes.setOpenExternalLinks(False)
        app.update_notes.hide()
        self.job = None
        self.pending = None
        self.restart = False
        self.clean_exit = False
        self.timer = QTimer(self)
        self.timer.setInterval(12 * 60 * 60 * 1000)
        self.timer.timeout.connect(self.automatic)
        app.auto_update.toggled.connect(self.toggle)
        app.update_check.clicked.connect(self.check)
        app.update_apply.clicked.connect(self.apply)

    def start(self):
        # Only the actual app entry point enables network access. Constructing
        # a window for local tests, export or diagnostics never polls GitHub.
        if self.app.auto_update.isChecked():
            self.timer.start()
            QTimer.singleShot(5000, self, self.automatic)

    def automatic(self):
        if not self.app.auto_update.isChecked() or self.app.closing:
            return
        if self.app.startup_loading:
            QTimer.singleShot(5000, self, self.automatic)
        elif not self.pending:
            self.check()

    def toggle(self, enabled):
        app = self.app
        app.settings['automatic_app_updates'] = enabled
        try:
            app.write_settings()
        except OSError:
            with QSignalBlocker(app.auto_update):
                app.auto_update.setChecked(not enabled)
            app.settings['automatic_app_updates'] = not enabled
            app.update_status.setText('Не удалось сохранить настройку. Проверьте доступ к папке приложения.')
            return
        if enabled:
            self.timer.start()
            self.automatic()
        else:
            self.timer.stop()
            if self.job:
                self.job.requestInterruption()
            if not self.pending:
                app.update_status.setText('Автоматическое обновление выключено.')
        if self.pending:
            self.ready()

    def change_channel(self):
        app = self.app
        selected = app.update_channel.currentData()
        if selected not in ('stable', 'beta') or selected == self.channel:
            return
        app.settings['update_channel'] = selected
        try:
            app.write_settings()
        except OSError:
            app.settings['update_channel'] = self.channel
            with QSignalBlocker(app.update_channel):
                app.update_channel.setCurrentIndex(app.update_channel.findData(self.channel))
            app.update_status.setText('Не удалось сохранить выбор канала обновлений.')
            return
        self.channel = selected
        self.pending = None
        self.restart = False
        if self.job:
            self.job.discard = True
            self.job.requestInterruption()
        app.update_notes.clear()
        app.update_notes.hide()
        app.update_badge.hide()
        app.update_apply.hide()
        app.update_check.show()
        app.update_status.setText('Выбран канал Beta. Будут доступны тестовые версии.' if selected == 'beta'
                                  else 'Выбран канал Stable. Обновления до более ранних версий исключены.')
        if self.timer.isActive() and not self.job:
            self.automatic()

    def check(self):
        app = self.app
        if self.job or app.closing or self.pending:
            return
        app.update_status.setText('Проверяем новые версии на GitHub…')
        app.update_check.setEnabled(False)
        self.job = _Check(self, self.cache, self.version, self.channel)
        self.job.progress.connect(self.progress)
        self.job.finished.connect(self.finished)
        self.job.start()

    def progress(self, version, percent):
        if self.job and not getattr(self.job, 'discard', False):
            self.app.update_status.setText(f'Загружаем версию {version} · {percent}%')

    def finished(self):
        job = self.job
        job.wait()
        self.job = None
        job.deleteLater()
        app = self.app
        if app.closing:
            app.close()
            return
        app.update_check.setEnabled(True)
        if getattr(job, 'discard', False) or job.channel != self.channel:
            if self.timer.isActive():
                self.automatic()
        elif job.error:
            app.update_status.setText(job.error)
        elif job.envelope:
            self.pending = job.envelope
            self.ready()
        else:
            now = datetime.now().strftime('%d.%m.%Y %H:%M')
            app.update_status.setText(f'Установлена последняя версия. Проверено {now}.')

    def ready(self):
        app = self.app
        release = verify_manifest(self.pending, self.channel)
        version = release.version
        notes = release.notes if isinstance(release.notes, str) else ''
        app.update_notes.setText('Что нового\n' + notes if notes else '')
        app.update_notes.setVisible(bool(notes))
        hint = ('Установится при полном выходе через меню или значок рядом с часами.'
                if app.auto_update.isChecked() else 'Для установки нажмите «Обновить и перезапустить».')
        label = ' Beta' if release.channel == 'beta' else ''
        app.update_status.setText(f'Версия {version}{label} проверена. {hint}')
        app.update_check.hide()
        app.update_apply.show()
        app.update_badge.setText(f'Версия {version}{label} готова')
        app.update_badge.show()

    def apply(self):
        app = self.app
        if not self.pending or self.job or app.closing:
            return
        if (app.worker or app.startup_loading or app.export_worker or app.task_link.running()
                or app.sending_dialog or QApplication.activeModalWidget() or app.tasks_page.dragging):
            app.update_status.setText('Дождитесь завершения текущей операции и закройте открытые окна писем.')
            return
        if app.settings_dirty():
            app.update_status.setText('Сохраните или отмените изменения настроек перед перезапуском.')
            return
        self.restart = True
        app.exit_from_tray()

    def stop(self):
        self.timer.stop()
        if self.job:
            self.job.requestInterruption()

    def after_exit(self):
        """Hold the data lock through validation and installation, never across relaunch."""
        if self.job:
            self.job.requestInterruption()
            self.job.wait()
        if self.clean_exit and self.pending and (self.restart or self.app.auto_update.isChecked()):
            try:
                options = {}
                if self.channel != 'stable':
                    options['channel'] = self.channel
                if self.work:
                    options['work'] = True
                launcher = install_update(self.cache, self.version, self.pending, **options)
                return launcher if self.restart else None
            except Exception:
                QMessageBox.warning(None, 'MailPilot',
                                    'Обновление не установлено. Откройте программу снова и повторите проверку.')
        return None


def relaunch(launcher):
    if launcher:
        try:
            work = '--work' in sys.argv[1:]
            if work and not work_profile_exists():
                QMessageBox.warning(None, 'MailPilot',
                                    'Рабочий профиль недоступен. Перезапуск отменён.')
                return
            command = [str(launcher)] + (['--work'] if work else [])
            subprocess.Popen(command, cwd=launcher.parent)
        except OSError:
            QMessageBox.warning(None, 'MailPilot',
                                'Обновление установлено. Запустите MailPilot с рабочего стола.')
