"""MailPilot desktop, Qt Widgets. No browser and no web UI."""
import json, os, sqlite3, sys, time, threading, tempfile, traceback
from pathlib import Path
from dataclasses import asdict
from datetime import datetime, date, timedelta
from html import escape
from qt_runtime import configure_qt
configure_qt()
from PySide6.QtCore import Qt, QThread, Signal, QTimer, QDate, QUrl, QItemSelectionModel, QSize, QAbstractTableModel, QModelIndex
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QHBoxLayout,QVBoxLayout,QGridLayout,QLabel,QPushButton,
 QLineEdit,QListWidget,QListWidgetItem,QStackedWidget,QSplitter,QTextBrowser,QTabWidget,QComboBox,
 QProgressBar,QTableWidget,QTableWidgetItem,QHeaderView,QFileDialog,QMessageBox,QFormLayout,QCheckBox,
 QDateEdit,QScrollArea,QDialog,QDialogButtonBox,QPlainTextEdit,QInputDialog,QMenu,QSizePolicy,QButtonGroup,
 QTableView,QSystemTrayIcon)
from core import Extractor,analyze,Record,message_identity,current_body,MSK,AnalysisCancelled
from state import ORIGINAL_KEYS, WORKFLOW_KEYS, State
from mailbox import Mailbox,FolderUnavailable
from components import discover,root
from credentials import Credentials
from connection_ui import MailConnectionDialog, connect_mail, credential_scope, validate_address, profile
from mail_providers import normalize, password_for, PROVIDERS, sent_folder
from analysis_cache import AnalysisCache
from client_ui import DateField,MailListDelegate,Composer
from initial_mail import InitialMailDialog, background_start, completed as mail_loaded, source_key
from mail_client import matches,compose,deliver,repair_sent,release_sent_spools,ensure_client_tables,read_flags,set_flag,DeliveryPartial,DeliveryUncertain,remember_recipients
from deadlines import review_due,status as due_status
from presentation import deadline_view,mail_timestamp,message_html,query_match,safe_url
from brand import app_icon
from navigation_ui import CompactRail, FolderDrawer, PageStack
from day_dashboard import DayDashboard
from themes import palette, load_theme, DEFAULT_THEME, DARK_THEME
from PySide6.QtGui import QKeySequence, QShortcut
from workspace_ui import DayView, ElidedLabel, avatar_colors, initials
from design_ui import ui_icon,folder_label,folder_icon,desktop_style
from reader_ui import source_html,overview_html,reader_header,reader_badge_colors,details_html,list_preview
from folder_ui import FolderList,FolderDelegate,COUNT_ROLE
from task_model import tasks_from_records,STATES,STATE_LABELS
from tasks_ui import TasksPage
import personal_tasks
from mail_client import internal_folder
from task_link import TaskLink
from flow_ui import ActionFlow, ReadingActions
from task_board import event_status
from online_mail import request_original,original_from_server,original_text
from registry_export import registry_value, write_registry_csv
from registry_page import TABLE_COLUMNS, visible_set, correspondent, register_stamp
from original_mail import forwarded_by, original_author, sender_source
from mail_filters import MailRefinements
from workdesk import CHECK, INVITATIONS, READ, REVIEW, WORK, WORK_CATEGORIES, work_category
from project_picker import populate_projects, project_name, configure_entry
from windows_startup import is_startup_enabled, set_startup_enabled
from update_ui import UpdateController, relaunch
from mail_notifications import new_incoming_since, received_since
import mail_rules
import profile_runtime
from profile_runtime import policy as office

VERSION=json.loads(Path(__file__).with_name('version.json').read_text())['version']
DATA=profile_runtime.data_dir()
PRODUCT='MailPilot Work' if office else 'MailPilot Personal'
DEFAULTS={'account':'','remember_mail_password':True,'since':datetime.now(MSK).date().isoformat(),'inbox':'INBOX','sent':'Sent','tesseract':'','tessdata':'','llama_cli':'','model':'','theme':DEFAULT_THEME,'auto_sync':True,'analysis_mode':'fast','notify_new_mail':True,'mail_notification_sound':'soft','sync_all_folders':False,'storage_mode':'online','workdesk_version':1}
MAIL_NOTIFICATION_SOUNDS=(('Мягкий','soft'),('Короткий','short'),('Колокольчик','bell'),
                          ('Системный','system'),('Без звука','silent'))
WORK_FOLDER_SETTINGS=('inbox','sent')
if office:
    DEFAULTS.update(office.DEFAULTS)
    WORK_FOLDER_SETTINGS += ('destination',)
FILTERS=['Все','С объектом','Без объекта','С вложениями',CHECK,'Исходящие','Важные','Непрочитанные',WORK,READ,REVIEW,INVITATIONS,'Входящие']
FILTER_LABELS=dict(zip(FILTERS, ('Все письма','С объектом','Без объекта','С вложениями','Уточнить','Отправленные','Важные','Непрочитанные',WORK,READ,REVIEW,INVITATIONS,'Входящие')))
if office:
    FILTERS.extend(office.FILTERS)
    FILTER_LABELS.update(office.FILTERS)
WORK_FILTER_HINTS={
    WORK:'Активные проверки РД, актуальные приглашения и непрочитанные письма.',
    INVITATIONS:'Сегодняшние, предстоящие и ещё не обработанные приглашения без даты.',
    CHECK:'Только новые входящие с неясным объектом или предупреждением при разборе.',
}
Cancelled=AnalysisCancelled

class Worker(QThread):
    progress=Signal(str);letter=Signal(str,int,int);record_ready=Signal(object);finished_job=Signal(str,str)
    def __init__(self,fn,password=''):
        super().__init__();self.fn=fn;self.password=password;self.cancel=False;self.paused=False
    def checkpoint(self):
        while self.paused and not self.cancel:time.sleep(.1)
        if self.cancel:raise Cancelled()
    def run(self):
        try:self.fn(self);self.finished_job.emit('done',getattr(self,'result_message','Готово'))
        except Cancelled:self.finished_job.emit('done','Остановлено. Обработанные письма сохранены.')
        except Exception as e:
            text=str(e).replace(self.password,'[скрыто]') if self.password else str(e)
            self.finished_job.emit('error',text[:1200])

def button(text,fn,primary=False):
    b=QPushButton(text);b.clicked.connect(fn)
    if primary:b.setProperty('primary',True)
    return b

def title(text,size=20):
    l=QLabel(text);l.setFont(QFont('Segoe UI',size,QFont.Weight.DemiBold));l.setStyleSheet(f'font-size:{size}px;font-weight:600;');return l

class RegistryModel(QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(TABLE_COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole and 0<=section<len(TABLE_COLUMNS):
            name, caption, _ = TABLE_COLUMNS[section]
            if name == 'subject' and getattr(self.parent(),'compact',False):
                return 'О чём письмо'
            return caption
        return super().headerData(section, orientation, role)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or role not in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return None
        record = self.rows[index.row()]
        field = TABLE_COLUMNS[index.column()][0]
        if field in ('review_sets','revision'):
            if role == Qt.ItemDataRole.ToolTipRole:
                return registry_value(record, 'review_sets')
            table = self.parent()
            code, revision = table.current_set(record) if hasattr(table, 'current_set') else visible_set(record)
            return code if field == 'review_sets' else revision
        if field in ('date','time'):
            value = record.get('date') or ''
            if role == Qt.ItemDataRole.ToolTipRole:
                return mail_timestamp(value) or value
            day, clock = register_stamp(value)
            return clock if field == 'time' else day
        if field == 'organization':
            return correspondent(record)
        value = registry_value(record, field)
        return str(value)

    def set_rows(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

class App(QMainWindow, office.Workspace if office else object):
    shutdown_finished = Signal()

    def __init__(self,defer_startup=False):
        super().__init__();DATA.mkdir(parents=True,exist_ok=True);self.config=DATA/'settings.json';self.settings=DEFAULTS.copy()
        if self.config.exists():
            try:
                saved_settings = json.loads(self.config.read_text(encoding='utf-8'))
                self.settings.update(saved_settings)
                # An existing explicit sorting choice is kept. New accounts are read-only by default for sorting.
            except Exception:
                if office:
                    raise
        self.settings=discover(self.settings)
        load_theme(self.settings)
        self.store=None;self.creds=Credentials(DATA);self.analysis_cache=None;self.startup_failed=False;self.startup_loading=defer_startup;self.startup_start=time.perf_counter()
        self.triage_since='';self.triage_done_ids=set();self.triage_inbox_ids=set()
        if not defer_startup:self.prepare_data()
        self.worker=None;self.log=[];self.started=0;self.selection=None;self.filter=WORK;self.records={};self.closing=False;self.selected_folder=None;self.folder_ids={};self.settings_lock=threading.RLock()
        self.tray_icon=None
        self.personal_tasks = {}
        if office:
            office.init_workspace(self)
        self.registry_index = {}
        self.local_seen=set()
        self.new_incoming_ids=set()
        self.mail_notification_popup=None
        self.pending_mail_notifications=set()
        self.export_worker=None
        self._open_read_target=None;self._keep_read_context=None;self.open_read_timer=QTimer(self);self.open_read_timer.setSingleShot(True);self.open_read_timer.timeout.connect(self.flush_open_read)
        self.setWindowIcon(app_icon());self.setWindowTitle(PRODUCT+' '+VERSION+' — почта');self.resize(1440,900);self.setMinimumSize(1080,710)
        outer=QWidget();self.setCentralWidget(outer);layout=QVBoxLayout(outer);layout.setContentsMargins(0,0,0,0);layout.setSpacing(0)
        body=QWidget();row=QHBoxLayout(body);row.setContentsMargins(0,0,0,0);row.setSpacing(0);layout.addWidget(body,1)
        self.build_sidebar(row)
        content = QWidget()
        content.setObjectName('workspace')
        col = QVBoxLayout(content)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        self.build_header()
        col.addWidget(self.header)
        self.build_mail_controls(col)

        self.pages=PageStack();col.addWidget(self.pages,1);row.addWidget(content,1)
        self.build_mail();self.build_registry();self.build_settings();self.tasks_page=TasksPage(self);self.pages.addWidget(self.tasks_page)
        self.tasks_page.layout().setContentsMargins(15, 13, 15, 10)
        self.dashboard = DayDashboard(self)
        self.pages.addWidget(self.dashboard)
        self.pages.currentChanged.connect(self.section_changed)
        self.workspace_scope=None
        bottom=QWidget();bottom.setObjectName('bottom');bl=QHBoxLayout(bottom);bl.setContentsMargins(18,5,16,5)
        self.stage=QLabel('Готово к работе');self.stage.setMinimumWidth(160);self.stage.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred);bl.addWidget(self.stage,1);bl.addWidget(self.sync_state)
        self.elapsed=QLabel('00:00');bl.addWidget(self.elapsed);self.progress=QProgressBar();self.progress.setMaximumWidth(200);self.progress.setMaximumHeight(9);self.progress.setTextVisible(False);bl.addWidget(self.progress)
        self.letter_label=QLabel('');bl.addWidget(self.letter_label)
        self.pause=button('Пауза',self.pause_job);self.stop=button('Стоп',self.stop_job);self.pause.setEnabled(False);self.stop.setEnabled(False);bl.addWidget(self.pause);bl.addWidget(self.stop)
        log_button=button('Журнал',self.show_log)
        self.nav_icons[log_button]='log'
        bl.addWidget(log_button)
        col.addWidget(bottom)
        self.busy_status = [self.elapsed,self.progress,self.letter_label,self.pause,self.stop]
        self.set_busy_status(False)
        self.shortcuts = []
        for keys, handler in [('Ctrl+0',lambda:self.open_section(9)), ('Ctrl+4',lambda:self.open_section(7)),
                              ('Ctrl+K', self.focus_search), ('Ctrl+1',lambda:self.open_section(0)),
                              ('Ctrl+2',lambda:self.open_section(8)),('Ctrl+3',lambda:self.open_section(6)),
                              ('Ctrl+N',self.compose_button.click),('F5',self.sync_button.click)]:
            shortcut = QShortcut(QKeySequence(keys),self)
            shortcut.activated.connect(handler)
            self.shortcuts.append(shortcut)
        self._initial_mail_view = True
        self.timer=QTimer(self);self.timer.timeout.connect(self.tick);self.timer.start(200)
        self.live_pending={};self.live_timer=QTimer(self);self.live_timer.timeout.connect(self.flush_live);self.live_timer.start(700)
        self.sync_timer=QTimer(self);self.sync_timer.timeout.connect(self.auto_sync);self.sync_timer.start(300000)
        self.task_link=TaskLink(self, Mailbox)
        self.updates=UpdateController(self, DATA, VERSION)
        if QApplication.platformName()=='windows' or QSystemTrayIcon.isSystemTrayAvailable():
            self.init_tray()
        self.theme();self.nav.setCurrentRow(0);self.refresh()
        if os.name=='nt' and os.environ.get('MAILPILOT_LAUNCH_TICK'):
            clock=__import__('ctypes').windll.kernel32.GetTickCount64;clock.restype=__import__('ctypes').c_ulonglong
            elapsed=(clock()-int(os.environ['MAILPILOT_LAUNCH_TICK']))/1000
            self.note(f'Запуск EXE до создания окна: {elapsed:.3f} с')
        err=root()/'update-error.txt'
        if err.exists():self.note(err.read_text());err.unlink()
        if defer_startup:
            self.note('Запуск: подготавливаю базу писем…')
            QTimer.singleShot(0,self.start_data_job)
        else:self.settings['data_version']=VERSION;self.write_settings()

    def set_busy_status(self, busy):
        for widget in self.busy_status:
            widget.setVisible(busy)

    def focus_search(self):
        if self.pages.currentIndex() == 2:
            self.open_section(0)
        self.search.setFocus()
        self.search.selectAll()

    def section_changed(self, index):
        self.drawer.hide()
        self.mail_controls.setVisible(index == 0)
        hint = ['Поиск по теме, исходящему номеру, шифру или подрядчику',
                'Поиск по реестру, номеру письма или комплекту РД',
                'Поиск по почте', 'Поиск по задачам, объекту или дате встречи',
                'Поиск по всей почте, шифру или номеру'][index]
        self.search.setPlaceholderText(hint)
        self.search.setAccessibleName(hint)
        if index == 2:
            self.search.hide()
            self.settings_caption.show()
        else:
            self.settings_caption.hide()
            self.search.show()

    def build_sidebar(self, row):
        self.sending_dialog = None
        self.nav_icons = {}
        self.rail = CompactRail(self)
        row.addWidget(self.rail)
        self.rail_group = self.rail.group
        self.rail_buttons = self.rail.buttons
        self.task_count = self.rail.task_count
        self.theme_button = self.rail.theme_button
        self.drawer = FolderDrawer(row.parentWidget(), self.rail)
        self.sidebar = sidebar = self.drawer.panel
        nav = QVBoxLayout(sidebar)
        nav.setContentsMargins(12, 14, 12, 16)
        nav.setSpacing(4)
        self.nav = QListWidget(sidebar)
        for name in ('Все письма', 'С объектом', 'Без объекта', 'Требует проверки',
                     'Исходящие', 'Важные', 'Реестр', 'Настройки', 'Задачи', 'Обзор дня'):
            self.nav.addItem(name)
        self.nav.currentRowChanged.connect(self.navigate)
        self.nav.hide()
        folders = QHBoxLayout()
        folders.setContentsMargins(9,0,3,0)
        section = QLabel('ПОЧТОВЫЕ ПАПКИ')
        section.setObjectName('sectionLabel')
        folders.addWidget(section,1)
        add_folder = button('', self.new_folder)
        add_folder.setObjectName('folderAdd')
        add_folder.setFixedSize(26,26)
        add_folder.setAccessibleName('Новая папка')
        add_folder.setToolTip('Новая папка')
        self.nav_icons[add_folder] = 'plus'
        folders.addWidget(add_folder)
        close = button('×',self.drawer.hide)
        close.setFixedSize(26,26)
        close.setAccessibleName('Закрыть папки')
        close.setObjectName('folderAdd')
        folders.addWidget(close)
        nav.addLayout(folders)
        self.folder_list = FolderList()
        self.folder_list.setItemDelegate(FolderDelegate(self.folder_list))
        self.folder_list.setObjectName('serverFolders')
        self.folder_list.setIconSize(QSize(17, 17))
        self.folder_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.folder_list.currentItemChanged.connect(self.select_folder)
        self.folder_list.unreadClicked.connect(self.select_unread_folder)
        self.folder_list.itemClicked.connect(
            lambda item: self.select_folder(item, None) if self.filter == 'Непрочитанные' else None
        )
        for signal in (self.folder_list.itemClicked, self.folder_list.itemActivated,
                       self.folder_list.unreadClicked):
            signal.connect(self.drawer.hide)
        nav.addWidget(self.folder_list, 1)
        drafts = button('Черновики на ПК', self.open_drafts)
        drafts.clicked.connect(self.drawer.hide)
        drafts.setObjectName('sideSmall')
        drafts.setToolTip('Локальные черновики MailPilot')
        self.nav_icons[drafts] = 'file'
        nav.addWidget(drafts)
        nav.addSpacing(6)
        separator = QWidget()
        separator.setObjectName('railLine')
        separator.setFixedHeight(1)
        nav.addWidget(separator)
        nav.addSpacing(6)
        self.account_label = ElidedLabel()
        self.account_label.setObjectName('accountLabel')
        self.account_label.setMinimumHeight(20)
        nav.addWidget(self.account_label)
        self.mail_connection_button = button('', self.open_mail_connection)
        self.mail_connection_button.setObjectName('mailConnectionButton')
        nav.addWidget(self.mail_connection_button)

    def toggle_folders(self):
        self.drawer.toggle()

    def open_calendar(self):
        self.tasks_page.reset_filters()
        self.tasks_page.mode.setCurrentIndex(1)
        self.open_section(8)

    def show_all_mail(self, unread=False):
        self.open_day()
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.reset_quick_filters()
        self.quick_filters['new'].setChecked(unread)
        self.update_quick_icons()
        self.show_project_filter(FILTERS.index('Входящие'))

    def search_from_dashboard(self, text):
        if self.pages.currentWidget() is self.dashboard and text:
            self.open_day()
            self.reset_quick_filters()
            self.show_project_filter(FILTERS.index('Входящие'))
            self.search.setFocus()

    def build_header(self):
        self.header = QWidget()
        self.header.setObjectName('workspaceHeader')
        top = QHBoxLayout(self.header)
        top.setContentsMargins(20, 12, 16, 12)
        top.setSpacing(8)
        name = QLabel('MailPilot')
        name.setObjectName('headerBrand')
        top.addWidget(name)
        top.addSpacing(15)
        self.settings_caption = QLabel('Версия ' + VERSION)
        self.settings_caption.setObjectName('messageSender')
        self.settings_caption.hide()
        top.addWidget(self.settings_caption,1)
        self.search = QLineEdit()
        self.search.setObjectName('globalSearch')
        self.search.setAccessibleName('Поиск писем и комплектов')
        self.search.setPlaceholderText('Поиск по теме, исходящему номеру, шифру или подрядчику')
        self.search.setClearButtonEnabled(True)
        self.search_icon = self.search.addAction(ui_icon('search'), QLineEdit.ActionPosition.LeadingPosition)
        self.search.textEdited.connect(self.search_from_dashboard)
        self.search.textChanged.connect(self.render_current_view)
        top.addWidget(self.search, 1)
        hint = QLabel('Ctrl + K',self.search)
        hint.setObjectName('searchHint')
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setFixedSize(55,23)
        hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        search_layout = QHBoxLayout(self.search)
        search_layout.setContentsMargins(0,0,10,0)
        search_layout.addStretch()
        search_layout.addWidget(hint)
        self.search.setTextMargins(3,0,65,0)
        def search_hint(text):
            hint.setVisible(not text)
            self.search.setTextMargins(3,0,0 if text else 65,0)
        self.search_hint = search_hint
        self.search.textChanged.connect(search_hint)
        self.update_badge = button('Обновление готово', lambda: self.show_update_details())
        self.update_badge.setToolTip('Открыть настройки для установки обновления')
        self.update_badge.hide()
        top.addWidget(self.update_badge)
        self.connection_status = button('Mail.ru',self.open_mail_connection)
        self.connection_status.setObjectName('smallToolbarButton')
        self.connection_status.setIconSize(QSize(12,12))
        top.addWidget(self.connection_status)
        self.sync_button = button('', self.manual_sync)
        self.sync_button.setObjectName('syncMail')
        self.sync_button.setAccessibleName('Обновить почту')
        self.sync_button.setToolTip('Обновить почту  ·  F5')
        self.sync_button.setFixedSize(36,36)
        self.nav_icons[self.sync_button] = 'refresh'
        top.addWidget(self.sync_button)
        self.bell = button('', lambda: self.show_all_mail(True))
        self.bell.setObjectName('smallToolbarButton')
        self.bell.setAccessibleName('Непрочитанные входящие')
        self.bell.setFixedSize(36,36)
        self.bell.setIconSize(QSize(20,20))
        self.nav_icons[self.bell] = 'bell'
        self.bell_dot = QLabel(self.bell)
        self.bell_dot.setObjectName('unreadIndicator')
        self.bell_dot.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.bell_dot.setGeometry(22,4,10,10)
        self.bell_dot.hide()
        top.addWidget(self.bell)
        tools_button = QPushButton()
        tools_button.setObjectName('smallToolbarButton')
        tools_button.setToolTip('Инструменты')
        tools_button.setAccessibleName('Инструменты')
        self.nav_icons[tools_button] = 'tools'
        tools_menu = QMenu(tools_button)
        for text, action in (
            ('Импорт .eml', self.import_files),
            ('Повторный анализ писем', self.reanalyze),
            ('Разобрать вложения выбранного письма', self.analyze_selected_attachments),
            ('Экспорт в Excel', self.export),
        ):
            tools_menu.addAction(text, action)
        tools_menu.addSeparator()
        tools_menu.addAction('Выйти из MailPilot', self.exit_from_tray)
        tools_button.setMenu(tools_menu)
        tools_button.setFixedSize(44,35)
        tools_button.setStyleSheet('QPushButton#smallToolbarButton {padding-right:16px;}')
        top.addWidget(tools_button)
        self.compose_button = button(' Новое письмо', lambda: self.compose_dialog('new'), True)
        self.compose_button.setAccessibleName('Новое письмо')
        self.compose_button.setToolTip('Новое письмо  ·  Ctrl+N')
        self.compose_button.setObjectName('composeMail')
        self.compose_button.setIconSize(QSize(18,18))
        self.compose_button.setFixedHeight(38)
        self.nav_icons[self.compose_button] = 'plus'
        top.addWidget(self.compose_button)
        self.actions = [self.compose_button, tools_button, self.mail_connection_button,
                        self.rail.account, self.connection_status]

    def build_mail_controls(self, layout):
        self.heading = ElidedLabel('Рабочая почта')
        self.heading.setMinimumHeight(36)
        self.heading.setStyleSheet('font-size:23px;font-weight:650;')
        self.filter_combo = QComboBox()
        self.filter_combo.setAccessibleName('Фильтр писем')
        self.filter_combo.setFixedWidth(145)
        self.filter_combo.setPlaceholderText('Ещё разделы')
        self.filter_combo.addItems(list(FILTER_LABELS.values()))
        self.filter_combo.currentIndexChanged.connect(self.choose_filter)
        self.selection_count = QLabel()
        self.selection_count.setObjectName('selectionCount')
        self.selection_count.hide()
        self.sync_state = QLabel('Нет связи')

        self.mail_controls = QWidget()
        self.mail_controls.setObjectName('mailTools')
        period = QHBoxLayout(self.mail_controls)
        period.setContentsMargins(20, 13, 18, 5)
        period.addWidget(self.heading, 1)
        period.setSpacing(7)
        since_label = QLabel('Письма с')
        since_label.setObjectName('mutedLabel')
        period.addWidget(since_label)
        self.period_date = DateField(self.settings['since'])
        period.addWidget(self.period_date)
        self.period_date.setFixedWidth(120)
        self.period_date.setAccessibleName('Письма с даты')
        apply_button = button('',self.apply_period)
        apply_button.setObjectName('periodApply')
        apply_button.setToolTip('Применить период и обновить почту')
        apply_button.setAccessibleName('Применить период')
        self.nav_icons[apply_button] = 'check'
        period.addWidget(apply_button)
        self.actions.append(apply_button)
        period.addSpacing(7)
        self.urgent_button = button('Сроки', self.show_due_filter)
        period.addWidget(self.urgent_button)
        self.nav_icons[self.urgent_button] = 'clock'
        sort_button = QPushButton('Разложить по папкам')
        sort_button.setObjectName('sortMail')
        self.nav_icons[sort_button] = 'folder'
        sort_menu = QMenu(sort_button)
        sort_menu.addAction('По названиям объектов — просмотр списка', lambda: self.sort_dialog(False))
        sort_menu.addAction('По запросу — выбрать папку', lambda: self.sort_dialog(True))
        sort_button.setMenu(sort_menu)
        period.addWidget(sort_button)
        self.actions.append(sort_button)
        layout.addWidget(self.mail_controls)

    def init_tray(self):
        self.tray_icon=QSystemTrayIcon(self.windowIcon(),self)
        self.tray_icon.setToolTip(PRODUCT)
        menu=QMenu(self)
        menu.addAction('Открыть '+PRODUCT,self.restore_main_window)
        menu.addAction('Выйти из '+PRODUCT,self.exit_from_tray)
        self.tray_icon.setContextMenu(menu)
        self.tray_icon.activated.connect(self.on_tray_activated)
        self.tray_icon.show()

    def on_tray_activated(self,reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,QSystemTrayIcon.ActivationReason.DoubleClick):
            self.restore_main_window()

    def restore_main_window(self):
        if self.closing:
            return
        if self.isMinimized():
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def exit_from_tray(self):
        dialog=QApplication.activeModalWidget()
        if dialog is not None and dialog is not self and not dialog.close():
            return
        self.closing=True
        self.close()

    def prepare_data(self,progress=lambda text:None):
        database=DATA/'letters.sqlite3'
        if office and not database.is_file():
            raise RuntimeError('Рабочий реестр не найден. Создание пустой базы отменено.')
        if database.exists() and self.settings.get('data_version')!=VERSION:
            from storage_maintenance import backup_database
            backup_database(database,DATA/'backups',progress)
        self.store=State(database,progress=progress)
        self.store.online=True
        if office:
            office.init_database(self.store.db)
        self.triage_since=self.store.meta('triage_since')
        if not self.triage_since:
            self.triage_since=datetime.now(MSK).replace(microsecond=0).isoformat()
            self.store.set_meta('triage_since',self.triage_since)
        if self.store.online and not self.store.meta('deduplicated_attachment_text'):
            progress('Подготавливаю компактное хранение текста вложений')
            self.store.compact_online_text()
            self.store.set_meta('deduplicated_attachment_text','1')
        self.analysis_cache=AnalysisCache(DATA/'analysis-cache.sqlite3',max_bytes=32*1024*1024);ensure_client_tables(self.store)
    def start_data_job(self):
        for widget in (self.nav,self.rail,self.search,self.pages):widget.setEnabled(False)
        def work(w):
            self.prepare_data(w.progress.emit)
            w.progress.emit('Запуск: загружаю реестр писем')
            self.startup_rows=self.store.all()
            if office:
                office.load_history(self,w)
        self.job(work)
        self.pause.setEnabled(False);self.stop.setEnabled(False)
    def build_mail(self):
        page = QWidget()
        page.setObjectName('mailPage')
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(16, 0, 16, 12)
        page_layout.setSpacing(0)
        header = QWidget()
        header.setObjectName('mailViewHeader')
        actions = QHBoxLayout(header)
        actions.setContentsMargins(0, 3, 0, 11)
        actions.setSpacing(3)
        self.direction_tabs={}
        for mode,caption in [('Входящие','Входящие'),('Исходящие','Отправленные')]:
            control=button(caption,lambda checked=False,m=mode:self.switch_direction(m))
            control.setObjectName('mailFilterButton')
            control.setCheckable(True)
            self.direction_tabs[mode]=control
            actions.addWidget(control)
        self.all_letters = button('Все', self.clear_mail_view)
        self.all_letters.setToolTip('Все направления · сбросить фильтры')
        self.all_letters.setCheckable(True)
        self.all_letters.setObjectName('mailFilterButton')
        actions.addWidget(self.all_letters)
        self.work_buttons = {}
        for name in (WORK, READ, REVIEW, INVITATIONS, CHECK):
            control = button(FILTER_LABELS[name], lambda checked=False, f=name: self.show_project_filter(FILTERS.index(f)))
            control.setObjectName('mailFilterButton')
            control.setCheckable(True)
            if name in WORK_FILTER_HINTS:
                control.setToolTip(WORK_FILTER_HINTS[name])
            self.work_buttons[name] = control
            actions.addWidget(control)
        actions.addStretch()
        self.quick_filters = {}
        for icon, hint in [('new','Только непрочитанные'), ('clip','Только с вложениями'), ('sort','Сначала старые')]:
            control = QPushButton()
            control.setObjectName('mailQuickButton')
            control.setCheckable(True)
            control.setToolTip(hint)
            control.setAccessibleName(hint)
            if icon == 'new':
                control.setText('Новые')
                control.setObjectName('mailFilterButton')
                actions.insertWidget(3,control)
            else:
                control.setFixedSize(32,32)
            control.setIconSize(QSize(18,18))
            self.nav_icons[control] = icon
            self.quick_filters[icon] = control
            control.clicked.connect(self.quick_filter_changed)
        self.refine_mail=button('Фильтр',lambda:None)
        self.refine_mail.setCheckable(True)
        self.refine_mail.setObjectName('mailFilterButton')
        actions.addWidget(self.refine_mail)
        page_layout.addWidget(header)
        self.mail_conditions=MailRefinements(self,self.refine_mail)
        self.mail_conditions.indicate()
        page_layout.addWidget(self.mail_conditions)
        self.mail_controls.layout().insertWidget(1,self.filter_combo)

        split=QSplitter();split.setObjectName('mailSplit');split.setChildrenCollapsible(False);split.setHandleWidth(12)
        self.mail_split = split
        self.mail_list=QListWidget();self.mail_list.setObjectName('mailList');self.mail_list.setMinimumWidth(305);self.mail_list.setMouseTracking(True);self.mail_list.setItemDelegate(MailListDelegate(self.mail_list));self.mail_list.setUniformItemSizes(True);self.mail_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff);self.mail_list.currentItemChanged.connect(self.select_item);self.mail_list.verticalScrollBar().valueChanged.connect(self.load_on_scroll)
        self.mail_list.setAccessibleName('Список писем')
        list_area=QWidget();list_area.setObjectName('mailListArea');list_layout=QVBoxLayout(list_area);list_layout.setContentsMargins(3,5,3,5);list_layout.setSpacing(0)
        list_tools = QHBoxLayout()
        list_tools.setContentsMargins(12,2,6,6)
        list_tools.setSpacing(4)
        self.mail_count = ElidedLabel()
        self.mail_count.setStyleSheet('font-size:15px;font-weight:600;')
        self.unread_count = QLabel()
        self.unread_count.setObjectName('messageMeta')
        list_tools.addWidget(self.mail_count,1)
        list_tools.addWidget(self.unread_count)
        list_tools.addWidget(self.quick_filters['clip'])
        list_tools.addWidget(self.quick_filters['sort'])
        list_layout.addLayout(list_tools)
        self.triage_hint=QLabel(WORK_FILTER_HINTS[CHECK]);self.triage_hint.setObjectName('messageMeta')
        self.triage_hint.setContentsMargins(12, 8, 12, 8)
        self.triage_hint.setWordWrap(True);self.triage_hint.hide();list_layout.addWidget(self.triage_hint)
        list_layout.addWidget(self.selection_count)
        self.list_stack = QStackedWidget()
        self.list_stack.addWidget(self.mail_list)
        self.empty_mail = QWidget()
        empty_layout = QVBoxLayout(self.empty_mail)
        empty_layout.setContentsMargins(16,16,16,16)
        empty_layout.setSpacing(10)
        empty_layout.addStretch()
        self.empty_icon = QLabel()
        self.empty_head = title('',17)
        self.empty_hint = QLabel()
        self.empty_hint.setObjectName('mutedLabel')
        self.empty_hint.setWordWrap(True)
        for label in (self.empty_icon,self.empty_head,self.empty_hint):
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty_layout.addWidget(label)
        self.empty_button = button('', self.clear_mail_view)
        empty_layout.addWidget(self.empty_button,0,Qt.AlignmentFlag.AlignCenter)
        empty_layout.addStretch()
        self.list_stack.addWidget(self.empty_mail)
        list_layout.addWidget(self.list_stack,1)
        split.addWidget(list_area)
        self.mail_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection);self.mail_list.setToolTip('Shift — диапазон писем; Ctrl — отдельные письма; Ctrl+A — все показанные письма');self.mail_list.itemSelectionChanged.connect(self.update_selection_count)
        self.mail_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu);self.mail_list.customContextMenuRequested.connect(self.mail_context_menu)
        self.reader_stack = PageStack()
        self.day_view = DayView(self)
        self.reader_stack.addWidget(self.day_view)
        card=QWidget();card.setObjectName('readerCard')
        self.reader_stack.addWidget(card)
        v=QVBoxLayout(card);v.setContentsMargins(20,16,19,12);v.setSpacing(10)
        self.reader_badges = QWidget(card)
        badges = QHBoxLayout(self.reader_badges)
        badges.setContentsMargins(0, 0, 0, 0)
        badges.setSpacing(6)
        self.reader_project = QLabel()
        self.reader_kind = QLabel()
        for label in (self.reader_project, self.reader_kind):
            label.setObjectName('readerBadge')
            label.setTextFormat(Qt.TextFormat.PlainText)
            badges.addWidget(label)
        badges.addStretch()
        self.day_button = button('',self.open_day)
        self.day_button.setAccessibleName('Закрыть письмо')
        self.day_button.setToolTip('Закрыть письмо')
        self.day_button.setFixedSize(28,28)
        self.day_button.setObjectName('smallToolbarButton')
        self.nav_icons[self.day_button] = 'close'
        badges.addWidget(self.day_button)
        self.reader_badges.hide()
        v.addWidget(self.reader_badges)

        self.subject=title('Выберите письмо',21);self.subject.setTextFormat(Qt.TextFormat.PlainText);self.subject.setWordWrap(True);v.addWidget(self.subject)
        self.reader_metadata = QWidget(card)
        metadata = QGridLayout(self.reader_metadata)
        metadata.setContentsMargins(0, 0, 0, 0)
        metadata.setVerticalSpacing(2)
        metadata.setHorizontalSpacing(9)
        metadata.setColumnStretch(1,1)
        self.sender_picture = QLabel()
        self.sender_picture.setFixedSize(34,34)
        self.sender_picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        metadata.addWidget(self.sender_picture,0,0,3,1,Qt.AlignmentFlag.AlignVCenter)
        self.meta=ElidedLabel();self.meta.setObjectName('messageSender');self.meta.setTextFormat(Qt.TextFormat.PlainText)
        self.forwarded_by=ElidedLabel()
        self.forwarded_by.setObjectName('messageMeta')
        self.forwarded_by.setTextFormat(Qt.TextFormat.PlainText)
        self.recipient_line=ElidedLabel()
        self.recipient_line.setObjectName('messageMeta')
        metadata.addWidget(self.meta,0,1)
        metadata.addWidget(self.recipient_line,1,1,1,2)
        metadata.addWidget(self.forwarded_by,2,1,1,2)
        self.reader_date=QLabel();self.reader_date.setObjectName('messageDate');self.reader_date.setTextFormat(Qt.TextFormat.PlainText)
        self.reader_date.setToolTip('Дата и время письма')
        metadata.addWidget(self.reader_date,0,2,Qt.AlignmentFlag.AlignVCenter)

        self.reader_metadata.hide()
        v.addWidget(self.reader_metadata)
        self.due_banner=QLabel();self.due_banner.setWordWrap(True);self.due_banner.hide();v.addWidget(self.due_banner)
        self.message_toolbar=ReadingActions();self.message_toolbar.setObjectName('messageToolbar');flow=ActionFlow(self.message_toolbar);self.message_buttons={}
        for key,label,icon,tip,fn in [('reply','Ответить','reply','Ответить отправителю',lambda:self.compose_dialog('reply')),('all','Ответить всем','replyall','Ответить всем участникам',lambda:self.compose_dialog('all')),('forward','Переслать','send','Переслать письмо с оформлением и вложениями',lambda:self.compose_dialog('forward')),('move','В папку','folder','Переместить выделенные письма',lambda:self.move_to_folder(self.selected_mail_records() or [self.selected()])),('task','Задача','tasks','Создать задачу из письма',self.create_selected_task),('read','Прочитано','mail','Изменить отметку прочтения',self.toggle_selected_read)]:
            b=button(label,fn)
            b.setIconSize(QSize(16,16))
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            b.setEnabled(False)
            if key=='reply':
                b.setObjectName('replyMail')
            elif key in ('all','forward','move'):
                self.message_toolbar.secondary.append((b,label))
            self.nav_icons[b]=icon
            self.actions.append(b)
            self.message_buttons[key]=b
            flow.addWidget(b)
        replybar=QHBoxLayout()
        more=QPushButton('Ещё');more.setObjectName('moreMail');menu=QMenu(more)
        for text,fn in [('Подробности письма и анализа',self.show_analysis_details),('Открыть EML',self.open_original),('Вернуть письмо',self.undo)]:menu.addAction(text,fn)
        more.setMenu(menu);replybar.addWidget(more);replybar.addStretch();web_button=button('Mail.ru',self.open_web_original);web_button.setToolTip('Открыть оригинал в Mail.ru');replybar.addWidget(web_button);self.web_button=web_button
        self.detail_tabs=QTabWidget();self.overview=QTextBrowser();self.source=QTextBrowser();self.attachments=QTextBrowser()
        for w,n in [(self.overview,'Суть и действия'),(self.source,'Текст письма'),(self.attachments,'Вложения')]:self.detail_tabs.addTab(w,n)
        self.overview.setOpenLinks(False);self.overview.anchorClicked.connect(self.open_overview_link)
        self.source.setOpenLinks(False);self.source.anchorClicked.connect(self.open_source_link);self.attachments.setOpenLinks(False);self.attachments.anchorClicked.connect(self.preview_attachment);self.detail_tabs.setCurrentWidget(self.overview);v.addWidget(self.detail_tabs,1)
        self.card_fields=QWidget();edit_layout=QVBoxLayout(self.card_fields);edit_layout.setContentsMargins(0,0,0,0);self.card_fields.hide()
        self.triage_done_button=button('Разобрано',self.mark_selected_triage_done)
        self.triage_done_button.setToolTip('Убрать письмо из раздела «Уточнить»')
        self.triage_done_button.hide();replybar.addWidget(self.triage_done_button)
        self.reader_history_button = button('История комплекта', self.show_letter_history)
        self.reader_history_button.setObjectName('historyButton')
        self.reader_history_button.hide()
        replybar.addWidget(self.reader_history_button)
        replybar.addWidget(button('Карточка',lambda:self.card_fields.setVisible(not self.card_fields.isVisible())))
        controls=QHBoxLayout();self.project=QComboBox();configure_entry(self.project);self.state=QComboBox()
        for value in STATES:self.state.addItem(STATE_LABELS[value],value)
        controls.addWidget(self.project);controls.addWidget(self.state)
        self.important=QCheckBox('Важное');controls.addWidget(self.important);self.save_card=button('Сохранить',self.edit_card,True);controls.addWidget(self.save_card);edit_layout.addLayout(controls)
        dl=QHBoxLayout();self.manual_due=QCheckBox('Задать срок');self.due=QDateEdit();self.due.setCalendarPopup(True);self.due.setDisplayFormat('dd.MM.yyyy');self.due.setDate(QDate.currentDate());dl.addWidget(self.manual_due);dl.addWidget(self.due);dl.addWidget(button('Проверка РД: 5 дней',self.calculate_due));self.resolve_button=button('Разрешить конфликт',self.resolve);self.resolve_button.hide();dl.addWidget(self.resolve_button);edit_layout.addLayout(dl);v.addWidget(self.card_fields)
        v.addWidget(self.message_toolbar)
        v.addLayout(replybar)
        split.addWidget(self.reader_stack)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 1)
        split.setSizes([434,666])
        page_layout.addWidget(split, 1)
        self.pages.addWidget(page)
    def open_day(self):
        self.open_read_timer.stop()
        self._open_read_target = self._keep_read_context = None
        self.selection = None
        self.mail_list.clearSelection()
        self.mail_list.setCurrentRow(-1)
        self.card_fields.hide()
        self.update_message_actions()
        self.reader_stack.setCurrentWidget(self.day_view)

    def quick_filter_changed(self):
        self._keep_read_context = None
        self.update_quick_icons()
        if self.quick_filters['new'].isChecked() and (self.filter=='Исходящие' or self.selected_folder==self.settings['sent']):
            self.switch_direction('Входящие')
            return
        self.render_current_view()

    def update_quick_icons(self):
        t = palette(self.settings.get('theme'))
        for icon, control in self.quick_filters.items():
            tint = (t.on_accent if icon == 'new' else t.accent) if control.isChecked() else t.muted
            control.setIcon(ui_icon('asc' if icon == 'sort' and control.isChecked() else icon,tint,18))
        sort = self.quick_filters['sort']
        sort.setToolTip('Сначала новые' if sort.isChecked() else 'Сначала старые')

    def reset_quick_filters(self):
        self.mail_conditions.reset(silent=True)
        for control in self.quick_filters.values():
            control.setChecked(False)
        self.update_quick_icons()

    def clear_mail_view(self):
        self._keep_read_context = None
        self.reset_quick_filters()
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.search_hint('')
        self.show_project_filter(0)

    def update_mail_panels(self):
        empty = not self.visible_rows
        self.mail_count.setText(f'Писем · {len(self.visible_rows)}')
        unread = sum(not self.message_seen(r,self.selected_folder) for r in self.visible_rows)
        self.unread_count.setText(f'Не прочитано · {unread}' if unread else '')
        self.list_stack.setCurrentIndex(1 if empty else 0)
        if empty:
            restricted = self.search.text().strip() or self.mail_conditions.criteria() or any(
                self.quick_filters[name].isChecked() for name in ('new','clip'))
            if not self.records:
                heading, hint = 'Писем пока нет', 'Подключите ящик и обновите почту.' if not self.settings['account'] else 'Обновите почту или измените дату начала периода.'
            elif restricted:
                heading, hint = 'Ничего не найдено', 'Измените запрос или сбросьте фильтры.'
            elif self.filter == WORK:
                heading, hint = 'Всё разобрано', 'Новых писем и задач в этом разделе нет.'
            else:
                heading, hint = 'Здесь пока пусто', 'За выбранный период писем нет.'
            self.empty_head.setText(heading)
            self.empty_hint.setText(hint)
            self.empty_button.setText('Сбросить фильтры' if restricted else 'Все письма')
            self.empty_button.setVisible(bool(self.records))
        self.heading.setToolTip(f'{self.heading.text()} · {len(self.visible_rows)}')
        if self.filter in self.work_buttons or self.filter in ('Сроки','Входящие','Исходящие') or (self.filter=='Все' and not self.selected_folder):
            self.filter_combo.blockSignals(True)
            self.filter_combo.setCurrentIndex(-1)
            self.filter_combo.blockSignals(False)

    def switch_direction(self,mode):
        self._keep_read_context=None
        if mode=='Исходящие':
            self.quick_filters['new'].setChecked(False)
            self.update_quick_icons()
        self.show_project_filter(FILTERS.index(mode))

    def choose_filter(self,index):
        if index < 0:return
        if self.filter!=FILTERS[index]:
            self._keep_read_context=None
        if FILTERS[index]=='Исходящие' and self.quick_filters['new'].isChecked():
            self.quick_filters['new'].setChecked(False)
            self.update_quick_icons()
        self.rail_buttons[0].setChecked(True)
        self.pages.setCurrentIndex(0)
        self.filter=FILTERS[index]
        heading = folder_label(self.selected_folder) if self.selected_folder else ('Рабочая почта' if self.filter in (WORK,'Все') else FILTER_LABELS[self.filter])
        if self.selected_folder and self.filter == 'Непрочитанные':heading += ' · непрочитанные'
        self.heading.setText(heading)
        self.render_current_view()
        if self.filter in (WORK,'Входящие','Исходящие'):self.mail_list.scrollToTop()
    def show_project_filter(self,index):
        self.selected_folder=None;self.folder_list.blockSignals(True);self.folder_list.setCurrentRow(-1);self.folder_list.blockSignals(False)
        self.filter_combo.blockSignals(True);self.filter_combo.setCurrentIndex(index);self.filter_combo.blockSignals(False);self.choose_filter(index)
    def show_due_filter(self):
        self.rail_buttons[0].setChecked(True)
        self.selected_folder=None;self.folder_list.blockSignals(True);self.folder_list.setCurrentRow(-1);self.folder_list.blockSignals(False)
        self.filter='Сроки';self.pages.setCurrentIndex(0);self.heading.setText('Сроки проверки');self.render_current_view()
    def append_mail_page(self):
        if getattr(self,'_mail_page_loading',False):return
        self._mail_page_loading=True
        try:
            start=self.mail_list.count();today=datetime.now(MSK).date()
            dark=palette(self.settings.get('theme')).dark
            for r in self.visible_rows[start:start+50]:
                view=deadline_view(r,today)
                seen = self.message_seen(r,self.selected_folder)
                new = not seen and r['id'] in self.new_incoming_ids
                status = 'Новое' if new else 'Прочитано' if seen else 'Непрочитано'
                category = self.workspace_category(r,seen,today)
                event = r.get('invitation') or {}
                meeting = self.meeting_changes.get(r['id'])
                change = ''
                if meeting and meeting['event_updates'][-1]['id'] == r['id']:
                    change = event_status(meeting)
                    event = meeting.get('invitation') or event
                event_details = ' · '.join(filter(None, (change, mail_timestamp(event.get('date')),
                                                         event.get('time'), event.get('place'))))
                stamp=mail_timestamp(r['date'])
                header = reader_header(r)
                item=QListWidgetItem(header.title)
                item.setToolTip('\n'.join(part for part in (status,header.sender, r.get('recipients') if r['direction']=='Исходящее' else '',r['subject'],stamp,view['detail']) if part))
                item.setData(Qt.ItemDataRole.UserRole,r['id'])
                item.setData(Qt.ItemDataRole.AccessibleTextRole,'. '.join(part for part in (status,header.title,stamp) if part))
                who='Кому · '+correspondent(r) if r['direction']=='Исходящее' else header.sender
                item.setData(Qt.ItemDataRole.UserRole+1,dict(sender=who,subject=header.title,summary=event_details or list_preview(r),date=r['date'],project=r['project'],seen=seen,new=new,dark=dark,category=event.get('kind') or header.status or category,important=r['important'],attachment=bool(r['attachments']),due_text=view['text'] if r['due'] or r['state']=='Завершено' else '',due_color=view['color']))
                self.mail_list.addItem(item)
                if r['id']==self.selection:self.mail_list.setCurrentItem(item,QItemSelectionModel.SelectionFlag.NoUpdate)
        finally:self._mail_page_loading=False
    def update_selection_count(self):
        count=len(self.mail_list.selectedItems());self.selection_count.setText(f'Выбрано: {count}');self.selection_count.setVisible(count>1)
        self.update_message_actions()
    def update_message_actions(self):
        if not hasattr(self,'message_buttons'):return
        records=self.selected_mail_records() or ([self.selected()] if self.selected() else [])
        available=bool(records) and not self.worker and not self.startup_loading
        for key,b in self.message_buttons.items():b.setEnabled(available and (key in ('move','read') or len(records)==1))
        selected=self.selected()
        can_finish_triage=bool(self.filter==CHECK and len(records)==1 and selected
                               and records[0]['id']==selected['id']
                               and self.workspace_category(selected,self.message_seen(selected,self.selected_folder))==CHECK)
        self.triage_done_button.setVisible(can_finish_triage)
        self.triage_done_button.setEnabled(can_finish_triage and available)
        shown = self.registry_index.get(selected['id'],selected) if selected else None
        self.reader_history_button.setVisible(bool(shown and shown.get('review_sets')))
        self.reader_history_button.setEnabled(available and len(records)==1)
        unread=any(not self.message_seen(r,self.selected_folder) for r in records)
        self.message_buttons['read'].setText('Прочитано' if unread else 'Непрочитано')
        self.message_buttons['read'].setToolTip('Отметить выделенные письма '+('прочитанными' if unread else 'непрочитанными'))
    def toggle_selected_read(self):
        records=self.selected_mail_records() or ([self.selected()] if self.selected() else [])
        if records:self.set_mail_flags(records,'\\Seen',any(not self.message_seen(r,self.selected_folder) for r in records))
    def restore_mail_selection(self,ids):
        positions=[i for i,r in enumerate(self.visible_rows) if r['id'] in ids]
        if positions:
            while self.mail_list.count()<=max(positions):self.append_mail_page()
        for i in range(self.mail_list.count()):
            item=self.mail_list.item(i);item.setSelected(item.data(Qt.ItemDataRole.UserRole) in ids)
        self.update_selection_count()
    def load_on_scroll(self,value):
        if self.mail_list.signalsBlocked() or getattr(self,'_mail_page_loading',False):return
        bar=self.mail_list.verticalScrollBar()
        if value>=bar.maximum()-3 and self.mail_list.count()<len(getattr(self,'visible_rows',[])):self.append_mail_page()
    def open_overview_link(self,url):
        if url.scheme()=='mailpilot' and url.path()=='history':
            from PySide6.QtCore import QUrlQuery
            number = QUrlQuery(url).queryItemValue('set')
            self.show_letter_history(int(number) if number.isdigit() and len(number)<5 else 0)
        elif url.toString()=='mailpilot:attachments':
            self.detail_tabs.setCurrentWidget(self.attachments)
        else:
            self.open_link(url)

    def open_link(self,url):
        if safe_url(url.toString()):QDesktopServices.openUrl(url)
    def open_web_original(self):
        if profile(self.settings)['provider']!='mailru':return
        r=self.selected()
        if not r:return
        # IMAP UID is not Mail.ru's browser ID. Never fabricate a deep link.
        link=self.store.meta('web_url:'+r['id'])
        if link and safe_url(link) and __import__('urllib.parse',fromlist=['urlsplit']).urlsplit(link).hostname=='e.mail.ru':self.open_link(QUrl(link));return
        d=QDialog(self);d.setWindowTitle('Оригинал в Mail.ru');d.resize(600,290);v=QVBoxLayout(d)
        text=QLabel('Прямая ссылка на это письмо пока не сохранена. Откройте Mail.ru и найдите письмо по теме, отправителю, дате и времени. Ссылку из адресной строки можно сохранить ниже.');text.setWordWrap(True);v.addWidget(text)
        criteria=QLineEdit(r['subject']);criteria.setReadOnly(True);v.addWidget(criteria)
        v.addWidget(QLabel(' · '.join(part for part in (r['sender'],mail_timestamp(r['date'])) if part)))
        field=QLineEdit();field.setPlaceholderText('https://e.mail.ru/… — адрес открытого письма');v.addWidget(field)
        def save():
            value=field.text().strip()
            if not safe_url(value) or __import__('urllib.parse',fromlist=['urlsplit']).urlsplit(value).hostname!='e.mail.ru':QMessageBox.warning(d,'Ссылка','Нужна ссылка https://e.mail.ru/…');return
            self.store.set_meta('web_url:'+r['id'],value);self.open_link(QUrl(value));d.accept()
        bar=QHBoxLayout();bar.addWidget(button('Открыть Mail.ru',lambda:self.open_link(QUrl('https://e.mail.ru/'))));bar.addWidget(button('Сохранить и открыть',save));v.addLayout(bar);d.exec()
    def attachment_parts(self,r):
        from email import policy
        from email.parser import BytesParser
        return [p for p in BytesParser(policy=policy.default).parsebytes(self.store.raw(r['id'])).walk() if p.get_filename()]
    def show_attachments(self,r):
        if not self.store.has_original(r['id']):
            rows=''.join('<p>'+escape(a['name'])+' · '+str(round(a['size']/1024))+' КБ</p>' for a in r['attachments'])
            self.attachments.setHtml(rows+'<p>Для просмотра вложений нужен оригинал с сервера. <a href="mailpilot:retry-online">Загрузить оригинал</a></p>');return
        html='<style>a{color:'+palette(self.settings.get('theme')).accent+'}</style><h3>Файлы письма</h3>'
        for i,p in enumerate(self.attachment_parts(r)):
            data=p.get_payload(decode=True);size=len(data) if isinstance(data,bytes) else 0
            html+='<p><a href="attachment:'+str(i)+'">'+escape(p.get_filename())+'</a> · '+escape(p.get_content_type())+' · '+str(round(size/1024))+' КБ · <a href="save:'+str(i)+'">Скачать</a></p>'
        self.attachments.setHtml(html+('<p>Нет вложений</p>' if not self.attachment_parts(r) else '')+'<hr><p>'+escape(r['text']).replace('\n','<br>')+'</p>')
    def preview_attachment(self,url):
        r=self.selected()
        if not r:return
        if url.toString()=='mailpilot:retry-online':
            if self.require_mail():request_original(self,r,force=True)
            return
        if not request_original(self,r,lambda:self.preview_attachment(url),force=True):return
        try:
            index=int(url.path());part=self.attachment_parts(r)[index];data=part.get_payload(decode=True)
            if not isinstance(data,bytes):raise ValueError('Это вложение нужно сохранить через кнопку скачивания')
            filename=Path(part.get_filename().replace('\\','/')).name;filename=__import__('re').sub(r'[<>:"/\\|?*\x00-\x1f]','_',filename) or 'attachment'
            if url.scheme()=='save':
                dest,_=QFileDialog.getSaveFileName(self,'Сохранить вложение',filename)
                if dest:Path(dest).write_bytes(data)
                return
            suffix=Path(filename).suffix.lower()
            if suffix not in ('.pdf','.png','.jpg','.jpeg','.bmp','.gif','.webp','.tif','.tiff','.doc','.docx','.xls','.xlsx','.odt','.ods'):raise ValueError('Этот формат доступен через «Скачать»')
            if not hasattr(self,'_preview_temp'):self._preview_temp=tempfile.TemporaryDirectory(prefix='MailPilot-preview-',ignore_cleanup_errors=True)
            folder=Path(self._preview_temp.name)/r['id']/str(index);folder.mkdir(parents=True,exist_ok=True);path=folder/filename;path.write_bytes(data)
            if suffix in ('.pdf','.png','.jpg','.jpeg','.bmp','.gif','.webp','.tif','.tiff'):
                from preview import AttachmentViewer
                dialog=AttachmentViewer(path,self)
                try:dialog.exec()
                finally:dialog.close();path.unlink(missing_ok=True)
            else:QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        except Exception as e:QMessageBox.warning(self,'Просмотр вложения',str(e))
    def sort_dialog(self,by_query=False):
        if self.worker or self.store is None:return
        selected_ids={item.data(Qt.ItemDataRole.UserRole) for item in self.mail_list.selectedItems()}
        d=QDialog(self);d.setWindowTitle('Сортировка на сервере — предварительный просмотр');d.resize(1000,650);v=QVBoxLayout(d)
        hint=QLabel('Проверьте письма и выбранную папку, затем подтвердите перенос.' if by_query else
                    'Папки предложены по названиям объектов из писем. Проверьте названия и отметьте только те письма, которые хотите перенести.');hint.setWordWrap(True);v.addWidget(hint)
        only_selected=QCheckBox(f'Только выделенные письма ({len(selected_ids)})');only_selected.setChecked(len(selected_ids)>1);only_selected.setVisible(len(selected_ids)>1);v.addWidget(only_selected)
        request=QLineEdit();request.setPlaceholderText('Например, письма о совещаниях или отчёты от отдела закупок');request.setVisible(by_query);v.addWidget(request)
        dest=QComboBox();dest.setEditable(True);dest.addItems([f['name'] for f in json.loads(self.store.meta('mail_folders') or '[]')]);dest.setEditText('');dest.setVisible(by_query);v.addWidget(dest)
        ai_terms=[];ai_job=[None]
        explanation=QLabel('Поиск по словам в тексте, документах и адресах; «от …» ограничивает отправителя. Это правила поиска, результаты требуют проверки.');explanation.setWordWrap(True);explanation.setVisible(by_query);v.addWidget(explanation)
        table=QTableWidget(0,5);table.setHorizontalHeaderLabels(['Выбор','Письмо','Отправитель','Папка','Основание']);table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch);v.addWidget(table,1);plans=[]
        def fill():
            plans.clear();table.setRowCount(0)
            for r in self.filtered():
                if only_selected.isChecked() and r['id'] not in selected_ids:continue
                if by_query:
                    from query_ai import expanded_match
                    hit,reason,ai_hit=expanded_match(r,request.text(),ai_terms)
                    if not hit:continue
                    target=dest.currentText().strip()
                else:
                    target=r['project'];reason='Объект: '+r['project']
                    if target in ('Без объекта','Проверить','Смешанное') or not target or internal_folder(target) or target.casefold() in {self.settings[key].casefold() for key in WORK_FOLDER_SETTINGS}:continue
                locs=self.store.locations(r['id'])
                if self.selected_folder:locs=[l for l in locs if l[1]==self.selected_folder]
                if len(locs)!=1:continue
                if target and locs[0][1]==target:continue
                ambiguous=bool((by_query and ai_hit) or r['warnings'] or r['conflicts'] or r['project'] in ('Проверить','Смешанное'))
                i=table.rowCount();table.insertRow(i);check=QTableWidgetItem();check.setFlags(Qt.ItemFlag.ItemIsEnabled|Qt.ItemFlag.ItemIsUserCheckable);check.setCheckState(Qt.CheckState.Checked if by_query and not ambiguous else Qt.CheckState.Unchecked);table.setItem(i,0,check)
                for j,val in enumerate([r['subject'],r['sender'],target or 'Выберите папку',reason+(' · проверить: ошибки/конфликты' if ambiguous else '')],1):
                    item=QTableWidgetItem(val);item.setFlags(Qt.ItemFlag.ItemIsEnabled);item.setToolTip(val);table.setItem(i,j,item)
                plans.append((r,locs[0],target))
        ai_button=button('Уточнить запрос с локальным ИИ',lambda:None);ai_button.setVisible(by_query);v.addWidget(ai_button)
        def refine():
            if ai_job[0] or not request.text().strip():return
            from query_ai import expand_query
            query=request.text();settings=dict(self.settings)
            def work(w):w.terms=expand_query(settings.get('llama_cli'),settings.get('model'),query)
            job=Worker(work);ai_job[0]=job;ai_button.setEnabled(False);request.setEnabled(False);explanation.setText('Локальная модель уточняет тему запроса…')
            def ready(kind,text):
                job.wait();ai_job[0]=None;ai_button.setEnabled(True);request.setEnabled(True)
                if kind=='error':explanation.setText(text);return
                ai_terms[:]=job.terms;explanation.setText('Близкие формулировки: '+', '.join(ai_terms)+'. Совпадения ИИ не отмечены — проверьте их вручную.');fill()
            job.finished_job.connect(ready);job.start()
        ai_button.clicked.connect(refine)
        def can_close(event):
            if ai_job[0]:event.ignore();explanation.setText('Дождитесь уточнения запроса (до 2 минут).');return
            event.accept()
        d.closeEvent=can_close
        def reject():
            if ai_job[0]:explanation.setText('Дождитесь уточнения запроса (до 2 минут).');return
            QDialog.reject(d)
        d.reject=reject
        v.addWidget(button('Показать найденные письма',fill))
        def apply():
            if ai_job[0]:return
            chosen=[p for i,p in enumerate(plans) if table.item(i,0).checkState()==Qt.CheckState.Checked]
            if not chosen:QMessageBox.information(d,'Сортировка','Отметьте письма в списке');return
            if by_query and (not dest.currentText().strip() or any(p[2]!=dest.currentText().strip() for p in chosen)):QMessageBox.information(d,'Папка','Выберите имя папки и обновите предварительный просмотр');return
            if not self.require_mail():return
            if QMessageBox.question(d,'Подтвердить перенос',f'Переместить {len(chosen)} писем в показанные папки на сервере?')!=QMessageBox.StandardButton.Yes:return
            account=self.settings['account'];password=self.password.text();d.accept()
            def work(w):
                box=connect_mail(Mailbox,self.settings,account,password)
                try:
                    for i,(record,loc,target) in enumerate(chosen):w.checkpoint();w.letter.emit('Сортировка',i+1,len(chosen));self.record_server_move(box,w,record,loc,target)
                    self.store.set_meta('mail_folders',json.dumps(box.list_folders(),ensure_ascii=False))
                finally:box.close()
            self.job(work)
        v.addWidget(button('Подтвердить перенос на сервере',apply,True))
        only_selected.toggled.connect(lambda _:fill())
        if by_query:
            request.textChanged.connect(lambda _:table.setRowCount(0));request.textChanged.connect(lambda _:plans.clear());request.textChanged.connect(lambda _:ai_terms.clear())
        else:fill()
        d.exec()

    def save_attachment(self):
        r=self.selected()
        if not r:return
        if not request_original(self,r,self.save_attachment,force=True):return
        from email import policy
        from email.parser import BytesParser
        m=BytesParser(policy=policy.default).parsebytes(self.store.raw(r['id']));parts=[p for p in m.walk() if p.get_filename()]
        if not parts:QMessageBox.information(self,'Вложения','В письме нет файлов.');return
        names=[str(i+1)+'. '+p.get_filename() for i,p in enumerate(parts)];name,ok=QInputDialog.getItem(self,'Скачать вложение','Файл',names,0,False)
        if not ok:return
        part=parts[names.index(name)];filename=__import__('re').sub(r'[<>:"/\\|?*\x00-\x1f]','_',part.get_filename())[:180] or 'attachment.bin'
        filename='attachment_'+filename if filename.split('.')[0].upper() in {'CON','AUX','PRN','NUL','COM1','LPT1'} else filename
        path,_=QFileDialog.getSaveFileName(self,'Сохранить вложение',filename)
        if not path:return
        data=part.get_payload(decode=True)
        if data is None and part.get_content_type()=='message/rfc822' and isinstance(part.get_payload(),list):data=part.get_payload()[0].as_bytes(policy=policy.SMTP)
        if not isinstance(data,bytes):QMessageBox.warning(self,'Вложение','Не удалось получить содержимое файла.');return
        try:Path(path).write_bytes(data);self.note('Вложение сохранено: '+Path(path).name)
        except OSError as e:QMessageBox.warning(self,'Вложение',str(e))

    def apply_period(self):
        if self.worker:return
        if self.settings['account'] and not mail_loaded(self.store,self.settings):
            self.manual_sync()
            return
        self.fields['since'].setText(self.period_date.text())
        if self.save_settings():
            self.refresh()
            if self.settings['account'] and self.password.text():self.sync()
    def refresh_folders(self):
        self.folder_list.blockSignals(True);self.folder_list.clear()
        try:folders=json.loads(self.store.meta('mail_folders') or '[]')
        except (ValueError,TypeError):folders=[]
        for f in folders:
            if internal_folder(f['name']):continue
            item=QListWidgetItem(folder_label(f['name']));item.setData(Qt.ItemDataRole.UserRole,f['name']);item.setToolTip(f['name']);self.folder_list.addItem(item)
            if f['name']==self.selected_folder:self.folder_list.setCurrentItem(item)
        self.folder_list.blockSignals(False)
        self.update_folder_icons()
    def update_folder_icons(self):
        color=palette(self.settings.get('theme')).rail_text
        for i in range(self.folder_list.count()):
            item=self.folder_list.item(i)
            item.setIcon(ui_icon(folder_icon(item.data(Qt.ItemDataRole.UserRole)),color))
    def message_seen(self,r,folder=None):
        if folder:return getattr(self,'folder_seen',{}).get(folder,{}).get(r['id'],r['direction']=='Исходящее')
        if r['id'] in getattr(self,'managed_ids',set()):
            return r.get('server_seen',r['direction']=='Исходящее')
        return r['direction']=='Исходящее' or r['id'] in self.local_seen
    def update_folder_counts(self):
        for i in range(self.folder_list.count()):
            item=self.folder_list.item(i);name=item.data(Qt.ItemDataRole.UserRole)
            count=sum(1 for identity in self.folder_ids.get(name,set()) if identity in self.records and (not self.records[identity]['date'] or self.records[identity]['date'][:10]>=self.settings['since']) and not self.message_seen(self.records[identity],name))
            item.setData(COUNT_ROLE,count);item.setToolTip(name+f'\nНепрочитанных среди загруженных писем: {count}\nНажмите на число, чтобы показать непрочитанные.')
    def select_unread_folder(self,item):
        if self.startup_loading:return
        self.reset_quick_filters()
        self.selected_folder=item.data(Qt.ItemDataRole.UserRole)
        self.folder_list.blockSignals(True);self.folder_list.setCurrentItem(item);self.folder_list.blockSignals(False)
        self.search.blockSignals(True);self.search.clear();self.search.blockSignals(False)
        self.filter_combo.blockSignals(True);self.filter_combo.setCurrentIndex(7);self.filter_combo.blockSignals(False)
        self.nav.blockSignals(True);self.nav.setCurrentRow(-1);self.nav.blockSignals(False);self.choose_filter(7)
    def select_folder(self,item,previous):
        if item and not self.startup_loading:
            self.filter_combo.blockSignals(True);self.filter_combo.setCurrentIndex(0);self.filter_combo.blockSignals(False)
            self.rail_buttons[0].setChecked(True);self.selected_folder=item.data(Qt.ItemDataRole.UserRole);self.filter=FILTERS[self.filter_combo.currentIndex()];self.nav.blockSignals(True);self.nav.setCurrentRow(-1);self.nav.blockSignals(False);self.pages.setCurrentIndex(0);self.heading.setText(folder_label(self.selected_folder));self.render_current_view()
    def require_mail(self):
        if self.worker:return False
        if not self.settings['account'] or not self.password.text():
            if not self.open_mail_connection():return False
        return self.save_settings()
    def new_folder(self):
        if not self.require_mail():return
        name,ok=QInputDialog.getText(self,'Новая папка на сервере','Имя папки')
        if not ok or not name.strip():return
        account=self.settings['account'];password=self.password.text()
        def work(w):
            box=connect_mail(Mailbox,self.settings,account,password)
            try:
                box.create_folder(name);self.store.set_meta('mail_folders',json.dumps(box.list_folders(),ensure_ascii=False));w.progress.emit('Папка создана на сервере: '+name)
            finally:box.close()
        self.job(work)
    def compose_dialog(self,mode):
        if not self.settings.get('account') and not self.open_mail_connection():return
        r=self.selected()
        if mode!='new' and not r:return
        if mode!='new' and not request_original(self,r,lambda:self.compose_dialog(mode),force=True):return
        try:dialog=Composer(self,self.store.raw(r['id']) if r and mode!='new' else None,mode)
        except Exception as e:QMessageBox.warning(self,'Подготовка письма',str(e));return
        dialog.exec()
    def send_composed(self,dialog):
        if self.worker:
            QMessageBox.information(dialog,'Почта занята','Дождитесь завершения синхронизации. Можно закрыть окно письма: черновик сохранится и будет доступен по кнопке «Черновики».');return
        if not self.require_mail():return
        values=dialog.snapshot();account=self.settings['account'];password=self.password.text();sent=self.settings['sent']
        # Retain user text even if a file disappears before MIME assembly or login fails.
        try:
            recovery=DATA/'outgoing/recovery';recovery.mkdir(parents=True,exist_ok=True)
            recovery_file=recovery/(__import__('uuid').uuid4().hex+'.json')
            recovery_file.write_text(json.dumps(values,ensure_ascii=False),encoding='utf-8')
        except OSError as e:QMessageBox.warning(dialog,'Сохранение письма','Отправка не начата: '+str(e));return
        dialog.retry_blocked=True
        if not dialog.save_draft():
            dialog.retry_blocked=False;QMessageBox.warning(dialog,'Черновик','Не удалось сохранить письмо. Отправка не начата.');return
        dialog.set_sending(True);self.sending_dialog=dialog
        def work(w):
            w.delivered=False;w.delivery_blocked=False
            message,recipients=compose(account,**values);box=connect_mail(Mailbox,self.settings,account,password)
            try:
                inventory=box.list_folders()
                destination=sent_folder(inventory,sent)
                try:raw=deliver(box,password,message,recipients,destination,DATA/'outgoing',w.progress.emit)
                except DeliveryPartial as error:
                    w.delivery_blocked=True
                    if error.raw:
                        try:self.process(error.raw,w)
                        except Exception as analysis_error:w.progress.emit('Письмо принято. Реестр обновится после синхронизации: '+str(analysis_error))
                    raise
                except DeliveryUncertain:w.delivery_blocked=True;raise
                w.delivered=True;self.process(raw,w)
                try:recovery_file.unlink(missing_ok=True)
                except OSError:pass
                w.progress.emit('Письмо отправлено через SMTP и сохранено в отправленных')
            finally:box.close()
        self.job(work)
    def open_drafts(self):
        from drafts import Drafts
        drafts=Drafts(DATA/'drafts');rows=drafts.list()
        if not rows:QMessageBox.information(self,'Черновики','Сохранённых черновиков пока нет.');return
        labels=[f'{i+1}. '+(v.get('subject') or 'Без темы')+' · '+(v.get('to') or 'Получатель не указан') for i,(_,v) in enumerate(rows)]
        label,ok=QInputDialog.getItem(self,'Черновики','Выберите письмо',labels,0,False)
        if not ok:return
        try:
            dialog=Composer(self);dialog.restore_draft(rows[labels.index(label)][0]);dialog.exec()
        except Exception as e:QMessageBox.warning(self,'Черновик',str(e))
    def repair_sent_copies(self):
        if not self.require_mail():return
        account=self.settings['account'];password=self.password.text()
        def work(w):
            box=connect_mail(Mailbox,self.settings,account,password)
            try:count=repair_sent(box,DATA/'outgoing');w.progress.emit(f'Копии отправленных восстановлены: {count}. Повторной отправки не было.')
            finally:box.close()
        self.job(work)
    def show_outgoing(self):
        d=QDialog(self);d.setWindowTitle('Исходящие задачи');d.resize(850,500);v=QVBoxLayout(d);text=QPlainTextEdit();text.setReadOnly(True)
        rows=[]
        for p in (DATA/'outgoing').glob('*.json'):
            a=json.loads(p.read_text());rows.append(a.get('status','')+' · '+a.get('subject','')+' · '+a.get('to','')+'\n'+str(p.with_suffix('.eml'))+(' · отклонены: '+', '.join(a['refused']) if a.get('refused') else ''))
        text.setPlainText('\n\n'.join(rows) or 'Отправок пока нет. Текст начатых писем сохраняется также в outgoing/recovery.');v.addWidget(text)
        open_button=button('Открыть папку сохранённых писем',lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(DATA/'outgoing'))));v.addWidget(open_button);v.addWidget(button('Открыть сохранённый текст',self.open_recovery));d.exec()
    def open_recovery(self):
        if self.worker:return
        path,_=QFileDialog.getOpenFileName(self,'Сохранённый текст письма',str(DATA/'outgoing/recovery'),'Тексты (*.json)')
        if not path:return
        try:
            value=json.loads(Path(path).read_text());d=Composer(self);d.to.setText(value['to']);d.cc.setText(value.get('cc',''));d.subject.setText(value['subject']);d.body.setPlainText(value['body']);d.files=[f for f in value.get('files',[]) if Path(f).is_file()];d.reply_to=value.get('reply_to','');d.references=value.get('references','');d.refresh_files()
            if QMessageBox.question(self,'Сохранённый текст','Перед повторной отправкой проверьте папку отправленных. письмо могло быть уже доставлено. Открыть текст для редактирования?')==QMessageBox.StandardButton.Yes:d.exec()
        except Exception as e:QMessageBox.warning(self,'Текст письма',str(e))
    def record_server_move(self,box,w,r,location,destination,*,existing_only=False):
        if internal_folder(location[1]) or internal_folder(destination):
            raise ValueError('Перемещение доступно только для рабочих почтовых папок')
        new=box.move_message(r['id'],location,destination,existing_only=existing_only)
        event=self.store.change(r['id'],'move',{'from':location[1],'to':destination});self.store.db.execute('INSERT INTO moves VALUES (?,?,0)',(event['id'],json.dumps({'letter':r['id'],'from':location[1],'to':destination})))
        self.store.db.execute('DELETE FROM locations WHERE account=? AND folder=? AND validity=? AND uid=?',location)
        if new:
            self.store.db.execute('INSERT OR REPLACE INTO locations VALUES (?,?,?,?,?)',(r['id'],*new))
            self.store.db.execute('INSERT OR REPLACE INTO mail_flags SELECT ?,?,?,?,seen,flagged FROM mail_flags WHERE account=? AND folder=? AND validity=? AND uid=?',(*new,*location))
            self.store.db.execute('DELETE FROM mail_flags WHERE account=? AND folder=? AND validity=? AND uid=?', location)
        self.store.db.commit()
        if new is None:
            for raw,loc,total in box.fetch(destination,self.settings['since'],self.store):self.process(raw,w,loc,received=box.received.get(loc))
        w.progress.emit('Перемещено на сервере: '+destination)
    def move_to_folder(self,records=None):
        records=records if isinstance(records,list) else [self.selected()]
        records=[r for r in records if r]
        if not records or not self.require_mail():return
        jobs=[]
        for r in records:
            locations=self.store.locations(r['id'])
            if self.selected_folder:locations=[l for l in locations if l[1]==self.selected_folder]
            if len(locations)!=1:QMessageBox.information(self,'Папка','Обновите почту и выберите письма в их серверной папке.');return
            jobs.append((r,locations[0]))
        folders=json.loads(self.store.meta('mail_folders') or '[]');source_folders={loc[1] for r,loc in jobs};names=[f['name'] for f in folders if f['name'] not in source_folders]
        dest,ok=QInputDialog.getItem(self,'Переместить на сервере','Папка (можно ввести новое имя)',names,0,True)
        if not ok or not dest.strip():return
        dest=dest.strip()
        if dest in source_folders:QMessageBox.information(self,'Папка','Выберите другую папку.');return
        if QMessageBox.question(self,'Перемещение',f'Переместить письма ({len(jobs)}) на сервере в '+folder_label(dest)+'?')!=QMessageBox.StandardButton.Yes:return
        account=self.settings['account'];password=self.password.text()
        def work(w):
            box=connect_mail(Mailbox,self.settings,account,password)
            try:
                for i,(r,location) in enumerate(jobs,1):w.checkpoint();self.record_server_move(box,w,r,location,dest);w.progress.emit(f'Перемещено: {i} из {len(jobs)}')
                self.store.set_meta('mail_folders',json.dumps(box.list_folders(),ensure_ascii=False))
            finally:box.close()
        self.job(work)
    def toggle_read(self):
        r=self.selected()
        if r:self.set_mail_flags([r],'\\Seen',not self.message_seen(r,self.selected_folder))
    def queue_open_read(self,r):
        self.open_read_timer.stop();self._open_read_target=None
        if self.startup_loading or self.startup_failed or self.store is None or self.closing:return
        if not self.store.has_original(r['id']):return
        if r['id'] not in self.managed_ids and not self.message_seen(r):
            self._open_read_target=(r['id'],self.selected_folder,())
            self.open_read_timer.start(700)
            return
        if not self.settings.get('account') or not self.password.text():return
        locations=[loc for loc in self.store.locations(r['id']) if loc[0].casefold()==self.settings['account'].casefold() and (not self.selected_folder or loc[1]==self.selected_folder)]
        unread=[]
        for loc in locations:
            row=self.store.db.execute('SELECT seen FROM mail_flags WHERE account=? AND folder=? AND validity=? AND uid=?',loc).fetchone()
            if row is not None and not row[0]:unread.append(loc)
        if unread:
            self._open_read_target=(r['id'],self.selected_folder,tuple(unread))
            self.open_read_timer.start(700)
    def flush_open_read(self):
        target=self._open_read_target
        if not target:return
        identity,folder,locations=target
        if self.closing or self.selection!=identity or self.selected_folder!=folder or self.pages.currentIndex()!=0:
            self._open_read_target=None;return
        if self.worker or self.startup_loading:self.open_read_timer.start(500);return
        self._open_read_target=None
        if not locations:
            if identity not in self.managed_ids and not self.store.locations(identity):
                self._keep_read_context=(identity,folder)
                self.set_local_seen([identity],True)
            return
        account=self.settings.get('account','');password=self.password.text()
        if not account or not password:return
        current=set(self.store.locations(identity))
        locations=[loc for loc in locations if loc in current and loc[0].casefold()==account.casefold()]
        locations=[loc for loc in locations if (row:=self.store.db.execute('SELECT seen FROM mail_flags WHERE account=? AND folder=? AND validity=? AND uid=?',loc).fetchone()) is not None and not row[0]]
        if not locations:return
        if self.filter in ('Непрочитанные', WORK, READ) or self.quick_filters['new'].isChecked():
            self._keep_read_context=(identity,folder)
        def work(w):
            box=connect_mail(Mailbox,self.settings,account,password)
            try:
                for loc in locations:w.checkpoint();set_flag(box,identity,loc,'\\Seen',True,self.store)
                w.progress.emit('Открытое письмо отмечено прочитанным на сервере')
            finally:box.close()
        self.job(work)
    def set_local_seen(self, identities, enabled):
        self.store.set_local_seen(identities,enabled)
        if enabled:
            self.local_seen.update(identities)
            marked=self.new_incoming_ids.intersection(identities)
            if marked:self.store.clear_new_incoming(marked);self.new_incoming_ids.difference_update(marked)
        else:self.local_seen.difference_update(identities)
        self.update_work_buttons()
        self.update_bell()
        self.render_current_view()
    def set_mail_flags(self,records,flag,enabled):
        if flag=='\\Seen' and self._open_read_target and self._open_read_target[0] in {r['id'] for r in records}:
            self.open_read_timer.stop();self._open_read_target=None
        if self.worker or not records:return
        if flag=='\\Seen':
            local_ids={r['id'] for r in records if r['id'] not in self.managed_ids}
            if local_ids:
                self._keep_read_context=(self.selection,self.selected_folder)
                records=[r for r in records if r['id'] not in local_ids]
                self.set_local_seen(local_ids,enabled)
        if not records or not self.require_mail():return
        jobs=[]
        for r in records:
            locations=self.store.locations(r['id'])
            if self.selected_folder:locations=[loc for loc in locations if loc[1]==self.selected_folder]
            if not locations:QMessageBox.information(self,'Отметка','У одного из выбранных писем нет серверной записи. Обновите почту.');return
            jobs.append((r,locations))
        account=self.settings['account'];password=self.password.text()
        def work(w):
            box=connect_mail(Mailbox,self.settings,account,password)
            try:
                for i,(r,locations) in enumerate(jobs,1):
                    w.checkpoint()
                    for loc in locations:set_flag(box,r['id'],loc,flag,enabled,self.store)
                    if flag=='\\Flagged':self.store.change(r['id'],'important',enabled)
                    w.progress.emit(f'Отметки обновлены на сервере: {i} из {len(jobs)}')
            finally:box.close()
        self.job(work)
    def selected_mail_records(self):
        ids=[item.data(Qt.ItemDataRole.UserRole) for item in self.mail_list.selectedItems()]
        return [self.records[id] for id in ids if id in self.records]
    def mail_context_menu(self,point):
        item=self.mail_list.itemAt(point)
        if not item:return
        if not item.isSelected():self.mail_list.setCurrentItem(item,QItemSelectionModel.SelectionFlag.ClearAndSelect)
        else:self.mail_list.setCurrentItem(item,QItemSelectionModel.SelectionFlag.NoUpdate)
        records=self.selected_mail_records()
        if not records:return
        menu=self.build_mail_context_menu(records)
        menu.exec(self.mail_list.viewport().mapToGlobal(point))
    def build_mail_context_menu(self,records):
        menu=QMenu(self);single=len(records)==1;available=not self.worker and not self.startup_loading
        def add(text,fn,enabled=True):
            action=menu.addAction(text,fn);action.setEnabled(available and enabled);return action
        if single:
            add('Ответить',lambda:self.compose_dialog('reply'));add('Ответить всем',lambda:self.compose_dialog('all'));add('Переслать',lambda:self.compose_dialog('forward'));menu.addSeparator()
        else:
            label=menu.addAction(f'Выбрано писем: {len(records)}');label.setEnabled(False)
        add('Отметить прочитанными',lambda:self.set_mail_flags(records,'\\Seen',True))
        add('Отметить непрочитанными',lambda:self.set_mail_flags(records,'\\Seen',False))
        add('Отметить важными',lambda:self.set_mail_flags(records,'\\Flagged',True))
        add('Снять отметку «Важное»',lambda:self.set_mail_flags(records,'\\Flagged',False))
        menu.addSeparator();add('Переместить в папку…',lambda:self.move_to_folder(records))
        if single:
            menu.addSeparator();add('Создать задачу из письма',self.create_selected_task);add('Карточка письма',lambda:self.card_fields.show());add('Подробности письма и анализа',self.show_analysis_details);add('Открыть оригинал EML',self.open_original)
        return menu
    def update_tasks(self):
        tasks = tasks_from_records((r for r in self.records.values() if not self.outside_work(r)), self.settings['since'])
        tasks.extend(self.personal_tasks.values())
        active = sum(t['state']!='Завершено' for t in tasks)
        self.meeting_changes = {identity: task for task in tasks if task.get('event_updates')
                                for identity in task['event_ids']}
        self.rail.set_count(active)
        self.tasks_page.tasks=tasks

    def new_personal_task(self):
        return self.edit_personal_task(None)

    def edit_personal_task(self, task):
        if self.worker or self.store is None or self.startup_loading:
            self.note('Дождитесь окончания обновления почты')
            return False
        dialog = personal_tasks.StickerDialog(self, task)
        syncing = self.sync_timer.isActive()
        self.sync_timer.stop()
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return False
            updated = dialog.result_task()
            if not updated['title'] or not self.persist_sticker(updated['id'], updated):
                return False
            if not task:
                self.tasks_page.mode.setCurrentIndex(0)
                self.tasks_page.reset_filters(archive=updated['state']=='Завершено')
            return True
        finally:
            if syncing:
                self.sync_timer.start()

    def persist_sticker(self, identity, task):
        if self.worker or self.store is None or self.startup_loading:
            return False
        try:
            personal_tasks.save(self.store.db, identity, task)
        except sqlite3.Error as error:
            QMessageBox.warning(self, 'Задача', f'Не удалось сохранить задачу. {error}')
            return False
        if task is None:
            self.personal_tasks.pop(identity, None)
        else:
            self.personal_tasks[identity] = task
        self.update_tasks()
        self.refresh_day()
        self.render_current_view()
        self.note('Задача сохранена' if task else 'Личная задача удалена')
        self.task_link.edited()
        return True

    def open_task_message(self,identity):
        if identity not in self.records:return
        self.reset_quick_filters()
        self.search.blockSignals(True);self.search.clear();self.search.blockSignals(False)
        self.mail_list.clearSelection()
        self._keep_read_context=None
        self.selection=identity
        target=self.records[identity]
        if self.in_work_period(target) and target['direction'] in ('Входящее','Исходящее'):
            self.show_project_filter(FILTERS.index('Исходящие' if target['direction']=='Исходящее' else 'Входящие'))
        else:self.show_project_filter(0)
        position=next((i for i,r in enumerate(self.visible_rows) if r['id']==identity),None)
        if position is not None:
            while self.mail_list.count() <= position:
                self.append_mail_page()
            item=self.mail_list.item(position)
            self.mail_list.setCurrentItem(item,QItemSelectionModel.SelectionFlag.ClearAndSelect)
            self.mail_list.scrollToItem(item)
        self.queue_open_read(self.records[identity])
    def create_selected_task(self):
        if self.selection and self.set_letter_task(self.selection,True):self.nav.setCurrentRow(8)
    def task_letter_ids(self, identity):
        # Replies shown just for context must keep their own state.
        return next((t['event_ids'] for t in self.tasks_page.tasks
                     if t['id'] == identity and 'event_ids' in t), (identity,))
    def set_letter_task(self,identity,enabled):
        if self.worker or self.store is None or self.startup_loading:return False
        if identity in self.personal_tasks:
            if enabled:
                return True
            if QMessageBox.question(self, 'Удалить личную задачу?',
                    ('Стикер и заметки будут удалены и на связанном устройстве.' if self.task_link.enabled()
                     else 'Стикер и заметки к нему будут удалены с этого компьютера.'),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return False
            return self.persist_sticker(identity, None)
        changes = []
        for letter in ((identity,) if enabled else self.task_letter_ids(identity)):
            value,conflict=self.store.value(letter,'analysis',{})
            if conflict:QMessageBox.information(self,'Задача','Сначала разрешите конфликт анализа в карточке письма.');return False
            if not value:QMessageBox.information(self,'Задача','Сначала выполните анализ письма.');return False
            changes.append((letter, 'analysis', dict(value, task_enabled=bool(enabled))))
        try:
            self.store.change_many(changes)
        except (sqlite3.Error, ValueError) as error:
            QMessageBox.warning(self, 'Задача', f'Не удалось сохранить задачу. {error}')
            return False
        self.refresh();self.note('Задача добавлена' if enabled else 'Задача убрана с доски')
        self.task_link.edited();return True
    def change_task_state(self,identity,state):return self.save_task(identity,{'state':state})
    def save_task(self,identity,values):
        if identity in self.personal_tasks:
            if set(values)-{'state','due'} or ('state' in values and values['state'] not in STATES):
                return False
            task = dict(self.personal_tasks[identity], **values)
            if task['due']:
                try:
                    date.fromisoformat(task['due'])
                except (TypeError, ValueError):
                    return False
            task.update(manual_due=bool(task['due']), due_source='Срок задачи' if task['due'] else '')
            return self.persist_sticker(identity, task)
        if self.worker or self.store is None or self.startup_loading or identity not in self.records:return False
        meeting = self.meeting_changes.get(identity)
        if meeting and meeting['event_updates'][-1]['action'] == 'cancel':
            self.note('Организатор отменил совещание. Задача закрыта.')
            return False
        if set(values)-{'state','due'} or ('state' in values and values['state'] not in STATES):return False
        letters = self.task_letter_ids(identity)
        if any(self.records[i].get('conflicts') for i in letters):QMessageBox.information(self,'Задача','Сначала разрешите конфликт в карточке исходного письма.');return False
        try:
            if values.get('due'):date.fromisoformat(values['due'])
            self.store.change_many((i, field, value) for i in letters for field, value in values.items()
                                   if field == 'due' or value != self.records[i].get(field))
        except sqlite3.Error as error:
            self.store.db.rollback()
            QMessageBox.warning(self, 'Задача', f'Не удалось сохранить задачу. {error}')
            return False
        except (ValueError,TypeError) as e:QMessageBox.warning(self,'Задача',str(e));return False
        self.refresh();self.note('Задача сохранена')
        self.task_link.edited();return True

    def build_registry(self):
        from registry_page import build_registry
        build_registry(self, RegistryModel)

    def build_settings(self):
        from settings_page import build_settings
        build_settings(self, MAIL_NOTIFICATION_SOUNDS, is_startup_enabled, VERSION)

    def open_section(self,index):
        if self.nav.currentRow()==index:self.navigate(index)
        else:self.nav.setCurrentRow(index)
    def navigate(self,index):
        if index<0:return
        self.drawer.hide()
        self.rail_buttons[index if index in (6,7,8,9) else 0].setChecked(True)
        if index in (6,7,8,9) and self.pages.currentIndex()==0:
            self._previous_mail_view = (self.selected_folder, self.filter, self.heading.text(),
                                        self.filter_combo.currentIndex(), self.mail_list.verticalScrollBar().value())
        if index==9:
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
            self.pages.setCurrentWidget(self.dashboard)
            self.render_current_view()
            return
        if index==0 and self.pages.currentIndex()!=0 and hasattr(self,'_previous_mail_view'):
            folder, mode, heading, combo, scroll = self._previous_mail_view
            row = next((i for i in range(self.folder_list.count())
                        if self.folder_list.item(i).data(Qt.ItemDataRole.UserRole)==folder), -1)
            if not folder or row >= 0:
                self.selected_folder, self.filter = folder, mode
                self.folder_list.blockSignals(True)
                self.folder_list.setCurrentRow(row)
                self.folder_list.blockSignals(False)
                self.filter_combo.blockSignals(True)
                self.filter_combo.setCurrentIndex(combo)
                self.filter_combo.blockSignals(False)
                self.heading.setText(heading)
                self.pages.setCurrentIndex(0)
                self.render_current_view()
                self.mail_list.verticalScrollBar().setValue(scroll)
                return
        self.selected_folder=None;self.folder_list.blockSignals(True);self.folder_list.setCurrentRow(-1);self.folder_list.blockSignals(False)
        self.pages.setCurrentIndex(1 if index==6 else 2 if index==7 else 3 if index==8 else 0)
        self.filter=[WORK,'С объектом','Без объекта',CHECK,'Исходящие','Важные','Все','Все','Все'][index]
        self.filter_combo.blockSignals(True);self.filter_combo.setCurrentIndex(FILTERS.index(self.filter));self.filter_combo.blockSignals(False)
        self.heading.setText('Рабочая почта' if self.filter == WORK else FILTER_LABELS[self.filter])
        self.render_current_view()
        if index==0:self.mail_list.scrollToTop()
    def theme(self):
        from settings_page import style_settings
        t = palette(self.settings.get('theme'))
        self.theme_options[t.name].setChecked(True)
        self.setStyleSheet(desktop_style(t) + style_settings(t))
        self.mail_list.setProperty('mailTheme', t.name)
        self.folder_list.setProperty('mailTheme', t.name)
        self.mail_list.viewport().update()
        self.folder_list.viewport().update()
        self.update_folder_icons()
        self.rail.apply_theme(t)
        self.registry_page.apply_theme()
        self.update_mail_account()
        icon_color = t.muted
        target = palette(self.settings.get('day_theme') if t.dark else DARK_THEME)
        self.theme_button.setToolTip(f'Переключить на «{target.label}»')
        self.theme_button.setAccessibleName(self.theme_button.toolTip())
        for control, name in self.nav_icons.items():
            tint = t.rail_text if self.sidebar.isAncestorOf(control) else icon_color
            if control.objectName() in ('replyMail','composeMail'):
                tint = t.on_accent
            control.setIcon(ui_icon(name, tint, max(17,control.iconSize().width())))
        self.empty_icon.setPixmap(ui_icon('inbox',t.accent,42).pixmap(42,42))
        self.update_quick_icons()
        if self.workspace_scope is not None:
            self.refresh_day()
            if self.pages.currentWidget() is self.dashboard:
                self.dashboard.refresh()
            if self.pages.currentWidget() is self.tasks_page:
                self.tasks_page.render()
            record = self.records.get(getattr(self, '_reader_identity', None))
            if record and self.reader_stack.currentIndex() == 1:
                record = self.registry_index.get(record['id'],record)
                self.style_reader(record, reader_header(record), self.overview.verticalScrollBar().value())
        self.search_icon.setIcon(ui_icon('search', icon_color, 17))

    def set_theme(self, name):
        t = palette(name)
        previous = palette(self.settings['theme'])
        if previous == t:
            return
        old_day = self.settings['day_theme']
        self.settings['theme'] = t.name
        if not t.dark:
            self.settings['day_theme'] = t.name
        try:
            self.write_settings()
        except OSError as error:
            self.settings.update(theme=previous.name, day_theme=old_day)
            self.theme_options[previous.name].setChecked(True)
            QMessageBox.warning(self, 'Цветовая тема', f'Не удалось сохранить тему.\n{error}')
            return
        # Recolor the existing view without reopening messages or losing selection.
        if previous.dark != t.dark:
            role = Qt.ItemDataRole.UserRole + 1
            for i in range(self.mail_list.count()):
                item = self.mail_list.item(i)
                data = item.data(role)
                if data:
                    item.setData(role, dict(data, dark=t.dark))
        self.theme()

    def toggle_theme(self):
        self.set_theme(self.settings['day_theme'] if palette(self.settings['theme']).dark else DARK_THEME)
    def write_settings(self):
        with self.settings_lock:
            tmp=self.config.with_suffix('.tmp');tmp.write_text(json.dumps(self.settings,ensure_ascii=False,indent=2),encoding='utf-8');tmp.replace(self.config)
    def change_windows_startup(self, enabled):
        try:
            set_startup_enabled(enabled)
        except OSError as error:
            self.windows_startup.blockSignals(True)
            self.windows_startup.setChecked(not enabled)
            self.windows_startup.blockSignals(False)
            QMessageBox.warning(self,'Автозапуск MailPilot',str(error))

    def change_mail_notifications(self, enabled):
        self.settings['notify_new_mail'] = enabled
        try:
            self.write_settings()
        except OSError as error:
            self.settings['notify_new_mail'] = not enabled
            self.notify_new_mail.blockSignals(True)
            self.notify_new_mail.setChecked(not enabled)
            self.notify_new_mail.blockSignals(False)
            QMessageBox.warning(self,'Уведомления MailPilot',str(error))
            return
        if not enabled:
            self.pending_mail_notifications.clear()
            if self.mail_notification_popup is not None:self.mail_notification_popup.close()

    def change_mail_notification_sound(self):
        previous=self.settings['mail_notification_sound']
        sound=self.mail_notification_sound.currentData()
        self.settings['mail_notification_sound']=sound
        try:
            self.write_settings()
        except OSError as error:
            self.settings['mail_notification_sound']=previous
            self.mail_notification_sound.blockSignals(True)
            self.mail_notification_sound.setCurrentIndex(self.mail_notification_sound.findData(previous))
            self.mail_notification_sound.blockSignals(False)
            QMessageBox.warning(self,'Уведомления MailPilot',str(error))
        self.preview_notification_sound.setEnabled(self.mail_notification_sound.currentData()!='silent')

    def preview_mail_notification_sound(self):
        from notification_sound import play_sound
        sound=self.mail_notification_sound.currentData()
        if sound!='silent' and not play_sound(sound):
            self.note('Не удалось воспроизвести звук уведомления')

    def show_new_mail_notification(self, identities):
        if self.closing or not self.settings['notify_new_mail']:
            return
        self.pending_mail_notifications.update(identities)
        self.present_mail_notifications()

    def present_mail_notifications(self):
        if self.mail_notification_popup is not None or not self.pending_mail_notifications:
            return
        from notification_preview import MailPreviewPopup
        from notification_sound import notifications_allowed, play_sound

        identities=self.pending_mail_notifications.copy()
        self.pending_mail_notifications.clear()
        screen=self.screen() or QApplication.primaryScreen()
        if not self.isVisible() and self.tray_icon is not None:
            icon_area=self.tray_icon.geometry()
            if icon_area.isValid():
                screen=QApplication.screenAt(icon_area.center()) or screen
        if self.closing or not screen or not self.settings['notify_new_mail'] or not notifications_allowed():
            return
        records=sorted((self.records[identity] for identity in identities if identity in self.records
                        and not self.outside_work(self.records[identity])),
                       key=lambda record:(record['date'],record['id']),reverse=True)
        if not records:return
        popup=MailPreviewPopup(self,records,dark=palette(self.settings.get('theme')))
        self.mail_notification_popup=popup
        popup.letter_clicked.connect(self.open_mail_from_notification)
        popup.inbox_clicked.connect(self.open_mail_from_notification)
        popup.dismissed.connect(self.mail_notification_dismissed)
        popup.show_at_edge(screen)
        sound=self.settings['mail_notification_sound']
        if sound!='silent':play_sound(sound)

    def mail_notification_dismissed(self):
        self.mail_notification_popup=None
        if self.pending_mail_notifications and not self.closing:
            QTimer.singleShot(0,self.present_mail_notifications)

    def open_mail_from_notification(self, identity=None):
        if self.closing:return
        if identity is not None and identity not in self.records:
            self.note('Письмо больше не найдено в реестре')
            return
        self.restore_main_window()
        if identity is not None:
            busy=self.worker is not None
            self.open_task_message(identity)
            if busy:self.show_record(self.records[identity])
            return
        self.reset_quick_filters()
        self.search.blockSignals(True);self.search.clear();self.search.blockSignals(False)
        for i in range(self.folder_list.count()):
            item=self.folder_list.item(i)
            if item.data(Qt.ItemDataRole.UserRole)==self.settings['inbox']:
                self.folder_list.blockSignals(True);self.folder_list.setCurrentItem(item);self.folder_list.blockSignals(False)
                self.select_folder(item,None)
                return
        self.show_project_filter(0)

    def update_mail_account(self):
        account = self.settings['account']
        if hasattr(self, 'rules_panel'):self.rules_panel.refresh()
        self.account_label.setText(account or 'Почта не подключена')
        self.account_label.setToolTip(self.account_label.text())
        self.rail.account.setText(initials(account.split('@')[0].replace('.', ' ')) if account else '@')
        provider=(self.settings.get('mail_profile') or {}).get('provider','mailru')
        service=PROVIDERS.get(provider,'Почта') if provider!='custom' else 'IMAP'
        self.rail.account.setToolTip(self.account_label.text()+' · Подключение почты')
        self.rail.folders.setToolTip('Почтовые папки и черновики')
        self.connection_status.setText(service if account else 'Подключить почту')
        self.web_button.setVisible(bool(account) and provider=='mailru')
        t = palette(self.settings.get('theme'))
        ready = bool(account and self.password.text())
        self.connection_status.setToolTip(self.account_label.text() if ready else 'Подключить почту')
        self.connection_status.setIcon(ui_icon('dot',t.accent if ready else t.muted,12))
        if hasattr(self, 'settings_account'):
            self.settings_account.setText(account or 'Почта не подключена')
        label = ('Подключение ' if account and self.password.text() else 'Подключить ')+service
        if not account:label='Подключить почту'
        self.mail_connection_button.setText(label)
        self.mail_connection_button.setAccessibleName(label)
        self.update_import_button()

    def update_import_button(self):
        if not self.store or self.startup_loading or self.worker:return
        pending=bool(self.settings['account']) and not mail_loaded(self.store,self.settings)
        self.sync_button.setText('Загрузить письма' if pending else '')
        self.sync_button.setFixedWidth(self.sync_button.sizeHint().width()+10 if pending else 36)
        self.sync_button.setAccessibleName('Загрузить письма' if pending else 'Обновить почту')
        self.sync_button.setToolTip('Выбрать дату первой загрузки  ·  F5' if pending else 'Обновить почту  ·  F5')
        if pending:self.sync_state.setText('Первая загрузка ждёт выбора даты')

    def open_mail_connection(self):
        if self.worker or self.store is None:
            self.note('Дождитесь окончания обновления почты')
            return False
        account = self.settings['account'] or self.store.meta('account')
        dialog = MailConnectionDialog(self, account, self.password.text(), self.settings['remember_mail_password'])
        try:
            return dialog.exec() == QDialog.DialogCode.Accepted
        finally:
            dialog.password.clear()
            dialog.deleteLater()

    def validate_mail_account(self, account):
        bound = self.store.meta('account')
        if bound and account != bound:
            raise ValueError('Эта база относится к '+bound+'. Для другого ящика нужна отдельная установка данных.')

    def save_mail_connection(self, account, password, remember, config=None):
        account=validate_address(account)
        self.validate_mail_account(account)
        config=normalize(config)
        password=password_for(config,password)
        if self.worker or self.task_link.running():
            raise ValueError('Дождитесь окончания обновления почты или задач.')
        previous=self.settings.copy()
        scope=credential_scope(config)
        try:old_scope=credential_scope(previous.get('mail_profile'))
        except ValueError:old_scope=None
        if remember:
            self.creds.save(account,password,*scope)
        else:
            self.creds.forget(account,*scope)
        self.settings.update(account=account,remember_mail_password=remember,mail_profile=config)
        try:
            self.write_settings()
        except OSError:
            self.settings.clear()
            self.settings.update(previous)
            raise
        self.password.setText(password)
        self._online_attempted=set()
        self.update_mail_account()
        self.task_link.status()
        self.task_link.request()
        self.note('Данные подключения почты сохранены')
        if old_scope is not None and previous['account'] and (scope!=old_scope or account!=previous['account']):
            try:self.creds.forget(previous['account'],*old_scope)
            except OSError:self.note('Windows не удалось удалить предыдущий пароль. Проверьте сохранённые данные.')

    def save_settings(self):
        if self.worker:return
        values={k:e.text().strip() for k,e in self.fields.items()}
        try:
            date.fromisoformat(values['since'])
            if any(internal_folder(values[key]) for key in WORK_FOLDER_SETTINGS):
                raise ValueError('Выберите рабочие папки для получения и сортировки писем.')
            account=self.settings['account'];self.validate_mail_account(account)
            if office:
                office.save_settings(self,values)
            self.settings.update(discover(values));self.settings['auto_sync']=self.auto.isChecked();self.settings['analysis_mode']=self.analysis_mode.currentData();self.write_settings()
            self.period_date.setText(self.settings['since']);self.note('Настройки сохранены');return True
        except Exception as e:QMessageBox.warning(self,'Настройки',str(e));return False
    def forget_password(self):
        if self.worker:return
        if self.settings['account']:self.creds.forget(self.settings['account'],*credential_scope(self.settings.get('mail_profile')))
        self.password.clear();self.update_mail_account();self.note('Сохранённый пароль удалён')
    def note(self,text):
        self.stage.setText(text[:160]);self.stage.setToolTip(text);self.log.append(datetime.now().strftime('%H:%M:%S')+'  '+text);self.log=self.log[-200:]
        if self.startup_loading or text.startswith('Готово к работе.'):
            try:
                with (DATA/'startup-timing.log').open('a',encoding='utf-8') as log:log.write(datetime.now().isoformat()+' '+text+'\n')
            except OSError:pass
    def job(self,fn):
        if self.worker:return
        self.set_busy_status(True)
        self.started=time.monotonic();self.progress.setRange(0,0);self.pause.setEnabled(True);self.stop.setEnabled(True)
        for b in self.actions+[self.sync_button,self.save_card]:b.setEnabled(False)
        self.compose_button.setEnabled(not self.startup_loading)
        self.period_date.setEnabled(False);self.worker=Worker(fn,self.password.text());self.worker.progress.connect(self.note);self.worker.letter.connect(self.letter_progress);self.worker.record_ready.connect(self.queue_live);self.worker.finished_job.connect(self.done);self.worker.start()
        self.tasks_page.setEnabled(False)
    def letter_progress(self,folder,index,total):
        self.letter_label.setText(f'{folder}: {index} / {total}');self.progress.setRange(0,total);self.progress.setValue(index-1)
    def done(self,kind,text):
        # Wait only after run emitted its terminal signal; no network wait here.
        worker=self.worker;worker.wait();self.worker=None;self.period_date.setEnabled(True);self.progress.setRange(0,100);self.progress.setValue(100 if kind=='done' else 0)
        if getattr(worker,'detected_sent_folder',None)==self.settings['sent']:
            self.fields['sent'].setText(self.settings['sent'])
        self.tasks_page.setEnabled(True)
        self.set_busy_status(False)
        if self.sending_dialog is not None:
            dialog=self.sending_dialog;self.sending_dialog=None
            delivered=getattr(worker,'delivered',False);dialog.finish_send(delivered,getattr(worker,'delivery_blocked',False))
            if delivered:
                values=dialog.snapshot()
                try:remember_recipients(self.store,values['to'],values['cc'])
                except Exception as e:self.note('Письмо отправлено; адресаты не сохранены в подсказках: '+str(e))
            if delivered and kind=='done':text='Письмо отправлено и сохранено в «Отправленных»'
        self.pause.setEnabled(False);self.stop.setEnabled(False);self.pause.setText('Пауза')
        for b in self.actions+[self.sync_button,self.save_card]:b.setEnabled(True)
        if self.startup_loading and kind=='done' and hasattr(self,'startup_rows'):
            self.startup_loading=False
            self.settings['data_version']=VERSION;self.write_settings()
            for widget in (self.nav,self.rail,self.search,self.pages):widget.setEnabled(True)
            text=f'Готово к работе. Подготовка базы: {time.perf_counter()-self.startup_start:.1f} с'
        elif self.startup_loading:
            self.startup_failed=True;self.startup_loading=False
            for b in self.actions+[self.sync_button,self.save_card]:b.setEnabled(False)
        first_load = hasattr(self,'startup_rows')
        if office and hasattr(worker,'projection'):
            office.apply_history(self,worker)
        if hasattr(worker,'mail_notification_source') or first_load or getattr(worker,'task_edited',False):
            self.task_link.request()
        self.live_pending.clear();self.note(text);self.refresh()
        if self.startup_failed and self.pages.currentWidget() is self.dashboard:
            self.dashboard.refresh()
        if first_load and self.pages.currentWidget() is self.dashboard:
            QTimer.singleShot(0,self.dashboard.animate)
        notification_letters = getattr(worker, 'notification_letters', ())
        if notification_letters:
            self.show_new_mail_notification(notification_letters)
        if kind=='done' and getattr(worker,'online_identity',None)==self.selection and self.selected():self.queue_open_read(self.selected())
        callback=getattr(worker,'online_callback',None)
        if kind=='done' and callback and self.selection==getattr(worker,'online_identity',None):QTimer.singleShot(0,callback)
        if kind=='error':
            self.sync_state.setText('Операция не завершена — см. журнал')
            if self.isVisible() and not self.closing:
                QMessageBox.warning(self,'Операция не завершена',text)
        if self.closing:self.close()
    def tick(self):
        if self.worker:
            seconds=int(time.monotonic()-self.started);self.elapsed.setText(f'{seconds//60:02d}:{seconds%60:02d}')
        elif (not self.closing and self.isVisible() and self.workspace_scope
              and self.workspace_scope[1] != datetime.now(MSK).date()):
            self.render_current_view()
    def pause_job(self):
        if self.worker:self.worker.paused=not self.worker.paused;self.pause.setText('Продолжить' if self.worker.paused else 'Пауза');self.note('Пауза после текущего этапа' if self.worker.paused else 'Продолжаю обработку')
    def stop_job(self):
        if self.worker:self.worker.cancel=True;self.note('Останавливаю после текущего этапа')
    def extractor(self,worker):
        if not hasattr(worker,'extractor'):
            def progress(text):worker.checkpoint();worker.progress.emit(text)
            worker.extractor=Extractor(self.settings['tesseract'],self.settings['tessdata'],progress=progress)
        return worker.extractor
    def process(self,raw,worker,location=None,force=False,received=None,with_ai=False,with_attachments=False):
        started=time.perf_counter()
        worker.checkpoint();identity=message_identity(raw)
        if location:self.store.db.execute('INSERT OR IGNORE INTO server_letters VALUES (?)',(identity,))
        remote,conflict=self.store.value(identity,'analysis',{})
        receipt_key = 'received:' + identity
        synced_receipt = remote.get('date') if remote.get('server_receipt') else ''
        first_receipt = self.store.meta(receipt_key) or synced_receipt or received
        receipt_update = bool(first_receipt and remote.get('direction') in ('Входящее', 'Не определено')
                              and (first_receipt != synced_receipt or remote['direction'] == 'Не определено'))
        current_analysis = (all(key in remote for key in (*ORIGINAL_KEYS, *WORKFLOW_KEYS))
                            and isinstance(remote.get('review_requested'), bool) and not receipt_update)
        row=self.store.db.execute('SELECT payload FROM letters WHERE id=?',(identity,)).fetchone()
        local=json.loads(row[0]) if row else {}
        if current_analysis and not force:
            if first_receipt and remote['direction'] == 'Входящее':
                self.store.set_meta(receipt_key,first_receipt)
            if local:
                record=Record(**local)
                if not record.body:record.body=original_text(raw)
                self.store.put(record,raw,location)
                worker.progress.emit('Письмо уже проанализировано; обновлена запись папки');self.emit_record(worker,identity);return
            record=analyze(raw,self.settings['account'],Extractor(),{'analysis_mode':'fast','attachments_mode':'on_demand'})
            self.store.hydrate(record,raw,location,remote);worker.progress.emit('Использован сохранённый локальный анализ')
        else:
            settings=dict(self.settings)
            settings['attachments_mode']='extract' if with_attachments else 'on_demand'
            baseline = getattr(worker, 'mail_notification_baseline', None)
            settings['route_pdf'] = bool(
                location and received and (location[1]==settings.get('inbox') or
                                           (office and location[1]==settings.get('destination')))
                and (received_since(received, baseline)
                     or received[:10] >= (datetime.now(MSK).date() - timedelta(days=7)).isoformat())
            )
            rule_fields = None
            if (not remote and not local and not force and location and location[1]==settings['inbox']
                    and isinstance(getattr(worker, 'incoming_rules', None), list) and worker.incoming_rules
                    and received_since(received, baseline)):
                rule_fields = settings['_rule_fields'] = ['', []]
            if with_ai:settings['analysis_mode']='full'
            if office:
                covers=office.source_hook(settings,location)
            record=analyze(raw,self.settings['account'],self.extractor(worker),settings,worker.progress.emit,cache=self.analysis_cache)
            cached_attachment_project = remote.get('attachment_project')
            if (not conflict and cached_attachment_project and not record.attachment_project
                and record.project in ('Без объекта','Проверить', cached_attachment_project)
                and record.body_project in ('', cached_attachment_project)):
                record.project=record.attachment_project=cached_attachment_project
                record.evidence=remote['evidence']
                record.invitation=record.invitation or remote.get('invitation') or {}
            # Reanalysing the same message without its PDF must keep the revision
            # already read from the cover, including analyses saved by 0.6.16.
            cached_pdf_review = remote.get('review_from_pdf') or remote.get('approved_rd') or (cached_attachment_project
                                and not remote.get('body_project') and remote.get('review_requested'))
            if (not conflict and cached_pdf_review and not (record.review_from_pdf or record.approved_rd)
                and not (remote.get('review_result') and record.review_requested)
                and record.project == remote.get('project')):
                record.review_requested=remote.get('review_requested') is True
                record.approved_rd=remote.get('approved_rd') is True
                record.review_result=remote.get('review_result') is True
                record.action=remote['action']
                record.summary=remote['summary']
                record.review_sets=list(remote.get('review_sets') or ())
                record.review_from_pdf=bool(record.review_sets)
            if not with_attachments and remote:
                if record.project in ('Без объекта','Проверить') and remote.get('project'):
                    record.project=remote['project'];record.evidence=remote['evidence']
                if not record.outgoing_number and remote.get('outgoing_number'):
                    record.outgoing_number=remote['outgoing_number']
                    record.original_date=remote.get('original_date') or record.original_date
                if not record.contractor:
                    record.contractor=remote.get('contractor') or local.get('contractor') or ''
                if not record.review_from_pdf:
                    record.review_sets=list(dict.fromkeys([*(remote.get('review_sets') or []),*(record.review_sets or [])]))[:40]
                if local.get('text'):
                    record.text=local['text']
                    record.attachments=local.get('attachments') or record.attachments
            if (settings.get('analysis_mode')=='fast' and not record.review_from_pdf
                and remote.get('summary_mode','').startswith('Локальная модель')):
                record.summary=remote['summary'];record.summary_mode=remote['summary_mode']
                record.warnings.extend(w for w in remote.get('warnings',[]) if w.startswith('Модель получила') and w not in record.warnings)
            worker.checkpoint()
            if record.direction == 'Входящее':
                record.date = first_receipt or remote.get('date') or record.date
                if first_receipt:
                    self.store.set_meta(receipt_key,first_receipt)
            self.store.save_analysis(record,raw,location)
            if office and covers:
                office.save_evidence(self.store.db,record,covers)
            if rule_fields is not None and (not office or office.accept_rules(self.store.one(identity))):
                rule=mail_rules.prepare(worker, location, received, self.store.one(identity), rule_fields)
                if rule and rule.get('project') and (not office or office.allow_label(record,rule['project'])):
                    self.store.change(identity,'project',rule['project'])
                    worker.progress.emit(f"Правило «{rule['name']}» назначило объект «{rule['project']}»")
        arrival = (location,received) if location and not force and not remote and not local else None
        self.emit_record(worker,identity,arrival=arrival)
        worker.progress.emit(f'Письмо обработано: {time.perf_counter()-started:.1f} с')
    def emit_record(self,worker,identity,*,arrival=None):
        # Database reads happen in the same worker that saved the letter.
        record = self.store.one(identity)
        baseline = getattr(worker, 'mail_notification_baseline', None)
        if (record and arrival and isinstance(baseline, str) and arrival[0][:2]==worker.mail_notification_source
                and (not office or office.notify(self, record))
                and new_incoming_since(record, arrival[1], baseline)):
            self.store.mark_new_incoming(identity)
            record['new_incoming']=True
            if worker.mail_notification_enabled:worker.notification_letters.append(identity)
        worker.record_ready.emit((record,self.store.locations(identity)))
        return record
    def queue_live(self,payload):
        record,locations=payload
        if record:
            identity=record['id']
            if record.pop('new_incoming',False):self.new_incoming_ids.add(identity)
            self.live_pending[identity]=(record,locations)
    def flush_live(self):
        if not self.live_pending or self.startup_loading or self.store is None:return
        pending=self.live_pending;self.live_pending={}
        for identity,(record,locations) in pending.items():
            old=self.records.get(identity,{})
            for key in ('server_seen','server_flagged'):
                if key in old:record[key]=old[key]
            self.records[identity]=record
            if self.registry_index is not self.records:
                self.registry_index[identity]=record
            for ids in self.folder_ids.values():ids.discard(identity)
            for loc in locations:self.folder_ids.setdefault(loc[1],set()).add(identity)
            account=self.settings['account'].casefold()
            inbox=self.settings['inbox']
            if any(loc[0].casefold()==account and loc[1]==inbox for loc in locations):
                self.triage_inbox_ids.add(identity)
            else:self.triage_inbox_ids.discard(identity)
            if locations:
                self.managed_ids.add(identity);self.active_ids.add(identity)
            else:self.active_ids.discard(identity)
        self.update_workspace_counts()
        if self.pages.currentIndex()==0:self.render_mail(preserve_scroll=True)
        else:self.render_current_view()
    def render_mail(self, *, preserve_scroll=False):
        bar=self.mail_list.verticalScrollBar();scroll=bar.value();limit=max(50,self.mail_list.count()) if preserve_scroll else 50
        bar.blockSignals(True)
        anchor=self.mail_list.itemAt(5,5) if preserve_scroll and scroll>0 else None
        anchor_id=anchor.data(Qt.ItemDataRole.UserRole) if anchor else None
        selected_ids={item.data(Qt.ItemDataRole.UserRole) for item in self.mail_list.selectedItems()}
        self.visible_rows=self.filtered()
        self.update_mail_panels()
        self.triage_hint.setVisible(self.filter==CHECK)
        if self.filter==CHECK:
            self.triage_hint.setText(WORK_FILTER_HINTS[CHECK] if self.visible_rows or self.search.text().strip()
                                     else 'Сейчас нет новых писем, которые нужно уточнить.')
        self.mail_list.blockSignals(True);self.mail_list.clear()
        while self.mail_list.count()<min(limit,len(self.visible_rows)):self.append_mail_page()
        self.restore_mail_selection(selected_ids)
        self.mail_list.blockSignals(False)
        if preserve_scroll:
            bar.setValue(scroll)
        if anchor_id:
            for i in range(self.mail_list.count()):
                item=self.mail_list.item(i)
                if item.data(Qt.ItemDataRole.UserRole)==anchor_id:
                    self.mail_list.scrollToItem(item,QListWidget.ScrollHint.PositionAtTop);break
        bar.blockSignals(False)
        if preserve_scroll:return
        selected=self.selection
        keep_open=(self.filter in ('Непрочитанные',WORK,READ) or self.quick_filters['new'].isChecked()) and self._keep_read_context==(selected,self.selected_folder) and selected in self.records
        if keep_open or any(r['id']==selected for r in self.visible_rows):
            if not self.worker:self.show_record(self.records[selected])
        else:
            self.selection = None
            self.reader_stack.setCurrentWidget(self.day_view)
            self.card_fields.hide()
            self.subject.setText('Выберите письмо')
            self.subject.setToolTip('')
            self.reader_badges.hide()
            self.reader_metadata.hide()
            self.overview.clear()
            self.source.clear()
            self.attachments.clear()
            self.due_banner.hide()
            self.resolve_button.hide()
            self.update_message_actions()
    def analyze_selected_attachments(self):
        if self.worker:return
        record=self.selected()
        if not record:return
        if not request_original(self,record,self.analyze_selected_attachments,force=True):return
        raw=self.store.raw(record['id'])
        self.job(lambda w:self.process(raw,w,force=True,with_attachments=True))
    def import_files(self):
        if self.worker or not self.save_settings():return
        paths,_=QFileDialog.getOpenFileNames(self,'Импорт писем','','Письма (*.eml)')
        if not paths:return
        def work(w):
            for i,p in enumerate(paths):w.letter.emit('Импорт',i+1,len(paths));w.progress.emit(f'Импорт: письмо {i+1} из {len(paths)}');self.process(Path(p).read_bytes(),w)
        self.job(work)
    def reanalyze(self):
        if self.worker or not self.save_settings():return
        records=self.store.all()
        account=self.settings['account'];password=self.password.text()
        def work(w):
            without_original=0
            for i,r in enumerate(records):
                w.checkpoint()
                w.letter.emit('Анализ',i+1,len(records));w.progress.emit(f'Анализ: письмо {i+1} из {len(records)}')
                raw=self.store.raw(r['id'])
                if not raw:
                    if not self.store.locations(r['id']) or not account or not password:
                        without_original+=1
                        continue
                    box=connect_mail(Mailbox,self.settings,account,password)
                    try:raw=original_from_server(self.store,box,r['id'],checkpoint=w.checkpoint)
                    finally:box.close()
                self.process(raw,w,force=True)
            if without_original:
                w.progress.emit(f'Записей без доступного оригинала: {without_original}. Они сохранены в реестре.')
        self.job(work)
    def manual_sync(self):
        if self.worker or not self.store or self.startup_failed:return
        if not self.settings['account'] or not self.password.text():
            if not self.open_mail_connection():return
        if not mail_loaded(self.store,self.settings):
            dialog=InitialMailDialog(self,self.period_date.text(),self.auto.isChecked())
            try:
                if dialog.exec()!=QDialog.DialogCode.Accepted:return
                self.fields['since'].setText(dialog.since.text())
                self.period_date.setText(dialog.since.text())
                self.auto.setChecked(dialog.automatic.isChecked())
            finally:dialog.deleteLater()
        self.sync()

    def sync(self,*,automatic=False):
        if self.worker:return
        if not self.settings['account'] or not self.password.text():return
        if automatic and not mail_loaded(self.store,self.settings):return
        if not self.save_settings():return
        self._online_attempted=set()
        account=self.settings['account'];password=self.password.text()
        self.sync_state.setText('Обновление почты…')
        def work(w):
            inbox = self.settings['inbox']
            baseline_key = f'mail_notification_baseline:{account.casefold()}:{inbox}'
            # Keep the sync's start time so mail delivered during this refresh can
            # still notify when the next refresh discovers it.
            started_sync = datetime.now(MSK).replace(microsecond=0).isoformat()
            w.mail_notification_source = (account, inbox)
            w.mail_notification_baseline = self.store.meta(baseline_key)
            w.incoming_rules = mail_rules.get_rules(self) if mail_loaded(self.store,self.settings) else []
            w.rule_queue = []
            w.rule_errors = 0
            since=self.settings['since']
            if automatic:
                since=background_start(since,w.mail_notification_baseline)
            w.mail_notification_enabled = bool(self.settings.get('notify_new_mail'))
            w.notification_letters = []
            w.progress.emit('Подключаюсь к почтовому серверу');box=connect_mail(Mailbox,self.settings,account,password)
            released=0
            confirmed_folders=set()
            def loading_progress(text):w.checkpoint();w.progress.emit(text)
            box.progress=loading_progress
            try:
                w.checkpoint()
                # Bind only after the server has accepted the account, before importing mail.
                if not self.store.meta('account'):self.store.set_meta('account',account)
                inventory=None
                try:
                    inventory=[folder for folder in box.list_folders() if not internal_folder(folder['name'])]
                    self.store.set_meta('mail_folders',json.dumps(inventory,ensure_ascii=False))
                except Cancelled:raise
                except Exception as e:
                    w.progress.emit('Список папок недоступен: '+str(e))
                    box.fetch_issues.append('Не прочитан список папок')
                if inventory is not None:
                    names={f['name'] for f in inventory}
                    sent=sent_folder(inventory,self.settings['sent'])
                    if sent!=self.settings['sent']:
                        self.settings['sent']=sent;self.write_settings()
                        w.detected_sent_folder=sent
                    if names:
                        self.store.db.execute('DELETE FROM locations WHERE account=? AND folder NOT IN ('+','.join('?' for _ in names)+')',(account,*names))
                        self.store.db.commit()
                folders=dict.fromkeys(self.settings[key] for key in WORK_FOLDER_SETTINGS)
                for folder in folders:
                    if not folder or internal_folder(folder):continue
                    if office and inventory is not None and folder==self.settings['destination'] and folder not in names:
                        continue
                    count=0
                    try:
                        if inventory is not None:box.reconcile(folder,self.store)
                        while True:
                            loaded=pending=0
                            for raw,loc,pending in box.fetch(folder,since,self.store,batch_size=20):
                                total=count+pending-loaded
                                loaded+=1;count+=1
                                w.letter.emit(folder,count,total)
                                w.progress.emit(f'{folder}: письмо {count} из {total}')
                                self.process(raw,w,loc,received=box.received.get(loc))
                            if loaded<500 or loaded>=pending:break
                    except FolderUnavailable:
                        if folder==self.settings['inbox']:raise
                        w.progress.emit('Папка '+folder+' недоступна; проверьте её имя в настройках.')
                        box.fetch_issues.append('Недоступна папка '+folder)
                        continue
                    if inventory is not None:
                        try:
                            read_flags(box,folder,self.store)
                            released+=self.store.release_folder_originals(account,folder,loading_progress)
                            confirmed_folders.add(folder)
                        except Cancelled:raise
                        except Exception as e:w.progress.emit('Не обновлены отметки папки '+folder+': '+str(e));box.fetch_issues.append('Не обновлены отметки папки '+folder)
                    if folder==inbox and w.rule_queue:
                        mail_rules.apply_server_actions(self,box,w,inventory)
                if self.store.online and confirmed_folders:
                    def has_server_copy(raw,folder):
                        if folder not in confirmed_folders:return False
                        return any(loc[:2]==(account,folder) for loc in self.store.locations(message_identity(raw)))
                    released+=release_sent_spools(DATA/'outgoing',account,has_server_copy)
                if self.store.online and self.store.db.execute('PRAGMA freelist_count').fetchone()[0]*self.store.db.execute('PRAGMA page_size').fetchone()[0]>32*1024*1024:
                    w.checkpoint()
                    w.progress.emit('Уменьшаю файл базы: остаются анализ и поисковый индекс')
                    if not self.store.compact():
                        w.progress.emit('Сжатие базы отложено: мало свободного места')
                if released:
                    w.progress.emit(f'Удалены подтверждённые локальные копии: {released/1024/1024:.1f} МБ. Оригиналы остались на сервере.')
                if office:
                    office.sort_incoming(self,box,w)
                w.checkpoint()
                issues=getattr(box,'fetch_issues',[])
                if isinstance(issues,list) and issues:raise RuntimeError(f'Загрузка завершена частично: обнаружено {len(issues)} проблем чтения почты или отметок. Остальные письма обработаны. Подробности в журнале; повторите обновление почты.')
                w.checkpoint()
                if office:
                    office.update_history(self,box,w,inventory,since)
                self.store.set_meta('last_mail_source',source_key(self.settings))
                self.store.set_meta(baseline_key, started_sync)
                self.store.set_meta('last_mail_sync',datetime.now(MSK).isoformat())
                if w.rule_errors:
                    w.result_message = f'Почта обновлена. Проверьте правила в журнале. Ошибок: {w.rule_errors}'
            finally:box.close()
        self.job(work)
    def auto_sync(self):
        if (self.store is not None and not self.closing and not self.startup_loading and not self.startup_failed
                and not self.worker and not self.tasks_page.dragging and self.settings.get('auto_sync')
                and self.password.text() and not QApplication.activeModalWidget() and mail_loaded(self.store,self.settings)):
            self.sync(automatic=True)
    def in_work_period(self,record):
        identity=record['id']
        if identity in self.managed_ids and identity not in self.active_ids:return False
        return not record['date'] or record['date'][:10]>=self.settings['since']
    def outside_work(self,record):
        return bool(office and office.excluded(self,record))
    def workspace_category(self,record,seen,today=None):
        if self.outside_work(record):return ''
        meeting = getattr(self, 'meeting_changes', {}).get(record['id'])
        if meeting:
            notice = meeting['event_updates'][-1]
            if record['id'] == notice['id'] and notice['action'] == 'move':
                record = dict(record, invitation=meeting['invitation'], state=meeting['state'],
                              project=meeting['project'])
            elif record.get('invitation'):
                # The original stays in the mailbox but is no longer an active invitation.
                record = dict(record, state='Завершено')
        category=work_category(record,seen,today)
        if category==CHECK:
            identity=record['id']
            if (identity not in self.triage_inbox_ids or identity in self.triage_done_ids
                or not record.get('server_receipt')
                or not new_incoming_since(record,record['date'],self.triage_since)):
                return ''
        return category
    def update_work_buttons(self):
        today=datetime.now(MSK).date()
        counts={name:0 for name in self.work_buttons}
        for record in self.records.values():
            if not self.in_work_period(record):continue
            category=self.workspace_category(record,self.message_seen(record),today)
            if category:
                counts[category]+=1
                if category in WORK_CATEGORIES:counts[WORK]+=1
        for name,control in self.work_buttons.items():
            control.setText(f'{FILTER_LABELS[name]} · {counts[name]}' if counts[name] else FILTER_LABELS[name])
    def registry_records(self):
        query=self.search.text().strip()
        direction=self.registry_direction.currentText() if self.registry_direction.currentIndex() else ''
        project=self.registry_project.currentText() if self.registry_project.currentIndex() else ''
        extra_filter=self.registry_page.record_filter()
        return self.table.ordered(r for r in (getattr(self,'registry_index',None) or self.records).values()
                       if (not direction or r['direction']==direction) and (not project or r['project']==project)
                       and extra_filter(r)
                       and (not self.registry_rd_only.isChecked() or r.get('review_sets'))
                       and (not query or matches(r,query)))
    def filtered(self):
        query=self.search.text().strip();result=[];today=datetime.now(MSK).date()
        unread = self.quick_filters['new'].isChecked()
        attached = self.quick_filters['clip'].isChecked()
        newest = not self.quick_filters['sort'].isChecked()
        refine=self.mail_conditions.criteria()
        for r in sorted(self.records.values(),key=lambda r:(r['date'],r['id']),reverse=newest):
            opening_from_register=self.filter=='Все' and not self.selected_folder and r['id']==self.selection
            if not self.in_work_period(r) and not opening_from_register:continue
            if self.selected_folder and r['id'] not in self.folder_ids.get(self.selected_folder,set()):continue
            if (self.filter=='Непрочитанные' or unread) and self.message_seen(r,self.selected_folder):continue
            if attached and not r['attachments']:continue
            if self.filter=='С объектом' and not project_name(r):continue
            if self.filter=='Без объекта' and project_name(r):continue
            if self.filter=='С вложениями' and not r['attachments']:continue
            if office and self.filter in office.FILTERS and not office.matches(self.filter,r):continue
            if self.filter=='Сроки' and (self.outside_work(r) or not r.get('due') or r['state']=='Завершено'):continue
            if self.filter in self.work_buttons:
                category=self.workspace_category(r,self.message_seen(r,self.selected_folder),today)
                if self.filter==WORK:
                    if category not in WORK_CATEGORIES:continue
                elif category!=self.filter:continue
            if self.filter=='Входящие' and r['direction']!='Входящее':continue
            if self.filter=='Исходящие' and r['direction']!='Исходящее':continue
            if self.filter=='Важные' and not r['important']:continue
            if refine and not refine(r):continue
            if query and not matches(self.registry_index.get(r['id'],r),query):continue
            result.append(r)
        return result
    def refresh_day(self):
        today = datetime.now(MSK).date()
        days = {(today-timedelta(days=i)).isoformat():0 for i in range(6,-1,-1)}
        for r in self.records.values():
            day = (r.get('date') or '')[:10]
            if day in days and r.get('direction')=='Входящее' and self.in_work_period(r) and not self.outside_work(r):
                days[day] += 1
        self.day_view.refresh(today,self.tasks_page.tasks,list(days.values()),palette(self.settings.get('theme')))

    def update_bell(self):
        unread=sum(r.get('direction')=='Входящее' and not self.outside_work(r) and self.in_work_period(r) and not self.message_seen(r)
                   for r in self.records.values())
        self.bell.setToolTip(f'Непрочитанные входящие · {unread}')
        self.bell_dot.setVisible(unread>0)

    def update_workspace_counts(self):
        today=datetime.now(MSK).date()
        self.workspace_scope=(self.settings['since'],today)
        self.update_folder_counts()
        self.update_bell()
        self.update_tasks()
        self.refresh_day()
        self.update_work_buttons()
        deadlines=[deadline_view(r,today) for r in self.records.values()
                   if r.get('due') and r['state']!='Завершено' and not self.outside_work(r)]
        self.urgent_button.setText(f'Сроки: {len(deadlines)}')
        self.urgent_button.setToolTip(
            f'Срочно: {sum(view["urgent"] for view in deadlines)} · Просрочено: {sum(view["overdue"] for view in deadlines)}'
        )
    def render_current_view(self):
        self.search_hint(self.search.text())
        page=self.pages.currentIndex()
        active=self.filter if page==0 and self.selected_folder is None else None
        self.all_letters.setChecked(active=='Все' and not self.quick_filters['new'].isChecked())
        for mode,control in self.direction_tabs.items():control.setChecked(active==mode)
        if page==0:
            self.mail_conditions.direction(self.filter=='Исходящие' or self.selected_folder==self.settings['sent'])
        for name,control in self.work_buttons.items():control.setChecked(name==active)
        if self.workspace_scope is None or self.startup_loading or self.startup_failed:
            if self.pages.currentWidget() is self.dashboard:
                self.dashboard.refresh()
            return
        if self.workspace_scope!=(self.settings['since'],datetime.now(MSK).date()):
            self.update_workspace_counts()
        if page==0:self.render_mail()
        elif page==1:self.render_registry()
        elif self.pages.currentWidget() is self.dashboard:self.dashboard.refresh()
        elif self.pages.currentWidget() is self.tasks_page:self.tasks_page.render()
    @property
    def registry_rows(self):
        return self.registry_model.rows
    def render_registry(self):
        rows=self.registry_records()
        previous=self.registry_rows
        if len(rows)==len(previous) and all(row is other for row,other in zip(rows,previous)):
            return
        current=self.table.currentIndex()
        selected=previous[current.row()]['id'] if current.isValid() else None
        horizontal_scroll=self.table.horizontalScrollBar().value()
        vertical_scroll=self.table.verticalScrollBar().value()
        self.registry_model.set_rows(rows)
        self.counters.setText(f'Писем: {len(rows)}')
        if selected:
            for i,row in enumerate(rows):
                if row['id']==selected:
                    self.table.setCurrentIndex(self.registry_model.index(i,current.column()))
                    self.table.verticalScrollBar().setValue(vertical_scroll)
                    break
        self.table.horizontalScrollBar().setValue(horizontal_scroll)
    def refresh(self):
        if self.store is None or self.startup_failed:return
        if self.worker:
            self.render_current_view()
            return
        if hasattr(self,'startup_rows'):data=self.startup_rows;del self.startup_rows
        else:data=self.store.all()
        self.records={r['id']:r for r in data};self.folder_ids={};self.managed_ids={r[0] for r in self.store.db.execute('SELECT id FROM server_letters')};self.active_ids=set()
        self.personal_tasks = personal_tasks.load(self.store.db)
        self.local_seen={r[0] for r in self.store.db.execute('SELECT id FROM local_seen')}
        self.triage_done_ids={identity for identity, in self.store.db.execute('SELECT id FROM triage_done')}
        self.triage_inbox_ids={identity for identity, in self.store.db.execute(
            'SELECT id FROM locations WHERE account=? COLLATE NOCASE AND folder=?',
            (self.settings['account'],self.settings['inbox']),
        )}
        for id,folder in self.store.db.execute('SELECT id,folder FROM locations'):self.folder_ids.setdefault(folder,set()).add(id);self.active_ids.add(id)
        self.new_incoming_ids=self.store.new_incoming_ids()
        self.folder_seen={};seen_by_id={};cleared=set()
        for id,folder,seen,flagged in self.store.db.execute('SELECT l.id,l.folder,f.seen,f.flagged FROM locations l JOIN mail_flags f USING(account,folder,validity,uid)'):
            self.folder_seen.setdefault(folder,{})[id]=self.folder_seen.get(folder,{}).get(id,True) and bool(seen)
            seen_by_id[id]=seen_by_id.get(id,True) and bool(seen)
            if seen and id in self.new_incoming_ids:cleared.add(id)
            if id in self.records:
                self.records[id]['server_flagged']=self.records[id]['important']=bool(flagged)
        for id,seen in seen_by_id.items():
            if id in self.records:self.records[id]['server_seen']=seen
        cleared.update(identity for identity in self.new_incoming_ids
                       if identity not in self.active_ids or identity not in self.records)
        if cleared:
            self.store.clear_new_incoming(cleared)
            self.new_incoming_ids.difference_update(cleared)
        self.refresh_folders()
        self.registry_index = office.registry(self,data) if office else dict(self.records)
        populate_projects(self)
        self.update_workspace_counts()
        last=self.store.meta('last_mail_sync')
        if self._initial_mail_view and not self.startup_loading:
            self._initial_mail_view = False
            if self.pages.currentIndex()==0 and self.filter == WORK and not self.selected_folder and not self.search.text().strip() and not any(
                    self.in_work_period(r) and self.workspace_category(r,self.message_seen(r)) in WORK_CATEGORIES
                    for r in self.records.values()):
                for idx in range(self.folder_list.count()):
                    item = self.folder_list.item(idx)
                    if item.data(Qt.ItemDataRole.UserRole)==self.settings['inbox'] and self.folder_ids.get(self.settings['inbox']):
                        self.folder_list.setCurrentItem(item)
                        break
        self.sync_state.setText('Почта обновлена' if last else 'Почта ещё не обновлялась')
        stamp=datetime.fromisoformat(last).astimezone(MSK).strftime('%d.%m.%Y %H:%M') if last else 'ещё не выполнялось'
        self.mail_updated.setText('Последнее обновление почты: '+stamp)
        if last:
            self.sync_state.setText('Обновлено  ·  '+stamp+' МСК')
        self.refresh_settings_fields()
        self.period_date.setText(self.settings['since'])
        self.update_import_button()
        self.render_current_view()
    def select_item(self,item,previous):
        if item:
            self.selection=item.data(Qt.ItemDataRole.UserRole);self._keep_read_context=None;self.show_record(self.records[self.selection]);self.queue_open_read(self.records[self.selection])
    def show_record(self,r):
        self.reader_stack.setCurrentIndex(1)
        self.update_message_actions()
        original = r
        r=self.registry_index.get(r['id'],r)
        header = reader_header(r)
        title_text = header.title
        if len(title_text)>120:
            title_text = title_text[:117].rstrip()+'…'
        self.subject.setText(title_text)
        self.subject.setToolTip(header.title+'\n'+r['subject'])
        self.sender_picture.setText(initials(header.sender))
        outgoing=r['direction']=='Исходящее'
        self.meta.setText(('От · ' if outgoing else '')+header.sender)
        self.recipient_line.setVisible(outgoing)
        self.recipient_line.setText('Кому · '+correspondent(r) if outgoing else '')
        self.recipient_line.setToolTip(r.get('recipients','') if outgoing else '')
        if outgoing:
            author=original_author(r)
            line='Автор оригинала · '+author if author else ''
            tip=r.get('original_sender','') if author else ''
        else:
            name=forwarded_by(r)
            line='Пересылка от '+name if name else ''
            tip=r.get('sender','')
        self.forwarded_by.setText(line)
        self.forwarded_by.setToolTip(tip)
        self.forwarded_by.setVisible(bool(line))
        self.meta.setToolTip(sender_source(r) + '\n' + r['direction'])
        self.reader_date.setText(header.stamp)
        self.reader_date.setVisible(bool(header.stamp))
        self.reader_metadata.setVisible(bool(header.sender or header.stamp))
        self.reader_badges.show()
        changed=getattr(self,'_reader_identity',None)!=r['id']
        overview_scroll=0 if changed else self.overview.verticalScrollBar().value()
        if changed:
            self._reader_full_history=False;self._reader_identity=r['id']
            if self.detail_tabs.currentWidget() is not self.source:self.detail_tabs.setCurrentWidget(self.overview)
        view = deadline_view(r,datetime.now(MSK).date())
        self.style_reader(r,header,overview_scroll,view)
        self.render_message_source(r)
        self.show_attachments(r)
        count = len(r.get('attachments') or ())
        self.detail_tabs.setTabText(2, f'Вложения ({count})' if count else 'Вложения')
        sender_due = r.get('deadline','')
        detail = view['detail'].splitlines()[0] if view['detail'] else ''
        if sender_due and not sender_due.startswith('Не '):
            detail += '  ·  Срок отправителя: ' + sender_due
        self.due_banner.setTextFormat(Qt.TextFormat.PlainText)
        self.due_banner.setText(detail)
        self.due_banner.setToolTip(view['detail'])
        self.due_banner.setVisible(bool(r['due']) or r['state']=='Завершено')
        r=original
        self.resolve_button.setVisible(bool(r['conflicts']))
        if r['conflicts']:self.card_fields.show()
        self.project.setCurrentText(r['project']);self.state.setCurrentIndex(self.state.findData(r['state']));self.important.setChecked(r['important'])
        self.manual_due.setChecked(bool(r['manual_due'] and r['due']))
        if r['due']:self.due.setDate(QDate.fromString(r['due'],'yyyy-MM-dd'))
    def style_reader(self,r,header,overview_scroll,view=None):
        t = palette(self.settings.get('theme'))
        fill, ink = avatar_colors(header.sender,t)
        self.sender_picture.setStyleSheet(f'border-radius:17px;background:{fill};color:{ink};font-size:13px;font-weight:650;')
        for label, value in ((self.reader_project, header.project), (self.reader_kind, header.status)):
            label.setText(value)
            label.setVisible(bool(value))
            if value:
                ink, fill = reader_badge_colors(value,t)
                label.setStyleSheet(
                    f'color:{ink};background:{fill};border-radius:4px;padding:3px 7px;font-size:12px;font-weight:650;'
                )
        self.overview.setHtml(overview_html(r,dark=t,desktop=True))
        self.overview.verticalScrollBar().setValue(overview_scroll)
        urgent = (view or deadline_view(r,datetime.now(MSK).date()))['urgent']
        fill, ink = (t.amber_bg,t.amber) if urgent else (t.selected,t.accent)
        self.due_banner.setStyleSheet(f'background:{fill};color:{ink};border-radius:7px;padding:6px 10px;font-weight:600;')

    def render_message_source(self,r):
        if not self.store.has_original(r['id']):
            if r['id'] in self.managed_ids and r['id'] not in self.active_ids:
                self.source.setHtml('<p>Запись есть в локальном реестре. Оригинал можно найти на сервере по теме и дате.</p>')
                return
            self.source.setHtml('<p>Оригинал письма хранится на сервере. Для просмотра нужна сеть.</p><p><a href="mailpilot:retry-online">Загрузить оригинал</a></p>')
            request_original(self,r);return
        raw=self.store.raw(r['id']);body=original_text(raw) if self.store.online else r['body']
        html,_=source_html(raw,body,getattr(self,'_reader_full_history',False))
        self.source.setHtml('<style>a{color:'+palette(self.settings.get('theme')).accent+'}</style>'+html)
    def open_source_link(self,url):
        if url.toString()=='mailpilot:retry-online':
            r=self.selected()
            if r and self.require_mail():request_original(self,r,force=True)
            return
        if url.toString()=='mailpilot:history':
            r=self.selected()
            if r:self._reader_full_history=not getattr(self,'_reader_full_history',False);self.render_message_source(r)
        else:self.open_link(url)
    def show_analysis_details(self):
        r=self.selected()
        if not r:return
        d=QDialog(self);d.setWindowTitle('Подробности письма');d.resize(740,500);v=QVBoxLayout(d);text=QTextBrowser();text.setHtml(details_html(r));v.addWidget(text);v.addWidget(button('Закрыть',d.accept));d.exec()
    def selected(self):return self.records.get(self.selection)
    def mark_selected_triage_done(self):
        record=self.selected()
        if (self.worker or not record or self.filter!=CHECK
            or self.workspace_category(record,self.message_seen(record,self.selected_folder))!=CHECK):
            return
        identity=record['id']
        self.store.mark_triage_done(identity)
        self.triage_done_ids.add(identity)
        self.update_work_buttons()
        self.render_mail()
        self.note('Письмо убрано из раздела «Уточнить»')
    def edit_card(self):
        r=self.selected()
        if not r or self.worker:return
        from core import valid_project
        project=self.project.currentText().strip() or 'Без объекта'
        if not valid_project(project):
            QMessageBox.warning(self,'Объект','Укажите название до 80 символов без переносов строк.')
            return
        values={'project':project,'state':self.state.currentData(),'important':self.important.isChecked()}
        due_override = r['due'] if r['manual_due'] else None
        if self.manual_due.isChecked():values['due']=self.due.date().toString('yyyy-MM-dd')
        elif due_override:values['due']=None
        updates = {field: value for field, value in values.items()
                   if value != (due_override if field == 'due' else r[field]) or field in r['conflicts']}
        triage_confirmed=(self.filter==CHECK and bool(project_name(updates))
                          and self.workspace_category(r,self.message_seen(r,self.selected_folder))==CHECK)
        locations=self.store.locations(r['id'])
        if locations and values['important']!=r.get('server_flagged',r['important']):
            if not self.require_mail():return
            account=self.settings['account'];password=self.password.text()
            def work(w):
                box=connect_mail(Mailbox,self.settings,account,password)
                try:
                    for loc in locations:set_flag(box,r['id'],loc,'\\Flagged',values['important'],self.store)
                    for k,v in updates.items():self.store.change(r['id'],k,v)
                    w.task_edited=True
                    if triage_confirmed:self.store.mark_triage_done(r['id'])
                finally:box.close()
            self.job(work);return
        for k,v in updates.items():self.store.change(r['id'],k,v)
        if triage_confirmed:self.store.mark_triage_done(r['id'])
        self.refresh();self.note('Изменения сохранены');self.task_link.edited()
    def calculate_due(self):
        r=self.selected()
        if not r or self.worker:return
        try:
            due = r['calculated_due'] or review_due(r['date'])
            automatic = bool(r['calculated_due'])
            if r['manual_due'] or not automatic:
                self.store.change(r['id'], 'due', None if automatic else due)
            if r['state'] == 'Информация':
                self.store.change(r['id'], 'state', 'В работе')
            self.refresh()
            self.note('Срок проверки РД рассчитан: 5 рабочих дней, день получения — первый')
            self.task_link.edited()
        except Exception as e:QMessageBox.warning(self,'Срок',str(e))
    def resolve(self):
        r=self.selected()
        if not r or self.worker:return
        if not r['conflicts']:QMessageBox.information(self,'Конфликты','Одновременных разных правок нет');return
        from PySide6.QtWidgets import QInputDialog
        for field in r['conflicts']:
            heads=self.store.heads(r['id'],field);choices=[f'{i+1}. {e.get("device_name","")} · {str(e["value"])[:200]}' for i,e in enumerate(heads)]
            answer,ok=QInputDialog.getItem(self,'Выбор изменения',field,choices,0,False)
            if ok:self.store.change(r['id'],field,heads[choices.index(answer)]['value'])
        self.refresh()
    def open_registry_row(self,row):
        if 0<=row<len(self.registry_rows):self.open_task_message(self.registry_rows[row]['id'])
    def open_registry_history(self):
        row = self.table.currentIndex().row()
        anchor = self.registry_rows[row]['id'] if 0 <= row < len(self.registry_rows) else ''
        self.open_review_history(anchor, self.table.selected_code())
    def show_letter_history(self, position=0):
        identity = self.selection
        if identity and identity in self.records:
            from reader_ui import _confirmed_review_sets
            from review_set import REVISION_SEPARATOR
            record=self.registry_index.get(identity,self.records[identity])
            sets = _confirmed_review_sets(record)
            code = sets[position].partition(REVISION_SEPARATOR)[0] if 0 <= position < len(sets) else ''
            self.open_section(6)
            self.registry_page.reset_filters()
            if code and code != visible_set(record)[0]:
                self.search.setText(code)
            if not self.table.show_history_for(identity):
                self.open_review_history(identity,code)

    def open_review_history(self, anchor, code=''):
        if self.store is None or self.worker or self.startup_loading:
            return
        from registry_history_ui import ReviewHistoryDialog
        was_syncing = self.sync_timer.isActive()
        self.sync_timer.stop()
        try:
            dialog = ReviewHistoryDialog(self, (getattr(self,'registry_index',None) or self.records).values(), self.store.db, anchor or '', code or self.search.text())
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
            self.table.refresh_history()
            if accepted and dialog.open_identity:
                self.open_task_message(dialog.open_identity)
        except sqlite3.Error as error:
            QMessageBox.warning(self, 'История комплекта', f'Не удалось открыть историю.\n{error}')
        finally:
            if was_syncing:
                self.sync_timer.start()
    def open_original(self):
        r=self.selected()
        if not r:return
        if not request_original(self,r,self.open_original,force=True):return
        if not hasattr(self,'_original_temp'):self._original_temp=tempfile.TemporaryDirectory(prefix='MailPilot-original-',ignore_cleanup_errors=True)
        p=Path(self._original_temp.name);file=p/(r['id']+'.eml');file.write_bytes(self.store.raw(r['id']));QDesktopServices.openUrl(QUrl.fromLocalFile(str(file)))
    def undo(self):
        r=self.selected()
        if not r or self.worker:return
        moves=[]
        for id,p in self.store.db.execute('SELECT id,payload FROM moves WHERE undone=0 ORDER BY rowid DESC'):
            value=json.loads(p)
            if value['letter']==r['id']:moves.append((id,value))
        if not moves:QMessageBox.information(self,'Возврат','На этом ПК нет перемещения для отмены');return
        id,m=moves[0];locs=[x for x in self.store.locations(r['id']) if x[1]==m['to']]
        if internal_folder(m['from']) or internal_folder(m['to']):
            QMessageBox.information(self,'Возврат','Возврат доступен для рабочих почтовых папок.')
            return
        if len(locs)!=1:QMessageBox.information(self,'Возврат','Сначала обновите почту, чтобы найти письмо в целевой папке');return
        if not self.require_mail():return
        if QMessageBox.question(self,'Возврат','Вернуть письмо в '+m['from']+'?')!=QMessageBox.StandardButton.Yes:return
        password=self.password.text()
        def work(w):
            box=connect_mail(Mailbox,self.settings,self.settings['account'],password)
            try:
                box.undo_move(r['id'],locs[0],m['from']);self.store.db.execute('UPDATE moves SET undone=1 WHERE id=?',(id,));self.store.db.execute('DELETE FROM locations WHERE id=?',(r['id'],));self.store.db.commit();self.store.change(r['id'],'move',{'from':m['to'],'to':m['from']})
                w.progress.emit('Письмо возвращено на сервер. Обновите почту, чтобы открыть его в исходной папке.')
            finally:box.close()
        self.job(work)
    def export(self):
        if self.worker or self.export_worker:return
        excel_filter='Книга Excel (*.xlsx)'
        csv_filter='CSV (*.csv)'
        path,selected_filter=QFileDialog.getSaveFileName(
            self,'Экспорт реестра','Реестр_почты.xlsx',f'{excel_filter};;{csv_filter}'
        )
        if not path:return
        path=Path(path)
        suffix=path.suffix.casefold()
        if suffix not in ('.xlsx','.csv'):
            suffix='.csv' if selected_filter==csv_filter else '.xlsx'
            path=path.with_name(path.name+suffix)
        rows=self.registry_records()
        if suffix=='.xlsx':
            self.export_xlsx(path,rows)
            return
        try:
            write_registry_csv(path,rows)
        except (OSError,ValueError) as error:
            QMessageBox.warning(self,'Экспорт реестра',f'Не удалось сохранить файл.\n{error}')
            return
        self.note('Реестр сохранён: '+str(len(rows))+' писем')

    def export_xlsx(self,path,rows):
        snapshot=tuple(record.copy() for record in rows)
        def write(worker):
            from registry_export import write_registry_xlsx
            write_registry_xlsx(path,snapshot)
        self.export_worker=Worker(write)
        self.export_worker.row_count=len(snapshot)
        self.export_worker.finished_job.connect(self.finish_registry_export)
        self.export_button.setEnabled(False)
        self.note('Сохраняю реестр в Excel…')
        self.export_worker.start()

    def finish_registry_export(self,kind,text):
        worker=self.export_worker
        worker.wait()
        self.export_worker=None
        self.export_button.setEnabled(True)
        if kind=='done':
            self.note(f'Реестр сохранён: {worker.row_count} писем')
        else:
            self.note(f'Не удалось сохранить реестр. {text}')
            if self.isVisible() and not self.closing:
                QMessageBox.warning(self,'Экспорт реестра',f'Не удалось сохранить файл.\n{text}')
        if self.closing and not self.worker:self.close()

    def show_log(self):
        d=QDialog(self);d.setWindowTitle('Журнал работы');d.resize(900,520);v=QVBoxLayout(d);v.addWidget(QLabel('Последние операции. Если возникла ошибка, скопируйте журнал для проверки.'));text=QPlainTextEdit();text.setReadOnly(True);text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap);text.setPlainText('\n'.join(self.log));text.moveCursor(__import__('PySide6.QtGui',fromlist=['QTextCursor']).QTextCursor.MoveOperation.End);v.addWidget(text);bar=QHBoxLayout();bar.addWidget(button('Копировать журнал',lambda:QApplication.clipboard().setText(text.toPlainText())));bar.addStretch();bar.addWidget(button('Закрыть',d.accept));v.addLayout(bar);d.exec()
    def check_components(self):
        if self.worker or not self.save_settings():return
        def work(w):
            for k in ('tessdata',):
                if not self.settings.get(k) or not Path(self.settings[k]).exists():raise RuntimeError('Компонент отсутствует: '+k)
            from PIL import Image,ImageDraw,ImageFont
            with tempfile.TemporaryDirectory() as temp:
                fontpath=Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts/arial.ttf'
                font=ImageFont.truetype(str(fontpath) if fontpath.exists() else '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',36)
                image=Image.new('RGB',(1400,220),'white');ImageDraw.Draw(image).text((30,40),'Рабочая документация на проверку.',fill='black',font=font)
                p=Path(temp)/'ocr.png';image.save(p);text=self.extractor(w).image(p)
                if 'документац' not in text.lower():raise RuntimeError('Русский OCR не прошёл контрольный пример')
                if not (self.settings['llama_cli'] and self.settings['model']):
                    w.progress.emit('Русский OCR прошёл проверку')
                    return
                w.progress.emit('OCR работает. Проверяю локальную модель')
                from core import model_summary
                answer=model_summary(self.settings['llama_cli'],self.settings['model'],'Направляем рабочую документацию на проверку. Просим рассмотреть комплект.')
                if not __import__('re').search('[А-Яа-я]',answer):raise RuntimeError('Модель не вернула русский тезис')
                w.progress.emit('OCR и модель прошли проверку: '+answer)
        self.job(work)
    def closeEvent(self,event):
        self.open_read_timer.stop();self._open_read_target=None
        application=QApplication.instance()
        if (not self.closing and self.tray_icon is not None and self.tray_icon.isVisible()
            and QSystemTrayIcon.isSystemTrayAvailable() and not application.isSavingSession()):
            self.hide()
            event.ignore()
            return
        self.closing=True
        self.sync_timer.stop()
        self.updates.stop()
        if self.worker:
            self.stop_job();event.ignore()
        elif self.export_worker or self.task_link.running() or self.updates.job:
            event.ignore()
        else:
            if self.tray_icon is not None:self.tray_icon.hide()
            self.timer.stop()
            self.live_timer.stop()
            self.pending_mail_notifications.clear()
            if self.mail_notification_popup is not None:self.mail_notification_popup.close()
            if self.store:self.store.clear_originals()
            for name in ('_original_temp','_preview_temp'):
                if hasattr(self,name):getattr(self,name).cleanup()
            event.accept()
            self.updates.clean_exit=not application.isSavingSession() and not self.startup_failed
            self.shutdown_finished.emit()

def main():
    application=QApplication.instance() or QApplication(sys.argv);application.setFont(QFont('Segoe UI',10))
    application.setQuitOnLastWindowClosed(False)
    from PySide6.QtCore import QLockFile
    DATA.mkdir(parents=True,exist_ok=True);lock=QLockFile(str(DATA/'instance.lock'));lock.setStaleLockTime(0)
    if not lock.tryLock(100):QMessageBox.information(None,'MailPilot','Программа уже запущена на этом компьютере');return
    window=App(defer_startup=True)
    if '--registry' in sys.argv[1:]:
        window.open_section(6)
    else:
        window.show_project_filter(FILTERS.index('Входящие'))
        window.open_section(9)
    window.shutdown_finished.connect(application.quit,Qt.ConnectionType.QueuedConnection)
    window.show()
    window.updates.start()
    try:
        application.exec()
        launcher=window.updates.after_exit()
    finally:lock.unlock()
    relaunch(launcher)

if __name__=='__main__':main()
