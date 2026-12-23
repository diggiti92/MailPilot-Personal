"""Small native vector icons for MailPilot's desktop interface."""
from PySide6.QtCore import Qt,QByteArray
from PySide6.QtGui import QIcon,QPixmap,QPainter
from PySide6.QtSvg import QSvgRenderer
from themes import palette

PATHS={
 'board':'<rect x="3" y="3" width="18" height="18" rx="3"/><path d="M8 7v9m4-9v5m4-5v7"/>',
 'table':'<rect x="2.5" y="4" width="19" height="16" rx="2"/><path d="M3 9h18M3 14.5h18M9 9v11"/>',
 'dot':'<circle cx="12" cy="12" r="6" stroke-width="5"/>',
 'bell':'<path d="M18 9a6 6 0 0 0-12 0c0 5-2 6-2 8h16c0-2-2-3-2-8M10 20q2 3 4 0M12 2v1"/>',
 'sun':'<circle cx="12" cy="12" r="4"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3M5 5l2 2m10 10 2 2M5 19l2-2M17 7l2-2"/>',
 'calendar':'<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M7 3v4m10-4v4M3 10h18m-14 4h3m3 0h3m-9 3h3"/>',
 'clip':'<path d="m20 11-8.5 8.5a6 6 0 0 1-8.5-8.5l8.4-8.4a4.25 4.25 0 1 1 6 6L9 17a2.1 2.1 0 0 1-3-3l8-8"/>',
 'new':'<path d="M12 5H6a3 3 0 0 0-3 3v9a3 3 0 0 0 3 3h12a3 3 0 0 0 3-3v-6M4 8l8 6 4-3"/><circle cx="18" cy="6" r="3" fill="currentColor"/>',
 'sort':'<path d="M6 4v16l-3-3m3 3 3-3M11 5h10M11 10h7M11 15h4"/>',
 'asc':'<path d="M6 20V4L3 7m3-3 3 3M11 5h4M11 10h7M11 15h10"/>',
 'clock':'<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
 'edit':'<path d="M13 5H6a3 3 0 0 0-3 3v10a3 3 0 0 0 3 3h10a3 3 0 0 0 3-3v-7"/><path d="m10 11 9-9 3 3-9 9-4 1Z"/>',
 'check':'<path d="m4 12 5 5L20 6"/>',
 'chevron':'<path d="m6 9 6 6 6-6"/>',
 'close':'<path d="M5 5l14 14m0-14L5 19"/>',
 'history':'<path d="M3 10a9 9 0 1 1 0 5M3 5v5h5m4-3v5l3 2"/>',
 'replyall':'<path d="m8 6-6 6 6 6m6-12-6 6 6 6v-4q5 0 8 4 0-9-8-9Z"/>',
 'external':'<path d="M10 5H4v15h15v-6M12 12 21 3m-7 0h7v7"/>',
 'log':'<path d="M4 5h16M4 12h16M4 19h11"/>',
 'mail':'<rect x="3" y="5" width="18" height="14" rx="3"/><path d="m4 7 8 6 8-6"/>',
 'folder':'<path d="M3 8V6a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v10H3Z"/>',
 'inbox':'<path d="m3 13 3-8h12l3 8v6H3Z"/><path d="M3 13h5l2 3h4l2-3h5"/>',
 'send':'<path d="m3 11 18-8-6 18-4-7-8-3Z"/><path d="m11 14 10-11"/>',
 'file':'<path d="M6 3h8l4 4v14H6Z"/><path d="M14 3v5h4M9 12h6M9 16h6"/>',
 'grid':'<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
 'tasks':'<rect x="5" y="4" width="15" height="17" rx="2"/><path d="M9 4V2h7v2M8 10l2 2 3-3M14 11h3M8 16l2 2 3-3M14 17h3"/>',
 'settings':'<path d="M3 6h2m5 0h11M3 12h11m5 0h2M3 18h4m5 0h9"/><circle cx="7.5" cy="6" r="2.3"/><circle cx="16.5" cy="12" r="2.3"/><circle cx="9.5" cy="18" r="2.3"/>',
 'moon':'<path d="M20 15A9 9 0 0 1 9 4a9 9 0 1 0 11 11Z"/>',
 'plus':'<path d="M12 5v14M5 12h14"/>',
 'refresh':'<path d="M20 7v5h-5M4 17v-5h5M5 7a8 8 0 0 1 13-2l2 3M4 16l2 3a8 8 0 0 0 13-2"/>',
 'reply':'<path d="m10 5-7 7 7 7v-5h4c4 0 6 2 7 5v-7c0-3-3-5-7-5h-4Z"/>',
 'tag':'<path d="M3 3h9l9 9-9 9-9-9Z"/><circle cx="8" cy="8" r="1"/>',
 'tools':'<path d="M14 3a5 5 0 0 0-6 6l-5 8 4 4 8-5a5 5 0 0 0 6-6l-4 3-3-3 3-4Z"/>',
 'search':'<circle cx="10" cy="10" r="6"/><path d="m15 15 6 6"/>',
 'archive':'<rect x="3" y="4" width="18" height="4" rx="1"/><path d="M5 8v12h14V8M9 12h6"/>',
 'exit':'<path d="M12 4H5v16h7m3-4 4-4-4-4m4 4H9"/>',
}
def ui_icon(name,color='#66758d',size=22):
    svg=f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24"><g fill="none" stroke="{color}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">{PATHS.get(name,PATHS["folder"])}</g></svg>'
    pixmap=QPixmap(size*2,size*2);pixmap.fill(Qt.GlobalColor.transparent)
    painter=QPainter(pixmap);QSvgRenderer(QByteArray(svg.encode())).render(painter);painter.end();pixmap.setDevicePixelRatio(2)
    return QIcon(pixmap)

def folder_label(name):
    # Keep the server path in item data; shorten only the visible INBOX prefix.
    if name.upper().startswith('INBOX/'):
        return name[6:]
    return {'INBOX':'Входящие','Sent':'Отправленные','Drafts':'Черновики','Archive':'Архив','Trash':'Корзина'}.get(name,name)

def folder_icon(name):
    return 'inbox' if name in ('INBOX','Входящие') else 'send' if name in ('Sent','Отправленные') else 'file' if name in ('Drafts','Черновики') else 'archive' if name in ('Archive','Архив') else 'folder'


def desktop_style(dark):
    from pathlib import Path
    arrow = Path(__file__).with_name('chevron.svg').as_posix()
    t = palette(dark)
    bg, card, fg, muted, line = t.bg, t.card, t.fg, t.muted, t.line
    selected, accent, hover, subtle = t.selected, t.accent, t.hover, t.subtle
    disabled = '#83919c' if t.dark else '#84918e'
    rail, primary = t.rail, t.accent
    progress = '#63727e' if t.dark else '#a9b9b6'
    return f'''
        QWidget {{font-family:"Segoe UI";font-size:13px;color:{fg};selection-background-color:{primary};selection-color:{t.on_accent};}}
        QMainWindow,QDialog,QStackedWidget,QWidget#workspace,QWidget#mailPage {{background:{bg};}}
        QWidget#workspaceHeader,QWidget#bottom {{background:{card};}}
        QWidget#workspaceHeader {{border-bottom:1px solid {line};}}
        QWidget#bottom {{border-top:1px solid {line};}}
        QWidget#bottom QLabel {{font-size:12px;color:{muted};}}
        QWidget#bottom QPushButton {{font-size:12px;padding:3px 8px;}}
        QLabel {{background:transparent;}}
        QLabel#mutedLabel,QLabel#messageMeta {{color:{muted};}}
        QLabel#messageSender,QLabel#agendaTitle {{font-weight:600;font-size:14px;}}
        QLabel#messageDate {{background:{subtle};color:{fg};border-radius:6px;padding:5px 9px;font-size:14px;font-weight:650;}}
        QLabel#selectionCount {{color:{accent};padding:5px 10px;font-weight:600;}}
        QLabel#tasksTitle {{font-size:23px;font-weight:650;}}
        QScrollArea#taskBoard {{border:none;background:transparent;}}
        QListWidget#taskColumn {{background:transparent;border:none;border-radius:0;}}
        QListWidget#taskColumn::item {{padding:0;border:none;}}
        QPushButton {{background:{card};border:1px solid {line};border-radius:7px;padding:7px 11px;font-weight:500;}}
        QPushButton:hover {{border-color:{accent};background:{hover};}}
        QPushButton:focus {{border-color:{accent};}}
        QPushButton:pressed,QPushButton:checked {{background:{selected};color:{accent};}}
        QPushButton:disabled {{color:{disabled};}}
        QPushButton[primary="true"] {{background:{primary};color:{t.on_accent};border-color:{primary};font-weight:600;}}
        QPushButton[primary="true"]:hover {{background:{t.primary_hover};}}
        QPushButton[primary="true"]:disabled {{background:{disabled};color:white;border-color:{disabled};}}
        QPushButton[primary="true"]:focus {{border-color:{t.brand};}}
        QPushButton::menu-indicator {{image:url("{arrow}");width:13px;height:13px;subcontrol-position:center right;right:4px;}}
        QPushButton#sortMail,QPushButton#moreMail {{padding-right:21px;}}
        QPushButton#smallToolbarButton,QPushButton#mailQuickButton {{padding:6px;border:1px solid transparent;background:transparent;}}
        QPushButton#smallToolbarButton:hover,QPushButton#mailQuickButton:hover {{background:{hover};}}
        QPushButton#smallToolbarButton:focus,QPushButton#mailQuickButton:focus {{border-color:{accent};}}
        QPushButton#mailQuickButton:checked {{background:{selected};border-color:{accent};}}
        QPushButton#syncMail {{background:transparent;border:1px solid transparent;padding:6px;}}
        QPushButton#syncMail:hover {{background:{hover};}}
        QWidget#compactRail QPushButton#railIcon {{background:transparent;border:1px solid transparent;padding:0;border-radius:12px;}}
        QWidget#compactRail QPushButton#railIcon:hover {{background:rgba(255,255,255,20);}}
        QWidget#compactRail QPushButton#railIcon:focus:checked {{border-color:{t.brand};}}
        QWidget#compactRail QPushButton#railAccount {{background:{t.rail_active};border:1px solid {t.brand};color:{t.rail_text};border-radius:20px;padding:0;font-weight:600;}}
        QWidget#compactRail QPushButton#railAccount:hover {{color:{t.brand};}}
        QWidget#railDivider {{background:{t.rail_active};}}
        QLabel#railBadge {{color:#102022;background:{t.brand};font-weight:650;font-size:10px;border-radius:8px;}}
        QLabel#unreadIndicator {{background:{accent};border:1px solid {card};border-radius:5px;}}
        QLabel#headerBrand {{color:{fg};font-weight:700;font-size:21px;}}
        QWidget#sidebar {{background:{rail};border-radius:14px;}}
        QWidget#sidebar QLabel {{color:{t.rail_text};}}
        QWidget#sidebar QLabel#sectionLabel {{color:{t.rail_text};font-size:11px;font-weight:600;letter-spacing:1px;}}
        QWidget#sidebar QLabel#accountLabel {{color:{t.rail_text};font-size:13px;font-weight:600;}}
        QWidget#sidebar QPushButton {{text-align:left;background:transparent;color:{t.rail_text};border:1px solid transparent;
            padding:9px 10px;border-radius:8px;font-size:14px;}}
        QWidget#sidebar QPushButton:hover {{background:{t.rail_active};}}
        QWidget#sidebar QPushButton:checked {{background:{t.rail_active};color:{t.rail_text};border-left:3px solid {t.brand};padding-left:8px;font-weight:650;}}
        QWidget#sidebar QPushButton:focus {{border-color:{t.brand};}}
        QPushButton#composeMail {{border-radius:10px;font-weight:650;text-align:center;padding:7px 15px;}}
        QWidget#sidebar QPushButton#mailConnectionButton {{color:{t.brand};font-size:12px;padding:2px 0;}}
        QWidget#sidebar QPushButton#sideSmall {{color:{t.rail_text};font-size:13px;padding:6px 9px;}}
        QWidget#sidebar QPushButton#folderAdd {{padding:3px;}}
        QWidget#sidebar QPushButton:disabled {{color:#89a1b5;}}
        QWidget#sidebar QLabel#navCount {{color:#102022;background:{t.brand};font-weight:600;font-size:12px;border-radius:8px;}}
        QWidget#sidebar QWidget#railLine {{background:{t.rail_active};}}
        QWidget#sidebar QScrollBar::handle {{background:{t.rail_active};}}
        QListWidget#serverFolders {{background:transparent;border:none;color:{t.rail_text};outline:none;}}
        QListWidget#serverFolders::item {{padding:6px 6px;border:none;border-radius:6px;margin:1px 0;}}
        QListWidget#serverFolders::item:hover {{background:{t.rail_active};}}
        QListWidget#serverFolders::item:selected {{background:{t.rail_active};color:#ffffff;font-weight:600;}}
        QWidget#mailTools,QWidget#mailViewHeader {{background:transparent;}}
        QWidget#mailTools QPushButton,QWidget#mailTools QDateEdit {{padding:6px 9px;}}
        QWidget#mailTools QPushButton#sortMail {{padding-right:22px;}}
        QWidget#mailTools QPushButton#periodApply {{padding:5px;}}
        QLabel#mailCount {{background:{line};color:{muted};padding:2px 7px;border-radius:8px;font-weight:600;font-size:12px;}}
        QPushButton#mailFilterButton {{background:transparent;color:{muted};border:1px solid transparent;padding:6px 5px;font-weight:500;}}
        QPushButton#mailFilterButton:hover {{background:{card};color:{fg};}}
        QPushButton#mailFilterButton:checked {{background:{primary};color:{t.on_accent};font-weight:500;}}
        QPushButton#mailFilterButton:focus {{border-color:{accent};}}
        QLineEdit,QComboBox,QDateEdit {{background:{card};border:1px solid {line};border-radius:7px;padding:7px 8px;}}
        QComboBox,QDateEdit {{padding-right:20px;}}
        QComboBox::drop-down,QDateEdit::drop-down {{border:0;width:22px;}}
        QComboBox::down-arrow,QDateEdit::down-arrow {{image:url("{arrow}");width:14px;height:14px;}}
        QComboBox QAbstractItemView {{background:{card};color:{fg};padding:4px;outline:none;}}
        QComboBox QAbstractItemView::item {{padding:6px;}}
        QLineEdit:focus,QComboBox:focus,QDateEdit:focus {{border-color:{accent};}}
        QLineEdit#globalSearch {{background:{subtle};padding:9px 10px;min-height:20px;font-size:14px;border-radius:9px;}}
        QLabel#searchHint {{background:{card};border:1px solid {line};border-radius:5px;color:{muted};font-size:11px;}}
        QListWidget,QTextBrowser,QTextEdit,QPlainTextEdit,QTableView,QScrollArea {{
            background:{card};border:1px solid {line};border-radius:8px;
        }}
        QListWidget::item {{padding:8px 7px;border-bottom:1px solid {line};}}
        QListWidget::item:selected {{background:{selected};color:{fg};}}
        QWidget#mailListArea,QWidget#readerCard,QScrollArea#dayView {{background:{card};border:1px solid {line};border-radius:12px;}}
        QScrollArea#dayView {{padding:5px;}}
        QListWidget#mailList {{padding:0;border:none;outline:none;border-radius:0;}}
        QListWidget#mailList::item {{padding:0;border:none;}}
        QSplitter#mailSplit::handle {{background:transparent;}}
        QSplitter#mailSplit::handle:hover {{background:{line};border-radius:5px;}}
        QWidget#readerCard QTextBrowser {{border:none;border-radius:0;font-size:14px;}}
        QWidget#readerCard QStackedWidget,QWidget#dayContent {{background:{card};}}
        QWidget#messageToolbar QPushButton {{padding:6px 8px;font-size:12px;background:{subtle};border:1px solid transparent;}}
        QWidget#messageToolbar QPushButton:hover {{background:{selected};color:{accent};}}
        QWidget#messageToolbar QPushButton:focus {{border-color:{accent};}}
        QWidget#readerCard QPushButton#replyMail {{background:{primary};color:{t.on_accent};}}
        QWidget#readerCard QPushButton#replyMail:hover {{background:{t.primary_hover};}}
        QWidget#readerCard QPushButton#historyButton {{color:{accent};font-weight:600;}}
        QLabel#dayHeading {{font-weight:650;font-size:17px;}}
        QLabel#dayEmpty {{padding:18px 14px;border:1px dashed {line};border-radius:9px;color:{muted};background:{subtle};}}
        QPushButton#dayLink {{color:{accent};border:1px solid transparent;padding:5px 6px;font-weight:600;}}
        QPushButton#dayLink:hover,QPushButton#dayLink:focus {{background:{selected};}}
        QPushButton#agendaRow {{background:{subtle};border:1px solid transparent;}}
        QPushButton#agendaRow:hover,QPushButton#agendaRow:focus {{background:{selected};border-color:{accent};}}
        QPushButton#agendaRow QLabel#mutedLabel {{font-size:12px;}}
        QHeaderView::section {{background:{subtle};padding:8px;border:none;border-bottom:1px solid {line};font-weight:650;}}
        QTableWidget {{alternate-background-color:{subtle};gridline-color:{line};}}
        QTabWidget::pane {{background:{card};border:none;border-top:1px solid {line};}}
        QTabBar::tab {{background:transparent;color:{muted};padding:9px 12px;}}
        QTabBar::tab:selected {{color:{accent};font-weight:650;border-bottom:2px solid {accent};}}
        QMenu {{background:{card};border:1px solid {line};padding:4px;}}
        QMenu::item {{padding:8px 14px;}}
        QMenu::item:selected {{background:{selected};color:{accent};}}
        QScrollBar:vertical {{background:transparent;width:8px;margin:2px;}}
        QScrollBar:horizontal {{background:transparent;height:8px;margin:2px;}}
        QScrollBar::handle {{background:{progress};border-radius:3px;min-height:27px;min-width:27px;}}
        QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {{height:0;}}
        QScrollBar::add-line:horizontal,QScrollBar::sub-line:horizontal {{width:0;}}
        QScrollBar::add-page,QScrollBar::sub-page {{background:transparent;}}
        QProgressBar {{background:{line};border:none;border-radius:4px;}}
        QProgressBar::chunk {{background:{accent};border-radius:4px;}}
    '''
