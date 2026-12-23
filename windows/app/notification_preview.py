"""A transient desktop preview with an exact message target for every row."""

import re

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QBoxLayout, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from presentation import mail_timestamp
from original_mail import displayed_sender
from reader_ui import _FORWARD_COVER, _before_signature, _content_lines, _current_message, _current_text, document_summary


_URL = re.compile(r'https?://[^\s<>"\']+', re.I)
_DISPLAY_CONTROLS = re.compile(r'[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]')
MAX_PREVIEWS = 3
PREVIEW_DURATION = 12000
EDGE_MARGIN = 14
PROJECT_COLORS = {
    False: {
        'common': ('#dce8f2', '#315573'),
        'uncertain': ('#f5e8d3', '#704a17'),
    },
    True: {
        'common': ('#354e6a', '#e0efff'),
        'uncertain': ('#614928', '#fff0d0'),
    },
}


def _plain_line(text):
    return ' '.join(_DISPLAY_CONTROLS.sub(' ', text).split())


def preview_details(record):
    sender = displayed_sender(record)
    subject, body = _current_message(record)
    if not record.get('body'):
        body = _current_text(record.get('summary') or '')
    content = _content_lines(body)
    if record.get('review_result') or not content or all(_FORWARD_COVER.fullmatch(line) for line in content):
        if structured := document_summary(record):
            content = [structured]
    if not content and any(_URL.search(line) for line in _before_signature(body)):
        content = ['В письме есть ссылка. Чтобы перейти по ней, откройте письмо.']
    text = '\n'.join(_plain_line(line) for line in content)
    return (
        _plain_line(sender) or 'Отправитель не указан',
        _plain_line(subject) or 'Без темы',
        text,
    )


def project_badge(record):
    if {'analysis', 'project'}.intersection(record.get('conflicts') or ()):
        return 'Уточнить объект', 'uncertain'
    return (record.get('project') or 'Без объекта', 'common')


def _label(text, name='', *, wrap=False):
    label = QLabel()
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setText(text)
    label.setWordWrap(wrap)
    label.setObjectName(name)
    return label


def _fit_label(label, width):
    label.setFixedWidth(width)
    label.setFixedHeight(max(label.fontMetrics().height(), label.heightForWidth(width)))
    return label.height()


def _fit_metadata(layout, width):
    sender = layout.itemAt(0).widget()
    badge = layout.itemAt(1).widget()
    badge_width = min(width, badge.sizeHint().width())
    sender_width = width - badge_width - layout.spacing()
    side_by_side = sender_width >= 150
    layout.setDirection(QBoxLayout.Direction.LeftToRight if side_by_side else QBoxLayout.Direction.TopToBottom)
    sender_height = _fit_label(sender, sender_width if side_by_side else width)
    badge_height = _fit_label(badge, badge_width)
    return max(sender_height, badge_height) if side_by_side else sender_height + badge_height + layout.spacing()


class MailPreviewPopup(QFrame):
    letter_clicked = Signal(str)
    inbox_clicked = Signal()
    dismissed = Signal()

    def __init__(self, parent, records, dark=False):
        # The popup must remain visible when its owner is hidden in the tray.
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint)
        self.setObjectName('mailPreviewPopup')
        self.setWindowTitle('Новые письма MailPilot')
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.close)
        self.anchor_screen = None
        self.letter_buttons = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(13, 11, 13, 13)
        layout.setSpacing(8)
        self.header = QWidget()
        heading = QHBoxLayout(self.header)
        heading.setContentsMargins(0, 0, 0, 0)
        heading.addWidget(_label('Новое письмо' if len(records) == 1 else 'Новые письма',
                                 'mailPreviewTitle'), 1)
        close_button = QPushButton('Закрыть')
        close_button.clicked.connect(self.close)
        heading.addWidget(close_button)
        layout.addWidget(self.header)

        self.scroll = QScrollArea()
        self.scroll.setObjectName('mailPreviewScroll')
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.content = QWidget()
        self.content.setObjectName('mailPreviewContent')
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.content_layout.setSpacing(8)
        self.scroll.setWidget(self.content)
        layout.addWidget(self.scroll)

        for record in records[:MAX_PREVIEWS]:
            sender, subject, excerpt = preview_details(record)
            stamp = mail_timestamp(record.get('date'))
            project, project_tone = project_badge(record)
            letter = QPushButton()
            letter.setObjectName('mailPreviewLetter')
            accessible_project = project
            letter.setAccessibleName('. '.join(part for part in (sender, accessible_project, subject, stamp) if part))
            letter.setAccessibleDescription(excerpt)
            letter.clicked.connect(lambda _checked=False, identity=record['id']: self.open_letter(identity))
            row = QVBoxLayout(letter)
            row.setContentsMargins(10, 7, 10, 7)
            row.setSpacing(3)
            metadata = QBoxLayout(QBoxLayout.Direction.LeftToRight)
            metadata.setContentsMargins(0, 0, 0, 0)
            metadata.setSpacing(7)
            sender_label = _label(sender, 'mailPreviewSender', wrap=True)
            sender_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            badge = _label(project, 'mailPreviewProject', wrap=True)
            badge.setAccessibleName(accessible_project)
            badge.setProperty('projectTone', project_tone)
            badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            metadata.addWidget(sender_label, 1, Qt.AlignmentFlag.AlignTop)
            metadata.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            row.addLayout(metadata)
            for text, name in ((stamp, 'mailPreviewTimestamp'), (subject, 'mailPreviewSubject'),
                               (excerpt, 'mailPreviewExcerpt')):
                if text:
                    detail = _label(text, name, wrap=True)
                    detail.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                    row.addWidget(detail)
            self.letter_buttons.append(letter)
            self.content_layout.addWidget(letter)
        if len(records) > MAX_PREVIEWS:
            inbox = QPushButton(f'Открыть входящие · ещё {len(records) - MAX_PREVIEWS}')
            inbox.setObjectName('mailPreviewInbox')
            inbox.clicked.connect(self.open_inbox)
            self.inbox = inbox
            layout.addWidget(inbox)
        else:
            self.inbox = None

        from themes import palette
        t = palette(dark)
        surface, ink, secondary, line = t.card, t.fg, t.muted, t.line
        row_fill, hover, focus = t.unread, t.selected, t.accent
        project_styles = '\n'.join(
            f'QLabel#mailPreviewProject[projectTone="{tone}"] {{background:{bg};color:{fg};}}'
            for tone, (bg, fg) in PROJECT_COLORS[t.dark].items()
        )
        self.setStyleSheet(f'''
            QFrame#mailPreviewPopup {{background:{surface};border:1px solid {line};}}
            QScrollArea#mailPreviewScroll, QWidget#mailPreviewContent {{background:{surface};border:none;}}
            QLabel {{color:{ink};font-size:13px;}}
            QLabel#mailPreviewTitle, QLabel#mailPreviewSubject {{font-weight:600;}}
            QLabel#mailPreviewSender, QLabel#mailPreviewTimestamp, QLabel#mailPreviewExcerpt {{color:{secondary};}}
            QLabel#mailPreviewProject {{border-radius:6px;padding:2px 7px;font-weight:600;}}
            {project_styles}
            QPushButton {{color:{ink};background:{row_fill};border:1px solid {line};border-radius:8px;}}
            QPushButton:hover {{background:{hover};}}
            QPushButton:focus {{border-color:{focus};}}
        ''')

    def show_at_edge(self, screen):
        self.anchor_screen = screen
        screen.availableGeometryChanged.connect(self.fit_at_edge)
        screen.logicalDotsPerInchChanged.connect(self.fit_at_edge)
        self.fit_at_edge()
        self.timer.start(PREVIEW_DURATION)
        self.show()
        self.fit_at_edge()

    def fit_at_edge(self):
        area = self.anchor_screen.availableGeometry()
        width = min(460, max(1, area.width() - 2 * EDGE_MARGIN))
        self.setFixedWidth(width)
        self.ensurePolished()
        frame = self.contentsMargins()
        margins = self.layout().contentsMargins()
        non_scroll_height = frame.top() + frame.bottom() + margins.top() + margins.bottom()
        non_scroll_height += self.header.sizeHint().height() + self.layout().spacing()
        if self.inbox is not None:
            non_scroll_height += self.inbox.sizeHint().height() + self.layout().spacing()
        max_content_height = max(1, area.height() - 2 * EDGE_MARGIN - non_scroll_height)
        content_width = max(1, width - frame.left() - frame.right() - margins.left() - margins.right())
        content_height = self.fit_letters(content_width)
        if content_height > max_content_height:
            scrollbar = self.scroll.verticalScrollBar().sizeHint().width()
            content_height = self.fit_letters(max(1, content_width - scrollbar))
        self.scroll.setFixedHeight(min(content_height, max_content_height))
        self.layout().activate()
        self.setFixedHeight(self.layout().totalSizeHint().height())
        self.move(max(area.left(), area.right() + 1 - self.width() - EDGE_MARGIN),
                  max(area.top(), area.bottom() + 1 - self.height() - EDGE_MARGIN))

    def fit_letters(self, width):
        for letter in self.letter_buttons:
            layout = letter.layout()
            margins = layout.contentsMargins()
            label_width = max(1, width - margins.left() - margins.right())
            height = margins.top() + margins.bottom()
            for i in range(layout.count()):
                item = layout.itemAt(i)
                if metadata := item.layout():
                    height += _fit_metadata(metadata, label_width)
                else:
                    height += _fit_label(item.widget(), label_width)
            letter.setFixedHeight(height + layout.spacing() * (layout.count() - 1))
        height = sum(letter.height() for letter in self.letter_buttons)
        height += self.content_layout.spacing() * max(0, len(self.letter_buttons) - 1)
        self.content.setFixedSize(width, height)
        return height

    def open_letter(self, identity):
        self.letter_clicked.emit(identity)
        self.close()

    def open_inbox(self):
        self.inbox_clicked.emit()
        self.close()

    def enterEvent(self, event):
        self.timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.timer.start(PREVIEW_DURATION)
        super().leaveEvent(event)

    def closeEvent(self, event):
        self.timer.stop()
        super().closeEvent(event)
        if event.isAccepted():
            self.dismissed.emit()
