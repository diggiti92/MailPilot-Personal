"""Native task boards and letter-linked task cards."""

from datetime import datetime
from html import escape

from PySide6.QtCore import QPoint, QRect, Qt, QSignalBlocker, QTimer, QVariantAnimation
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QGraphicsEffect, QHBoxLayout, QLabel, QListWidget,
    QListWidgetItem, QMenu, QPushButton, QScrollArea, QTabBar, QTextBrowser, QVBoxLayout, QWidget,
)

from client_ui import DateField
from core import MSK
from presentation import mail_timestamp, safe_url
from task_board import (MIME, TASK_ROLE, BoardSurface, CompletionFeedback, TaskList, board_symbol, event_action,
                        event_slot, event_status, task_date_label)
from task_model import KINDS, STATES, STATE_LABELS, deadline_bucket, ordered
from themes import palette


def event_history(updates):
    if not updates:
        return ''
    lines = []
    for update in updates:
        before = event_slot(update['old_date'], update['old_time'])
        after = event_slot(update['date'], update['time'])
        change = 'Отменено · ' + after if update['action'] == 'cancel' else before + ' → ' + after
        stamp = mail_timestamp(update.get('received'))
        lines.append(escape((stamp + ' — ' if stamp else '') + change))
    return '<p><b>История изменений</b><br>' + '<br>'.join(lines) + '</p>'


class BoardMode(QTabBar):
    """Keep both board views one click away."""
    def __init__(self):
        super().__init__()
        self.addTab('По статусу')
        self.addTab('По срокам')
        self.setExpanding(False)
        self.setDrawBase(False)
        self.setUsesScrollButtons(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName('Режим доски')

    def currentText(self):
        return self.tabText(self.currentIndex())


_LANE_DOTS = {
    'К работе': '#e5b332', 'В работе': '#478deb', 'Ожидаю ответа': '#eb8961',
    'Выполнено': '#20af85', 'Просрочены': '#dc6358', 'Сегодня': '#e5b332',
    'На этой неделе': '#478deb', 'Позже': '#9972dc', 'Без срока': '#92a0b7',
    'Завершены': '#20af85',
}


class _BoardMotion(QGraphicsEffect):
    """Animate only painted pixels so sorting, scroll positions and hit testing stay intact."""

    def __init__(self, widget, *, delay=0, gap=None):
        super().__init__(widget)
        self.gap = gap
        self.motion = QVariantAnimation(self)
        self.motion.valueChanged.connect(self.update)
        self.motion.finished.connect(self.finish)
        self.motion.setDuration(300 + delay)
        self.motion.setStartValue(-delay / 300.)
        self.motion.setEndValue(1.)
        widget.setGraphicsEffect(self)
        self.motion.start()

    def finish(self):
        self.setEnabled(False)
        self.deleteLater()

    def draw(self, painter):
        value = max(0., self.motion.currentValue())
        progress = 1 - (1 - value)**3
        painter.save()
        if self.gap is None:
            if progress:
                painter.setOpacity(progress)
                painter.drawPixmap(0, round(18 * (1 - progress)), self.sourcePixmap())
        else:
            # Keep rows above the moved note still, slide its successors up one slot.
            image = self.sourcePixmap()
            bounds = self.sourceBoundingRect().toRect()
            cut = self.gap.top()
            painter.setClipRect(0, 0, bounds.width(), cut)
            painter.drawPixmap(0, 0, image)
            shift = round(self.gap.height() * (1 - progress))
            painter.setClipRect(0, cut + shift, bounds.width(), bounds.height() - cut)
            painter.drawPixmap(0, shift, image)
        painter.restore()


class TaskLane(QWidget):
    """Include the column heading and empty space in the drop area."""

    def __init__(self, title, count, listing, dark, empty_label=''):
        super().__init__()
        t = palette(dark)
        self.listing = listing
        self.setAcceptDrops(bool(listing.target_state))
        self.setObjectName('taskLane')
        self.setAccessibleName(title)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)
        caption = QWidget()
        caption.setObjectName('taskLaneBar')
        caption.setFixedHeight(35)
        bar = QHBoxLayout(caption)
        bar.setContentsMargins(10, 7, 8, 7)
        bar.setSpacing(7)
        dot = QLabel()
        dot.setFixedSize(9,9)
        dot.setStyleSheet(f'background:{_LANE_DOTS[title]};border-radius:4px;')
        bar.addWidget(dot)
        header = QLabel(title)
        header.setObjectName('taskLaneTitle')
        bar.addWidget(header,1)
        if count is not None:
            badge = QLabel(str(count))
            badge.setObjectName('taskLaneCount')
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setMinimumWidth(21)
            badge.setFixedHeight(21)
            bar.addWidget(badge)
        layout.addWidget(caption)
        if empty_label:
            panel = QWidget()
            panel.setObjectName('taskLaneTarget' if count is None else 'taskLaneGap')
            panel.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            content = QVBoxLayout(panel)
            content.setContentsMargins(8, 22, 8, 22)
            content.setSpacing(10)
            if count is None:
                marker = QLabel()
                marker.setPixmap(board_symbol(t, drop=True))
                content.addWidget(marker, 0, Qt.AlignmentFlag.AlignCenter)
            hint = QLabel(empty_label)
            hint.setObjectName('taskLaneEmpty')
            hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
            hint.setWordWrap(True)
            content.addWidget(hint)
            layout.addSpacing(6)
            layout.addWidget(panel)
        layout.addWidget(listing, 1)
        self.setStyleSheet(f"""
            QWidget#taskLane {{background:transparent; border:2px solid transparent; border-radius:10px;}}
            QWidget#taskLane[dropActive="true"] {{background:{t.selected}; border-color:{t.accent};}}
            QWidget#taskLaneBar {{background:{t.subtle}; border-radius:7px;}}
            QLabel#taskLaneTitle {{color:{t.fg}; font-size:13px; font-weight:650;}}
            QLabel#taskLaneCount {{background:{t.line}; color:{t.fg}; border-radius:9px; font-size:12px;
                font-weight:600; padding:0 3px;}}
            QWidget#taskLaneTarget {{background:{t.selected};border:1px dashed {t.accent};border-radius:9px;}}
            QWidget#taskLaneGap {{border:1px dashed {t.line};border-radius:9px;}}
            QLabel#taskLaneEmpty {{color:{t.muted};font-size:12px;}}
            QWidget#taskLaneTarget QLabel#taskLaneEmpty {{color:{t.accent};font-weight:600;font-size:13px;}}
        """)
        listing.targetHighlighted.connect(self.highlight)

    def animate(self, index):
        self.listing.viewport().setGraphicsEffect(None)
        _BoardMotion(self, delay=index * 55)

    def highlight(self, enabled):
        if self.property('dropActive') == enabled:
            return
        self.setProperty('dropActive', enabled)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def dragEnterEvent(self, event):
        self.listing.dragEnterEvent(event)

    def dragMoveEvent(self, event):
        self.listing.dragMoveEvent(event)

    def dragLeaveEvent(self, event):
        self.listing.dragLeaveEvent(event)

    def dropEvent(self, event):
        self.listing.dropEvent(event)


class TasksPage(QWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.tasks = []
        self.columns = {}
        self.dragging = False
        self._drop = None
        self._select_note = None
        self._rendered_tasks = None
        self._rendered_view = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        top = QHBoxLayout()
        heading = QLabel('Задачи')
        heading.setObjectName('tasksTitle')
        top.addWidget(heading)
        self.total = QLabel()
        self.total.setObjectName('taskTotal')
        self.total.setToolTip('Задач на доске с учётом фильтров')
        self.total.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top.addWidget(self.total, 0, Qt.AlignmentFlag.AlignVCenter)
        top.addStretch()
        self.mode = BoardMode()
        top.addWidget(self.mode)
        if hasattr(owner, 'new_personal_task'):
            self.new_task = QPushButton('+  Новая задача')
            self.new_task.setProperty('primary', True)
            self.new_task.setCursor(Qt.CursorShape.PointingHandCursor)
            self.new_task.clicked.connect(lambda: self.owner.new_personal_task())
            top.addWidget(self.new_task)
        layout.addLayout(top)

        controls = QHBoxLayout()
        controls.setSpacing(8)
        self.kind = QComboBox()
        self.kind.addItems(['Все типы', *KINDS])
        self.kind.setAccessibleName('Тип задачи')
        self.project = QComboBox()
        self.project.addItems(['Все объекты', 'Без объекта'])
        self.project.setAccessibleName('Объект')
        self.completed = QCheckBox('Завершённые')
        self.completed.hide()
        for widget in (self.kind, self.project, self.completed):
            widget.setCursor(Qt.CursorShape.PointingHandCursor)
            controls.addWidget(widget)
        controls.addStretch()
        self.quick_filters = {}
        for bucket in ('Сегодня', 'Просрочены'):
            toggle = QPushButton(bucket)
            toggle.setToolTip('Показать только задачи на сегодня' if bucket == 'Сегодня' else
                              'Показать только просроченные задачи')
            toggle.setCheckable(True)
            toggle.setCursor(Qt.CursorShape.PointingHandCursor)
            toggle.setObjectName('quickDeadline')
            toggle.clicked.connect(lambda checked, b=bucket: self.quick_filter(b, checked))
            self.quick_filters[bucket] = toggle
            controls.addWidget(toggle)
        layout.addLayout(controls)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setObjectName('taskBoard')
        self.scroll.viewport().setAutoFillBackground(False)
        layout.addWidget(self.scroll, 1)
        foot = QHBoxLayout()
        self.counts = QLabel()
        self.counts.setObjectName('mutedLabel')
        foot.addWidget(self.counts)
        foot.addStretch()
        self.help_label = QLabel()
        self.help_label.setObjectName('mutedLabel')
        foot.addWidget(self.help_label)
        layout.addLayout(foot)

        self.mode.currentChanged.connect(self.render)
        for combo in (self.kind, self.project):
            combo.currentIndexChanged.connect(self.render)
        self.completed.toggled.connect(self.toggle_archive)

    def animate(self):
        """Run once when switching to Tasks, never on a background refresh."""
        if not self.dragging:
            lanes = (listing.parentWidget() for listing in self.columns.values() if listing.isVisible())
            for index, lane in enumerate(lanes):
                lane.animate(index)

    def quick_filter(self, bucket, checked):
        for name, button in self.quick_filters.items():
            button.setChecked(name == bucket and checked)
        if checked:
            with QSignalBlocker(self.completed):
                self.completed.setChecked(False)
        self.render()

    def toggle_archive(self, enabled):
        if enabled:
            for button in self.quick_filters.values():
                button.setChecked(False)
        self.render()

    def reset_filters(self, *, archive=False):
        with QSignalBlocker(self.kind), QSignalBlocker(self.project), QSignalBlocker(self.mode), QSignalBlocker(self.completed):
            self.kind.setCurrentIndex(0)
            self.project.setCurrentIndex(0)
            self.mode.setCurrentIndex(1 if archive else self.mode.currentIndex())
            self.completed.setChecked(archive)
        for button in self.quick_filters.values():
            button.setChecked(False)
        self.owner.search.clear()
        self.render()

    def style_board(self, dark):
        t = palette(dark)
        self.mode.setStyleSheet(f"""
            QTabBar::tab {{background:{t.card};border:1px solid {t.line};color:{t.muted};padding:8px 14px;
                            font-weight:600;font-size:13px;}}
            QTabBar::tab:first {{border-top-left-radius:7px;border-bottom-left-radius:7px;}}
            QTabBar::tab:last {{border-top-right-radius:7px;border-bottom-right-radius:7px;}}
            QTabBar::tab:hover {{color:{t.accent}; background:{t.hover}; border-color:{t.accent};}}
            QTabBar::tab:selected {{color:{t.on_accent}; background:{t.accent};border-color:{t.accent};}}
            QTabBar::tab:focus:selected {{border-color:{t.fg};}}
        """)
        self.setStyleSheet(f"""
            QLabel#taskTotal {{color:{t.accent};background:{t.selected};border-radius:11px;
                              padding:3px 9px;font-size:13px;font-weight:650;}}
            QPushButton#quickDeadline {{background:{t.card};border:1px solid {t.line};color:{t.fg};
                                        border-radius:7px;padding:6px 12px;}}
            QPushButton#quickDeadline:hover, QPushButton#quickDeadline:focus {{border-color:{t.accent};}}
            QPushButton#quickDeadline:checked {{background:{t.selected};border-color:{t.accent};color:{t.accent};}}
            QListWidget#taskColumn, QListWidget#taskColumn::item:selected {{background:transparent;border:none;}}
            QLabel#emptyHeadline {{color:{t.fg};font-size:18px;font-weight:650;}}
        """)

    def empty_board(self, board, dark, filtered, startup_loading):
        empty = QWidget(board)
        content = QVBoxLayout(empty)
        content.setSpacing(10)
        content.setAlignment(Qt.AlignmentFlag.AlignCenter)
        symbol = QLabel()
        symbol.setPixmap(board_symbol(dark))
        content.addWidget(symbol, 0, Qt.AlignmentFlag.AlignCenter)
        if startup_loading:
            headline, description = 'Загружаем доску', 'Подготавливаем задачи из писем'
        elif filtered:
            headline, description = 'Задач не найдено', 'Измените запрос или сбросьте фильтры.'
        elif self.tasks:
            headline, description = 'Все задачи завершены', 'Здесь появятся ваши новые задачи.'
        else:
            headline, description = 'Задач пока нет', 'Создайте задачу или выберите письмо и нажмите «Задача».'
        title = QLabel(headline)
        title.setObjectName('emptyHeadline')
        content.addWidget(title, 0, Qt.AlignmentFlag.AlignCenter)
        detail = QLabel(description)
        detail.setObjectName('mutedLabel')
        content.addWidget(detail, 0, Qt.AlignmentFlag.AlignCenter)
        if not startup_loading and (filtered or self.tasks):
            action = QPushButton('Сбросить фильтры' if filtered else 'Показать завершённые')
            action.setCursor(Qt.CursorShape.PointingHandCursor)
            action.setProperty('primary', True)
            action.clicked.connect(lambda: self.reset_filters(archive=not filtered))
            content.addSpacing(6)
            content.addWidget(action, 0, Qt.AlignmentFlag.AlignCenter)
        return empty

    def set_tasks(self, tasks):
        self.tasks = tasks
        self._rendered_tasks = None
        self.render()

    def queue_drop(self, identity, state):
        # A successful save can replace the whole board. Keep only the geometry and
        # the lifted image until the native drag loop exits, never a stale widget.
        feedback = None
        if state == 'Завершено' and self.isVisible() and STATE_LABELS[state] in self.columns:
            lane = self.columns[STATE_LABELS[state]].parentWidget()
            panel = lane.findChild(QWidget, 'taskLaneTarget')
            if panel and panel.isVisible():
                board = self.scroll.widget()
                target = QRect(panel.mapTo(board, QPoint()), panel.size())
                image = next((col.drag_image for col in self.columns.values() if col.drag_image), None)
                preview = (*image, board.mapFromGlobal(QCursor.pos())) if image else None
                feedback = target, preview
        self._drop = (identity, state, feedback)
        if not self.dragging:
            QTimer.singleShot(0, self.finish_drop)

    def set_dragging(self, dragging):
        self.dragging = dragging
        if not dragging:
            QTimer.singleShot(0, self.finish_drop)

    def finish_drop(self):
        if self.dragging:
            return
        drop, self._drop = self._drop, None
        feedback = None
        gap = None
        if drop:
            identity, state, feedback = drop
            for name, listing in self.columns.items():
                item = listing.currentItem()
                if item and item.data(TASK_ROLE)['id'] == identity and listing.isVisible():
                    if listing.currentRow() + 1 < listing.count():
                        gap = name, listing.currentRow(), listing.verticalScrollBar().value()
                    break
            self._select_note = None if state == 'Завершено' else (identity, STATE_LABELS[state])
            if not self.owner.change_task_state(identity, state):
                self._select_note = None
                feedback = None
                gap = None
                if self.owner.worker:
                    self.owner.note('Почта обновляется. Повторите перенос после обновления.')
        self.render()
        if feedback and self.isVisible():
            CompletionFeedback(self.scroll.widget(), *feedback)
        if gap:
            # The replacement board restores its scroll position on the next Qt tick.
            QTimer.singleShot(0, self.scroll.widget(), lambda: self.close_gap(*gap))

    def close_gap(self, name, row, scroll):
        listing = self.columns.get(name)
        if (not listing or not listing.isVisible() or row >= listing.count()
                or listing.verticalScrollBar().value() != scroll or listing.parentWidget().graphicsEffect()):
            return
        rect = listing.visualItemRect(listing.item(row))
        if rect.top() >= 0 and rect.intersects(listing.viewport().rect()):
            _BoardMotion(listing.viewport(), gap=rect)

    def render(self, *_):
        if self.dragging:
            return
        today = datetime.now(MSK).date()
        query = self.owner.search.text().strip().casefold()
        by_deadline = self.mode.currentIndex() == 1
        self.completed.setVisible(by_deadline)
        kind = self.kind.currentText() if self.kind.currentIndex() else ''
        project = self.project.currentText() if self.project.currentIndex() else ''
        completed = by_deadline and self.completed.isChecked()
        startup_loading = self.owner.startup_loading
        theme = palette(getattr(self.owner, 'settings', {}).get('theme'))
        quick = next((name for name, button in self.quick_filters.items() if button.isChecked()), '')
        view = (today, query, by_deadline, kind, project, completed, quick, startup_loading, theme.name)
        if self._rendered_tasks is self.tasks and self._rendered_view == view:
            return
        if self._rendered_view is None or self._rendered_view[-1] != theme.name:
            self.style_board(theme)

        self.help_label.setText(
            'Двойной щелчок открывает карточку задачи'
            if by_deadline else 'Перетащите стикер, чтобы изменить статус'
        )
        horizontal = self.scroll.horizontalScrollBar().value()
        positions = {}
        for name, listing in self.columns.items():
            current = listing.currentItem()
            positions[name] = (
                listing.verticalScrollBar().value(),
                current.data(TASK_ROLE)['id'] if current else None,
            )
        board = BoardSurface(theme)
        board_layout = QVBoxLayout(board)
        board_layout.setContentsMargins(8, 8, 8, 8)
        lanes = QWidget()
        board_layout.addWidget(lanes)
        row = QHBoxLayout(lanes)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)

        if by_deadline:
            names = ['Просрочены', 'Сегодня', 'На этой неделе', 'Позже', 'Без срока']
            if completed:
                names.append('Завершены')
            states = {}
        else:
            states = {STATE_LABELS[state]: state for state in STATES}
            names = list(states)
        groups = {name: [] for name in names}
        overdue = no_due = total = 0
        for task in self.tasks:
            state = task['state']
            if ((kind and task['kind'] != kind) or (project and task['project'] != project)
                    or (not completed and state == 'Завершено')):
                continue
            event = task.get('invitation', {})
            day = '.'.join(reversed(event.get('date', '').split('-')))
            searchable = (task['title'], task['description'], task['sender'], task['project'],
                          task['kind'], *task.get('review_sets', ()), event_status(task),
                          day + ' ' + event.get('time', ''))
            if query and query not in '\n'.join(searchable).casefold():
                continue
            bucket = deadline_bucket(task, today)
            if quick and bucket != quick:
                continue
            total += 1
            overdue += bucket == 'Просрочены'
            no_due += not task['due'] and state != 'Завершено'
            groups[bucket if by_deadline else STATE_LABELS[state]].append(task)

        self.columns = {}
        visible_lanes = sum(bool(group) for group in groups.values())
        for name in names:
            listing = TaskList(today, theme, states.get(name, ''))
            if by_deadline and visible_lanes == 1 and groups[name]:
                listing.show_grid()
            listing.setAccessibleName(name)
            listing.setToolTip('Двойной щелчок — открыть задачу')
            self.columns[name] = listing
            for task in ordered(groups[name]):
                item = QListWidgetItem(task['title'])
                item.setData(TASK_ROLE, task)
                label, _ = task_date_label(task, today)
                text = '\n'.join(part for part in (
                    task['title'], task['project'], event_status(task), label, task['description'], task['due_source']
                ) if part)
                item.setToolTip(text)
                item.setData(Qt.ItemDataRole.AccessibleTextRole, text)
                listing.addItem(item)
            listing.itemActivated.connect(lambda item: self.open_task(item.data(TASK_ROLE)))
            listing.taskDropped.connect(self.queue_drop)
            listing.draggingChanged.connect(self.set_dragging)
            listing.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            listing.customContextMenuRequested.connect(lambda point, lst=listing: self.context_menu(lst, point))
            listing.setEnabled(not startup_loading)
            drop_only = states.get(name) == 'Завершено'
            hint = 'Перетащите стикер сюда' if drop_only else ''
            if total and not by_deadline and not groups[name] and not drop_only:
                hint = 'Можно перенести сюда'
            lane = TaskLane(name, None if drop_only else len(groups[name]), listing, theme, hint)
            lane.setMinimumWidth(196 if by_deadline else 177)
            row.addWidget(lane, 4 if drop_only else 5)
            if by_deadline and not groups[name]:
                lane.hide()

        if not total:
            lanes.hide()
            board_layout.addWidget(self.empty_board(board, theme, bool(query or quick or kind or project), startup_loading))
        self.help_label.setVisible(bool(total))
        self.scroll.setWidget(board)
        board.setAutoFillBackground(False)
        selection, self._select_note = self._select_note, None
        def restore_position():
            if self.scroll.widget() is not board:
                return
            self.scroll.horizontalScrollBar().setValue(horizontal)
            for name, listing in self.columns.items():
                previous, identity = positions.get(name, (0, None))
                if selection and name == selection[1]:
                    identity = selection[0]
                for i in range(listing.count()) if identity else ():
                    if listing.item(i).data(TASK_ROLE)['id'] == identity:
                        listing.setCurrentRow(i)
                        if selection == (identity, name):
                            listing.setFocus()
                            listing.scrollToItem(listing.item(i))
                            self.scroll.ensureWidgetVisible(listing, 4, 0)
                            break
                else:
                    listing.verticalScrollBar().setValue(previous)
        QTimer.singleShot(0, board, restore_position)
        suffix = ' · Нет задач по выбранным условиям' if not total and (query or quick or kind or project) else ''
        self.total.setText(str(total))
        self.counts.setText(f'Задач: {total} · Просрочены: {overdue} · Без срока: {no_due}' + suffix)
        self._rendered_tasks = self.tasks
        self._rendered_view = view


    def context_menu(self,listing,point):
        item=listing.itemAt(point)
        if not item:return
        task = item.data(TASK_ROLE)
        menu = QMenu(self)
        if not task.get('personal'):
            menu.addAction('Открыть исходное письмо', lambda: self.owner.open_task_message(task['id']))
        menu.addAction('Карточка задачи', lambda: self.open_task(task))
        menu.addSeparator()
        if event_action(task) != 'cancel':
            for state in STATES:
                action=menu.addAction(STATE_LABELS[state],lambda checked=False,s=state:self.owner.change_task_state(task['id'],s));action.setEnabled(not self.owner.worker)
            menu.addSeparator()
        action=menu.addAction('Убрать из задач',lambda:self.owner.set_letter_task(task['id'],False));action.setEnabled(not self.owner.worker)
        menu.exec(listing.viewport().mapToGlobal(point))
    def open_task(self,task):
        if task.get('personal'):
            self.owner.edit_personal_task(task)
            return
        dialog=QDialog(self);dialog.setWindowTitle('Задача из письма');dialog.resize(650,520);layout=QVBoxLayout(dialog)
        title=QLabel(task['title']);title.setTextFormat(Qt.TextFormat.PlainText);title.setWordWrap(True);title.setStyleSheet('font-size:18px;font-weight:600;');layout.addWidget(title)
        layout.addWidget(QLabel(task['kind']+' · '+task['project']))
        invitation=task.get('invitation',{})
        updates = task.get('event_updates', [])
        cancelled = event_action(task) == 'cancel'
        details=QTextBrowser()
        event_html=''
        if invitation:
            slot = event_slot(invitation.get('date'), invitation.get('time'))
            event_label = ' · '.join(v for v in (event_status(task), slot, invitation.get('place')) if v)
            event_html='<p><b>'+escape(event_label)+'</b></p>'
            link=invitation.get('link','')
            if not cancelled and safe_url(link):
                event_html+='<p><a href="'+escape(link,quote=True)+'">Ссылка на встречу</a></p>'
                details.setOpenExternalLinks(True)
        event_html += event_history(updates)
        details.setHtml(event_html+'<p>'+escape(task['description']).replace('\n','<br>')+'</p><p>'+escape(task['sender'])+'</p>');layout.addWidget(details,1)
        messages=task.get('messages',[])
        if len(messages)>1:
            layout.addWidget(QLabel('Переписка по событию'))
            related=QListWidget()
            notices = {u['id']: 'Отмена' if u['action']=='cancel' else 'Перенос' for u in updates}
            for message in sorted(messages,key=lambda m:m['date']):
                header = (mail_timestamp(message['date']), notices.get(message['id']), message['sender'])
                item = QListWidgetItem(' · '.join(part for part in header if part) + '\n' + message['subject'])
                item.setData(Qt.ItemDataRole.UserRole,message['id']);related.addItem(item)
            related.setMaximumHeight(140);layout.addWidget(related)
            related.itemActivated.connect(lambda item:(dialog.accept(),self.owner.open_task_message(item.data(Qt.ItemDataRole.UserRole))))
            layout.addWidget(QLabel('Двойной щелчок — открыть письмо из переписки'))
        if task['conflicts']:
            notice=QLabel('Есть противоречащие изменения. Откройте исходное письмо и разрешите конфликт в карточке.');notice.setWordWrap(True);layout.addWidget(notice)
        bar=QHBoxLayout();original=QPushButton('Исходное письмо');original.clicked.connect(lambda:(dialog.accept(),self.owner.open_task_message(task['id'])));bar.addWidget(original);bar.addStretch()
        if not cancelled:
            self._add_edit_controls(dialog, layout, bar, task)
        close=QPushButton('Закрыть');close.clicked.connect(dialog.reject);bar.addWidget(close);layout.addLayout(bar);dialog.exec()

    def _add_edit_controls(self, dialog, layout, bar, task):
        controls=QHBoxLayout();state=QComboBox()
        for value in STATES:state.addItem(STATE_LABELS[value],value)
        state.setCurrentIndex(STATES.index(task['state']));controls.addWidget(state)
        has_due=QCheckBox('Срок');has_due.setChecked(bool(task['due']));due=DateField(task['due'] or datetime.now(MSK).date().isoformat());due.setEnabled(has_due.isChecked());has_due.toggled.connect(due.setEnabled);controls.addWidget(has_due);controls.addWidget(due);layout.addLayout(controls)
        if task['due_source']:layout.addWidget(QLabel(task['due_source']))
        hint=QLabel('Статус и срок общие для всех приглашений на эту встречу.' if task.get('event_ids')
                    else 'Статус и срок связаны с карточкой исходного письма.')
        hint.setObjectName('mutedLabel');hint.setWordWrap(True);layout.addWidget(hint)
        save=QPushButton('Сохранить');save.setProperty('primary',True);save.setEnabled(not self.owner.worker and not task['conflicts'])
        initial_due=task['due'];initial_checked=bool(initial_due)
        def commit():
            new_due=due.text() if has_due.isChecked() else ''
            values={'state':state.currentData()}
            if new_due!=initial_due or has_due.isChecked()!=initial_checked:values['due']=new_due
            if self.owner.save_task(task['id'],values):dialog.accept()
        save.clicked.connect(commit);bar.addWidget(save)
