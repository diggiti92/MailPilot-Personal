"""Desktop preferences. Mail credentials never enter the editable settings fields."""

from PySide6.QtCore import Qt, QPointF, QSize, QTimer, QUrl
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QDesktopServices
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from client_ui import DateField
from design_ui import ui_icon
from themes import THEMES, palette
from profile_runtime import policy


def style_settings(dark):
    t = palette(dark)
    background, card, text, secondary = t.bg, t.card, t.fg, t.muted
    line, accent, tint = t.line, t.accent, t.selected
    return f'''
        QWidget#settingsPage,QScrollArea#settingsScroll,QWidget#settingsBody {{
            border: none; background: {background};
        }}
        QWidget#settingsPanel {{background:{card}; border:1px solid {line}; border-radius:12px;}}
        QWidget#settingsDivider {{background:{line}; border:none;}}
        QLabel#settingsTitle {{font-size:24px; font-weight:700; color:{text};}}
        QLabel#settingsHeading {{font-size:17px; font-weight:650; color:{text};}}
        QLabel#settingsName {{font-size:14px; font-weight:600; color:{text};}}
        QLabel#settingsHint {{font-size:12px; color:{secondary};}}
        QLabel#settingsBadge {{font-size:24px; font-weight:700; background:{tint}; color:{accent}; border-radius:12px;}}
        QLabel#settingsPending {{font-size:12px; color:{accent}; font-weight:600;}}
        QPushButton#themeOption {{font-size:14px; padding:8px 3px; border-radius:9px;}}
        QPushButton#themeOption:checked {{background:{tint};color:{accent};border:2px solid {accent};padding:7px 2px;font-weight:650;}}
        QPushButton#themeOption:focus {{border-color:{t.blue};}}
        QPushButton#savePreferences:disabled {{background:{card}; border-color:{line}; color:{secondary};}}
        QPushButton#settingsDetails {{
            text-align:left; font-size:14px; font-weight:600; color:{text};
            background:transparent; border:1px solid transparent; padding:10px 32px 10px 10px;
        }}
        QPushButton#settingsDetails:hover {{background:{tint};}}
        QPushButton#settingsDetails:checked {{color:{accent};}}
        QPushButton#settingsDetails:focus {{border-color:{accent};}}
        QPushButton#settingsForget {{background:transparent; border-color:transparent; color:{secondary};}}
        QPushButton#settingsForget:hover,QPushButton#settingsForget:focus {{border-color:{line};color:{text};}}
        QCheckBox[preferenceToggle="true"] {{color:{accent};}}
    '''


class _Switch(QCheckBox):
    """Keep the built-in checkbox semantics and keyboard behavior."""

    def __init__(self, label, name, checked):
        super().__init__(label)
        self.setObjectName(name)
        self.setProperty('preferenceToggle', True)
        self.setAccessibleName(label)
        self.setChecked(checked)
        self.setFixedSize(46, 28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        on = self.isChecked()
        accent = self.palette().color(self.foregroundRole())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.48)
        if self.hasFocus():
            painter.setPen(QPen(accent, 1))
            painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 13, 13)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(accent if on else QColor('#78899d'))
        painter.drawRoundedRect(4, 4, 38, 20, 10, 10)
        painter.setBrush(QColor('#102a35') if on and accent.lightness() > 145 else Qt.GlobalColor.white)
        painter.drawEllipse(24 if on else 6, 6, 16, 16)
        painter.end()


class _Disclosure(QPushButton):
    def __init__(self, name, icon):
        super().__init__(name)
        self.setObjectName('settingsDetails')
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setIcon(ui_icon(icon, '#778ea6', 18))

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(self.palette().color(self.foregroundRole()), 1.6))
        painter.translate(self.width() - 21, self.height() / 2)
        if self.isChecked():
            painter.rotate(180)
        painter.drawPolyline([QPointF(-5, -2.5), QPointF(0, 2.5), QPointF(5, -2.5)])
        painter.end()


def _label(text, style='settingsHint'):
    label = QLabel(text)
    label.setObjectName(style)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(style in ('settingsHint','settingsName'))
    return label


def _button(text, slot):
    button = QPushButton(text)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.clicked.connect(slot)
    return button


def _panel(layout, name='', timing=''):
    surface = QWidget()
    surface.setObjectName('settingsPanel')
    column = QVBoxLayout(surface)
    column.setContentsMargins(20, 16, 20, 16)
    column.setSpacing(12)
    if name:
        header = QHBoxLayout()
        heading = _label(name, 'settingsHeading')
        heading.setWordWrap(True)
        header.addWidget(heading, 1)
        if timing:
            hint = _label(timing)
            hint.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            header.addWidget(hint)
        column.addLayout(header)
    layout.addWidget(surface)
    return column


def _divider(layout):
    line = QWidget()
    line.setObjectName('settingsDivider')
    line.setFixedHeight(1)
    layout.addWidget(line)


def _row(layout, name, detail, control):
    row = QHBoxLayout()
    row.setSpacing(10)
    labels = QVBoxLayout()
    labels.setSpacing(3)
    title = _label(name, 'settingsName')
    title.setBuddy(control)
    labels.addWidget(title)
    if detail:
        labels.addWidget(_label(detail))
        control.setAccessibleDescription(detail)
    row.addLayout(labels, 1)
    row.addWidget(control)
    layout.addLayout(row, 1)


def _section(layout, scroll, title, icon):
    button = _Disclosure(title, icon)
    layout.addWidget(button)
    content = QWidget()
    content.hide()
    layout.addWidget(content)
    form = QFormLayout(content)
    form.setContentsMargins(12, 4, 12, 16)
    form.setSpacing(12)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

    def expand(show):
        content.setVisible(show)
        if show:
            QTimer.singleShot(0, content, lambda: scroll.ensureWidgetVisible(content, 0, 36))
    button.toggled.connect(expand)
    return form


def _path_field(app, key, label, form):
    field = app.fields[key]
    field.setPlaceholderText('Выберите папку' if key == 'tessdata' else 'Выберите файл')

    def choose():
        if key == 'tessdata':
            value = QFileDialog.getExistingDirectory(app, label, field.text())
        else:
            files = 'Модель GGUF (*.gguf)' if key == 'model' else 'Программы (*.exe)'
            value, _ = QFileDialog.getOpenFileName(app, label, field.text(), files)
        if value:
            field.setText(value)

    row = QHBoxLayout()
    row.addWidget(field, 1)
    browse = _button('Обзор…', choose)
    browse.setAccessibleName('Выбрать · ' + label)
    row.addWidget(browse)
    form.addRow(label, row)


def _advanced(app, scroll, layout):
    options = _panel(layout)
    options.setContentsMargins(8, 6, 8, 6)
    options.setSpacing(3)
    folders = _section(options, scroll, 'Почтовые папки', 'folder')
    for key, name in (('inbox','Входящие'), ('sent','Отправленные')):
        folders.addRow(name, app.fields[key])

    _divider(options)
    analysis = _section(options, scroll, 'Распознавание и анализ писем', 'file')
    analysis.addRow('Режим анализа', app.analysis_mode)
    for key, name in (('tesseract','Внешний Tesseract (необязательно)'), ('tessdata','Языки распознавания'),
                      ('llama_cli','Движок локальной модели'), ('model','Файл модели GGUF')):
        _path_field(app, key, name, analysis)
    check = _button('Проверить компоненты', app.check_components)
    check.setToolTip('Сохранить настройки и проверить распознавание текста и локальную модель')
    analysis.addRow('', check)

    _divider(options)
    maintenance = _section(options, scroll, 'Восстановление писем', 'tools')
    for label, slot in [('Восстановить копии отправленных', app.repair_sent_copies),
                        ('Исходящие задачи и сохранённые письма', app.show_outgoing)]:
        maintenance.addRow(_button(label, slot))


def _about(app, layout, version):
    from components import root
    from personal_update import REPO
    profile = 'Work' if policy else 'Personal'
    about = _panel(layout, 'О программе', f'MailPilot {version}  ·  {profile}')
    app.update_channel = QComboBox()
    app.update_channel.setAccessibleName('Канал обновлений')
    app.update_channel.addItem('Stable · стабильный', 'stable')
    app.update_channel.addItem('Beta · тестовый', 'beta')
    _row(about, 'Канал обновлений',
         'Stable получает проверенные выпуски. Beta позволяет попробовать новые функции раньше. '
         'Возврат к Stable не понижает установленную версию.', app.update_channel)
    enabled = app.settings.get('automatic_app_updates', True) is True
    app.auto_update = _Switch('Обновлять программу автоматически', 'automaticAppUpdates', enabled)
    _row(about, 'Обновлять программу автоматически',
         'Проверяем GitHub при запуске и каждые 12 часов. Скачиваем подписанное обновление '
         'и устанавливаем при полном выходе. Адрес почты и письма на GitHub не передаются.',
         app.auto_update)
    row = QHBoxLayout()
    app.update_status = _label('Загрузка обновлений не требует учётной записи GitHub.'
                               if enabled else 'Автоматическое обновление выключено.')
    row.addWidget(app.update_status, 1)
    app.update_check = QPushButton('Проверить обновления')
    app.update_check.setToolTip('Проверить и скачать новую версию. Перезапуск можно отложить.')
    app.update_apply = QPushButton('Обновить и перезапустить')
    app.update_apply.setProperty('primary', True)
    app.update_apply.hide()
    row.addWidget(app.update_check)
    row.addWidget(app.update_apply)
    about.addLayout(row)
    app.update_notes = _label('')
    app.update_notes.setTextFormat(Qt.TextFormat.PlainText)
    app.update_notes.setWordWrap(True)
    app.update_notes.hide()
    about.addWidget(app.update_notes)
    _divider(about)
    def support_project():
        url = QUrl('https://pay.cloudtips.ru/p/2e23af2f')
        if not QDesktopServices.openUrl(url):
            notice = QMessageBox(app)
            notice.setWindowTitle('Поддержать MailPilot')
            notice.setText('Браузер не открылся. Скопируйте ссылку на страницу MailPilot в CloudTips.')
            notice.setInformativeText(url.toString())
            notice.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse |
                                           Qt.TextInteractionFlag.TextSelectableByKeyboard)
            notice.exec()
    support = _button('Поддержать MailPilot', support_project)
    support.setObjectName('supportProject')
    support.setToolTip('Открыть страницу поддержки MailPilot на pay.cloudtips.ru в браузере')
    _row(about, 'MailPilot бесплатен',
         'Поддержка добровольная. Страница CloudTips откроется в браузере.', support)
    _divider(about)
    about.addWidget(_label('© 2026 Авторы MailPilot. Программу можно изменять и распространять '
                           'на условиях GNU AGPL версии 3. Программа предоставляется без гарантий. '
                           'Qt и PySide6 используются на условиях GNU LGPL версии 3.'))
    links = QHBoxLayout()
    about.addLayout(links)
    def show(relative, fallback):
        file = root() / relative
        if not file.is_file() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(file))):
            QDesktopServices.openUrl(QUrl(REPO + fallback))
    links.addWidget(_button('Исходный код', lambda: QDesktopServices.openUrl(QUrl(f'{REPO}/tree/v{version}'))))
    links.addWidget(_button('Лицензия AGPL-3.0', lambda: show('LICENSE', f'/blob/v{version}/LICENSE')))
    third_party = 'notices/THIRD_PARTY_NOTICES.md'
    links.addWidget(_button('Лицензии компонентов', lambda: show(third_party, f'/blob/v{version}/{third_party}')))
    links.addStretch()


def _account(app, layout):
    section = _panel(layout)
    row = QHBoxLayout()
    section.addLayout(row)
    row.setSpacing(12)
    badge = _label('@', 'settingsBadge')
    badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
    badge.setFixedSize(44, 44)
    row.addWidget(badge)
    details = QVBoxLayout()
    details.setSpacing(3)
    app.settings_account = _label('', 'settingsHeading')
    app.settings_account.setWordWrap(True)
    app.settings_account.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    details.addWidget(app.settings_account)
    app.mail_updated = _label('')
    details.addWidget(app.mail_updated)
    row.addLayout(details, 1)
    forget = _button('Забыть пароль', app.forget_password)
    forget.setObjectName('settingsForget')
    row.addWidget(forget)
    row.addWidget(_button('Подключение почты', app.open_mail_connection))

    app.password = QLineEdit(app)
    app.password.setEchoMode(QLineEdit.EchoMode.Password)
    app.password.hide()
    if app.settings['account'] and app.settings['remember_mail_password']:
        try:
            from connection_ui import credential_scope
            app.password.setText(app.creds.load(app.settings['account'],*credential_scope(app.settings.get('mail_profile'))))
        except (OSError, RuntimeError, ValueError):
            app.log.append('Проверьте параметры подключения и сохранённый пароль почты.')
    app.update_mail_account()


def _swatch(t):
    pixmap = QPixmap(88, 40)
    pixmap.fill(Qt.GlobalColor.transparent)
    pixmap.setDevicePixelRatio(2)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor(t.line), 1))
    for x, color in zip((9, 22, 35), (t.rail, t.brand, t.selected)):
        painter.setBrush(QColor(color))
        painter.drawEllipse(QPointF(x, 10), 8, 8)
    painter.end()
    return QIcon(pixmap)


def _appearance(app, layout):
    panel = _panel(layout, 'Цветовая тема', 'Сохраняется сразу')
    row = QHBoxLayout()
    row.setSpacing(9)
    app.theme_group = QButtonGroup(app)
    app.theme_options = {}
    for t in THEMES.values():
        option = _button(t.label, lambda checked, name=t.name: app.set_theme(name))
        option.setObjectName('themeOption')
        option.setIcon(_swatch(t))
        option.setIconSize(QSize(44, 20))
        option.setCheckable(True)
        option.setAccessibleName('Цветовая тема · ' + t.label)
        option.setMinimumHeight(44)
        app.theme_group.addButton(option)
        app.theme_options[t.name] = option
        row.addWidget(option, 1)
    app.theme_options[palette(app.settings.get('theme')).name].setChecked(True)
    panel.addLayout(row)


def _preferences(app, layout, sounds, startup_enabled):
    columns = QHBoxLayout()
    columns.setSpacing(16)
    layout.addLayout(columns)
    mail = _panel(columns, 'Обработка почты', 'После сохранения')
    system = _panel(columns, 'Запуск и уведомления', 'Применяется сразу')
    columns.setStretch(0, 1)
    columns.setStretch(1, 1)

    app.auto = _Switch('Обновлять почту каждые 5 минут', 'autoSync', app.settings['auto_sync'])
    _row(mail, 'Автообновление', 'Каждые 5 минут после первой загрузки вручную', app.auto)
    if policy:
        _divider(mail)
        name = policy.SORT_LABEL
        app.auto_sort = _Switch(name, 'profileSort', app.settings[policy.SORT_KEY])
        _row(mail, name, 'Рабочее правило имеет приоритет над дополнительными правилами. '
             'Письма с подтверждённым объектом переносятся и отмечаются прочитанными.', app.auto_sort)
        _row(mail, 'Папка для переноса', 'Папка рабочего профиля', app.fields['destination'])
    _divider(mail)
    app.fields['since'].setMaximumWidth(142)
    _row(mail, 'Письма с даты', '', app.fields['since'])

    app.windows_startup = _Switch('Запускать MailPilot при входе в Windows', 'windowsStartup', False)
    try:
        app.windows_startup.setChecked(startup_enabled())
    except OSError as error:
        app.windows_startup.setEnabled(False)
        app.windows_startup.setToolTip(str(error))
    app.windows_startup.toggled.connect(app.change_windows_startup)
    _row(system, 'Автозапуск', 'Открывать MailPilot при входе в Windows', app.windows_startup)
    _divider(system)
    app.notify_new_mail = _Switch('Уведомления о новых письмах', 'newMailNotifications', app.settings['notify_new_mail'])
    app.notify_new_mail.toggled.connect(app.change_mail_notifications)
    _row(system, 'Новые письма', 'Показывать всплывающие карточки писем', app.notify_new_mail)
    _divider(system)
    app.mail_notification_sound = QComboBox()
    app.mail_notification_sound.setObjectName('mailNotificationSound')
    app.mail_notification_sound.setAccessibleName('Звук уведомления о новых письмах')
    for label, sound in sounds:
        app.mail_notification_sound.addItem(label, sound)
    selected_sound = app.mail_notification_sound.findData(app.settings['mail_notification_sound'])
    if selected_sound < 0:
        selected_sound = 0
        app.settings['mail_notification_sound'] = sounds[0][1]
    app.mail_notification_sound.setCurrentIndex(selected_sound)
    app.preview_notification_sound = _button('Прослушать', app.preview_mail_notification_sound)
    app.preview_notification_sound.setObjectName('previewMailNotificationSound')
    app.preview_notification_sound.setEnabled(app.mail_notification_sound.currentData() != 'silent')
    app.mail_notification_sound.currentIndexChanged.connect(app.change_mail_notification_sound)
    sound = QHBoxLayout()
    sound.addWidget(_label('Звук', 'settingsName'), 1)
    sound.addWidget(app.mail_notification_sound)
    sound.addWidget(app.preview_notification_sound)
    system.addLayout(sound, 1)


def _bind_form(app, header):
    """Track only controls applied by Save. Notification and Windows controls save immediately."""
    pending = _label('Есть несохранённые изменения', 'settingsPending')
    header.addWidget(pending)
    saved = {k: app.settings[k] for k in app.fields}

    def changed():
        dirty = (any(field.text().strip() != app.settings[k] for k, field in app.fields.items())
                 or app.settings['auto_sync'] != app.auto.isChecked()
                 or (policy is not None and app.settings[policy.SORT_KEY] != app.auto_sort.isChecked())
                 or app.settings['analysis_mode'] != app.analysis_mode.currentData())
        pending.setVisible(dirty)
        reset.setVisible(dirty)
        save.setEnabled(dirty)

    def refresh_fields(reset_all=False):
        app.rules_panel.refresh()
        # A background mail refresh must not overwrite edits in progress.
        for key, field in app.fields.items():
            if reset_all or field.text() == saved[key]:
                field.setText(str(app.settings[key]))
            saved[key] = app.settings[key]
        if reset_all:
            app.auto.setChecked(app.settings['auto_sync'])
            if policy:
                app.auto_sort.setChecked(app.settings[policy.SORT_KEY])
            app.analysis_mode.setCurrentIndex(app.analysis_mode.findData(app.settings['analysis_mode']))
        changed()

    def commit():
        if app.worker:
            app.note('Дождитесь обновления почты, затем сохраните настройки.')
        elif app.save_settings():
            refresh_fields(True)
            app.refresh()

    reset = _button('Отменить', lambda: refresh_fields(True))
    reset.setObjectName('resetPreferences')
    save = _button('Сохранить настройки', commit)
    save.setObjectName('savePreferences')
    save.setProperty('primary', True)
    header.addWidget(reset)
    header.addWidget(save)
    for key, field in app.fields.items():
        (field.dateChanged if key == 'since' else field.textChanged).connect(changed)
    app.auto.toggled.connect(changed)
    if policy:
        app.auto_sort.toggled.connect(changed)
    app.analysis_mode.currentIndexChanged.connect(changed)
    app.refresh_settings_fields = refresh_fields
    app.settings_dirty = save.isEnabled
    changed()


def build_settings(app, sounds, startup_enabled, version):
    page = QWidget()
    page.setObjectName('settingsPage')
    page_layout = QVBoxLayout(page)
    page_layout.setContentsMargins(16, 16, 16, 12)
    page_layout.setSpacing(16)
    header = QHBoxLayout()
    header.addWidget(_label('Настройки', 'settingsTitle'), 1)
    page_layout.addLayout(header)
    scroll = QScrollArea()
    scroll.setObjectName('settingsScroll')
    scroll.setWidgetResizable(True)
    page_layout.addWidget(scroll)
    body = QWidget()
    body.setObjectName('settingsBody')
    layout = QVBoxLayout(body)
    layout.setContentsMargins(0, 0, 4, 4)
    layout.setSpacing(16)
    app.fields = {}
    if policy:
        app.fields['destination'] = QLineEdit(str(app.settings['destination']))
    for key in ('since', 'inbox', 'sent', 'tesseract', 'tessdata', 'llama_cli', 'model'):
        field = DateField if key == 'since' else QLineEdit
        app.fields[key] = field(str(app.settings[key]))
    app.analysis_mode = QComboBox()
    app.analysis_mode.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    app.analysis_mode.setMinimumContentsLength(12)
    app.analysis_mode.addItem('Быстрый · распознавание текста, ИИ по запросу', 'fast')
    app.analysis_mode.addItem('Полный · ИИ обрабатывает каждое письмо', 'full')
    app.analysis_mode.setCurrentIndex(0 if app.settings.get('analysis_mode') == 'fast' else 1)
    _account(app, layout)
    from rules_ui import RulesPanel
    app.rules_panel = RulesPanel(app)
    _panel(layout).addWidget(app.rules_panel)
    tasks = _panel(layout)
    row = QHBoxLayout()
    tasks.addLayout(row)
    info = QVBoxLayout()
    info.addWidget(_label('Синхронизация задач', 'settingsHeading'))
    app.task_sync_status = _label('Подключите телефон для обмена стикерами через Mail.ru')
    app.task_sync_status.setWordWrap(True)
    info.addWidget(app.task_sync_status)
    row.addLayout(info, 1)
    app.task_sync_now = _button('Синхронизировать', lambda:app.task_link.request(0))
    app.task_sync_now.setObjectName('taskSyncNow')
    row.addWidget(app.task_sync_now)
    app.task_pair = _button('Подключить телефон', lambda:app.task_link.manage())
    app.task_pair.setObjectName('pairPhone')
    row.addWidget(app.task_pair)
    _appearance(app, layout)
    _preferences(app, layout, sounds, startup_enabled)
    _about(app, layout, version)
    def show_update_details():
        app.open_section(7)
        QTimer.singleShot(0, scroll, lambda: scroll.ensureWidgetVisible(app.update_status, 0, 100))
    app.show_update_details = show_update_details
    layout.addWidget(_label('Реестр хранится на этом компьютере. Оригиналы писем и вложения остаются в вашем ящике.'))
    layout.addWidget(_label('Дополнительно', 'settingsHeading'))
    _advanced(app, scroll, layout)
    layout.addWidget(_label(f'MailPilot {version}   ·   Календарь РФ 2025–2027   ·   День получения считается первым рабочим днём.'))
    layout.addStretch()
    _bind_form(app, header)
    scroll.setWidget(body)
    app.pages.addWidget(page)
