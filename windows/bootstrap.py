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
    import app
    if app.VERSION != version:
        raise ValueError('Версия приложения не соответствует установке')
    app.main()


if __name__ == '__main__':
    try:
        start()
    except Exception:
        log_dir = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'MailPilotPublic'
        log_dir.mkdir(exist_ok=True, parents=True)
        log = log_dir / 'startup-error.log'
        log.write_text(traceback.format_exc(), encoding='utf-8')
        if os.name == 'nt' and '--check-qt' not in sys.argv:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, 'Не удалось запустить программу. Журнал\n' + str(log), 'MailPilot Personal', 16)
        raise
