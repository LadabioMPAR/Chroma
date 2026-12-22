"""Etapa 4: quantificar as amostras.

Aplica as curvas da etapa 3 a todos os cromatogramas da pasta de amostras
(os padrões que estiverem nela também, como faz a chroma-quantificar) e
mostra, em cada célula, a concentração e o julgamento de faixa. Clicar numa
célula mostra o pico usado e explica o aviso.
"""

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView, QDoubleSpinBox, QFileDialog, QGridLayout, QHBoxLayout, QHeaderView,
    QPushButton, QSpinBox, QTableWidgetItem, QVBoxLayout, QWidget,
)

from chroma.app import theme
from chroma.app.curvas import equation
from chroma.app.project import model_names
from chroma.app.widgets import (
    LEFT, RIGHT, Segmented, clear_layout, label, left_first_header, panel, paper_plot,
    set_role, side_scroll, table,
)

WARN_STATUS = ("limite", "abaixo", "acima")
MISSING_STATUS = ("ausente", "retirado")
NOTE = {
    "ok": "dentro da curva",
    "limite": "no limite da curva",
    "abaixo": "abaixo do menor padrão",
    "acima": "acima do maior padrão",
    "ausente": "sem pico",
    "retirado": "marcado como ausente",
    "?": "faixa desconhecida",
}


def expected(chrom, analyte):
    """Faz sentido procurar o analito neste arquivo? Num padrão de outro
    analito, a falta do pico é o esperado e não conta como aviso."""
    return not chrom.is_standard or analyte in chrom.concentrations


class Quantificar(QWidget):
    changed = Signal()
    openFile = Signal(object, object)
    goCurves = Signal()

    def __init__(self, project, parent=None):
        super().__init__(parent)
        self.project = project
        self.filter = "todas"
        self.cell = None               # (Chromatogram, analito)
        self.rows = []                 # [(Chromatogram, [resultado por curva])]
        self.curves = []
        root = QHBoxLayout(self)
        root.setContentsMargins(14, 0, 14, 14)
        root.setSpacing(12)
        root.addWidget(self._build_left(), 0)
        root.addWidget(self._build_center(), 1)
        root.addWidget(self._build_detail(), 0)

    # ------------------------------------------------------------ montagem
    def _build_left(self):
        side = QWidget()
        col = QVBoxLayout(side)
        col.setContentsMargins(0, 0, 4, 0)
        col.setSpacing(12)
        f, lay = panel()
        lay.addWidget(label("Curvas em uso", "h2"))
        lay.addWidget(label("Modelo do pico", muted=True))
        self.model_seg = Segmented([(m, m) for m in model_names()], "Modelo do pico")
        self.model_seg.changed.connect(self._set_model)
        lay.addWidget(self.model_seg)
        lay.addWidget(label("Trocar o modelo refaz as curvas e as áreas das amostras juntas.",
                            muted=True, wrap=True))
        self.curve_box = QVBoxLayout()
        self.curve_box.setSpacing(8)
        lay.addLayout(self.curve_box)
        b = QPushButton("Rever curvas")
        b.clicked.connect(self.goCurves.emit)
        lay.addWidget(b)
        col.addWidget(f)

        f, lay = panel()
        lay.addWidget(label("Fator de diluição", "h2"))
        self.dil = QDoubleSpinBox(decimals=3, minimum=0.001, maximum=1e6, singleStep=1.0)
        self.dil.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.dil.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.dil.setKeyboardTracking(False)
        self.dil.setAccessibleName("Fator de diluição")
        self.dil.valueChanged.connect(self._set_dilution)
        lay.addWidget(self.dil)
        lay.addWidget(label("Multiplica a concentração depois da curva. Áreas e avisos de faixa "
                            "continuam valendo para o que foi injetado.", muted=True, wrap=True))
        col.addWidget(f)
        col.addStretch(1)
        return side_scroll(side, 320)

    def _build_center(self):
        f, lay = panel()
        top = QHBoxLayout()
        t = QVBoxLayout()
        t.setSpacing(0)
        t.addWidget(label("Concentrações", "h2"))
        self.subtitle = label("", muted=True)
        t.addWidget(self.subtitle)
        top.addLayout(t, 1)
        self.filter_seg = Segmented([("todas", "Todas as amostras"), ("aviso", "Só com aviso")],
                                    "Filtro")
        self.filter_seg.changed.connect(self._set_filter)
        top.addWidget(self.filter_seg, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(top)

        counts = QHBoxLayout()
        counts.setSpacing(18)
        self.n_ok = label("")
        self.n_out = label("")
        self.n_none = label("")
        for w in (self.n_ok, self.n_out, self.n_none):
            counts.addWidget(w)
        counts.addStretch(1)
        self.export_btn = QPushButton("Exportar CSV")
        self.export_btn.setProperty("primary", True)
        self.export_btn.clicked.connect(self._export)
        counts.addWidget(self.export_btn)
        lay.addLayout(counts)
        self.export_note = label("", muted=True, wrap=True)
        self.export_note.hide()
        lay.addWidget(self.export_note)

        self.table = table(["Amostra"], stretch=None)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.table.setWordWrap(True)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.table.cellClicked.connect(self._on_cell)
        self.table.currentCellChanged.connect(lambda r, c, *_: self._on_cell(r, c))
        lay.addWidget(self.table, 1)
        self.empty = label("", muted=True, wrap=True)
        lay.addWidget(self.empty)
        return f

    def _build_detail(self):
        side = QWidget()
        col = QVBoxLayout(side)
        col.setContentsMargins(0, 0, 4, 0)
        f, lay = panel()
        self.d_title = label("", "h2", wrap=True)
        lay.addWidget(self.d_title)
        self.d_status = label("", wrap=True)
        lay.addWidget(self.d_status)
        self.d_view = pg.GraphicsLayoutWidget()
        self.d_view.ci.setContentsMargins(0, 4, 8, 0)
        self.d_plot = paper_plot(self.d_view, 0, 0, xlabel="Tempo (min)")
        self.d_plot.vb.setMouseEnabled(x=False, y=False)
        self.d_plot.getAxis("left").setWidth(44)
        self.d_view.setFixedHeight(220)
        lay.addWidget(self.d_view)
        self.d_fields = QGridLayout()
        self.d_fields.setHorizontalSpacing(16)
        self.d_fields.setVerticalSpacing(2)
        lay.addLayout(self.d_fields)
        self.d_text = label("", muted=True, wrap=True)
        lay.addWidget(self.d_text)
        self.d_open = QPushButton("Abrir na bancada de picos")
        self.d_open.clicked.connect(self._open_current)
        lay.addWidget(self.d_open)
        col.addWidget(f)
        col.addStretch(1)
        self.d_panel = f
        return side_scroll(side, 380)

    # ------------------------------------------------------------ dados
    def refresh(self):
        p = self.project
        self.model_seg.set_value(p.settings.model)
        self.dil.blockSignals(True)
        self.dil.setValue(p.dilution_factor)
        self.dil.blockSignals(False)
        self.curves = p.curves()
        clear_layout(self.curve_box)
        if not self.curves:
            self.curve_box.addWidget(label("Nenhuma curva. Monte as curvas na etapa Curvas.",
                                           muted=True, wrap=True))
        for c in self.curves:
            a = p.analyte(c["analito"])
            w = label(f"<span style='color:{a.color if a else theme.NEUTRAL_PEAK}'>●</span> "
                      f"<b>{c['analito']}</b><br>{equation(c)}<br>"
                      f"<span style='color:{theme.MUTED}'>área de {theme.sig(c['area_min'])} "
                      f"a {theme.sig(c['area_max'])}</span>", wrap=True)
            w.setTextFormat(Qt.TextFormat.RichText)
            self.curve_box.addWidget(w)

        self.rows = [(c, p.quantify(c, self.curves)) for c in p.quant_files]
        n = {"ok": 0, "out": 0, "none": 0}
        for chrom, rs in self.rows:
            for r in rs:
                if r["status"] in MISSING_STATUS and not expected(chrom, r["analito"]):
                    continue
                if r["status"] in MISSING_STATUS:
                    n["none"] += 1
                elif r["status"] in WARN_STATUS:
                    n["out"] += 1
                else:
                    n["ok"] += 1
        n_warn = sum(1 for _, rs in self.rows if any(r["status"] in WARN_STATUS for r in rs))
        self.filter_seg.set_label("aviso", f"Só com aviso ({n_warn})")
        self.filter_seg.set_value(self.filter)
        self.n_ok.setText(f"<b>{n['ok']}</b> dentro da curva")
        self.n_out.setText(f"<b style='color:{theme.WARN}'>{n['out']}</b> no limite ou fora "
                           f"da faixa dos padrões")
        self.n_none.setText(f"<b>{n['none']}</b> sem pico do analito")
        dil = (f", diluição ×{theme.num(p.dilution_factor)}" if p.dilution_factor != 1 else "")
        self.subtitle.setText(f"{len(self.rows)} cromatogramas, áreas do modelo "
                              f"{p.settings.model}{dil}")
        self.export_btn.setEnabled(bool(self.rows and self.curves))
        self._fill_table()

    def _fill_table(self):
        p = self.project
        rows = self.rows if self.filter == "todas" else [
            (c, rs) for c, rs in self.rows if any(r["status"] in WARN_STATUS for r in rs)]
        self._shown = rows
        heads = ["Amostra"] + [c["analito"] for c in self.curves]
        self.table.blockSignals(True)
        self.table.clear()
        self.table.setColumnCount(len(heads))
        self.table.setHorizontalHeaderLabels(heads)
        left_first_header(self.table)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setRowCount(len(rows))
        for r, (chrom, rs) in enumerate(rows):
            it = QTableWidgetItem(chrom.stem)
            it.setTextAlignment(LEFT)
            f = it.font()
            f.setWeight(QFont.Weight.DemiBold)
            it.setFont(f)
            self.table.setItem(r, 0, it)
            for k, res in enumerate(rs, 1):
                st = res["status"]
                val = "—" if st in MISSING_STATUS else theme.sig(res["concentracao"])
                show = expected(chrom, res["analito"]) or st not in MISSING_STATUS
                note = NOTE.get(st, st) if show else ""
                nominal = chrom.concentrations.get(res["analito"])
                if nominal is not None and st not in MISSING_STATUS:
                    note += f", nominal {theme.num(nominal)}"
                cell = QTableWidgetItem(f"{val}\n{note}")
                cell.setTextAlignment(RIGHT)
                if st in WARN_STATUS:
                    cell.setForeground(QBrush(QColor(theme.WARN)))
                elif st in MISSING_STATUS:
                    cell.setForeground(QBrush(QColor(theme.MUTED)))
                cell.setToolTip(calibration_label(st))
                self.table.setItem(r, k, cell)
        self.table.verticalHeader().setDefaultSectionSize(
            2 * self.table.fontMetrics().height() + 14)
        self.table.blockSignals(False)
        self.empty.setVisible(not rows)
        if not self.project.quant_files:
            self.empty.setText("Nenhum cromatograma na pasta de amostras. Escolha a pasta na "
                               "etapa Importar.")
        elif not rows:
            self.empty.setText("Nenhuma amostra com aviso.")
        # mantém a célula selecionada, ou abre a primeira
        target = None
        for r, (chrom, rs) in enumerate(rows):
            for k, res in enumerate(rs, 1):
                if self.cell and (chrom, res["analito"]) == self.cell:
                    target = (r, k)
        if target is None and rows and self.curves:
            # abre no primeiro aviso; sem aviso, na primeira concentração calculada
            cells = [(r, k, res) for r, (chrom, rs) in enumerate(rows)
                     for k, res in enumerate(rs, 1)]
            first = (next((c for c in cells if c[2]["status"] in WARN_STATUS), None)
                     or next((c for c in cells if c[2]["status"] not in MISSING_STATUS), None)
                     or (cells[0] if cells else None))
            target = first[:2] if first else None
        if target:
            self.table.setCurrentCell(*target)
            self._on_cell(*target)
        else:
            self.d_panel.hide()

    def _on_cell(self, row, col):
        if row < 0 or col < 1 or row >= len(getattr(self, "_shown", [])):
            return
        chrom, rs = self._shown[row]
        if col - 1 >= len(rs):
            return
        self.cell = (chrom, rs[col - 1]["analito"])
        self._show_detail(chrom, rs[col - 1], self.curves[col - 1])

    def _show_detail(self, chrom, res, curve):
        p = self.project
        self.d_panel.show()
        a = p.analyte(res["analito"])
        color = a.color if a else theme.NEUTRAL_PEAK
        st = res["status"]
        self.d_title.setText(f"{chrom.stem}: {res['analito']}")
        if st in MISSING_STATUS:
            self.d_status.setText(NOTE[st].capitalize())
        else:
            self.d_status.setText(f"{theme.sig(res['concentracao'])}, {NOTE.get(st, st)}")
        set_role(self.d_status, "warn" if st in WARN_STATUS else "h3")

        # cromatograma recortado no analito
        self.d_plot.clear()
        t, y = chrom.data()
        tr = curve["tempo_pico"]
        lo, hi = tr - 1.5, tr + 1.5
        band = pg.LinearRegionItem((tr - p.tolerance, tr + p.tolerance), movable=False,
                                   brush=theme.alpha(color, 0.12), pen=pg.mkPen(None))
        self.d_plot.addItem(band)
        fit = p.fit(chrom)
        if res["peak_index"] is not None:
            pr = fit.peaks[res["peak_index"]]
            m = (t >= lo) & (t <= hi)
            self.d_plot.plot(t[m], pr["curve"][m], pen=pg.mkPen(theme.alpha(color, 0.8)),
                             fillLevel=0, brush=theme.alpha(color, 0.3))
        m = (t >= lo) & (t <= hi)
        self.d_plot.plot(t[m], y[m], pen=pg.mkPen(theme.INK, width=1.6))
        self.d_plot.setXRange(lo, hi, padding=0)
        if m.any():
            top = float(np.nanmax(y[m]))
            bot = min(float(np.nanmin(y[m])), 0.0)
            self.d_plot.setYRange(bot - 0.04 * (top - bot), top + 0.1 * (top - bot + 1e-9),
                                  padding=0)

        clear_layout(self.d_fields)
        fields = []
        if res["peak_index"] is not None:
            pr = fit.peaks[res["peak_index"]]
            fields = [("Pico em", f"{theme.fmt(pr['peak_time'], 2)} min"),
                      ("Área", theme.sig(res["area"])),
                      ("Concentração", theme.sig(res["concentracao"])),
                      ("× menor padrão", theme.fmt(res["x_menor_padrao"], 2))]
        fields.append(("Faixa de área da curva",
                       f"{theme.sig(curve['area_min'])} a {theme.sig(curve['area_max'])}"))
        nominal = chrom.concentrations.get(res["analito"])
        if nominal is not None:
            fields.append(("Nominal (padrão)", theme.num(nominal)))
        for k, (name, val) in enumerate(fields):
            r, c = divmod(k, 2)
            self.d_fields.addWidget(label(name, muted=True), r * 2, c)
            self.d_fields.addWidget(label(val), r * 2 + 1, c)
        self.d_text.setText(explain(st, res, curve, p.tolerance))
        self._detail_target = (chrom, res["peak_index"])

    # ------------------------------------------------------------ ações
    def _open_current(self):
        chrom, idx = self._detail_target
        fit = self.project.fit(chrom)
        pk = fit.peaks[idx]["peak_index"] if idx is not None else None
        self.openFile.emit(chrom, pk)

    def _set_filter(self, k):
        self.filter = k
        self._fill_table()

    def _set_model(self, m):
        self.project.set_settings(self.project.settings.with_(model=m))
        self.changed.emit()
        self.refresh()

    def _set_dilution(self, v):
        self.project.set_dilution(v)
        self.changed.emit()
        self.refresh()

    def _export(self):
        default = self.project.export_path()
        path, _ = QFileDialog.getSaveFileName(self, "Exportar concentrações", default,
                                              "CSV (*.csv)")
        if not path:
            return
        try:
            out = self.project.export_quant(path)
        except OSError as exc:
            self.export_note.setText(f"Não foi possível gravar: {exc}")
            set_role(self.export_note, "warn")
        else:
            self.export_note.setText(f"Concentrações exportadas para {out}.")
            set_role(self.export_note, None)
        self.export_note.show()


def calibration_label(status):
    from chroma import calibration
    return calibration.ROTULO_FAIXA.get(status, status)


def explain(status, res, curve, tolerance):
    """Frase que diz o que o status significa para esta amostra."""
    if status == "ausente":
        return (f"Nenhum pico a menos de {theme.fmt(tolerance, 2)} min de "
                f"{theme.fmt(curve['tempo_pico'], 2)} min. Se o pico existe, marque-o na "
                "bancada ou escolha-o como este analito.")
    if status == "retirado":
        return "O analito foi marcado como ausente neste arquivo, na bancada de picos."
    if status == "abaixo":
        return (f"A área é {theme.fmt(res['x_menor_padrao'], 2)} vez a do menor padrão. "
                "A concentração é uma extrapolação para baixo da curva.")
    if status == "acima":
        return ("A área passa a do maior padrão: a concentração é uma extrapolação. "
                "Dilua a amostra ou acrescente um padrão mais concentrado.")
    if status == "limite":
        return "A área está encostada numa ponta da curva, onde a reta erra mais."
    if status == "?":
        return "A curva não tem a faixa de área dos padrões."
    return "A área está entre a do menor e a do maior padrão."
