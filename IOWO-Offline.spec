# Build on Windows: .venv\Scripts\python -m PyInstaller IOWO-Offline.spec
from pathlib import Path
import ast
from PyInstaller.utils.hooks import collect_submodules

root=Path(SPECPATH)
app_version=next(ast.literal_eval(node.value) for node in ast.parse((root/'launcher.py').read_text(encoding='utf-8')).body
                 if isinstance(node,ast.Assign) and any(isinstance(target,ast.Name) and target.id=='APP_VERSION' for target in node.targets))
analysis=Analysis(
    [str(root/'launcher.py')], pathex=[str(root)], binaries=[],
    datas=[(str(root/'templates'),'templates'),(str(root/'static'),'static'),
           (str(root/'starter-event.json'),'.'),(str(root/'starter_assets'),'starter_assets'),
           (str(root/'windows_setup.ps1'),'.'),(str(root/'windows_print.ps1'),'.'),(str(root/'Start-AppUpdate.ps1'),'.')],
    # ReportLab's barcode widgets import implementations dynamically. Include the
    # whole barcode package, not only qrencoder, for Wi-Fi/URL QR and printable IDs.
    hiddenimports=['cheroot.ssl.builtin','PIL.ImageTk']+collect_submodules('reportlab.graphics.barcode'),
    hookspath=[],hooksconfig={},runtime_hooks=[],excludes=['pytest','unittest'],
    noarchive=False,optimize=0,
)
pyz=PYZ(analysis.pure)
exe=EXE(pyz,analysis.scripts,analysis.binaries,analysis.datas,[],
        name='IOWO Offline Registration '+app_version,debug=False,bootloader_ignore_signals=False,
        strip=False,upx=False,console=False,disable_windowed_traceback=False,
        icon=str(root/'static/img/logo.png'))
