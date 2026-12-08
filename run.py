"""Punto de entrada: python run.py"""
import sys


def main() -> int:
    from PySide6.QtGui import QColor, QPalette
    from PySide6.QtWidgets import QApplication

    from vct_analyzer.ui.main_window import MainWindow

    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    p = QPalette()
    p.setColor(QPalette.Window, QColor("#191919"))
    p.setColor(QPalette.WindowText, QColor("#efefef"))
    p.setColor(QPalette.Base, QColor("#141414"))
    p.setColor(QPalette.AlternateBase, QColor("#1f1f1f"))
    p.setColor(QPalette.Text, QColor("#efefef"))
    p.setColor(QPalette.Button, QColor("#262626"))
    p.setColor(QPalette.ButtonText, QColor("#efefef"))
    p.setColor(QPalette.Highlight, QColor("#257de0"))
    p.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    p.setColor(QPalette.ToolTipBase, QColor("#262626"))
    p.setColor(QPalette.ToolTipText, QColor("#efefef"))
    app.setPalette(p)
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
