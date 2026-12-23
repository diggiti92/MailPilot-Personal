"""Folder rows with a separately clickable unread badge."""
from PySide6.QtCore import Qt,Signal,QRect,QSize
from PySide6.QtGui import QColor,QFont
from themes import palette
from PySide6.QtWidgets import QListWidget,QStyledItemDelegate,QStyle,QStyleOptionViewItem

COUNT_ROLE=Qt.ItemDataRole.UserRole+1

def badge_rect(rect,count,metrics):
    width=max(24,metrics.horizontalAdvance(str(count))+14)
    return QRect(rect.right()-width-8,rect.center().y()-11,width,22)

class FolderDelegate(QStyledItemDelegate):
    def sizeHint(self,option,index):return QSize(170,36)
    def paint(self,painter,option,index):
        opt=QStyleOptionViewItem(option);self.initStyleOption(opt,index)
        count=index.data(COUNT_ROLE) or 0
        if not count:return super().paint(painter,option,index)
        text=opt.text;opt.text=''
        style=opt.widget.style();style.drawControl(QStyle.ControlElement.CE_ItemViewItem,opt,painter,opt.widget)
        painter.save();painter.setFont(opt.font)
        badge=badge_rect(opt.rect,count,painter.fontMetrics())
        area=style.subElementRect(QStyle.SubElement.SE_ItemViewItemText,opt,opt.widget)
        area.setRight(badge.left()-8)
        theme = palette(opt.widget.property('mailTheme'))
        painter.setPen(QColor(theme.rail_text))
        painter.drawText(area,Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignLeft,painter.fontMetrics().elidedText(text,Qt.TextElideMode.ElideRight,max(0,area.width())))
        painter.setRenderHint(painter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(QColor(theme.brand));painter.drawRoundedRect(badge,10,10)
        font=QFont(opt.font);font.setBold(True);font.setPixelSize(12);painter.setFont(font);painter.setPen(QColor('#10343d'))
        painter.drawText(badge,Qt.AlignmentFlag.AlignCenter,str(count));painter.restore()

class FolderList(QListWidget):
    unreadClicked=Signal(object)
    def mousePressEvent(self,event):
        item=self.itemAt(event.position().toPoint())
        if item and event.button()==Qt.MouseButton.LeftButton:
            count=item.data(COUNT_ROLE) or 0
            if count and badge_rect(self.visualItemRect(item),count,self.fontMetrics()).contains(event.position().toPoint()):
                self.unreadClicked.emit(item);event.accept();return
        super().mousePressEvent(event)
