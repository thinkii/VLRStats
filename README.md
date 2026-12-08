# VCT Analyzer

Aplicación de escritorio (Windows 11) para analizar los partidos de un equipo de VALORANT:
mapas de calor, primeros duelos por zona, victoria de ronda según el sitio de plant (propio y
del rival, en %), tiempos de plant, rendimiento de jugadores y un resumen visual por mapa. Pensada para Team Vitality, con equipos ampliables.

## Arrancar

1. Instala Python 3.10+ (python.org).
2. Doble clic en `run_dev.bat` (crea un entorno, instala dependencias y abre la app).
3. Para un `.exe`: `build_exe.bat` (instala también pyinstaller y pytest) → `dist\VCTAnalyzer\VCTAnalyzer.exe`.

Solo se analizan partidos oficiales descargados de VLR.gg / Riot. No hay datos de ejemplo,
ni importación de archivos, ni «resincronizar todo»: al abrir la app se actualiza sola.

**Colores fijos:** ataque = rojo · defensa = azul · primeras bajas = azul · primeras muertes = rojo.

**Ventana de análisis:** los últimos 6 mapas jugados de cada mapa (los últimos 6 Ascent, los últimos 6 Breeze…). Está en `vct_analyzer/window.py`. VLR se consulta hasta 40 partidos por equipo para llegar a 6 de cada mapa.

**Pestañas:** Resumen · Mapas de calor · Plants · una por mapa.

**Operator:** los mapas de calor y los primeros duelos permiten ver bajas con Operator (VLR da el arma del que mata, no la del que muere), muertes causadas por un Operator rival y muertes de jugadores propios que ese mismo round mataron con Operator.

**Eliminar datos:** el botón «Eliminar datos…» borra todo lo guardado de un equipo (y opcionalmente el equipo). Los mapas compartidos con otro equipo que sigues se conservan.

**Descarga rápida:** primero se leen las fichas de las series (4 a la vez), se calcula qué mapas entrarán en la ventana de los últimos 6 por mapa y solo se descargan esos (4 a la vez, con reintentos). Una actualización normal solo baja lo nuevo.

## Cómo funciona

```
Fuentes (VLR.gg · API Riot)
        └─> modelo común (partida → rondas → bajas con posición → stats de jugador)
              └─> SQLite local (%APPDATA%\VCTAnalyzer\vct.db)
                    └─> analítica (pandas) ─> gráficos (matplotlib) ─> interfaz (PySide6)
```

- **Actualizar** descarga solo lo nuevo (incremental). Hay actualización automática cada N
  minutos (Ajustes).
- **Varias fuentes**: si el mismo mapa llega de dos fuentes se queda la más completa
  (Riot > VLR) y no se cuenta dos veces.
- **Añadir equipo**: botón en la barra. Hace falta el nombre (y alias) y, según la fuente,
  el ID de VLR.gg (`vlr.gg/team/<ID>/…`) o PUUID de jugadores para la API de Riot.
- Si cambia la forma de interpretar VLR (`Database.PARSER_VERSION`), la app borra los mapas de
  VLR guardados y los vuelve a descargar sola.
- **Giro de minimapa:** el sistema de coordenadas de VLR no coincide con el del minimapa en
  algunos mapas. Se detecta solo comparando los plants con los sitios A/B/C (y, si no se puede,
  con la zona dibujada del minimapa). El resultado queda en el Registro («Orientación …»).

## Estado de cada pieza (sé honesto contigo mismo antes de fiarte)

| Pieza | Estado |
|---|---|
| Base de datos, analítica, gráficos, importación, deduplicado, sincronización incremental | Probado con 24 pruebas automáticas (`pytest`) y datos sintéticos (`tests/synth.py`, solo para pruebas) |
| Parser de `val-match-v1` (API Riot) | Probado con un MatchDto de ejemplo escrito a mano; no con respuestas reales |
| Adaptador VLR.gg (`sources/vlr.py`) | **Sin probar contra VLR.gg en vivo.** Escrito con la documentación de `vlrdevapi`; los campos no documentados se leen de forma defensiva. Si falla, ejecuta `python -m vct_analyzer.tools.probe_vlr <id>` y ajusta el fichero |
| Interfaz PySide6 | **Sin ejecutar** (el entorno de desarrollo no tenía PySide6). Compilada sin errores de sintaxis; es lo primero que debes probar |

Límites de los datos:
- La API de Riot exige clave de **producción** aprobada y no está confirmado que incluya partidos VCT.
  El análisis de partidos ya jugados es el uso que encaja con su política; no la uses para scouting previo a un partido.
- Las posiciones solo existen en eventos (bajas, plants), así que los mapas de calor son de
  **dónde ocurren bajas y plants**, no de tiempo de ocupación.
- Las zonas usan los callouts de valorant-api.com (descarga automática la primera vez).
  Sin conexión se usa una cuadrícula 4×4 aproximada.
- El ID de VLR de Vitality (2059) viene de memoria: la sincronización avisa si no coincide.
- Si el bando atacante no viene en los datos, se infiere (rondas 1-12 / 13-24, y alternando en prórroga).
- La clave de Riot se guarda en `%APPDATA%\VCTAnalyzer\settings.json` en texto plano, o usa la
  variable de entorno `RIOT_API_KEY`.

## Estructura

```
vct_analyzer/
  models.py  db.py  maps.py  sync.py  config.py  window.py  charts.py
  sources/   riot.py  vlr.py  importer.py (sin usar en la UI)  base.py  common.py
  analytics/ dataset.py  heatmaps.py  duels.py  plants.py  trends.py (pool de mapas)  performance.py
  ui/        main_window.py  dialogs.py  workers.py
tests/test_core.py
```

## Siguientes pasos naturales

Filtro por rival, comparar dos equipos, exportar tablas a CSV/Excel,
mapas de calor por ronda económica (hace falta la economía de GRID/Riot), y notificación
cuando termine un partido nuevo.
