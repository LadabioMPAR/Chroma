"""Gráfico do cromatograma: sinal, picos ajustados, soma do ajuste e resíduo.

Clique no traço marca um pico (vai para o máximo local mais próximo); clique
num marcador o seleciona e clique direito nele o retira. Roda do mouse dá zoom e arrastar move, como em
qualquer gráfico do pyqtgraph; os botões de vista da tela repõem a faixa.
"""

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPen
from PySide6.QtWidgets import QVBoxLayout, QWidget

from chroma.app import theme

pg.setConfigOptions(antialias=True, background=theme.PAPER, foreground=theme.MUTED)

MARKER_HIT_PX = 9
TRACE_HIT_PX = 12


class PtBrAxis(pg.AxisItem):
    """Eixo com vírgula decimal."""

    def tickStrings(self, values, scale, spacing):
        out = []
        for s in super().tickStrings(values, scale, spacing):
            s = s.replace(".", ",").replace("−", "-")
            if s.startswith("-") and set(s[1:]) <= set("0,"):
                s = s[1:]
            out.append(s)
        return out


def _axis(orientation):
    ax = PtBrAxis(orientation)
    ax.setPen(pg.mkPen(theme.GRID_MAJOR))
    ax.setTextPen(pg.mkPen(theme.MUTED))
    ax.setStyle(tickTextOffset=6)
    return ax


class ChromatogramPlot(QWidget):
    peakClicked = Signal(int)           # índice do pico (no sinal) clicado
    addPeakAt = Signal(float)           # tempo (min) onde marcar um pico
    removePeak = Signal(int)            # índice do pico a retirar

    def __init__(self, parent=None):
        super().__init__(parent)
        self.view = pg.GraphicsLayoutWidget()
        self.view.ci.layout.setSpacing(0)
        self.view.ci.setContentsMargins(4, 8, 12, 4)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.view)

        self.main = self.view.addPlot(row=0, col=0, axisItems={
            "left": _axis("left"), "bottom": _axis("bottom")})
        self.res = self.view.addPlot(row=1, col=0, axisItems={
            "left": _axis("left"), "bottom": _axis("bottom")})
        self.view.ci.layout.setRowStretchFactor(0, 5)
        self.view.ci.layout.setRowStretchFactor(1, 1)
        self.res.setXLink(self.main)
        self.main.getAxis("bottom").setStyle(showValues=False)
        self.res.setLabel("bottom", "Tempo (min)", color=theme.MUTED)
        self.main.setLabel("left", "Sinal", color=theme.MUTED)
        self.res.setLabel("left", "Resíduo", color=theme.MUTED)
        for p in (self.main, self.res):
            p.showGrid(x=True, y=True, alpha=0.55)
            p.setMenuEnabled(False)
            p.hideButtons()
            p.getAxis("left").setWidth(58)
        self.main.vb.setMouseEnabled(x=True, y=True)
        self.res.vb.setMouseEnabled(x=True, y=False)

        self._bands = []
        self._fills = []
        self._zero_main = pg.InfiniteLine(0, angle=0, pen=pg.mkPen(theme.ZERO))
        self._zero_res = pg.InfiniteLine(0, angle=0, pen=pg.mkPen(theme.ZERO))
        self.main.addItem(self._zero_main)
        self.res.addItem(self._zero_res)
        self.signal = self.main.plot(pen=pg.mkPen(theme.INK, width=1.7))
        self.signal.setZValue(10)
        dash = pg.mkPen(theme.FIT, width=1.7)
        dash.setStyle(Qt.PenStyle.CustomDashLine)
        dash.setDashPattern([5, 3])
        self.total = self.main.plot(pen=dash)
        self.total.setZValue(11)
        self.residual = self.res.plot(pen=pg.mkPen(theme.FIT, width=1.2))
        self.markers = pg.ScatterPlotItem(size=11, symbol="t", pxMode=True)
        self.markers.setZValue(20)
        self.main.addItem(self.markers)
        self.selected_ring = pg.ScatterPlotItem(size=19, symbol="o", pxMode=True,
                                                brush=None, pen=pg.mkPen(theme.INK, width=2))
        self.selected_ring.setZValue(21)
        self.main.addItem(self.selected_ring)

        self._t = np.array([])
        self._marker_pts = []          # (t, y, peak_index)
        self.view.scene().sigMouseClicked.connect(self._on_click)

    # ------------------------------------------------------------------
    def set_bands(self, analytes, tolerance):
        """Faixas de retenção (tR ± tolerância) de cada analito."""
        for b in self._bands:
            self.main.removeItem(b)
        self._bands = []
        for an in analytes:
            r = pg.LinearRegionItem((an.peak_time - tolerance, an.peak_time + tolerance),
                                    movable=False, brush=theme.alpha(an.color, 0.10),
                                    pen=pg.mkPen(None))
            r.setZValue(-10)
            self.main.addItem(r)
            self._bands.append(r)

    def show(self, t, y, result, colors, selected=None):
        """Desenha um cromatograma e seu ajuste.

        `colors` diz a cor de cada pico (lista paralela a result.peaks);
        `selected` é o peak_index do pico em destaque."""
        self._t = t
        self.signal.setData(t, y)
        for f in self._fills:
            self.main.removeItem(f)
        self._fills = []
        self._marker_pts = []
        spots = []
        if result is not None:
            self.total.setData(t, result.total)
            self.residual.setData(t, result.residual)
            ymax = float(np.nanmax(y)) if len(y) else 1.0
            for pr, col in zip(result.peaks, colors):
                i = pr["peak_index"]
                if pr["success"]:
                    c = pr["curve"]
                    m = c > max(ymax, 1e-12) * 2e-3
                    if m.any():
                        sel = selected == i
                        item = pg.PlotDataItem(
                            t[m], c[m], pen=pg.mkPen(theme.alpha(col, 0.9 if sel else 0.5),
                                                     width=1.4 if sel else 1.0),
                            fillLevel=0, brush=theme.alpha(col, 0.34 if sel else 0.18))
                        item.setZValue(1)
                        self.main.addItem(item)
                        self._fills.append(item)
                ty = float(y[i])
                self._marker_pts.append((float(t[i]), ty, i))
                spots.append({"pos": (float(t[i]), ty), "brush": pg.mkBrush(col),
                              "pen": pg.mkPen("#FFFFFF", width=1.2), "data": i})
        else:
            self.total.setData([], [])
            self.residual.setData([], [])
        self.markers.setData(spots)
        sel = [p for p in self._marker_pts if p[2] == selected]
        self.selected_ring.setData([p[0] for p in sel], [p[1] for p in sel])
        self._fit_y()

    def set_xrange(self, lo, hi):
        self.main.setXRange(lo, hi, padding=0)
        self._fit_y()

    def _fit_y(self):
        """Ajusta o eixo y ao que está visível (sinal e resíduo)."""
        if not len(self._t):
            return
        lo, hi = self.main.vb.viewRange()[0]
        m = (self._t >= lo) & (self._t <= hi)
        if not m.any():
            return
        y = self.signal.yData[m]
        top, bot = float(np.nanmax(y)), float(np.nanmin(y))
        span = max(top - min(bot, 0.0), 1e-9)
        self.main.setYRange(min(bot, 0.0) - 0.04 * span, top + 0.10 * span, padding=0)
        if self.residual.yData is not None and len(self.residual.yData):
            r = np.nanmax(np.abs(self.residual.yData[m])) if m.any() else 1.0
            r = max(float(r), span * 0.01)
            self.res.setYRange(-1.15 * r, 1.15 * r, padding=0)

    # ------------------------------------------------------------------
    def _on_click(self, ev):
        """Clique esquerdo num marcador seleciona o pico; clique direito o
        retira. Clique esquerdo no traço (a poucos pixels da linha do sinal)
        marca um pico ali. Clique no papel em branco não faz nada, para um
        clique perdido não criar pico."""
        btn = ev.button()
        if btn not in (Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton) or ev.double():
            return
        pos = ev.scenePos()
        vb = self.main.vb
        if not vb.sceneBoundingRect().contains(pos):
            return
        for t, y, i in self._marker_pts:
            p = vb.mapViewToScene(pg.Point(t, y))
            if abs(p.x() - pos.x()) <= MARKER_HIT_PX and abs(p.y() - pos.y()) <= MARKER_HIT_PX:
                (self.removePeak if btn == Qt.MouseButton.RightButton else self.peakClicked).emit(i)
                ev.accept()
                return
        if btn != Qt.MouseButton.LeftButton or not len(self._t):
            return
        x = float(vb.mapSceneToView(pos).x())
        k = int(np.argmin(np.abs(self._t - x)))
        on_trace = vb.mapViewToScene(pg.Point(self._t[k], self.signal.yData[k]))
        if abs(on_trace.y() - pos.y()) <= TRACE_HIT_PX:
            self.addPeakAt.emit(x)
            ev.accept()
