"""Diálogos: alta/edición de equipo y ajustes."""
from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit,
    QMessageBox, QPlainTextEdit, QSpinBox, QVBoxLayout,
)

from ..config import Settings
from ..models import Team


class TeamDialog(QDialog):
    def __init__(self, team: Optional[Team] = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Equipo")
        self.team = team
        form = QFormLayout()
        self.name = QLineEdit(team.name if team else "")
        self.tag = QLineEdit(team.tag if team else "")
        self.aliases = QLineEdit(", ".join(team.aliases) if team else "")
        self.vlr = QLineEdit(str(team.vlr_team_id) if team and team.vlr_team_id else "")
        self.vlr.setPlaceholderText("número de vlr.gg/team/<ID>/…")
        self.puuids = QPlainTextEdit("\n".join(team.riot_puuids) if team else "")
        self.puuids.setPlaceholderText("Opcional: un PUUID de jugador de Riot por línea")
        self.puuids.setFixedHeight(80)
        form.addRow("Nombre*", self.name)
        form.addRow("Siglas", self.tag)
        form.addRow("Alias (coma)", self.aliases)
        form.addRow("ID en VLR.gg", self.vlr)
        form.addRow("PUUID Riot", self.puuids)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(QLabel("Los nombres y alias sirven para reconocer al equipo en los datos importados."))
        lay.addWidget(bb)

    def _ok(self) -> None:
        if not self.name.text().strip():
            QMessageBox.warning(self, "Equipo", "El nombre es obligatorio.")
            return
        vlr_txt = self.vlr.text().strip()
        if vlr_txt and not vlr_txt.isdigit():
            QMessageBox.warning(self, "Equipo", "El ID de VLR.gg debe ser un número.")
            return
        self.accept()

    def result_team(self) -> Team:
        return Team(
            id=self.team.id if self.team else None,
            name=self.name.text().strip(), tag=self.tag.text().strip(),
            aliases=[a.strip() for a in self.aliases.text().split(",") if a.strip()],
            vlr_team_id=int(self.vlr.text()) if self.vlr.text().strip() else None,
            riot_puuids=[p.strip() for p in self.puuids.toPlainText().splitlines() if p.strip()],
        )


class SettingsDialog(QDialog):
    def __init__(self, s: Settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Ajustes")
        self.s = s
        form = QFormLayout()
        self.key = QLineEdit(s.riot_api_key)
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setPlaceholderText("Clave de producción de Riot (opcional)")
        self.region = QComboBox()
        self.region.addItems(["eu", "na", "ap", "kr", "br", "latam"])
        self.region.setCurrentText(s.riot_region)
        self.use_vlr = QCheckBox("Usar VLR.gg")
        self.use_vlr.setChecked(s.use_vlr)
        self.use_riot = QCheckBox("Usar API oficial de Riot")
        self.use_riot.setChecked(s.use_riot)
        self.auto = QCheckBox("Actualizar automáticamente")
        self.auto.setChecked(s.auto_update)
        self.minutes = QSpinBox()
        self.minutes.setRange(5, 240)
        self.minutes.setSuffix(" min")
        self.minutes.setValue(s.update_minutes)
        form.addRow("Clave API Riot", self.key)
        form.addRow("Región Riot", self.region)
        form.addRow(self.use_riot)
        form.addRow(self.use_vlr)
        form.addRow(self.auto)
        form.addRow("Cada", self.minutes)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        note = QLabel("La clave se guarda en tu carpeta de usuario (AppData), no en el programa.\n"
                      "También se puede definir con la variable de entorno RIOT_API_KEY.")
        note.setWordWrap(True)
        lay.addWidget(note)
        lay.addWidget(bb)

    def _save(self) -> None:
        s = self.s
        s.riot_api_key = self.key.text().strip()
        s.riot_region = self.region.currentText()
        s.use_vlr, s.use_riot = self.use_vlr.isChecked(), self.use_riot.isChecked()
        s.auto_update, s.update_minutes = self.auto.isChecked(), self.minutes.value()
        s.save()
        self.accept()
