"""Apply the Stage 30 high-contrast desktop UI refresh before packaging."""
from pathlib import Path

APP = Path(__file__).with_name("app.py")
source = APP.read_text(encoding="utf-8")
old = "app=QApplication(sys.argv); app.setStyleSheet(STYLE)"
new = '''app=QApplication(sys.argv)
    app.setStyleSheet(STYLE + r"""
/* Stage 30 UI refresh: matte surfaces, stronger contrast, no washed-out canvas. */
QMainWindow, QWidget#CentralWorkspace { background: #100d18; color: #f7f2ff; }
QFrame#Sidebar { background: #17111f; border-right: 1px solid #49345f; }
QFrame#Panel { background: #211a2d; border: 1px solid #49365f; border-radius: 15px; }
QFrame#Panel:hover { border: 1px solid #8b5bb0; }
QLabel#Muted { color: #c4b8d2; }
QLabel#Heading { color: #ffffff; font-size: 25px; font-weight: 950; }
QLabel#SectionEyebrow { color: #d0a4f3; }
QPushButton { background: #30243e; border: 1px solid #624b78; color: #fbf8ff; padding: 10px 13px; }
QPushButton:hover { background: #40304f; border: 1px solid #b985e8; }
QPushButton#Nav { color: #e0d5eb; background: transparent; border-color: transparent; }
QPushButton#Nav:hover { background: #2b2038; border-color: #604777; }
QPushButton#Nav[active="true"] { background: #573276; border: 1px solid #b77be8; color: #ffffff; }
QPushButton#Primary { background: #8735c4; border: 1px solid #d5a5f2; color: #ffffff; }
QPushButton#Primary:hover { background: #9c45d8; border-color: #ffffff; }
QLineEdit, QTextEdit, QComboBox { background: #17121f; border: 1px solid #665078; color: #ffffff; padding: 10px 12px; }
QLineEdit:focus, QTextEdit:focus, QComboBox:focus { background: #21182d; border: 1px solid #d1a0f1; }
QTableWidget, QListWidget { background: #17121f; alternate-background-color: #211a2d; color: #f7f2ff; border: 1px solid #59436d; }
QHeaderView::section { background: #30243e; color: #ffffff; border-bottom: 1px solid #8b5bb0; }
QToolButton { background: #30243e; border: 1px solid #624b78; color: #ffffff; }
QToolButton#HeroTile { background: #1b1525; border: 1px solid #59436d; color: #ffffff; }
QScrollBar:vertical { background: #17121f; width: 11px; }
QScrollBar::handle:vertical { background: #70518a; border-radius: 5px; min-height: 30px; }
QStatusBar { background: #17111f; color: #e0d5eb; }
QToolTip { background: #30243e; color: #ffffff; border: 1px solid #b985e8; }
""")'''
if old not in source:
    if 'Stage 30 UI refresh:' in source:
        raise SystemExit('UI refresh already applied; refusing duplicate patch')
    raise SystemExit('Expected QApplication stylesheet anchor not found')
APP.write_text(source.replace(old, new, 1), encoding="utf-8")
print("Applied high-contrast matte UI refresh to app.py")
