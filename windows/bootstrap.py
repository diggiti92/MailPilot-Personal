# SPDX-License-Identifier: AGPL-3.0-only
"""Start a single side-by-side installation. Updates use the signed Personal release feed."""
from pathlib import Path
import json
import os
import re
import sys
import traceback

ROOT = Path(__file__).resolve().parent
os.environ['MAILPILOT_ROOT'] = str(ROOT)
sys.path.insert(0, str(ROOT))


def start():
    from qt_runtime import configure_qt
    configure_qt()
    from PySide6.QtWidgets import QApplication, QWidget
    application = QApplication.instance() or QApplication(sys.argv)
    if '--check-qt' in sys.argv:
        widget = QWidget()
        widget.resize(320, 200)
        result = {'render_ok': not widget.grab().isNull(), 'platform': application.platformName()}
        (ROOT / 'qt-startup-check.json').write_text(json.dumps(result), encoding='utf-8')
        return
    version = json.loads((ROOT / 'current.json').read_text(encoding='utf-8'))['version']
    if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version):
        raise ValueError('Некорректная версия')
    app_dir = ROOT / 'versions' / version
    if not (app_dir / 'app.py').is_file():
        raise FileNotFoundError('Установка повреждена')
    sys.path.insert(0, str(app_dir))
    import profile_runtime
    if '--work' in sys.argv[1:]:
        try:
            profile_runtime.activate()
            home = profile_runtime.data_dir()
            if not (home/'letters.sqlite3').is_file() or not (home/'settings.json').is_file():
                raise ValueError()
            if not isinstance(json.loads((home/'settings.json').read_text(encoding='utf-8-sig')), dict):
                raise ValueError()
        except Exception as exc:
            raise RuntimeError('Не удалось проверить рабочий профиль. Открытие отменено.') from exc
    import app
    if app.VERSION != version:
        raise ValueError('Версия приложения не соответствует установке')
    app.main()


if __name__ == '__main__':
    try:
        start()
    except Exception:
        work = '--work' in sys.argv[1:]
        log_dir = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / ('MailPilot' if work else 'MailPilotPublic')
        log_dir.mkdir(exist_ok=True, parents=True)
        log = log_dir / 'startup-error.log'
        log.write_text(traceback.format_exc(), encoding='utf-8')
        if os.name == 'nt' and '--check-qt' not in sys.argv:
            import ctypes
            msg = 'Проверьте файлы рабочего профиля. Открытие отменено.' if work else 'Не удалось запустить программу.'
            ctypes.windll.user32.MessageBoxW(None, msg + ' Журнал\n' + str(log), 'MailPilot', 16)
        raise
