"""Etapa 2: bancada de picos.

À esquerda, os padrões e as amostras do projeto; no centro, o cromatograma
escolhido com o ajuste e o resíduo; à direita, as opções de ajuste, a tabela
de picos e o pico selecionado comparado nos quatro modelos.

As opções valem para o projeto inteiro: ao mudar uma, o arquivo aberto é
reajustado na hora e os demais em segundo plano, para a coluna de R² da lista
mostrar logo onde o ajuste ficou ruim.
"""

from PySide6.QtCore import QObject, QRect, QRunnable, QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QIcon, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QDoubleSpinBox, QFrame, QGridLayout, QHBoxLayout,
    QHeaderView, QLabel, QListWidget, QListWidgetItem, QPushButton, QScrollArea, QSpinBox,
    QStyle, QStyledItemDelegate, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from chroma.app import theme
from chroma.app.plot import ChromatogramPlot
from chroma.app.project import MODEL_INFO, model_names
from chroma.models import get_model

ROLE_CHROM = Qt.ItemDataRole.UserRole + 1
ROLE_HEADER = Qt.ItemDataRole.UserRole + 2


# ---------------------------------------------------------------- utilidades
def label(text="", role=None, muted=False, wrap=False):
    w = QLabel(text)
    if role:
        w.setProperty("role", role)
    if muted:
        w.setProperty("muted", True)
    w.setWordWrap(wrap)
    return w


def panel():
    f = QFrame()
    f.setProperty("panel", True)
    lay = QVBoxLayout(f)
    lay.setContentsMargins(14, 12, 14, 14)
    lay.setSpacing(8)
    return f, lay


def dot_icon(color, size=10):
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor(color))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(0, 0, size, size)
    p.end()
    return QIcon(pm)


class Segmented(QFrame):
    """Grupo de botões exclusivos (escolha de uma opção entre poucas)."""
    changed = Signal(str)

    def __init__(self, options, accessible_name):
        super().__init__()
        self.setProperty("segmented", True)
        self.setAccessibleName(accessible_name)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(2)
        self.group = QButtonGroup(self)
        self.buttons = {}
        for key, text in options:
            b = QPushButton(text)
            b.setProperty("seg", True)
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            self.group.addButton(b)
            self.buttons[key] = b
            # largura do texto em negrito: marcar o botão não pode cortar o texto
            bold = QFont(b.font())
            bold.setBold(True)
            b.setMinimumWidth(QFontMetrics(bold).horizontalAdvance(text) + 26)
            lay.addWidget(b)
            b.clicked.connect(lambda _=False, k=key: self.changed.emit(k))

    def set_value(self, key):
        b = self.buttons.get(key)
        if b:
            b.setChecked(True)


class FileDelegate(QStyledItemDelegate):
    """Linha da lista de arquivos: bolinhas dos analitos, nome, concentrações
    (padrões) e o pior R² dos picos atribuídos."""

    def __init__(self, bancada):
        super().__init__()
        self.b = bancada

    def sizeHint(self, option, index):
        if index.data(ROLE_HEADER):
            return QSize(option.rect.width(), 34)
        if index.data(ROLE_CHROM) is None:
            return index.data(Qt.ItemDataRole.SizeHintRole) or QSize(option.rect.width(), 56)
        return QSize(option.rect.width(), 46)

    def paint(self, p, option, index):
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = option.rect
        header = index.data(ROLE_HEADER)
        if header:
            f = QFont(option.font)
            f.setBold(True)
            f.setPointSizeF(f.pointSizeF() * 1.05)
            p.setFont(f)
            p.setPen(QColor(theme.TEXT))
            p.drawText(r.adjusted(8, 8, -8, 0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, header)
            p.restore()
            return
        chrom = index.data(ROLE_CHROM)
        if chrom is None:          # linha com o aviso de "nenhuma amostra"
            p.restore()
            return
        selected = option.state & QStyle.StateFlag.State_Selected
        hover = option.state & QStyle.StateFlag.State_MouseOver
        box = r.adjusted(2, 1, -2, -1)
        if selected:
            p.setBrush(QColor(theme.INK))
        elif hover:
            p.setBrush(QColor("#E9EDF0"))
        else:
            p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(box, 6, 6)
        if option.state & QStyle.StateFlag.State_HasFocus and not selected:
            p.setPen(QColor(theme.INK))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(box, 6, 6)

        # bolinhas dos analitos do padrão
        x = box.left() + 10
        cy = box.center().y()
        cols = [self.b.project.analyte(a).color for a in chrom.concentrations
                if self.b.project.analyte(a)] or [theme.NEUTRAL_PEAK]
        for i, c in enumerate(cols[:3]):
            p.setBrush(QColor(c))
            p.setPen(QColor("#FFFFFF") if selected else Qt.PenStyle.NoPen)
            p.drawEllipse(x + i * 6, cy - 5, 10, 10)
        x += 22 + 6 * (min(len(cols), 3) - 1)

        main = QColor("#FFFFFF") if selected else QColor(theme.TEXT)
        sub = QColor("#C9D3E3") if selected else QColor(theme.MUTED)
        res = self.b.project.cached(chrom)
        r2txt = theme.r2(res.min_r2()) if res is not None else "…"
        fm = p.fontMetrics()
        r2w = fm.horizontalAdvance("0,0000") + 4
        text_rect = QRect(x, box.top() + 5, box.right() - x - r2w - 10, box.height() // 2 - 3)
        p.setPen(main)
        p.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   fm.elidedText(chrom.stem, Qt.TextElideMode.ElideMiddle, text_rect.width()))
        subtxt = ", ".join(f"{a} {theme.num(c)}" for a, c in chrom.concentrations.items()) \
            if chrom.concentrations else "amostra"
        sub_rect = text_rect.translated(0, box.height() // 2 - 3)
        p.setPen(sub)
        p.drawText(sub_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   fm.elidedText(subtxt, Qt.TextElideMode.ElideRight, sub_rect.width()))
        warn = res is not None and res.min_r2() < 0.99
        p.setPen(QColor("#FFD7A8") if (warn and selected) else QColor(theme.WARN) if warn else sub)
        p.drawText(QRect(box.right() - r2w - 8, box.top(), r2w, box.height()),
                   Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, r2txt)
        p.restore()


# ---------------------------------------------------------------- ajuste em 2º plano
class _FitSignals(QObject):
    progress = Signal(int, int, int)      # geração, feitos, total
    finished = Signal(int)


class _FitAll(QRunnable):
    def __init__(self, project, jobs, settings, generation):
        super().__init__()
        self.project, self.jobs, self.settings, self.gen = project, jobs, settings, generation
        self.signals = _FitSignals()
        self.cancelled = False

    def run(self):
        for n, (chrom, idx) in enumerate(self.jobs, 1):
            if self.cancelled:
                return
            self.project.fit_indices(chrom, self.settings, idx)
            self.signals.progress.emit(self.gen, n, len(self.jobs))
        self.signals.finished.emit(self.gen)


# ---------------------------------------------------------------- a tela
class Bancada(QWidget):
    def __init__(self, project, parent=None):
        super().__init__(parent)
        self.project = project
        self.current = None           # Chromatogram aberto
        self.selected = None          # peak_index selecionado
        self.view_mode = "regiao"
        self._gen = 0
        self._job = None
        self._refit_timer = QTimer(self, singleShot=True, interval=350)
        self._refit_timer.timeout.connect(self._fit_all_background)

        root = QHBoxLayout(self)
        root.setContentsMargins(14, 0, 14, 14)
        root.setSpacing(12)
        root.addWidget(self._build_list(), 0)
        root.addWidget(self._build_center(), 1)
        root.addWidget(self._build_side(), 0)

        QShortcut(QKeySequence.StandardKey.Delete, self, activated=self._remove_selected)

        self.plot.set_bands(project.analytes, project.tolerance)
        self._populate_list()
        self._sync_controls()
        first = next(iter(project.chromatograms), None)
        if first is not None:
            self._select_file(first)
        self._fit_all_background()

    # ------------------------------------------------------------ montagem
    def _build_list(self):
        f, lay = panel()
        f.setFixedWidth(260)
        lay.setContentsMargins(6, 4, 6, 8)
        self.files = QListWidget()
        self.files.setItemDelegate(FileDelegate(self))
        self.files.setMouseTracking(True)
        self.files.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.files.setAccessibleName("Cromatogramas do projeto")
        self.files.currentItemChanged.connect(self._on_file_changed)
        lay.addWidget(self.files)
        return f

    def _build_center(self):
        f, lay = panel()
        lay.setSpacing(6)
        top = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(0)
        self.title = label("", "h2")
        self.subtitle = label("", muted=True)
        titles.addWidget(self.title)
        titles.addWidget(self.subtitle)
        top.addLayout(titles, 1)
        self.view_seg = Segmented([("regiao", "Região dos analitos"), ("toda", "Corrida inteira")], "Vista")
        self.view_seg.changed.connect(self._set_view)
        top.addWidget(self.view_seg, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(top)

        legend = QHBoxLayout()
        legend.setSpacing(16)
        legend.addWidget(self._legend_line(theme.INK, False, "Sinal"))
        legend.addWidget(self._legend_line(theme.FIT, True, "Soma do ajuste"))
        tol = theme.fmt(self.project.tolerance, 2)
        legend.addWidget(self._legend_band(f"Faixa de retenção ± {tol} min"))
        for an in sorted(self.project.analytes, key=lambda a: a.peak_time):
            chip = QLabel(f"<span style='color:{an.color}'>●</span> {an.name}")
            legend.addWidget(chip)
        legend.addStretch(1)
        lay.addLayout(legend)
        lay.addWidget(label("Clique no traço para marcar um pico. Clique num marcador para "
                            "selecioná-lo; clique direito ou Delete o retira.", muted=True))

        self.plot = ChromatogramPlot()
        self.plot.setMinimumHeight(420)
        self.plot.peakClicked.connect(self._select_peak)
        self.plot.addPeakAt.connect(self._add_peak)
        self.plot.removePeak.connect(self._remove_peak)
        lay.addWidget(self.plot, 1)
        return f

    def _legend_line(self, color, dashed, text):
        pm = QPixmap(24, 10)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = p.pen()
        pen.setColor(QColor(color))
        pen.setWidthF(2)
        if dashed:
            pen.setStyle(Qt.PenStyle.CustomDashLine)
            pen.setDashPattern([2.5, 1.5])
        p.setPen(pen)
        p.drawLine(1, 5, 23, 5)
        p.end()
        return self._legend_item(pm, text)

    def _legend_band(self, text):
        pm = QPixmap(14, 12)
        pm.fill(theme.alpha(theme.NEUTRAL_PEAK, 0.35))
        return self._legend_item(pm, text)

    def _legend_item(self, pm, text):
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        ic = QLabel()
        ic.setPixmap(pm)
        h.addWidget(ic)
        h.addWidget(QLabel(text))
        return w

    def _build_side(self):
        side = QWidget()
        col = QVBoxLayout(side)
        col.setContentsMargins(0, 0, 4, 0)
        col.setSpacing(12)

        # --- Ajuste
        f, lay = panel()
        lay.addWidget(label("Ajuste", "h2"))
        lay.addWidget(label("Modelo do pico", muted=True))
        self.model_seg = Segmented([(m, m) for m in model_names()], "Modelo do pico")
        self.model_seg.changed.connect(lambda m: self._set_setting(model=m))
        lay.addWidget(self.model_seg)
        self.model_desc = label("", muted=True, wrap=True)
        lay.addWidget(self.model_desc)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(2)
        self.det_label = label("Proeminência", muted=True)
        self.det_value = QDoubleSpinBox(decimals=3, minimum=0.0, maximum=1e6, singleStep=0.01)
        self.det_value.setAccessibleName("Limiar de detecção")
        self.dist_value = QSpinBox(minimum=1, maximum=10000)
        self.dist_value.setAccessibleName("Distância mínima entre picos, em pontos")
        self.win_value = QSpinBox(minimum=1, maximum=100000)
        for w in (self.det_value, self.dist_value, self.win_value):
            w.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
            w.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.win_value.setAccessibleName("Janela de ajuste, em pontos para cada lado")
        for c, (lbl, w) in enumerate([(self.det_label, self.det_value),
                                      (label("Distância (pts)", muted=True), self.dist_value),
                                      (label("Janela (± pts)", muted=True), self.win_value)]):
            grid.addWidget(lbl, 0, c)
            grid.addWidget(w, 1, c)
        lay.addLayout(grid)
        self.det_value.valueChanged.connect(self._on_detect_changed)
        self.dist_value.valueChanged.connect(lambda v: self._set_setting(distance=int(v)))
        self.win_value.valueChanged.connect(lambda v: self._set_setting(extra_window=int(v)))

        row = QHBoxLayout()
        row.addWidget(label("Picos sobrepostos", muted=True))
        row.addStretch(1)
        self.mode_seg = Segmented([("individual", "Um a um"), ("cluster", "Juntos")], "Picos sobrepostos")
        self.mode_seg.changed.connect(lambda m: self._set_setting(mode=m))
        self.mode_seg.setToolTip("Um a um: cada pico na sua janela.\n"
                                 "Juntos: picos que se encostam são ajustados como soma, "
                                 "com uma reta de linha de base local.")
        row.addWidget(self.mode_seg)
        lay.addLayout(row)
        self.status = label("", muted=True, wrap=True)
        lay.addWidget(self.status)
        col.addWidget(f)

        # --- Picos detectados
        f, lay = panel()
        head = QHBoxLayout()
        head.addWidget(label("Picos detectados", "h2"))
        head.addStretch(1)
        self.n_peaks = label("", muted=True)
        head.addWidget(self.n_peaks)
        lay.addLayout(head)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Tempo (min)", "Área", "R²", "Analito"])
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        hh.setDefaultAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.table.itemSelectionChanged.connect(self._on_table_selection)
        lay.addWidget(self.table)
        self.reset_btn = QPushButton("Voltar aos picos detectados")
        self.reset_btn.clicked.connect(self._reset_peaks)
        lay.addWidget(self.reset_btn)
        col.addWidget(f)

        # --- Pico selecionado
        f, lay = panel()
        head = QHBoxLayout()
        self.sel_title = label("", "h2", wrap=True)
        head.addWidget(self.sel_title, 1)
        self.remove_btn = QPushButton("Retirar")
        self.remove_btn.setToolTip("Retirar este pico do ajuste (Delete)")
        self.remove_btn.clicked.connect(self._remove_selected)
        head.addWidget(self.remove_btn, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(head)
        self.params = QGridLayout()
        self.params.setHorizontalSpacing(18)
        self.params.setVerticalSpacing(2)
        lay.addLayout(self.params)
        lay.addSpacing(4)
        lay.addWidget(label("O mesmo pico nos quatro modelos", "h3"))
        self.cmp = QTableWidget(0, 4)
        self.cmp.setHorizontalHeaderLabels(["Modelo", "Área", "R²", "vs. atual"])
        self.cmp.verticalHeader().hide()
        self.cmp.setShowGrid(False)
        self.cmp.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.cmp.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.cmp.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.cmp.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        ch = self.cmp.horizontalHeader()
        ch.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        ch.setDefaultAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self.cmp)
        self.cmp_note = label("", muted=True, wrap=True)
        lay.addWidget(self.cmp_note)
        self.sel_panel = f
        col.addWidget(f)
        col.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidget(side)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        side.setFixedWidth(372)
        scroll.setFixedWidth(392)
        return scroll

    # ------------------------------------------------------------ lista
    def _populate_list(self):
        self.files.clear()

        def header(text):
            it = QListWidgetItem()
            it.setData(ROLE_HEADER, text)
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            self.files.addItem(it)

        header("Padrões")
        for c in self.project.standards:
            it = QListWidgetItem(c.stem)
            it.setData(ROLE_CHROM, c)
            self.files.addItem(it)
        header("Amostras")
        if self.project.samples:
            for c in self.project.samples:
                it = QListWidgetItem(c.stem)
                it.setData(ROLE_CHROM, c)
                self.files.addItem(it)
        else:
            it = QListWidgetItem()
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            self.files.addItem(it)
            note = label("Nenhuma amostra fora dos padrões. As amostras vêm da pasta "
                         "[quantify].chromatograms_root do config.", muted=True, wrap=True)
            note.setContentsMargins(8, 0, 8, 0)
            it.setSizeHint(QSize(200, 84))
            self.files.setItemWidget(it, note)

    def _item_of(self, chrom):
        for i in range(self.files.count()):
            if self.files.item(i).data(ROLE_CHROM) is chrom:
                return self.files.item(i)
        return None

    def _on_file_changed(self, item, _prev):
        c = item.data(ROLE_CHROM) if item else None
        if c is not None and c is not self.current:
            self._select_file(c, from_list=True)

    def _select_file(self, chrom, from_list=False):
        self.current = chrom
        self.selected = None
        if not from_list:
            it = self._item_of(chrom)
            if it:
                self.files.setCurrentItem(it)
        self._refresh(reset_view=True)

    # ------------------------------------------------------------ opções
    def _sync_controls(self):
        s = self.project.settings
        for w in (self.det_value, self.dist_value, self.win_value):
            w.blockSignals(True)
        if s.method == "relative_height":
            self.det_label.setText("Altura relativa")
            self.det_value.setValue(s.height_rel)
        else:
            self.det_label.setText("Proeminência")
            self.det_value.setValue(s.prominence)
        self.dist_value.setValue(s.distance)
        self.win_value.setValue(s.extra_window)
        for w in (self.det_value, self.dist_value, self.win_value):
            w.blockSignals(False)
        self.model_seg.set_value(s.model)
        self.mode_seg.set_value(s.mode)
        self.view_seg.set_value(self.view_mode)
        self.model_desc.setText(MODEL_INFO.get(s.model, ""))

    def _on_detect_changed(self, v):
        if self.project.settings.method == "relative_height":
            self._set_setting(height_rel=float(v))
        else:
            self._set_setting(prominence=float(v))

    def _set_setting(self, **kw):
        new = self.project.settings.with_(**kw)
        if new == self.project.settings:
            return
        self.project.settings = new
        self._sync_controls()
        self._refresh()
        self._refit_timer.start()

    def _fit_all_background(self):
        if self._job is not None:
            self._job.cancelled = True
        self._gen += 1
        s = self.project.settings
        jobs = [(c, self.project.peak_indices(c, s)) for c in self.project.chromatograms]
        job = _FitAll(self.project, jobs, s, self._gen)
        job.signals.progress.connect(self._on_fit_progress)
        job.signals.finished.connect(self._on_fit_finished)
        self._job = job
        self.status.setText(f"Ajustando os {len(jobs)} cromatogramas com {s.model}…")
        QThreadPool.globalInstance().start(job)

    def _on_fit_progress(self, gen, done, total):
        if gen == self._gen:
            self.files.viewport().update()

    def _on_fit_finished(self, gen):
        if gen != self._gen:
            return
        self._job = None
        res = [self.project.cached(c) for c in self.project.chromatograms]
        bad = [c.stem for c, r in zip(self.project.chromatograms, res)
               if r is not None and r.min_r2() < 0.99]
        s = self.project.settings
        n = len(res)
        modo = "um a um" if s.mode == "individual" else "picos juntos"
        txt = f"{n} cromatogramas ajustados com {s.model}, {modo}."
        if bad:
            txt += f" R² abaixo de 0,99 em {len(bad)}: {', '.join(bad[:4])}" + ("…" if len(bad) > 4 else ".")
        self.status.setText(txt)
        self.status.setProperty("role", "warn" if bad else None)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.files.viewport().update()

    # ------------------------------------------------------------ vista
    def _set_view(self, mode):
        self.view_mode = mode
        self._apply_view()

    def _apply_view(self):
        if self.current is None:
            return
        t, _ = self.current.data()
        win = self.project.analyte_window()
        if self.view_mode == "regiao" and win:
            self.plot.set_xrange(max(win[0], float(t[0])), min(win[1], float(t[-1])))
        else:
            self.plot.set_xrange(float(t[0]), float(t[-1]))

    # ------------------------------------------------------------ desenho
    def _colors(self, result):
        out = []
        for a in result.analyte_of:
            an = self.project.analyte(a) if a else None
            out.append(an.color if an else theme.NEUTRAL_PEAK)
        return out

    def _refresh(self, reset_view=False):
        c = self.current
        if c is None:
            return
        t, y = c.data()
        res = self.project.fit(c)
        if self.selected is not None and self.selected not in res.peak_indices:
            self.selected = None
        if self.selected is None:
            # abre no pico do analito do padrão, ou no maior pico atribuído
            for a in c.concentrations:
                j = res.peak_of(a)
                if j is not None:
                    self.selected = res.peaks[j]["peak_index"]
                    break
        self.plot.show(t, y, res, self._colors(res), self.selected)
        if reset_view:
            self._apply_view()

        self.title.setText(c.stem)
        if c.concentrations:
            conc = ", ".join(f"{a} {theme.num(v)}" for a, v in c.concentrations.items())
            self.subtitle.setText(f"Padrão: {conc}. Modelo {res.settings.model}.")
        else:
            self.subtitle.setText(f"Amostra. Modelo {res.settings.model}.")
        self._fill_table(res)
        self._fill_selected(res)
        self.reset_btn.setVisible(bool(c.added or c.removed))
        self.files.viewport().update()

    def _fill_table(self, res):
        self.table.blockSignals(True)
        self.table.setRowCount(len(res.peaks))
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        sel_row = None
        manual = self.current.added
        for r, (pr, an) in enumerate(zip(res.peaks, res.analyte_of)):
            tt = QTableWidgetItem(theme.fmt(pr["peak_time"], 2))
            if pr["peak_index"] in manual:
                f = tt.font()
                f.setItalic(True)
                tt.setFont(f)
                tt.setToolTip("Marcado à mão")
            area = QTableWidgetItem(theme.sig(pr["area"]))
            r2 = QTableWidgetItem(theme.r2(pr["R2"]))
            if not pr["success"]:
                r2.setText("falhou")
                r2.setForeground(QBrush(QColor(theme.WARN)))
                r2.setToolTip(pr.get("error", ""))
            elif pr["R2"] < 0.99:
                r2.setForeground(QBrush(QColor(theme.WARN)))
            for it in (tt, area, r2):
                it.setTextAlignment(right)
            a_obj = self.project.analyte(an) if an else None
            ai = QTableWidgetItem(an or "sem analito")
            ai.setIcon(dot_icon(a_obj.color if a_obj else theme.NEUTRAL_PEAK))
            if not an:
                ai.setForeground(QBrush(QColor(theme.MUTED)))
            for col, it in enumerate((tt, area, r2, ai)):
                self.table.setItem(r, col, it)
            if pr["peak_index"] == self.selected:
                sel_row = r
        self.table.clearSelection()
        if sel_row is not None:
            self.table.selectRow(sel_row)
        self.table.resizeRowsToContents()
        h = self.table.horizontalHeader().height() + sum(
            self.table.rowHeight(i) for i in range(self.table.rowCount())) + 4
        self.table.setFixedHeight(max(h, 40))
        self.table.blockSignals(False)
        n = len(res.peaks)
        na = sum(1 for a in res.analyte_of if a)
        self.n_peaks.setText(f"{n} {'pico' if n == 1 else 'picos'}, {na} com analito")

    def _fill_selected(self, res):
        while self.params.count():
            w = self.params.takeAt(0).widget()
            if w:
                w.hide()
                w.deleteLater()
        j = next((k for k, p in enumerate(res.peaks) if p["peak_index"] == self.selected), None)
        self.sel_panel.setVisible(j is not None)
        if j is None:
            return
        pr, an = res.peaks[j], res.analyte_of[j]
        self.sel_title.setText(f"Pico em {theme.fmt(pr['peak_time'], 2)} min, "
                               f"{an if an else 'sem analito'}")
        names = get_model(res.settings.model).param_names
        for k, n in enumerate(names):
            r, c = divmod(k, 2)
            self.params.addWidget(label(theme.GREEK.get(n, n), muted=True), r * 2, c)
            self.params.addWidget(label(theme.sig(pr["params"].get(n))), r * 2 + 1, c)

        rows = self.project.compare_models(self.current, pr["peak_index"])
        cur = pr["area"]
        self.cmp.setRowCount(len(rows))
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        for r, (m, area, r2) in enumerate(rows):
            diff = "atual" if m == res.settings.model else (
                "—" if not cur or area != area else f"{(area / cur - 1) * 100:+.1f}%".replace(".", ","))
            items = [QTableWidgetItem(m), QTableWidgetItem(theme.sig(area)),
                     QTableWidgetItem(theme.r2(r2)), QTableWidgetItem(diff)]
            for i, it in enumerate(items):
                it.setTextAlignment(right if i else Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
                if m == res.settings.model:
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                self.cmp.setItem(r, i, it)
        self.cmp.resizeRowsToContents()
        self.cmp.setFixedHeight(self.cmp.horizontalHeader().height() + sum(
            self.cmp.rowHeight(i) for i in range(self.cmp.rowCount())) + 4)
        best = max(rows, key=lambda x: -1 if x[2] != x[2] else x[2])
        self.cmp_note.setText(
            f"Maior R² com {best[0]}. Use o mesmo modelo nos padrões e nas amostras: "
            "a curva corrige a diferença de área entre modelos.")

    # ------------------------------------------------------------ picos
    def _select_peak(self, peak_index):
        self.selected = peak_index
        self._refresh()

    def _on_table_selection(self):
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        res = self.project.fit(self.current)
        i = res.peaks[rows[0].row()]["peak_index"]
        if i != self.selected:
            self._select_peak(i)

    def _add_peak(self, time_min):
        self.selected = self.project.add_peak(self.current, time_min)
        self._refresh()
        self.files.viewport().update()

    def _remove_peak(self, peak_index):
        self.project.remove_peak(self.current, peak_index)
        if self.selected == peak_index:
            self.selected = None
        self._refresh()

    def _remove_selected(self):
        if self.selected is not None and self.current is not None:
            self._remove_peak(self.selected)

    def _reset_peaks(self):
        self.project.reset_peaks(self.current)
        self.selected = None
        self._refresh()
