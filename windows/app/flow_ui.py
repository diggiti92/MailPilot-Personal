"""Native action bar that wraps to fit the reading pane."""
from PySide6.QtWidgets import QLayout, QWidget
from PySide6.QtCore import Qt,QSize,QRect,QPoint

class ReadingActions(QWidget):
    """Keep the main actions on one line as the splitter moves."""
    def __init__(self):
        super().__init__()
        self.secondary = []

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = event.size().width() < 610
        for button, label in self.secondary:
            button.setText('' if compact else label)
            button.setMinimumWidth(32 if compact else 0)
        self.layout().invalidate()

class ActionFlow(QLayout):
    def __init__(self,parent=None):
        super().__init__(parent);self.items=[];self.setContentsMargins(0,0,0,0);self.setSpacing(6)
    def addItem(self,item):self.items.append(item)
    def count(self):return len(self.items)
    def itemAt(self,index):return self.items[index] if 0<=index<len(self.items) else None
    def takeAt(self,index):return self.items.pop(index) if 0<=index<len(self.items) else None
    def expandingDirections(self):return Qt.Orientation(0)
    def hasHeightForWidth(self):return True
    def heightForWidth(self,width):return self.arrange(QRect(0,0,width,0),True)
    def sizeHint(self):return self.minimumSize()
    def minimumSize(self):
        size=QSize()
        for item in self.items:size=size.expandedTo(item.minimumSize())
        return size
    def setGeometry(self,rect):super().setGeometry(rect);self.arrange(rect,False)
    def arrange(self,rect,test):
        x,y,height=rect.x(),rect.y(),0
        for item in self.items:
            size=item.sizeHint()
            if height and x+size.width()>rect.right()+1:
                x=rect.x();y+=height+self.spacing();height=0
            if not test:item.setGeometry(QRect(QPoint(x,y),size))
            x+=size.width()+self.spacing();height=max(height,size.height())
        return y+height-rect.y()
