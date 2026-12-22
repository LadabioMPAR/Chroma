"""Etapa 3: curvas de calibração.

Para cada analito, a reta concentração = a·área + b feita com as áreas dos
padrões (as mesmas da bancada), o desvio de cada padrão em relação à reta e
a tabela onde um padrão pode sair da reta ou ter a concentração corrigida.
"""

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QDoubleSpinBox, QGridLayout, QHBoxLayout, QHeaderView, QListWidget,
    QPushButton, QSpinBox, QTableWidgetItem, QVBoxLayout, QWidget,
)

from chroma.app import theme
from chroma.app.project import model_names
from chroma.app.widgets import (
    LEFT, RIGHT, ROLE_OBJ, Hint, Segmented, TwoLineDelegate, dot_pixmap, fit_table_height,
    label, panel, paper_plot, parse_number, set_role, side_scroll, table, two_line_item,
)

DEV_BAND = 0.05        # faixa sombreada de ±5 % no gráfico de desvios


def equation(curve):
    a, b = curve["a_slope"], curve["b_intercept"]
    txt = f"c = {theme.sig(a)} · A"
    if b:
        txt += f" {'+' if b > 0 else '−'} {theme.sig(abs(b))}"
    return txt


class Curvas(QWidget):
    changed = Signal()
    openFile = Signal(object, object)      # (Chromatogram, peak_index) na bancada
    goImport = Signal()

    def __init__(self, project, parent=None):
        super().__init__(parent)
        self.project = project
        self.current = None                # nome do analito aberto
        root = QHBoxLayout(self)
        root.setContentsMargins(14, 0, 14, 14)
        root.setSpacing(12)
        root.addWidget(self._build_list(), 0)
        root.addWidget(self._build_center(), 1)
        root.addWidget(self._build_side(), 0)

    # ------------------------------------------------------------ montagem
    def _build_list(self):
        f, lay = panel((6, 8, 6, 10))
        f.setFixedWidth(260)
        h = label("Analitos", "h2")
        h.setContentsMargins(8, 0, 0, 4)
        lay.addWidget(h)
        self.list = QListWidget()
        self.list.setItemDelegate(TwoLineDelegate())
        self.list.setMouseTracking(True)
        self.list.setAccessibleName("Analitos")
        self.list.currentItemChanged.connect(self._on_pick)
        lay.addWidget(self.list, 1)
        b = QPushButton("Editar analitos")
        b.setToolTip("Nome e tempo de retenção dos analitos ficam na etapa Importar")
        b.clicked.connect(self.goImport.emit)
        lay.addWidget(b)
        n = label("Um analito é um nome e um tempo de retenção. As concentrações dos padrões "
                  "também ficam na etapa Importar.", muted=True, wrap=True)
        n.setContentsMargins(6, 0, 6, 0)
        lay.addWidget(n)
        return f

    def _build_center(self):
        f, lay = panel()
        lay.setSpacing(6)
        self.title = label("", "h2")
        self.subtitle = label("", muted=True)
        lay.addWidget(self.title)
        lay.addWidget(self.subtitle)
        leg = QHBoxLayout()
        leg.setSpacing(16)
        self.leg_used = Hint(dot_pixmap(theme.INK), "Padrão usado na reta")
        self.leg_out = Hint(dot_pixmap(theme.NEUTRAL_PEAK, hollow=True), "Padrão fora da reta")
        leg.addWidget(self.leg_used)
        leg.addWidget(self.leg_out)
        leg.addWidget(label("Desmarque um padrão na tabela para tirá-lo da reta.", muted=True))
        leg.addStretch(1)
        lay.addLayout(leg)

        self.view = pg.GraphicsLayoutWidget()
        self.view.ci.setContentsMargins(4, 8, 12, 4)
        self.view.ci.layout.setSpacing(0)
        self.main = paper_plot(self.view, 0, 0, ylabel="Concentração")
        self.dev = paper_plot(self.view, 1, 0, xlabel="Área do pico", ylabel="Desvio (%)")
        self.view.ci.layout.setRowStretchFactor(0, 4)
        self.view.ci.layout.setRowStretchFactor(1, 1)
        self.dev.setXLink(self.main)
        self.main.getAxis("bottom").setStyle(showValues=False)
        for p in (self.main, self.dev):
            p.vb.setMouseEnabled(x=False, y=False)
        self.band = pg.LinearRegionItem((-DEV_BAND * 100, DEV_BAND * 100), orientation="horizontal",
                                        movable=False, brush=theme.alpha(theme.NEUTRAL_PEAK, 0.18),
                                        pen=pg.mkPen(None))
        self.dev.addItem(self.band)
        self.dev.addItem(pg.InfiniteLine(0, angle=0, pen=pg.mkPen(theme.ZERO)))
        self.line = self.main.plot(pen=pg.mkPen(theme.FIT, width=1.8))
        self.pts_used = pg.ScatterPlotItem(size=11, pen=pg.mkPen("#FFFFFF", width=1.2))
        self.pts_out = pg.ScatterPlotItem(size=11, brush=None,
                                          pen=pg.mkPen(theme.NEUTRAL_PEAK, width=1.8))
        self.devs = pg.ScatterPlotItem(size=9, pen=pg.mkPen("#FFFFFF", width=1))
        for it in (self.pts_used, self.pts_out):
            self.main.addItem(it)
        self.dev.addItem(self.devs)
        self.labels = []
        self.empty = pg.TextItem("", color=theme.MUTED, anchor=(0.5, 0.5))
        self.main.addItem(self.empty)
        self.view.setMinimumHeight(330)
        lay.addWidget(self.view, 1)

        self.table_title = label("", "h3")
        lay.addWidget(self.table_title)
        self.table = table(["Padrão", "Nominal", "Área", "Calculada", "Desvio", "Usar", ""],
                           stretch=0)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked
                                   | QAbstractItemView.EditTrigger.EditKeyPressed
                                   | QAbstractItemView.EditTrigger.SelectedClicked)
        self.table.itemChanged.connect(self._on_item_changed)
        self.table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(6, 118)
        self.table.horizontalHeaderItem(5).setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.table)
        lay.addWidget(label("Dê dois cliques na concentração nominal para corrigi-la.", muted=True))
        return f

    def _build_side(self):
        side = QWidget()
        col = QVBoxLayout(side)
        col.setContentsMargins(0, 0, 4, 0)
        col.setSpacing(12)

        f, lay = panel()
        self.eq_title = label("", "h2")
        lay.addWidget(self.eq_title)
        self.eq = label("", wrap=True)
        self.eq.setStyleSheet(f"font-size: 15pt; color: {theme.INK}; font-weight: 600;")
        lay.addWidget(self.eq)
        lay.addWidget(label("c é a concentração, A a área do pico", muted=True))
        self.facts = QGridLayout()
        self.facts.setHorizontalSpacing(16)
        self.facts.setVerticalSpacing(2)
        self.fact_vals = {}
        for k, name in enumerate(["R²", "Padrões na reta", "Faixa de área", "Faixa de concentração"]):
            r, c = divmod(k, 2)
            self.facts.addWidget(label(name, muted=True), r * 2, c)
            v = label("")
            self.fact_vals[name] = v
            self.facts.addWidget(v, r * 2 + 1, c)
        lay.addLayout(self.facts)
        lay.addWidget(label("Amostras com área fora desta faixa saem marcadas como extrapolação "
                            "na etapa Quantificar.", muted=True, wrap=True))
        col.addWidget(f)

        f, lay = panel()
        lay.addWidget(label("Ajuste da reta", "h2"))
        lay.addWidget(label("Modelo do pico usado nas áreas", muted=True))
        self.model_seg = Segmented([(m, m) for m in model_names()], "Modelo do pico")
        self.model_seg.changed.connect(self._set_model)
        lay.addWidget(self.model_seg)
        row = QHBoxLayout()
        row.addWidget(label("Intercepto b", muted=True))
        row.addStretch(1)
        self.b_seg = Segmented([("zero", "Zero"), ("livre", "Ajustar")], "Intercepto b")
        self.b_seg.changed.connect(lambda k: self._set_intercept(k == "livre"))
        row.addWidget(self.b_seg)
        lay.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(label("Tolerância do tempo de retenção (min)", muted=True), 1)
        self.tol = QDoubleSpinBox(decimals=2, minimum=0.01, maximum=10.0, singleStep=0.05)
        self.tol.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.tol.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.tol.setKeyboardTracking(False)
        self.tol.setAccessibleName("Tolerância do tempo de retenção, em minutos")
        self.tol.valueChanged.connect(self._set_tolerance)
        row.addWidget(self.tol)
        lay.addLayout(row)
        self.cmp_title = label("", "h3")
        lay.addWidget(self.cmp_title)
        self.cmp = table(["Modelo", "Inclinação a", "R²", "vs. atual"], selectable=False)
        self.cmp.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.cmp)
        col.addWidget(f)

        f, lay = panel()
        lay.addWidget(label("Gravar", "h2"))
        self.save_btn = QPushButton("Gravar curvas")
        self.save_btn.setProperty("primary", True)
        self.save_btn.clicked.connect(self._save_curves)
        lay.addWidget(self.save_btn)
        self.save_note = label("Grava calibracao.txt e calibracao.csv, que a ferramenta "
                               "chroma-quantificar lê.", muted=True, wrap=True)
        lay.addWidget(self.save_note)
        col.addWidget(f)
        col.addStretch(1)
        return side_scroll(side, 392)

    # ------------------------------------------------------------ dados
    def refresh(self):
        p = self.project
        self.model_seg.set_value(p.settings.model)
        self.b_seg.set_value("livre" if p.fit_intercept else "zero")
        self.tol.blockSignals(True)
        self.tol.setValue(p.tolerance)
        self.tol.blockSignals(False)
        names = [a.name for a in p.analytes]
        if self.current not in names:
            self.current = names[0] if names else None
        self.list.blockSignals(True)
        self.list.clear()
        for a in sorted(p.analytes, key=lambda a: a.peak_time):
            c = p.build_curve(a.name)
            if c:
                sub, right, warn = f"a = {theme.sig(c['a_slope'])}", theme.r2(c["R2"]), c["R2"] < 0.99
            else:
                sub, right, warn = "menos de 2 padrões", "", True
            it = two_line_item(f"{a.name}  ({theme.fmt(a.peak_time, 2)} min)", sub, right,
                               a.color, warn, a.name)
            self.list.addItem(it)
            if a.name == self.current:
                self.list.setCurrentItem(it)
        self.list.blockSignals(False)
        self._show()

    def _on_pick(self, item, _prev):
        if item is not None:
            self.current = item.data(ROLE_OBJ)
            self._show()

    def _show(self):
        p = self.project
        a = p.analyte(self.current) if self.current else None
        for it in self.labels:
            self.main.removeItem(it)
        self.labels = []
        if a is None:
            self.title.setText("Nenhum analito")
            self.subtitle.setText("Cadastre os analitos na etapa Importar.")
            self.table.setRowCount(0)
            for it in (self.line, self.pts_used, self.pts_out, self.devs):
                it.setData([], [])
            return
        pts = p.curve_points(a.name)
        curve = p.build_curve(a.name)
        used = [q for q in pts if q["used"]]
        self.title.setText(a.name)
        b_txt = "b ajustado" if p.fit_intercept else "reta pela origem"
        self.subtitle.setText(f"{len(used)} de {len(pts)} padrões na reta, {b_txt}, "
                              f"áreas do modelo {p.settings.model}.")
        self.leg_used.icon.setPixmap(dot_pixmap(a.color))

        # gráfico
        ok = [q for q in pts if q["area"] == q["area"]]
        self.pts_used.setData([q["area"] for q in ok if q["used"]],
                              [q["conc"] for q in ok if q["used"]], brush=pg.mkBrush(a.color))
        self.pts_out.setData([q["area"] for q in ok if not q["used"]],
                             [q["conc"] for q in ok if not q["used"]])
        xmax = max([q["area"] for q in ok] + [1e-9]) * 1.08
        ymax = max([q["conc"] for q in ok] + [1e-9]) * 1.12
        for q in ok:
            # perto da borda direita, o rótulo vai para a esquerda do ponto
            anchor = (1.08, 1.1) if q["area"] > 0.7 * xmax else (-0.08, 1.1)
            t = pg.TextItem(q["chrom"].stem, color=theme.MUTED, anchor=anchor)
            t.setPos(q["area"], q["conc"])
            self.main.addItem(t)
            self.labels.append(t)
        if curve:
            xs = np.array([0.0, xmax])
            self.line.setData(xs, curve["a_slope"] * xs + curve["b_intercept"])
            devs = [(q["area"], (curve["a_slope"] * q["area"] + curve["b_intercept"]) / q["conc"] - 1)
                    for q in ok if q["conc"]]
            self.devs.setData([d[0] for d in devs], [d[1] * 100 for d in devs],
                              brush=[pg.mkBrush(a.color if q["used"] else theme.NEUTRAL_PEAK)
                                     for q in ok if q["conc"]])
            dm = max([abs(d[1]) * 100 for d in devs] + [DEV_BAND * 100 * 1.6])
            self.dev.setYRange(-dm * 1.2, dm * 1.2, padding=0)
            self.empty.setText("")
        else:
            self.line.setData([], [])
            self.devs.setData([], [])
            self.empty.setText("Com menos de 2 padrões não dá para ajustar a reta.\n"
                               "Marque mais padrões na tabela.")
            self.empty.setPos(xmax / 2, ymax / 2)
        self.main.setXRange(0, xmax, padding=0)
        self.main.setYRange(0, ymax, padding=0)

        # tabela
        self.table_title.setText(f"Padrões de {a.name}")
        self.table.blockSignals(True)
        self.table.setRowCount(len(pts))
        for r, q in enumerate(pts):
            calc = (curve["a_slope"] * q["area"] + curve["b_intercept"]) if curve and q["area"] == q["area"] else float("nan")
            dev = calc / q["conc"] - 1 if q["conc"] and calc == calc else float("nan")
            name = QTableWidgetItem(q["chrom"].stem)
            name.setTextAlignment(LEFT)
            if q["motivo"]:
                name.setToolTip(q["motivo"])
            nominal = QTableWidgetItem(theme.num(q["conc"]))
            nominal.setFlags(nominal.flags() | Qt.ItemFlag.ItemIsEditable)
            nominal.setToolTip("Dois cliques para corrigir a concentração")
            area = QTableWidgetItem(theme.sig(q["area"]) if q["area"] == q["area"] else "sem pico")
            calc_i = QTableWidgetItem(theme.sig(calc))
            dev_i = QTableWidgetItem(theme.pct(dev))
            if dev == dev and abs(dev) > DEV_BAND:
                dev_i.setForeground(QBrush(QColor(theme.WARN)))
            use = QTableWidgetItem("")
            use.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            use.setCheckState(Qt.CheckState.Unchecked if a.name in q["chrom"].excluded
                              else Qt.CheckState.Checked)
            use.setToolTip(f"Usar {q['chrom'].stem} na reta")
            for c, it in enumerate((name, nominal, area, calc_i, dev_i, use)):
                if c and c != 5:
                    it.setTextAlignment(RIGHT)
                if c != 1 and c != 5:
                    it.setFlags(it.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if not q["used"] and c in (2, 3, 4):
                    it.setForeground(QBrush(QColor(theme.MUTED)))
                it.setData(Qt.ItemDataRole.UserRole, r)
                self.table.setItem(r, c, it)
            btn = QPushButton("Ver ajuste")
            btn.setToolTip(f"Abrir {q['chrom'].stem} na bancada de picos")
            res = p.fit(q["chrom"])
            j = res.peak_of(a.name)
            pk = res.peaks[j]["peak_index"] if j is not None else None
            btn.clicked.connect(lambda _=False, ch=q["chrom"], i=pk: self.openFile.emit(ch, i))
            self.table.setCellWidget(r, 6, btn)
        self._pts = pts
        fit_table_height(self.table)
        self.table.blockSignals(False)

        # painel da reta
        self.eq_title.setText(f"Reta de {a.name}")
        if curve:
            self.eq.setText(equation(curve))
            self.fact_vals["R²"].setText(theme.r2(curve["R2"]))
            self.fact_vals["Padrões na reta"].setText(str(curve["n_pontos"]))
            self.fact_vals["Faixa de área"].setText(
                f"{theme.sig(curve['area_min'])} a {theme.sig(curve['area_max'])}")
            self.fact_vals["Faixa de concentração"].setText(
                f"{theme.num(curve['conc_min'])} a {theme.num(curve['conc_max'])}")
        else:
            self.eq.setText("sem reta")
            for v in self.fact_vals.values():
                v.setText("—")
        self._fill_compare(a, curve)

    def _fill_compare(self, a, curve):
        p = self.project
        self.cmp_title.setText(f"{a.name} nos quatro modelos")
        rows = []
        for m in model_names():
            c = p.build_curve(a.name, settings=p.settings.with_(model=m))
            rows.append((m, c))
        self.cmp.setRowCount(len(rows))
        cur_a = curve["a_slope"] if curve else None
        for r, (m, c) in enumerate(rows):
            diff = "atual" if m == p.settings.model else (
                theme.pct(c["a_slope"] / cur_a - 1) if c and cur_a else "—")
            items = [QTableWidgetItem(m), QTableWidgetItem(theme.sig(c["a_slope"]) if c else "—"),
                     QTableWidgetItem(theme.r2(c["R2"]) if c else "—"), QTableWidgetItem(diff)]
            for i, it in enumerate(items):
                it.setTextAlignment(RIGHT if i else LEFT)
                if m == p.settings.model:
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                self.cmp.setItem(r, i, it)
        fit_table_height(self.cmp)

    # ------------------------------------------------------------ edição
    def _on_item_changed(self, item):
        r = item.data(Qt.ItemDataRole.UserRole)
        if r is None or not hasattr(self, "_pts") or r >= len(self._pts):
            return
        q = self._pts[r]
        if item.column() == 5:
            self.project.set_excluded(q["chrom"], self.current,
                                      item.checkState() != Qt.CheckState.Checked)
        elif item.column() == 1:
            try:
                v = parse_number(item.text())
            except ValueError:
                v = q["conc"]
            if v is None or v <= 0:
                v = q["conc"]
            self.project.set_concentration(q["chrom"], self.current, v)
        else:
            return
        self.changed.emit()
        self.refresh()

    def _set_model(self, m):
        self.project.set_settings(self.project.settings.with_(model=m))
        self.changed.emit()
        self.refresh()

    def _set_intercept(self, flag):
        self.project.set_fit_intercept(flag)
        self.changed.emit()
        self.refresh()

    def _set_tolerance(self, v):
        self.project.set_tolerance(v)
        self.changed.emit()
        self.refresh()

    def _save_curves(self):
        try:
            paths = self.project.save_curves()
        except (ValueError, OSError) as exc:
            self.save_note.setText(str(exc))
            set_role(self.save_note, "warn")
            return
        self.save_note.setText("Curvas gravadas em " + " e ".join(paths) + ".")
        set_role(self.save_note, None)
