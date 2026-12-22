"""Peças de interface usadas por mais de uma tela."""

import pyqtgraph as pg
from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QFrame, QHBoxLayout, QHeaderView, QLabel,
    QListWidgetItem, QPushButton, QScrollArea, QStyle, QStyledItemDelegate, QTableWidget,
    QVBoxLayout, QWidget,
)

from chroma.app import theme

RIGHT = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
LEFT = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter


def label(text="", role=None, muted=False, wrap=False):
    w = QLabel(text)
    if role:
        w.setProperty("role", role)
    if muted:
        w.setProperty("muted", True)
    w.setWordWrap(wrap)
    return w


def set_role(widget, role):
    """Troca o papel de estilo (h2, warn...) e repinta."""
    widget.setProperty("role", role)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def panel(margins=(14, 12, 14, 14)):
    f = QFrame()
    f.setProperty("panel", True)
    lay = QVBoxLayout(f)
    lay.setContentsMargins(*margins)
    lay.setSpacing(8)
    return f, lay


def side_scroll(widget, width):
    """Coluna lateral com rolagem vertical e largura fixa."""
    widget.setFixedWidth(width - 20)
    scroll = QScrollArea()
    scroll.setWidget(widget)
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setFixedWidth(width)
    return scroll


def dot_icon(color, size=10, hollow=False):
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    if hollow:
        pen = p.pen()
        pen.setColor(QColor(color))
        pen.setWidthF(1.6)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(1, 1, size - 2, size - 2)
    else:
        p.setBrush(QColor(color))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(0, 0, size, size)
    p.end()
    return QIcon(pm)


def chip(name, color):
    return QLabel(f"<span style='color:{color}'>●</span> {name}")


def clear_layout(lay):
    while lay.count():
        it = lay.takeAt(0)
        w = it.widget()
        if w is not None:
            w.hide()
            w.deleteLater()
        elif it.layout() is not None:
            clear_layout(it.layout())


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

    def set_label(self, key, text):
        if key in self.buttons:
            self.buttons[key].setText(text)


def table(headers, stretch=None, selectable=True):
    """Tabela sem grade, cabeçalho discreto e linhas que crescem com o conteúdo."""
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().hide()
    t.setShowGrid(False)
    t.setWordWrap(False)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    if selectable:
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    else:
        t.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        t.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    hh = t.horizontalHeader()
    hh.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    if stretch is not None:
        hh.setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
    hh.setDefaultAlignment(RIGHT)
    left_first_header(t)
    return t


def left_first_header(t):
    """Primeira coluna (nomes) com o cabeçalho à esquerda, como o conteúdo."""
    it = t.horizontalHeaderItem(0)
    if it is not None:
        it.setTextAlignment(LEFT)


def bold_min_width(button, extra=26):
    """Largura mínima do texto em negrito: marcar o botão não corta o texto."""
    bold = QFont(button.font())
    bold.setBold(True)
    button.setMinimumWidth(QFontMetrics(bold).horizontalAdvance(button.text()) + extra)


def elided(label_widget, text, width):
    """Mostra `text` cortado no meio (caminhos longos), com o texto todo na dica."""
    fm = label_widget.fontMetrics()
    label_widget.setText(fm.elidedText(text, Qt.TextElideMode.ElideMiddle, width))
    label_widget.setToolTip(text)


def fit_table_height(t, minimum=40):
    """Altura da tabela = cabeçalho + linhas (sem rolagem interna)."""
    t.resizeRowsToContents()
    h = t.horizontalHeader().height() + sum(t.rowHeight(i) for i in range(t.rowCount())) + 4
    t.setFixedHeight(max(h, minimum))
    t.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)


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


def axis(orientation):
    ax = PtBrAxis(orientation)
    ax.setPen(pg.mkPen(theme.GRID_MAJOR))
    ax.setTextPen(pg.mkPen(theme.MUTED))
    ax.setStyle(tickTextOffset=6)
    ax.enableAutoSIPrefix(False)        # nada de "(x0,001)" no rótulo
    return ax


def paper_plot(layout_widget, row, col, xlabel=None, ylabel=None):
    """PlotItem com o visual de papel de registrador."""
    p = layout_widget.addPlot(row=row, col=col, axisItems={"left": axis("left"),
                                                            "bottom": axis("bottom")})
    p.showGrid(x=True, y=True, alpha=0.55)
    p.setMenuEnabled(False)
    p.hideButtons()
    p.getAxis("left").setWidth(58)
    if xlabel:
        p.setLabel("bottom", xlabel, color=theme.MUTED)
    if ylabel:
        p.setLabel("left", ylabel, color=theme.MUTED)
    return p


class Hint(QWidget):
    """Linha de legenda: um ícone pequeno e um texto."""

    def __init__(self, pixmap, text):
        super().__init__()
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        self.icon = QLabel()
        self.icon.setPixmap(pixmap)
        self.text = QLabel(text)
        h.addWidget(self.icon)
        h.addWidget(self.text)


def line_pixmap(color, dashed=False):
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
    return pm


def box_pixmap(color, a=0.35):
    pm = QPixmap(14, 12)
    pm.fill(theme.alpha(color, a))
    return pm


def dot_pixmap(color, hollow=False):
    return dot_icon(color, 11, hollow).pixmap(11, 11)


# ------------------------------------------------------------ lista de duas linhas
ROLE_TITLE = Qt.ItemDataRole.UserRole + 10
ROLE_SUB = Qt.ItemDataRole.UserRole + 11
ROLE_RIGHT = Qt.ItemDataRole.UserRole + 12
ROLE_COLOR = Qt.ItemDataRole.UserRole + 13
ROLE_WARN = Qt.ItemDataRole.UserRole + 14
ROLE_OBJ = Qt.ItemDataRole.UserRole + 15


class TwoLineDelegate(QStyledItemDelegate):
    """Item de lista com bolinha de cor, título, subtítulo e um valor à direita."""

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), 48)

    def paint(self, p, option, index):
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = option.rect.adjusted(2, 1, -2, -1)
        selected = option.state & QStyle.StateFlag.State_Selected
        hover = option.state & QStyle.StateFlag.State_MouseOver
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.INK) if selected else QColor("#E9EDF0") if hover
                   else Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(box, 6, 6)
        x = box.left() + 10
        color = index.data(ROLE_COLOR)
        if color:
            p.setBrush(QColor(color))
            p.setPen(QColor("#FFFFFF") if selected else Qt.PenStyle.NoPen)
            p.drawEllipse(x, box.center().y() - 5, 10, 10)
            x += 22
        fm = p.fontMetrics()
        right = index.data(ROLE_RIGHT) or ""
        rw = fm.horizontalAdvance(right) + 6 if right else 0
        main = QColor("#FFFFFF") if selected else QColor(theme.TEXT)
        sub = QColor("#C9D3E3") if selected else QColor(theme.MUTED)
        warn = index.data(ROLE_WARN)
        h2 = box.height() // 2
        tr = QRect(x, box.top() + 5, box.right() - x - rw - 10, h2 - 3)
        p.setPen(main)
        p.drawText(tr, LEFT, fm.elidedText(index.data(ROLE_TITLE) or "",
                                           Qt.TextElideMode.ElideRight, tr.width()))
        p.setPen(QColor("#FFD7A8") if (warn and selected) else QColor(theme.WARN) if warn else sub)
        sr = tr.translated(0, h2 - 3)
        p.drawText(sr, LEFT, fm.elidedText(index.data(ROLE_SUB) or "",
                                           Qt.TextElideMode.ElideRight, sr.width()))
        if right:
            p.setPen(sub)
            p.drawText(QRect(box.right() - rw - 8, box.top(), rw, box.height()), RIGHT, right)
        p.restore()


def two_line_item(title, sub="", right="", color=None, warn=False, obj=None):
    it = QListWidgetItem(title)
    it.setData(ROLE_TITLE, title)
    it.setData(ROLE_SUB, sub)
    it.setData(ROLE_RIGHT, right)
    it.setData(ROLE_COLOR, color)
    it.setData(ROLE_WARN, warn)
    it.setData(ROLE_OBJ, obj)
    return it


def parse_number(text):
    """Lê número escrito com vírgula ou ponto; '' -> None. ValueError se inválido."""
    t = (text or "").strip().replace(" ", "")
    if not t:
        return None
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    return float(t)
