"""Native desktop navigation. Transient animation surfaces never intercept page input."""
from PySide6.QtCore import Qt, QEvent, QPoint, QPointF, QRectF, QSize, QTimer, QVariantAnimation, QPropertyAnimation, QEasingCurve
from PySide6.QtGui import QColor, QPainter, QPen, QKeySequence, QShortcut
from PySide6.QtWidgets import (QWidget, QPushButton, QVBoxLayout, QButtonGroup,
                               QLabel, QStackedWidget, QToolTip)
from brand import plane_pixmap
from design_ui import ui_icon
from themes import palette


def _ease(value):
    return 1 - (1 - min(1., max(0., value))) ** 3


class RailButton(QPushButton):
    """Provide an immediate text label on hover, including for icon-only buttons."""
    def enterEvent(self, event):
        super().enterEvent(event)
        if self.toolTip() and self.isEnabled():
            QToolTip.showText(self.mapToGlobal(QPoint(self.width()+7, self.height()//2 - 11)),
                              self.toolTip(), self, self.rect())

    def leaveEvent(self, event):
        QToolTip.hideText()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        QToolTip.hideText()
        super().mousePressEvent(event)


class CompactRail(QWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.setObjectName('compactRail')
        self.setFixedWidth(78)
        self.theme = palette(owner.settings.get('theme'))
        self.symbols = {}
        self.buttons = {}
        self.group = QButtonGroup(self)
        self.current = None
        self.edges = None
        self.motion = QVariantAnimation(self)
        self.motion.setStartValue(0.)
        self.motion.setEndValue(1.)
        self.motion.setDuration(500)
        self.motion.valueChanged.connect(self._step)
        self.motion.finished.connect(self._settle)
        self.ripple = QVariantAnimation(self)
        self.ripple.setStartValue(0.)
        self.ripple.setEndValue(1.)
        self.ripple.setDuration(340)
        self.ripple.valueChanged.connect(lambda _: self.update())
        self.press_y = 0

        self.column = QVBoxLayout(self)
        self.column.setContentsMargins(15, 20, 15, 18)
        self.column.setSpacing(9)
        self.logo = QLabel()
        self.logo.setFixedSize(44, 44)
        self.logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.column.addWidget(self.logo, 0, Qt.AlignmentFlag.AlignHCenter)
        self._divider()
        for index, name, label, key in (
            (9, 'grid', 'Обзор дня', 'Ctrl+0'),
            (0, 'mail', 'Почта', 'Ctrl+1'),
            (8, 'board', 'Задачи', 'Ctrl+2'),
            (6, 'table', 'Реестр', 'Ctrl+3'),
        ):
            self._section(index, name, label, key)
        self._divider()
        self.calendar = self._button('calendar', 'Календарь задач', owner.open_calendar)
        self.folders = self._button('folder', 'Папки Mail.ru и черновики', owner.toggle_folders)
        self.column.addStretch(1)
        self.theme_button = self._button('moon', 'Сменить тему', owner.toggle_theme)
        self._section(7, 'settings', 'Настройки')
        self.account = self._button('', 'Подключение Mail.ru', owner.open_mail_connection)
        self.account.setObjectName('railAccount')
        self.account.setFixedSize(40, 40)
        self.column.setAlignment(self.account, Qt.AlignmentFlag.AlignHCenter)
        self.task_count = QLabel(self.buttons[8])
        self.task_count.setObjectName('railBadge')
        self.task_count.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.task_count.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.task_count.hide()
        self.buttons[0].setChecked(True)

    def _divider(self):
        line = QWidget()
        line.setObjectName('railDivider')
        line.setFixedSize(32,1)
        self.column.addSpacing(1)
        self.column.addWidget(line,0,Qt.AlignmentFlag.AlignHCenter)
        self.column.addSpacing(1)

    def _button(self, name, label, action):
        button = RailButton()
        button.setObjectName('railIcon')
        button.setFixedSize(48,46)
        button.setIconSize(QSize(23,23))
        button.setToolTip(label)
        button.setAccessibleName(label)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(action)
        button.pressed.connect(lambda: self._press(button))
        self.symbols[button] = name
        self.column.addWidget(button)
        return button

    def _section(self,index,name,label,key=''):
        button = self._button(name,label,lambda checked=False: self.owner.open_section(index))
        if key:
            button.setToolTip(label+'  ·  '+key)
        self.buttons[index] = button
        self.group.addButton(button)
        button.setCheckable(True)
        button.toggled.connect(lambda checked: self._select(button) if checked else None)

    def _press(self, button):
        self.press_y = button.geometry().center().y()
        self.ripple.stop()
        self.ripple.start()

    def set_count(self, active):
        tip = f'Задачи · {active}'
        self.buttons[8].setToolTip(tip)
        self.buttons[8].setAccessibleDescription(f'Активных задач · {active}')
        self.task_count.setText(str(active) if active < 1000 else '999+')
        width = max(17, self.task_count.fontMetrics().horizontalAdvance(self.task_count.text()) + 6)
        self.task_count.setGeometry(48-width,0,width,17)
        self.task_count.setVisible(active > 0)

    def _select(self, button):
        previous = self.current
        self.current = button
        self._icons()
        if previous is None or not self.isVisible() or previous is button:
            self._settle()
            return
        self.motion.stop()
        self.start_edges = self.edges or (previous.y(), previous.y()+previous.height())
        self.target = button.y()
        self.motion.start()

    def _step(self, u):
        a,b = self.start_edges
        lead,trail = _ease(u/.69),_ease((u-.17)/.83)
        rising = self.target < (a+b)/2-23
        self.edges = (a+(self.target-a)*(lead if rising else trail),
                      b+(self.target+46-b)*(trail if rising else lead))
        self.update()

    def _settle(self):
        self.edges = None
        self.update()

    def _icons(self):
        for button, name in self.symbols.items():
            if name:
                color = self.theme.brand if button is self.current else self.theme.rail_text
                button.setIcon(ui_icon(name,color,23))

    def apply_theme(self, theme):
        self.theme = theme
        self.symbols[self.theme_button] = 'sun' if theme.dark else 'moon'
        mark = plane_pixmap(88,theme)
        mark.setDevicePixelRatio(2)
        self.logo.setPixmap(mark)
        self._icons()
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            t = self.theme
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t.rail))
            p.drawRoundedRect(QRectF(7,8,64,self.height()-16),19,19)
            if self.current is not None:
                top, bottom = self.edges or (self.current.y(), self.current.y()+46)
                p.setBrush(QColor(t.rail_active))
                p.drawRoundedRect(QRectF(15,top,48,bottom-top),13,13)
                p.setBrush(QColor(t.brand))
                p.drawRoundedRect(QRectF(7,top+11,3.8,max(1,bottom-top-22)),1.9,1.9)
            if self.ripple.state() == QVariantAnimation.State.Running:
                v = float(self.ripple.currentValue())
                c = QColor(t.brand)
                c.setAlphaF(.8*(1-v))
                p.setPen(QPen(c,1.7))
                p.setBrush(Qt.BrushStyle.NoBrush)
                radius = 5+23*_ease(v)
                p.drawEllipse(QPointF(39,self.press_y),radius,radius)
        finally:
            p.end()


class FolderDrawer(QWidget):
    """Slide the full Mail.ru folder tree over the workspace without squeezing pages."""
    def __init__(self, parent, rail):
        super().__init__(parent)
        self.rail = rail
        self.setObjectName('folderBackdrop')
        self.panel = QWidget(self)
        self.panel.setObjectName('sidebar')
        self.panel.setFixedWidth(246)
        self.slide = QPropertyAnimation(self.panel,b'pos',self)
        self.slide.setDuration(220)
        self.slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.slide.setEndValue(QPoint(0,8))
        self.escape = QShortcut(QKeySequence('Esc'),self)
        self.escape.activated.connect(self.hide)
        self.hide()
        parent.installEventFilter(self)

    def eventFilter(self, obj, event):
        if event.type()==QEvent.Type.Resize and self.isVisible():
            self._fit()
        return False

    def _fit(self):
        r = self.parentWidget().rect().adjusted(self.rail.width(),0,0,0)
        self.setGeometry(r)
        self.panel.setFixedHeight(max(1, r.height()-16))

    def toggle(self):
        if self.isVisible():
            self.hide()
            return
        self._fit()
        self.raise_()
        self.show()
        self.slide.stop()
        self.slide.setStartValue(QPoint(-self.panel.width(),8))
        self.slide.start()

    def mousePressEvent(self,event):
        if not self.panel.geometry().contains(event.position().toPoint()):
            self.hide()
        event.accept()

    def paintEvent(self,event):
        p=QPainter(self)
        p.fillRect(self.rect(),QColor(12,22,32,55))
        p.end()


class PageFade(QWidget):
    """Briefly dissolve the previous page, without adding effects to live controls."""
    def __init__(self, stack):
        super().__init__(stack)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()
        self.old = None
        self.motion = QVariantAnimation(self)
        self.motion.setStartValue(0.)
        self.motion.setEndValue(1.)
        self.motion.setDuration(220)
        self.motion.valueChanged.connect(lambda _:self.update())
        self.motion.finished.connect(self.clear)

    def clear(self):
        self.motion.stop()
        self.hide()
        self.old = None

    def begin(self, image):
        self.old = image
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self.motion.start()

    def paintEvent(self,event):
        if self.old is None:
            return
        v = float(self.motion.currentValue())
        p = QPainter(self)
        p.setOpacity(1-v*(2-v))
        p.drawPixmap(0,-round(v*15),self.old)
        p.end()


class PageStack(QStackedWidget):
    def __init__(self):
        super().__init__()
        self.fade = PageFade(self)

    def setCurrentWidget(self, page):
        index = self.indexOf(page)
        if index >= 0:
            self.setCurrentIndex(index)

    def setCurrentIndex(self, index):
        if index == self.currentIndex():
            return
        self.fade.clear()
        old = self.currentWidget()
        image = old.grab() if self.isVisible() and old is not None else None
        super().setCurrentIndex(index)
        if image is not None:
            self.fade.begin(image)
            QTimer.singleShot(0,self._animate_page)

    def _animate_page(self):
        page = self.currentWidget()
        if self.isVisible() and page and hasattr(page,'animate'):
            page.animate()
