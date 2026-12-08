"""Ventana principal: cabecera, pestañas de análisis y una pestaña por mapa."""
from __future__ import annotations

from typing import Callable, Optional

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QComboBox, QDockWidget, QFileDialog, QFrame, QHBoxLayout, QLabel, QMainWindow, QMessageBox,
    QPlainTextEdit, QPushButton, QTabWidget, QVBoxLayout, QWidget,
)

from .. import charts
from ..analytics import TeamDataset, build_dataset
from ..config import Settings, cache_dir, db_path
from ..db import Database
from ..maps import ORIENT_LABELS, MapCatalog
from ..models import VITALITY_PRESET, Team
from .dialogs import SettingsDialog, TeamDialog
from .workers import SyncThread

QSS = """
* { font-family: 'Segoe UI', 'Inter', sans-serif; font-size: 10pt; }
QMainWindow, QWidget { background: #0b1220; color: #e8edf5; }
QFrame#header { background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #13213a, stop:0.6 #0f1827, stop:1 #0d1421);
                border-bottom: 1px solid #22314b; }
QLabel#title { font-size: 15pt; font-weight: 800; color: #ffffff; letter-spacing: 1px; }
QLabel#muted { color: #8a98b0; }
QLabel#field { color: #8a98b0; font-size: 8pt; font-weight: 700; letter-spacing: 1px; background: transparent; }
QLabel#window { color: #e4b64f; background: #231e12; border: 1px solid #4a3d1f; border-radius: 10px; padding: 3px 12px; font-weight: 600; }
QFrame#controls { background: #0f1827; border: 1px solid #1e2c45; border-radius: 10px; }
QFrame#controls QWidget { background: transparent; }
QPushButton { background: #16233a; border: 1px solid #263753; border-radius: 6px; padding: 6px 14px; }
QPushButton:hover { background: #1d2e4a; border-color: #35507a; }
QPushButton:disabled { color: #5c6a82; }
QPushButton#primary { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #3a95f2, stop:1 #1f6fd0); border-color: #2d82e6; color: white; font-weight: 700; }
QPushButton#primary:hover { background: #3a95f2; }
QPushButton#primary:disabled { background: #22324b; border-color: #22324b; color: #7d8aa0; }
QPushButton#danger { background: #2a1620; border-color: #5a2433; color: #ff8a90; }
QPushButton#danger:hover { background: #3a1a28; }
QComboBox { background: #16233a; border: 1px solid #263753; border-radius: 6px; padding: 5px 10px; min-height: 22px; min-width: 130px; }
QComboBox:hover { border-color: #35507a; }
QComboBox QAbstractItemView { background: #101a2b; selection-background-color: #257de0; border: 1px solid #263753; }
QTabWidget::pane { border: none; }
QTabBar { background: #0b1220; }
QTabBar::tab { background: #111b2e; color: #8a98b0; padding: 8px 20px; margin: 8px 3px 0 3px; border: 1px solid #1e2c45;
               border-radius: 8px; font-weight: 600; }
QTabBar::tab:selected { color: #ffffff; background: #1f6fd0; border-color: #338ced; }
QTabBar::tab:hover:!selected { color: #ffffff; background: #17253d; }
QPlainTextEdit { background: #0a101c; border: none; font-family: Consolas, monospace; font-size: 9pt; }
QDockWidget { color: #e8edf5; }
QToolTip { background: #16233a; color: #e8edf5; border: 1px solid #263753; }
QScrollBar:vertical { background: #0b1220; width: 10px; }
QScrollBar::handle:vertical { background: #263753; border-radius: 5px; }
"""


class ChartTab(QWidget):
    """Un lienzo que se vuelve a dibujar con el tamaño de la ventana, para que todo encaje."""

    def __init__(self, draw: Callable[[Figure], None], controls: Optional[list[QWidget]] = None):
        super().__init__()
        self._draw = draw
        self.fig = Figure(figsize=(9, 6), dpi=100)
        self.canvas = FigureCanvasQTAgg(self.fig)
        self.canvas.setStyleSheet("background:#0f1724")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        box = QFrame()
        box.setObjectName("controls")
        bar = QHBoxLayout(box)
        bar.setContentsMargins(12, 8, 12, 8)
        bar.setSpacing(14)
        for label, c in controls or []:
            bar.addWidget(_field(label, c))
        bar.addStretch(1)
        save = QPushButton("Guardar imagen")
        save.clicked.connect(self.save_image)
        bar.addWidget(save)
        lay.addWidget(box)
        lay.addWidget(self.canvas, 1)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self.redraw)
        self.canvas.mpl_connect("resize_event", lambda e: self._timer.start())
        self._dirty = True
        self._size = (0, 0)

    def invalidate(self) -> None:
        self._dirty = True

    def redraw(self) -> None:
        """Solo vuelve a dibujar si cambió algo (datos, filtros o tamaño); cambiar de pestaña
        sin cambios es instantáneo."""
        size = (self.canvas.width(), self.canvas.height())
        if not self._dirty and size == self._size:
            return
        self._dirty, self._size = False, size
        try:
            self._draw(self.fig)
        except Exception as e:  # noqa: BLE001  un gráfico roto no debe cerrar la app
            self.fig.clear()
            self.fig.set_facecolor(charts.SURFACE)
            self.fig.text(0.5, 0.5, f"No se pudo dibujar:\n{type(e).__name__}: {e}", color=charts.INK2,
                          ha="center", va="center")
        self.canvas.draw_idle()

    def save_image(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Guardar imagen", "grafico.png", "PNG (*.png)")
        if path:
            self.fig.savefig(path, dpi=160, facecolor=self.fig.get_facecolor())


def _field(label: str, widget: QWidget) -> QWidget:
    w = QWidget()
    v = QVBoxLayout(w)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(3)
    t = QLabel(label.upper())
    t.setObjectName("field")
    v.addWidget(t)
    v.addWidget(widget)
    return w


def _combo(items: list[str], current: Optional[str] = None) -> QComboBox:
    c = QComboBox()
    c.addItems(items)
    if current in items:
        c.setCurrentText(current)
    return c


class MainWindow(QMainWindow):
    STATIC_TABS = ["Resumen", "Mapas de calor", "Plants"]

    def __init__(self):
        super().__init__()
        self.setWindowTitle("VCT Analyzer")
        self.resize(1360, 860)
        self.setStyleSheet(QSS)
        self.settings = Settings.load()
        self.db = Database(db_path())
        self.catalog = MapCatalog(cache_dir())
        self.ds: Optional[TeamDataset] = None
        self.sync_thread: Optional[SyncThread] = None
        self._map_tabs: list[str] = []
        self._build_ui()
        self._seed_teams()
        self._load_teams()
        self.timer = QTimer(self)
        self.timer.timeout.connect(lambda: self._sync(silent=True))
        self._apply_timer()
        if self.settings.auto_update:  # actualiza al abrir
            QTimer.singleShot(800, lambda: self._sync(silent=True))

    # ------------------------------------------------------------------ interfaz
    def _build_ui(self) -> None:
        head = QFrame()
        head.setObjectName("header")
        h = QHBoxLayout(head)
        h.setContentsMargins(16, 10, 16, 10)
        title = QLabel("VCT Analyzer")
        title.setObjectName("title")
        h.addWidget(title)
        self.team_combo = QComboBox()
        self.team_combo.setMinimumWidth(190)
        self.team_combo.currentIndexChanged.connect(self._team_changed)
        h.addWidget(self.team_combo)
        for text, fn in (("Añadir equipo", self._add_team), ("Editar", self._edit_team)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            h.addWidget(b)
        b = QPushButton("Eliminar datos…")
        b.setObjectName("danger")
        b.clicked.connect(self._delete_team_data)
        h.addWidget(b)
        self.window_label = QLabel("")
        self.window_label.setObjectName("window")
        h.addWidget(self.window_label)
        self.status = QLabel("")
        self.status.setObjectName("muted")
        h.addWidget(self.status, 1)
        self.sync_btn = QPushButton("Actualizar")
        self.sync_btn.setObjectName("primary")
        self.sync_btn.clicked.connect(lambda: self._sync())
        h.addWidget(self.sync_btn)
        for text, fn in (("Registro", self._toggle_log), ("Ajustes", self._settings)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            h.addWidget(b)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.currentChanged.connect(lambda _i: self._redraw_current())

        # Resumen
        self.t_over = ChartTab(lambda f: charts.draw_overview(f, self.ds))
        self.tabs.addTab(self.t_over, "Resumen")
        # Mapas de calor
        self.heat_map = _combo(["Todos los mapas"])
        self.heat_mode = QComboBox()
        for key, label in (("kills", "Bajas conseguidas"), ("deaths", "Muertes"),
                           ("first_kills", "Primeras bajas"), ("first_deaths", "Primeras muertes"),
                           ("op_kills", "Bajas con Operator"), ("op_first_kills", "Primeras bajas con Operator")):
            self.heat_mode.addItem(label, key)
        self.heat_mode.setCurrentIndex(2)  # primeras bajas
        self.heat_side = _combo(["Ambos bandos", "Ataque", "Defensa"])
        self.heat_player = _combo(["Todos los jugadores"])
        for c in (self.heat_map, self.heat_mode, self.heat_side, self.heat_player):
            c.currentIndexChanged.connect(lambda _i: self._changed())
        self.t_heat = ChartTab(self._draw_heat, [("Mapa", self.heat_map), ("Qué mostrar", self.heat_mode),
                                                 ("Bando", self.heat_side), ("Jugador", self.heat_player)])
        self.tabs.addTab(self.t_heat, "Mapas de calor")
        # Plants y jugadores
        self.plant_map = _combo(["Todos los mapas"])
        self.plant_map.currentIndexChanged.connect(lambda _i: self._changed())
        self.t_plants = ChartTab(self._draw_plants, [("Mapa", self.plant_map)])
        self.tabs.addTab(self.t_plants, "Plants")

        central = QWidget()
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(head)
        lay.addWidget(self.tabs, 1)
        self.setCentralWidget(central)

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.dock = QDockWidget("Registro", self)
        self.dock.setWidget(self.log)
        self.addDockWidget(Qt.BottomDockWidgetArea, self.dock)
        self.dock.hide()

    # ------------------------------------------------------------------ equipos
    def _seed_teams(self) -> None:
        if not self.db.list_teams():
            self.db.save_team(Team(**{**VITALITY_PRESET.__dict__, "id": None}))

    def _load_teams(self, select: Optional[str] = None) -> None:
        self.team_combo.blockSignals(True)
        self.team_combo.clear()
        for t in self.db.list_teams():
            self.team_combo.addItem(t.name)
        want = select or self.settings.last_team
        if want:
            i = self.team_combo.findText(want)
            if i >= 0:
                self.team_combo.setCurrentIndex(i)
        self.team_combo.blockSignals(False)
        self._reload()

    def current_team(self) -> Optional[Team]:
        name = self.team_combo.currentText()
        return self.db.get_team(name) if name else None

    def _add_team(self) -> None:
        d = TeamDialog(None, self)
        if d.exec():
            t = d.result_team()
            self.db.save_team(t)
            self._load_teams(t.name)
            self._sync()

    def _edit_team(self) -> None:
        t = self.current_team()
        if not t:
            return
        d = TeamDialog(t, self)
        if d.exec():
            self.db.save_team(d.result_team())
            self._load_teams(d.result_team().name)

    def _delete_team_data(self) -> None:
        t = self.current_team()
        if not t:
            return
        if self.sync_thread and self.sync_thread.isRunning():
            QMessageBox.information(self, "Actualización en curso", "Espera a que termine la actualización.")
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Eliminar datos")
        box.setText(f"¿Borrar toda la información de {t.name}?")
        box.setInformativeText(
            "Se borran sus mapas, rondas, bajas y estadísticas. Los mapas que también pertenecen a "
            "otro equipo que sigues se conservan. Esta acción no se puede deshacer.")
        only = box.addButton("Borrar solo los datos", QMessageBox.AcceptRole)
        both = box.addButton("Borrar datos y quitar el equipo", QMessageBox.DestructiveRole)
        box.addButton("Cancelar", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() not in (only, both):
            return
        res = self.db.delete_team_data(t, remove_team=box.clickedButton() is both)
        self.log_line(f"Eliminados {res['borrados']} mapas de {t.name}"
                      + (f" ({res['compartidos']} compartidos con otro equipo se conservan)" if res["compartidos"] else ""))
        self.status.setText(f"Datos de {t.name} eliminados")
        self._load_teams(None if box.clickedButton() is both else t.name)

    def _team_changed(self) -> None:
        self.settings.last_team = self.team_combo.currentText()
        self.settings.save()
        self._reload()

    # ------------------------------------------------------------------ datos y dibujo
    def _reload(self) -> None:
        team = self.current_team()
        if not team:
            self.ds = None
            self.window_label.setText("sin equipo")
            self._rebuild_map_tabs()
            return
        self._invalidate_all()
        self.ds = build_dataset(self.db, team, self.catalog)
        ds = self.ds
        self.window_label.setText(
            f"{ds.window_label} · {len(ds.games)} mapas" if not ds.empty else "sin partidos")
        maps_items = ["Todos los mapas"] + ds.maps()
        pl_items = ["Todos los jugadores"] + sorted(self._players())
        for combo, items in ((self.heat_map, maps_items), (self.plant_map, maps_items),
                             (self.heat_player, pl_items)):
            cur = combo.currentText()
            combo.blockSignals(True)
            combo.clear()
            combo.addItems(items)
            if cur in items:
                combo.setCurrentText(cur)
            combo.blockSignals(False)
        self._rebuild_map_tabs()
        for m, (o, st) in ds.orientation.items():
            self.log_line(f"Orientación {m}: {ORIENT_LABELS[o]} ({st})")
        self._redraw_current()

    def _players(self) -> list[str]:
        p = self.ds.players if self.ds is not None else None
        return sorted(p["player"].dropna().unique()) if p is not None and not p.empty else []

    def _rebuild_map_tabs(self) -> None:
        maps = self.ds.maps() if self.ds is not None else []
        if maps == self._map_tabs:
            return
        current = self.tabs.tabText(self.tabs.currentIndex())
        while self.tabs.count() > len(self.STATIC_TABS):
            w = self.tabs.widget(len(self.STATIC_TABS))
            self.tabs.removeTab(len(self.STATIC_TABS))
            w.deleteLater()
        for m in maps:
            self.tabs.addTab(ChartTab(lambda f, m=m: charts.draw_map_summary(f, self.ds, m)), m)
        self._map_tabs = maps
        i = next((k for k in range(self.tabs.count()) if self.tabs.tabText(k) == current), 0)
        self.tabs.setCurrentIndex(i)

    def _side(self, combo: QComboBox) -> TeamDataset:
        side = {"Ataque": "atk", "Defensa": "def"}.get(combo.currentText())
        return self.ds.filter(side=side) if side else self.ds

    def _draw_heat(self, fig: Figure) -> None:
        m = self.heat_map.currentText()
        player = self.heat_player.currentText()
        charts.draw_heatmap(
            fig, self._side(self.heat_side), None if m.startswith("Todos") else m,
            self.heat_mode.currentData(), None if player.startswith("Todos") else player,
            side_label=self.heat_side.currentText().replace("Ambos bandos", "Ambos bandos (ataque y defensa)"))

    def _draw_plants(self, fig: Figure) -> None:
        m = self.plant_map.currentText()
        ds = self.ds if m.startswith("Todos") else self.ds.filter(map_name=m)
        charts.draw_plants(fig, ds)

    def _changed(self) -> None:
        """Un filtro cambió: la pestaña actual debe redibujarse."""
        w = self.tabs.currentWidget()
        if isinstance(w, ChartTab):
            w.invalidate()
        self._redraw_current()

    def _invalidate_all(self) -> None:
        for i in range(self.tabs.count()):
            w = self.tabs.widget(i)
            if isinstance(w, ChartTab):
                w.invalidate()

    def _redraw_current(self) -> None:
        w = self.tabs.currentWidget()
        if isinstance(w, ChartTab) and self.ds is not None:
            w.redraw()

    # ------------------------------------------------------------------ sincronización
    def log_line(self, text: str) -> None:
        self.log.appendPlainText(text)

    def _sync(self, silent: bool = False) -> None:
        team = self.current_team()
        if not team or (self.sync_thread and self.sync_thread.isRunning()):
            return
        self.sync_btn.setEnabled(False)
        self.status.setText("Actualizando…")
        self.log_line(f"— Actualizando {team.name} —")
        self.sync_thread = SyncThread(team, self.settings)
        self.sync_thread.progress.connect(self._progress)
        self.sync_thread.done.connect(lambda rep, s=silent: self._sync_done(rep, s))
        self.sync_thread.start()

    def _progress(self, text: str) -> None:
        self.log_line(text)
        self.status.setText(text.strip()[:90])

    def _sync_done(self, rep, silent: bool) -> None:
        self.sync_btn.setEnabled(True)
        self.log_line("Resultado: " + rep.summary())
        for e in rep.errors:
            self.log_line("  ⚠ " + e)
        self.status.setText("Actualizado" if not rep.errors else f"Actualizado con {len(rep.errors)} avisos (ver Registro)")
        self.catalog = MapCatalog(cache_dir())
        if rep.changed or self.ds is None or self.ds.empty:
            self._reload()
        if rep.errors and not silent:
            self.dock.show()

    def _apply_timer(self) -> None:
        self.timer.stop()
        if self.settings.auto_update:
            self.timer.start(max(5, self.settings.update_minutes) * 60_000)

    def _toggle_log(self) -> None:
        self.dock.setVisible(not self.dock.isVisible())

    def _settings(self) -> None:
        if SettingsDialog(self.settings, self).exec():
            self._apply_timer()

    def closeEvent(self, ev) -> None:
        if self.sync_thread and self.sync_thread.isRunning():
            self.sync_thread.cancel()
            self.sync_thread.wait(3000)
        self.db.close()
        super().closeEvent(ev)
