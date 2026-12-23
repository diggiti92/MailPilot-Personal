# SPDX-License-Identifier: AGPL-3.0-only
"""Update checks run independently from the mailbox and the Qt GUI thread."""
from datetime import datetime
import subprocess

from PySide6.QtCore import QObject, QSignalBlocker, QThread, QTimer, Signal
from PySide6.QtWidgets import QApplication, QMessageBox

from personal_update import InvalidUpdate, Cancelled, check_update, install_update, verify_manifest


class _Check(QThread):
    progress = Signal(str, int)

    def __init__(self, owner, cache, version):
        super().__init__(owner)
        self.cache = cache
        self.version = version
        self.envelope = None
        self.error = ''

    def run(self):
        try:
            self.envelope = check_update(self.cache, self.version, self.isInterruptionRequested,
                                         self.progress.emit)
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

    def check(self):
        app = self.app
        if self.job or app.closing or self.pending:
            return
        app.update_status.setText('Проверяем новые версии на GitHub…')
        app.update_check.setEnabled(False)
        self.job = _Check(self, self.cache, self.version)
        self.job.progress.connect(self.progress)
        self.job.finished.connect(self.finished)
        self.job.start()

    def progress(self, version, percent):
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
        if job.error:
            app.update_status.setText(job.error)
        elif job.envelope:
            self.pending = job.envelope
            self.ready()
        else:
            now = datetime.now().strftime('%d.%m.%Y %H:%M')
            app.update_status.setText(f'Установлена последняя версия. Проверено {now}.')

    def ready(self):
        app = self.app
        version = verify_manifest(self.pending).version
        hint = ('Установится при полном выходе через меню или значок рядом с часами.'
                if app.auto_update.isChecked() else 'Для установки нажмите «Обновить и перезапустить».')
        app.update_status.setText(f'Версия {version} проверена. {hint}')
        app.update_check.hide()
        app.update_apply.show()
        app.update_badge.setText(f'Версия {version} готова')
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
                launcher = install_update(self.cache, self.version, self.pending)
                return launcher if self.restart else None
            except Exception:
                QMessageBox.warning(None, 'MailPilot Personal',
                                    'Обновление не установлено. Откройте программу снова и повторите проверку.')
        return None


def relaunch(launcher):
    if launcher:
        try:
            subprocess.Popen([str(launcher)], cwd=launcher.parent)
        except OSError:
            QMessageBox.warning(None, 'MailPilot Personal',
                                'Обновление установлено. Запустите MailPilot Personal с рабочего стола.')
