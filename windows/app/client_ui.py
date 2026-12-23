from pathlib import Path
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr
from PySide6.QtCore import Qt,QDate,QSize,QStringListModel,QTimer,QRectF,QUrl
from PySide6.QtGui import QColor,QFont,QImage,QPen,QTextDocument
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QFormLayout,QLineEdit,QPlainTextEdit,QTextEdit,QPushButton,QListWidget,QFileDialog,QMessageBox,QLabel,QDateEdit,QStyledItemDelegate,QStyle)
from mail_client import addresses,reply_fields,sender_contacts
from presentation import mail_timestamp
from reader_ui import badge_colors
from themes import THEMES, palette
from workspace_ui import initials, avatar_colors
from design_ui import ui_icon
from PySide6.QtWidgets import QCompleter

class RecipientField(QLineEdit):
 def __init__(self,contacts,parent=None):
  super().__init__(parent);self.contacts=contacts
  self.suggestions=QCompleter(self);self.model=QStringListModel(self)
  self.suggestions.setModel(self.model);self.suggestions.setWidget(self)
  self.suggestions.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
  self.suggestions.activated[str].connect(self.insert_contact)
  self.textEdited.connect(self.suggest)
  self.setPlaceholderText('Имя или адрес; несколько адресов через запятую')
 def token_bounds(self):
  text=self.text();pos=self.cursorPosition();start=max(text.rfind(',',0,pos),text.rfind(';',0,pos))+1
  ends=[p for p in (text.find(',',pos),text.find(';',pos)) if p>=0]
  return start,min(ends) if ends else len(text)
 def suggest(self,_):
  start,end=self.token_bounds();query=self.text()[start:self.cursorPosition()].strip().casefold()
  if not query:self.suggestions.popup().hide();return
  hits=[c for c in self.contacts if query in c.casefold()][:20]
  self.model.setStringList(hits)
  if hits:self.suggestions.complete()
  else:self.suggestions.popup().hide()
 def insert_contact(self,value):
  start,end=self.token_bounds();text=self.text();prefix=text[:start]
  insertion=(' ' if prefix else '')+value
  self.setText(prefix+insertion+text[end:]);self.setCursorPosition(len(prefix+insertion))
 def keyPressEvent(self,event):
  if self.suggestions.popup().isVisible() and event.key() in (Qt.Key.Key_Enter,Qt.Key.Key_Return,Qt.Key.Key_Escape,Qt.Key.Key_Tab,Qt.Key.Key_Backtab):
   event.ignore();return
  super().keyPressEvent(event)

class DateField(QDateEdit):
 def __init__(self,text,parent=None):
  super().__init__(parent);self.setCalendarPopup(True);self.setDisplayFormat('dd.MM.yyyy');self.setMinimumDate(QDate(1900,1,1));self.setMaximumDate(QDate(2099,12,31));self.setText(text)
 def text(self):return self.date().toString('yyyy-MM-dd')
 def setText(self,value):
  d=QDate.fromString(value,'yyyy-MM-dd')
  if d.isValid():self.setDate(d)

def _mail_row_colors(t):
    badges = {tone: badge_colors(tone, t)[::-1] for tone in ('blue', 'green', 'amber', 'neutral')}
    return {
        'text': t.fg, 'muted': t.muted, 'paper': t.card,
        'new': t.unread, 'hover': t.hover, 'selected': t.selected,
        'accent': t.accent, 'unread': t.blue, 'divider': t.line,
        'timestamp': t.subtle if t.dark else t.card,
        **badges,
    }


MAIL_ROW_COLORS = {name: _mail_row_colors(t) for name, t in THEMES.items()}
for _legacy in (False, True):
    MAIL_ROW_COLORS[_legacy] = MAIL_ROW_COLORS[palette(_legacy).name]


def _due_color(color, t):
    """Recolor cached deadline states when a user changes palettes."""
    if color in ('#b23a32', '#f59f96'):
        return '#f59f96' if t.dark else '#a5342b'
    if color in ('#a96010', '#f4c66a'):
        return t.amber
    if color in ('#368269', '#80ccaf'):
        return badge_colors('green', t)[0]
    return t.accent


MAIL_PROJECT_TONES = {'Без объекта': 'neutral', 'Проверить': 'amber'}
from profile_runtime import policy as _office
if _office:
    MAIL_PROJECT_TONES.update(_office.TONES)
MAIL_STATUS_TONES = {
    'Проверка РД': 'amber', 'На согласование': 'amber', 'Проверить': 'amber',
    'Одобрено к направлению': 'green', 'Утверждено': 'green',
    'Комиссия': 'blue', 'Совещание': 'blue', 'Приглашения': 'blue',
}


class MailListDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(310, 108)

    def paint(self, painter, option, index):
        value = index.data(Qt.ItemDataRole.UserRole + 1)
        if not isinstance(value, dict):
            super().paint(painter, option, index)
            return

        rect = option.rect
        # A visible row may have been created before the last theme change.
        view = self.parent()
        theme = view.property('mailTheme') if view is not None else None
        if theme is None:
            theme = value.get('theme', value.get('dark', option.palette.base().color().lightness() < 128))
        t = palette(theme)
        colors = MAIL_ROW_COLORS[t.name]
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        focused = bool(option.state & QStyle.StateFlag.State_HasFocus)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        seen = value.get('seen', False)
        recent = not seen and value.get('new', False)
        surface = ('selected' if selected else 'hover' if hovered else 'new' if recent else 'paper')
        ink, muted = QColor(colors['text']), QColor(colors['muted'])
        avatar = rect.width() >= 345
        sender = value.get('sender') or ''
        sender = parseaddr(sender)[0] or sender
        left = rect.left() + (59 if avatar else 24)
        right, top = rect.right() - 13, rect.top()
        width = max(0, right - left)
        font = QFont(option.font)

        painter.save()
        painter.setClipRect(rect, Qt.ClipOperation.IntersectClip)
        painter.setRenderHint(painter.RenderHint.Antialiasing)
        painter.fillRect(rect, QColor(colors['paper']))
        painter.setBrush(QColor(colors[surface]))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(rect.adjusted(3,2,-3,-2),10,10)
        if selected:
            painter.setBrush(QColor(colors['accent']))
            painter.drawRoundedRect(QRectF(rect.left()+3, top+20, 3.5, rect.height()-40),1.75,1.75)
        if focused and not selected:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(colors['accent']), 1))
            painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 6, 6)
        if avatar:
            box = QRectF(rect.left()+13, top+11, 36, 36)
            bg, fg = avatar_colors(sender, t)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(bg))
            painter.drawEllipse(box)
            font.setWeight(QFont.Weight.DemiBold)
            font.setPixelSize(13)
            painter.setFont(font)
            painter.setPen(QColor(fg))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, initials(sender))
        if not seen:
            painter.setPen(QPen(QColor(colors[surface]), 2))
            painter.setBrush(QColor(colors['unread']))
            painter.drawEllipse(QRectF(rect.left()+(39 if avatar else 8), top+(11 if avatar else 17), 11, 11))

        font.setPixelSize(13)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        stamp = mail_timestamp(value.get('date'))
        if metrics.horizontalAdvance(stamp) + 32 > width:
            stamp = mail_timestamp(value.get('date'), with_year=False)
        stamp_width = metrics.horizontalAdvance(stamp)
        sender_right = right
        if stamp and stamp_width + 14 <= width:
            stamp_left = right - stamp_width - 7
            painter.setPen(QColor(colors['divider']))
            painter.setBrush(QColor(colors['timestamp']))
            painter.drawRoundedRect(QRectF(stamp_left - 7, top + 9, stamp_width + 14, 25), 5, 5)
            painter.setPen(ink)
            painter.drawText(stamp_left, top + 27, stamp)
            sender_right = stamp_left - 16

        font.setPixelSize(14)
        font.setWeight(QFont.Weight.Medium if seen else QFont.Weight.Bold)
        painter.setFont(font)
        painter.setPen(ink)
        painter.drawText(left, top + 27, painter.fontMetrics().elidedText(
            sender, Qt.TextElideMode.ElideRight, max(0, sender_right - left),
        ))

        font.setWeight(QFont.Weight.Normal if seen else QFont.Weight.DemiBold)
        painter.setFont(font)
        subject = value.get('subject') or 'Без темы'
        painter.drawText(left, top + 49, painter.fontMetrics().elidedText(
            subject, Qt.TextElideMode.ElideRight, width,
        ))

        due = value.get('due_text')
        preview = due or ' '.join((value.get('summary') or '').splitlines())
        font.setPixelSize(13)
        font.setWeight(QFont.Weight.DemiBold if due else QFont.Weight.Normal)
        painter.setFont(font)
        painter.setPen(QColor(_due_color(value.get('due_color'), t)) if due else muted)
        painter.drawText(left, top + 69, painter.fontMetrics().elidedText(
            preview, Qt.TextElideMode.ElideRight, width,
        ))

        font.setPixelSize(12)
        font.setWeight(QFont.Weight.Medium)
        painter.setFont(font)
        self._paint_tags(painter, value, colors, left, right, top + 78)
        painter.setPen(QColor(colors['divider']))
        painter.drawLine(rect.left()+12, rect.bottom(), rect.right()-10, rect.bottom())
        painter.restore()

    def _paint_tags(self, painter, value, colors, x, right, top):
        project, category = value.get('project'), value.get('category')
        if value.get('attachment'):
            if not hasattr(self, '_clips'):
                self._clips = {}
            color = colors['muted']
            if color not in self._clips:
                self._clips[color] = ui_icon('clip', color, 17)
            self._clips[color].paint(painter, right-17, top+1, 17, 17)
            right -= 22
        tags = []
        if value.get('new') and not value.get('seen'):
            tags.append(('Новое', 'unread'))
        tags.append((project, MAIL_PROJECT_TONES.get(project, 'neutral')))
        if category and category != project:
            tags.append((category, MAIL_STATUS_TONES.get(category, 'neutral')))
        if value.get('important'):
            tags.append(('Важно', 'amber'))

        metrics = painter.fontMetrics()
        for label, tone in tags:
            if not label:
                continue
            badge_width = metrics.horizontalAdvance(label) + 12
            if x + badge_width > right:
                continue
            bg, ink = (colors['unread'], colors['paper']) if tone=='unread' else colors[tone]
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(bg))
            painter.drawRoundedRect(QRectF(x, top, badge_width, 20), 5, 5)
            painter.setPen(QColor(ink))
            painter.drawText(x + 6, top + 14, label)
            x += badge_width + 5

class MessageEditor(QTextEdit):
 def __init__(self,parent=None):
  super().__init__(parent);self.source_html='';self.source_plain='';self.setAcceptRichText(False)
 def set_source(self,html):
  self.source_html=html;self.setAcceptRichText(True);self.setHtml(html);self.source_plain=self.toPlainText()
 def outgoing_html(self):
  if not self.source_html:return ''
  text=self.toPlainText()
  if text==self.source_plain:return self.source_html
  if self.source_plain and text.endswith(self.source_plain):
   from html import escape
   import re
   prefix='<div>'+escape(text[:-len(self.source_plain)]).replace('\n','<br>')+'</div>'
   match=re.search(r'<body\b[^>]*>',self.source_html,re.I)
   if match:return self.source_html[:match.end()]+prefix+self.source_html[match.end():]
   return prefix+self.source_html
  return self.toHtml()

class Composer(QDialog):
 def __init__(self,parent,raw=None,mode='new'):
  super().__init__(parent);self.owner=parent;self.files=[];self.attachment_meta={};self.reply_to='';self.references='';self.setWindowTitle({'new':'Новое письмо','reply':'Ответить','all':'Ответить всем','forward':'Переслать'}[mode]);self.resize(830,650)
  import json
  try:history=json.loads(parent.store.meta('recipient_history') or '[]')
  except (AttributeError,ValueError,TypeError):history=[]
  contacts=sender_contacts(parent.store.all(),parent.settings.get('account',''),history if isinstance(history,list) else [])
  from drafts import Drafts
  self.drafts=Drafts(parent.config.parent/'drafts');self.draft_id=None;self.sending=False;self.completed=False;self.retry_blocked=False
  v=QVBoxLayout(self);form=QFormLayout();self.to=RecipientField(contacts);self.cc=RecipientField(contacts);self.subject=QLineEdit();form.addRow('Кому',self.to);form.addRow('Копия',self.cc);form.addRow('Тема',self.subject);v.addLayout(form);self.body=MessageEditor();self.body.setPlaceholderText('Текст письма');v.addWidget(self.body,1)
  self.attachments=QListWidget();self.attachments.setMaximumHeight(100);v.addWidget(self.attachments)
  bar=QHBoxLayout();add=QPushButton('Прикрепить документы');add.clicked.connect(self.add_files);bar.addWidget(add);remove=QPushButton('Убрать вложение');remove.clicked.connect(self.remove_file);bar.addWidget(remove);bar.addStretch();send=QPushButton('Отправить');send.setProperty('primary',True);send.clicked.connect(self.send);bar.addWidget(send);v.addLayout(bar);v.addWidget(QLabel('Отправка через SMTP. Суммарный размер вложений — до 20 МБ.'))
  self.send_button=send;self.edit_widgets=[self.to,self.cc,self.subject,self.body,add,remove];self.draft_status=QLabel('Черновик сохраняется на этом компьютере');self.draft_status.setWordWrap(True);v.addWidget(self.draft_status)
  self.retry_button=QPushButton('Я проверил «Отправленные» — разрешить повтор');self.retry_button.hide();self.retry_button.clicked.connect(self.allow_retry);v.addWidget(self.retry_button)
  for b in (add,remove,send):b.setAutoDefault(False)
  if raw:
   m=BytesParser(policy=policy.default).parsebytes(raw)
   if mode in ('reply','all'):
    f=reply_fields(raw,parent.settings['account'],mode=='all');self.to.setText(f['to']);self.cc.setText(f['cc']);self.subject.setText(f['subject']);self.reply_to=f['reply_to'];self.references=f['references']
    text=parent.selected()['body'] if parent.selected() else ''
    self.body.setPlainText('\n\n'+str(m.get('From',''))+' написал:\n'+'\n'.join('> '+l for l in text[:20000].splitlines()));self.body.moveCursor(__import__('PySide6.QtGui',fromlist=['QTextCursor']).QTextCursor.MoveOperation.Start)
   elif mode=='forward':
    from forwarding import prepare_forward
    folder=parent.config.parent/'outgoing/forward-sources'/__import__('uuid').uuid4().hex
    f=prepare_forward(raw,folder);self.subject.setText(f['subject']);self.files=f['files'];self.attachment_meta=f['attachment_meta']
    if f['body_html']:self.body.set_source(f['body_html']);self.load_inline_images()
    else:self.body.setPlainText(f['body'])
    self.body.moveCursor(__import__('PySide6.QtGui',fromlist=['QTextCursor']).QTextCursor.MoveOperation.Start);self.refresh_files()
  self.draft_timer=QTimer(self);self.draft_timer.setSingleShot(True);self.draft_timer.setInterval(700);self.draft_timer.timeout.connect(self.save_draft)
  for field in (self.to,self.cc,self.subject):field.textChanged.connect(lambda:self.draft_timer.start())
  self.body.textChanged.connect(lambda:self.draft_timer.start())
  if raw:self.save_draft()
 def save_draft(self):
  if self.completed:return True
  value=self.snapshot()
  if not self.draft_id and not any(value[k] for k in ('to','cc','subject','body','files')):return True
  try:
   self.draft_id=self.drafts.save({**value,'retry_blocked':self.retry_blocked},self.draft_id)
   self.draft_status.setText('Черновик сохранён на этом компьютере'+(' · перед повторной отправкой проверьте «Отправленные» в почте' if self.retry_blocked else ''));return True
  except OSError as e:self.draft_status.setText('Не удалось сохранить черновик: '+str(e));return False
 def restore_draft(self,identifier):
  value=self.drafts.load(identifier);self.draft_id=identifier
  self.to.setText(value['to']);self.cc.setText(value.get('cc',''));self.subject.setText(value['subject']);self.files=list(value.get('files',[]));self.attachment_meta=value.get('attachment_meta',{});self.reply_to=value.get('reply_to','');self.references=value.get('references','');self.retry_blocked=bool(value.get('retry_blocked'))
  if value.get('body_html'):self.body.set_source(value['body_html']);self.load_inline_images()
  else:self.body.source_html='';self.body.setAcceptRichText(False);self.body.setPlainText(value['body'])
  self.refresh_files();self.save_draft();self.set_sending(False)
 def load_inline_images(self):
  for path,meta in self.attachment_meta.items():
   if meta.get('inline') and meta.get('cid') and meta.get('content_type','').startswith('image/'):
    image=QImage(path)
    if not image.isNull():self.body.document().addResource(QTextDocument.ResourceType.ImageResource,QUrl('cid:'+meta['cid'].strip('<>')),image)
  self.body.document().markContentsDirty(0,self.body.document().characterCount());self.body.viewport().update()
 def allow_retry(self):
  if QMessageBox.question(self,'Повторная отправка','Вы проверили папку «Отправленные» и убедились, что письмо не было доставлено? Повтор может создать дубликат.')!=QMessageBox.StandardButton.Yes:return
  self.retry_blocked=False;self.save_draft();self.set_sending(False)
 def set_sending(self,value):
  self.sending=value
  for widget in self.edit_widgets:widget.setEnabled(not value)
  self.send_button.setEnabled(not value and not self.retry_blocked);self.send_button.setText('Отправляю…' if value else 'Отправить')
  self.retry_button.setVisible(not value and self.retry_blocked)
  if value:self.draft_status.setText('Отправляю письмо. Дождитесь результата.')
 def finish_send(self,delivered,blocked=False):
  self.retry_blocked=blocked;self.set_sending(False)
  if delivered:
   self.completed=True;self.draft_timer.stop()
   if self.draft_id:
    try:self.drafts.remove(self.draft_id)
    except OSError:self.owner.note('Письмо отправлено, но локальный черновик не удалось удалить. Не отправляйте его повторно.')
   self.accept()
  else:self.save_draft()
 def reject(self):
  if self.sending:return
  self.draft_timer.stop()
  if self.save_draft():super().reject()
 def closeEvent(self,event):
  if self.sending:event.ignore();return
  self.draft_timer.stop()
  if not self.save_draft():event.ignore();return
  super().closeEvent(event)
 def add_files(self):
  files,_=QFileDialog.getOpenFileNames(self,'Документы для отправки')
  self.files=list(dict.fromkeys(self.files+files));self.refresh_files()
 def remove_file(self):
  row=self.attachments.currentRow()
  if row>=0:self.files.pop(row);self.refresh_files()
 def refresh_files(self):
  self.attachments.clear();self.attachments.addItems([Path(f).name+(' — файл отсутствует' if not Path(f).is_file() else '') for f in self.files])
  if hasattr(self,'draft_timer'):self.draft_timer.start()
 def snapshot(self):return dict(to=self.to.text().strip(),cc=self.cc.text().strip(),subject=self.subject.text(),body=self.body.toPlainText(),files=list(self.files),reply_to=self.reply_to,references=self.references,body_html=self.body.outgoing_html(),attachment_meta={path:self.attachment_meta[path] for path in self.files if path in self.attachment_meta})
 def send(self):
  if self.sending or self.retry_blocked:return
  try:
   addresses(self.to.text())
   if self.cc.text().strip():addresses(self.cc.text())
   if sum(Path(f).stat().st_size for f in self.files)>20*1024*1024:raise ValueError('Вложения превышают 20 МБ')
  except Exception as e:QMessageBox.warning(self,'Письмо',str(e));return
  self.owner.send_composed(self)
