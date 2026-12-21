"""GUI nova: estado do projeto (sem Qt) e um teste de fumaça da bancada."""

import os

import numpy as np
import pandas as pd
import pytest

from chroma.app.project import FitSettings, Project

EXEMPLO = os.path.join(os.path.dirname(__file__), "..", "examples", "padroes_hplc", "config.toml")


@pytest.fixture
def projeto():
    return Project.load(EXEMPLO)


def _chrom(p, stem):
    return next(c for c in p.chromatograms if c.stem == stem)


def test_projeto_do_exemplo(projeto):
    assert len(projeto.standards) == 12
    assert projeto.samples == []          # as amostras do exemplo são os próprios padrões
    assert [a.name for a in projeto.analytes] == ["Glicose", "Celobiose", "Xilose"]
    assert _chrom(projeto, "Glic_3gl_5").concentrations == {"Glicose": 0.75}
    # padrões agrupados por analito e em ordem de concentração
    assert [c.stem for c in projeto.standards[:4]] == [
        "Celob_1gl_5", "Celob_1gl_10", "Celob_1gl_20", "Celob_1gl_40"]


def test_configuracao_lida_do_config(projeto):
    s = projeto.settings
    assert (s.model, s.prominence, s.distance, s.extra_window, s.mode) == (
        "gamma", 0.1, 1, 10, "individual")
    assert projeto.tolerance == 0.35


def test_ajuste_bate_com_a_ferramenta_chroma_ajuste(projeto):
    # mesmas opções da chroma-ajuste -> mesma área que a calibração usa
    r = projeto.fit(_chrom(projeto, "Glic_3gl_20"))
    j = r.peak_of("Glicose")
    assert j is not None
    assert r.peaks[j]["area"] == pytest.approx(12.3071, rel=1e-4)
    assert r.analyte_of.count("Glicose") == 1
    assert np.allclose(r.residual, _chrom(projeto, "Glic_3gl_20").data()[1] - r.total)


def test_ajuste_fica_em_cache_por_opcoes(projeto):
    c = _chrom(projeto, "Glic_3gl_20")
    assert projeto.cached(c) is None
    r = projeto.fit(c)
    assert projeto.cached(c) is r
    assert projeto.fit(c) is r
    projeto.settings = projeto.settings.with_(model="emg")
    assert projeto.cached(c) is None


def test_marcar_e_retirar_pico(projeto):
    c = _chrom(projeto, "Glic_3gl_20")
    antes = projeto.peak_indices(c)
    i = projeto.add_peak(c, 15.0)
    assert i in projeto.peak_indices(c)
    projeto.remove_peak(c, i)
    assert projeto.peak_indices(c) == antes
    glic = projeto.fit(c).peaks[0]["peak_index"]
    projeto.remove_peak(c, glic)
    assert glic not in projeto.peak_indices(c)
    assert projeto.fit(c).peak_of("Glicose") is None
    projeto.reset_peaks(c)
    assert projeto.peak_indices(c) == antes


def test_marcar_pico_vai_para_o_maximo_local(projeto):
    c = _chrom(projeto, "Glic_3gl_20")
    t, y = c.data()
    apice = int(np.argmax(y))
    i = projeto.add_peak(c, float(t[apice] + 0.05))   # clique um pouco ao lado
    assert i == apice


def test_comparar_modelos(projeto):
    c = _chrom(projeto, "Glic_3gl_20")
    r = projeto.fit(c)
    pk = r.peaks[r.peak_of("Glicose")]
    linhas = projeto.compare_models(c, pk["peak_index"])
    assert [m for m, _, _ in linhas] == ["gamma", "gaussian", "emg", "egh"]
    gamma = dict((m, a) for m, a, _ in linhas)["gamma"]
    assert gamma == pytest.approx(pk["area"])


def test_settings_from_config_sem_secao():
    assert FitSettings.from_config({}) == FitSettings()


# ------------------------------------------------------------ Qt
def test_bancada_abre_e_reage(projeto):
    pytest.importorskip("PySide6")
    pytest.importorskip("pyqtgraph")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QThreadPool
    from PySide6.QtWidgets import QApplication

    from chroma.app.main import MainWindow

    app = QApplication.instance() or QApplication([])
    w = MainWindow(projeto)
    b = w.body
    QThreadPool.globalInstance().waitForDone(30000)
    app.processEvents()

    assert w.counts.text() == "12 padrões e nenhuma amostra"
    b._select_file(_chrom(projeto, "Celob_1gl_40"))
    assert b.title.text() == "Celob_1gl_40"
    assert b.table.rowCount() == 4
    assert b.selected == projeto.fit(b.current).peaks[1]["peak_index"]   # o da celobiose

    b._set_setting(model="emg")
    assert b.cmp.item(2, 3).text() == "atual"          # emg é a 3ª linha
    b._set_setting(mode="cluster")
    assert projeto.settings.mode == "cluster"

    n = b.table.rowCount()
    b._add_peak(15.0)
    assert b.table.rowCount() == n + 1
    assert b.reset_btn.isVisibleTo(b)
    b._remove_selected()
    assert b.table.rowCount() == n
    QThreadPool.globalInstance().waitForDone(30000)
    w.close()
