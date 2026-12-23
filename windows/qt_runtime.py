"""Use this installation's Qt plugins before creating any QApplication."""
import importlib.util,os
from pathlib import Path

_dll_handles=[]
def configure_qt():
    spec=importlib.util.find_spec('PySide6')
    if not spec or not spec.origin:return
    package=Path(spec.origin).resolve().parent
    plugins=package/'plugins'
    if not (plugins/'platforms/qwindows.dll').is_file():return
    # A foreign Qt path inherited from another program must not override ours.
    os.environ['QT_PLUGIN_PATH']=str(plugins)
    os.environ['QT_QPA_PLATFORM_PLUGIN_PATH']=str(plugins/'platforms')
    if os.name=='nt' and hasattr(os,'add_dll_directory') and not _dll_handles:
        _dll_handles.append(os.add_dll_directory(str(package)))
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.setLibraryPaths([str(plugins)])
