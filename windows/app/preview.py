"""On-demand viewer; PDF rasterization uses an isolated cancellable process."""
import os,subprocess,sys,time
from pathlib import Path
from PySide6.QtCore import Qt,QThread,Signal
from PySide6.QtGui import QImage,QPixmap,QImageReader
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QScrollArea,QSpinBox

RENDER_CODE='''import sys,fitz
with fitz.open(sys.argv[1]) as doc:
 p=doc[int(sys.argv[2])-1]
 factor=min(float(sys.argv[3])*1.4,(12000000/max(1,p.rect.width*p.rect.height))**.5)
 pix=p.get_pixmap(matrix=fitz.Matrix(factor,factor),alpha=False)
 sys.stdout.buffer.write(pix.tobytes('png'))
'''

class PdfRender(QThread):
 result=Signal(int,object,str)
 def __init__(self,path,page,zoom,revision):
  super().__init__();self.path=path;self.page=page;self.zoom=zoom;self.revision=revision
 def run(self):
  process=None
  try:
   from components import root
   exe=root()/'runtime/python.exe' if os.name=='nt' else Path(sys.executable)
   # A subprocess avoids concurrent access to MuPDF in different threads.
   process=subprocess.Popen([str(exe),'-I','-c',RENDER_CODE,str(self.path),str(self.page),str(self.zoom)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
   start=time.monotonic()
   while True:
    try:data,error=process.communicate(timeout=.15);break
    except subprocess.TimeoutExpired:
     if self.isInterruptionRequested():process.kill();process.communicate();return
     if time.monotonic()-start>60:raise RuntimeError('Страница слишком сложная. Откройте PDF во внешней программе.')
   if process.returncode:raise RuntimeError('Не удалось подготовить страницу PDF')
   self.result.emit(self.revision,data,'')
  except Exception as error:self.result.emit(self.revision,None,str(error))
  finally:
   if process and process.poll() is None:process.kill();process.communicate()

class AttachmentViewer(QDialog):
 def __init__(self,path,parent=None):
  super().__init__(parent);self.path=Path(path);self.doc=None;self.zoom=1.;self.rendered_pages=[];self.renderer=None;self.revision=0;self.closed=False
  self.setWindowTitle(self.path.name);self.resize(930,750);layout=QVBoxLayout(self);bar=QHBoxLayout()
  self.page=QSpinBox();self.page.setMinimum(1);bar.addWidget(QLabel('Страница'));bar.addWidget(self.page)
  for text,fn in [('−',lambda:self.scale(.8)),('+',lambda:self.scale(1.25))]:
   b=QPushButton(text);b.clicked.connect(fn);bar.addWidget(b)
  self.info=QLabel();bar.addWidget(self.info);bar.addStretch();layout.addLayout(bar)
  self.scroll=QScrollArea();self.label=QLabel();self.label.setAlignment(Qt.AlignmentFlag.AlignCenter);self.scroll.setWidget(self.label);layout.addWidget(self.scroll,1)
  if self.path.suffix.lower()=='.pdf':
   import fitz
   self.doc=fitz.open(self.path)
   if self.doc.is_encrypted or not self.doc.page_count:self.doc.close();self.doc=None;raise ValueError('PDF защищён паролем или не содержит страниц')
   self.page.setMaximum(self.doc.page_count)
  else:
   self.page.setMaximum(1);reader=QImageReader(str(self.path));size=reader.size()
   if size.width()*size.height()>32_000_000:reader.setScaledSize(size.scaled(5600,5600,Qt.AspectRatioMode.KeepAspectRatio))
   self.original=reader.read()
   if self.original.isNull():raise ValueError('Формат изображения не поддерживается')
  self.page.valueChanged.connect(self.render);self.render()
 def scale(self,factor):self.zoom=max(.25,min(3.,self.zoom*factor));self.render()
 def render(self,*args):
  if self.closed:return
  self.revision+=1
  if self.doc:
   self.info.setText('Подготавливаю страницу…')
   if self.renderer:
    self.renderer.requestInterruption();return
   self.start_render()
  else:
   factor=min(self.zoom,(32_000_000/max(1,self.original.width()*self.original.height()))**.5)
   self.display(self.original.scaled(self.original.size()*factor,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
 def start_render(self):
  self.request_page=self.page.value();self.request_zoom=self.zoom
  job=PdfRender(self.path,self.request_page,self.zoom,self.revision);self.renderer=job
  job.result.connect(self.render_result);job.finished.connect(self.render_finished);job.start()
 def render_result(self,revision,data,error):
  if self.closed or revision!=self.revision:return
  if error:self.info.setText(error);return
  image=QImage.fromData(data)
  if image.isNull():self.info.setText('Не удалось прочитать страницу');return
  self.rendered_pages=[self.request_page];self.display(image)
 def render_finished(self):
  job=self.renderer
  if job is None:return
  job.wait();revision=job.revision;self.renderer=None;job.deleteLater()
  if not self.closed and revision!=self.revision:self.start_render()
 def display(self,image):
  pix=QPixmap.fromImage(image);self.label.setPixmap(pix);self.label.resize(pix.size());self.info.setText(f'{self.page.value()} / {self.page.maximum()} · {self.zoom:.0%}')
 def closeEvent(self,event):
  self.closed=True
  if self.renderer:self.renderer.requestInterruption();self.renderer.wait();self.renderer=None
  if self.doc:self.doc.close();self.doc=None
  super().closeEvent(event)
