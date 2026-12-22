"""GUI nova: projeto (sem Qt), correções de picos, equivalência com a CLI e
um teste de fumaça das quatro etapas."""

import os
import shutil
import tomllib

import numpy as np
import pandas as pd
import pytest

from chroma import calibration, edits
from chroma.app.project import FitSettings, Project

EXEMPLO = os.path.join(os.path.dirname(__file__), "..", "examples", "padroes_hplc")


@pytest.fixture
def pasta(tmp_path):
    """Cópia do exemplo (o teste pode gravar no config sem mexer no original)."""
    dst = tmp_path / "padroes_hplc"
    shutil.copytree(EXEMPLO, dst, ignore=shutil.ignore_patterns("saidas"))
    return dst


@pytest.fixture
def projeto(pasta):
    return Project.load(str(pasta / "config.toml"))


def _chrom(p, stem):
    return next(c for c in p.chromatograms if c.stem == stem)


# ------------------------------------------------------------ projeto
def test_projeto_do_exemplo(projeto):
    assert len(projeto.standards) == 12
    assert projeto.samples == []          # as amostras do exemplo são os próprios padrões
    assert len(projeto.quant_files) == 12
    assert [a.name for a in projeto.analytes] == ["Glicose", "Celobiose", "Xilose"]
    assert _chrom(projeto, "Glic_3gl_5").concentrations == {"Glicose": 0.75}
    assert [c.stem for c in projeto.standards[:4]] == [
        "Celob_1gl_5", "Celob_1gl_10", "Celob_1gl_20", "Celob_1gl_40"]
    # cores na ordem de eluição: celobiose (9,3) azul, glicose (11,4) laranja
    assert projeto.analyte("Celobiose").color == "#0072B2"
    assert projeto.analyte("Glicose").color == "#E69F00"


def test_configuracao_lida_do_config(projeto):
    s = projeto.settings
    assert (s.model, s.prominence, s.distance, s.extra_window, s.mode) == (
        "gamma", 0.1, 1, 10, "individual")
    assert projeto.tolerance == 0.35
    assert projeto.fit_intercept is False


def test_settings_from_config_sem_secao():
    assert FitSettings.from_config({}) == FitSettings()


def test_ajuste_bate_com_a_ferramenta_chroma_ajuste(projeto):
    r = projeto.fit(_chrom(projeto, "Glic_3gl_20"))
    assert r.area_of("Glicose") == pytest.approx(12.3071, rel=1e-4)
    assert r.analyte_of.count("Glicose") == 1
    assert np.allclose(r.residual, _chrom(projeto, "Glic_3gl_20").data()[1] - r.total)


def test_ajuste_fica_em_cache_por_opcoes(projeto):
    c = _chrom(projeto, "Glic_3gl_20")
    assert projeto.cached(c) is None
    r = projeto.fit(c)
    assert projeto.cached(c) is r
    projeto.set_settings(projeto.settings.with_(model="emg"))
    assert projeto.cached(c) is None
    assert projeto.dirty


def test_marcar_e_retirar_pico(projeto):
    c = _chrom(projeto, "Glic_3gl_20")
    antes = projeto.peak_indices(c)
    i = projeto.add_peak(c, 15.0)
    assert i in projeto.peak_indices(c) and c.is_manual(i)
    projeto.remove_peak(c, i)
    assert projeto.peak_indices(c) == antes and not c.added
    glic = projeto.fit(c).peaks[0]["peak_index"]
    projeto.remove_peak(c, glic)
    assert glic not in projeto.peak_indices(c)
    assert projeto.fit(c).peak_of("Glicose") is None
    projeto.add_peak(c, float(c.data()[0][glic]))      # marcar de novo desfaz a retirada
    assert projeto.peak_indices(c) == antes and not c.removed


def test_marcar_pico_vai_para_o_maximo_local(projeto):
    c = _chrom(projeto, "Glic_3gl_20")
    t, y = c.data()
    apice = int(np.argmax(y))
    assert projeto.add_peak(c, float(t[apice] + 0.05)) == apice


def test_atribuir_analito_a_mao(projeto):
    c = _chrom(projeto, "Celob_1gl_40")
    r = projeto.fit(c)
    falsa = r.peaks[r.peak_of("Glicose")]["peak_index"]
    projeto.assign(c, falsa, None)                      # o pico não é glicose
    assert c.overrides == {"Glicose": None}
    assert projeto.fit(c).peak_of("Glicose") is None
    (res,) = [x for x in projeto.quantify(c) if x["analito"] == "Glicose"]
    assert res["status"] == "retirado"
    projeto.assign(c, falsa, "Xilose")                  # ...é xilose (só para o teste)
    assert projeto.fit(c).peaks[projeto.fit(c).peak_of("Xilose")]["peak_index"] == falsa


def test_comparar_modelos(projeto):
    c = _chrom(projeto, "Glic_3gl_20")
    r = projeto.fit(c)
    pk = r.peaks[r.peak_of("Glicose")]
    linhas = projeto.compare_models(c, pk["peak_index"])
    assert [m for m, _, _ in linhas] == ["gamma", "gaussian", "emg", "egh"]
    assert dict((m, a) for m, a, _ in linhas)["gamma"] == pytest.approx(pk["area"])


def test_curvas_e_exclusao(projeto):
    glic = projeto.build_curve("Glicose")
    assert glic["a_slope"] == pytest.approx(0.24114, rel=1e-4)
    assert glic["n_pontos"] == 4
    projeto.set_excluded(_chrom(projeto, "Glic_3gl_5"), "Glicose", True)
    sem5 = projeto.build_curve("Glicose")
    assert sem5["n_pontos"] == 3 and sem5["area_min"] > glic["area_min"]


def test_quantificar_reproduz_os_padroes(projeto):
    df = projeto.quant_table()
    g = df.set_index("arquivo").loc["Glic_3gl_20.csv"]
    assert g["Glicose"] == pytest.approx(2.968, abs=1e-3)
    assert g["Glicose_faixa"] == "dentro da curva"
    projeto.set_dilution(10)
    assert projeto.quant_table().set_index("arquivo").loc["Glic_3gl_20.csv", "Glicose"] == \
        pytest.approx(29.68, abs=1e-2)


# ------------------------------------------------------------ gravar
def test_salvar_sem_mudancas_nao_altera_o_config(projeto, pasta):
    antes = (pasta / "config.toml").read_text(encoding="utf-8")
    projeto.save()
    assert (pasta / "config.toml").read_text(encoding="utf-8") == antes


def test_salvar_e_reabrir(projeto, pasta):
    c = _chrom(projeto, "Celob_1gl_40")
    r = projeto.fit(c)
    projeto.assign(c, r.peaks[r.peak_of("Glicose")]["peak_index"], None)
    projeto.add_peak(_chrom(projeto, "Glic_3gl_20"), 12.6)
    projeto.set_excluded(_chrom(projeto, "Glic_3gl_5"), "Glicose", True)
    projeto.set_settings(projeto.settings.with_(model="emg"))
    projeto.add_analyte("Arabinose", 13.0)
    projeto.set_concentration(_chrom(projeto, "Xil_1gl_5"), "Arabinose", 0.5)
    projeto.save()
    assert not projeto.dirty

    texto = (pasta / "config.toml").read_text(encoding="utf-8")
    cfg = tomllib.loads(texto)
    assert "chroma-quantificar: aplica" in texto            # comentários preservados
    assert cfg["individual_fit"]["model"] == cfg["quantify"]["model"] == "emg"
    assert "parametros_ajuste_emg_" in cfg["calibration"]["areas_csv"]
    assert cfg["peak_edits"]["Celob_1gl_40.csv"]["analytes"] == {"Glicose": "ausente"}

    q = Project.load(str(pasta / "config.toml"))
    assert q.settings.model == "emg"
    assert _chrom(q, "Celob_1gl_40").overrides == {"Glicose": None}
    assert _chrom(q, "Glic_3gl_20").added == [12.6]
    assert "Glicose" in _chrom(q, "Glic_3gl_5").excluded
    assert q.analyte("Arabinose").peak_time == 13.0
    assert _chrom(q, "Xil_1gl_5").concentrations == {"Xilose": 0.25, "Arabinose": 0.5}


def test_criar_projeto(tmp_path):
    p = Project.create(str(tmp_path / "novo"))
    assert os.path.isfile(p.config_path) and os.path.isdir(p.chrom_dir)
    assert p.standards == [] and p.analytes == []
    with pytest.raises(FileExistsError):
        Project.create(str(tmp_path / "novo"))


# ------------------------------------------------------------ correções (biblioteca)
def test_apply_peak_edits():
    t = np.arange(0, 10, 0.1)
    y = np.zeros_like(t)
    assert edits.apply_peak_edits(t, y, [10, 50], {"removed": [5.02], "added": [7.0]}) == [10, 70]
    assert edits.apply_peak_edits(t, y, [10], {}) == [10]


def test_analyte_overrides():
    e = {"analytes": {"Glicose": 11.4, "Xilose": "ausente"}}
    assert edits.analyte_overrides(e) == {"Glicose": 11.4, "Xilose": None}
    cfg = {"peak_edits": {"Glic_3gl_20.csv": e}}
    assert edits.file_edits(cfg, "pasta/glic_3GL_20.csv") == e


def test_calibracao_respeita_exclusao_e_ausente():
    areas = pd.DataFrame({"arquivo": ["a.csv", "b.csv", "c.csv"],
                          "tempo_pico": [11.4, 11.4, 11.4], "area": [2.0, 4.0, 8.0]})
    analitos = [{"name": "G", "peak_time": 11.4, "points": [
        {"file": "a.csv", "concentration": 0.5, "exclude": True},
        {"file": "b.csv", "concentration": 1.0},
        {"file": "c.csv", "concentration": 2.0}]}]
    curvas, _, avisos = calibration.build_curves_from_areas(areas, analitos, 0.35)
    assert curvas[0]["n_pontos"] == 2 and any("fora da reta" in a for a in avisos)
    cfg = {"peak_edits": {"c.csv": {"analytes": {"G": "ausente"}}}}
    curvas, _, _ = calibration.build_curves_from_areas(areas, analitos, 0.35, cfg=cfg)
    assert curvas == []                          # sobrou 1 ponto


# ------------------------------------------------------------ GUI == CLI
def test_gui_e_cli_dao_os_mesmos_numeros(projeto, pasta):
    """Com correções gravadas no config, a cadeia chroma-ajuste ->
    chroma-calibracao -> chroma-quantificar dá as curvas e concentrações da GUI."""
    pytest.importorskip("matplotlib")
    from chroma.cli import ajuste_individual, calcular_concentracoes, curva_calibracao

    c = _chrom(projeto, "Celob_1gl_40")
    r = projeto.fit(c)
    projeto.assign(c, r.peaks[r.peak_of("Glicose")]["peak_index"], None)
    projeto.add_peak(_chrom(projeto, "Glic_3gl_20"), 12.6)
    projeto.set_excluded(_chrom(projeto, "Xil_1gl_5"), "Xilose", True)
    projeto.save()
    cfg = str(pasta / "config.toml")
    for mod in (ajuste_individual, curva_calibracao, calcular_concentracoes):
        mod.main(["--config", cfg])
    gui = Project.load(cfg)

    cli_curvas = pd.read_csv(pasta / "saidas" / "resultados" / "calibracao.csv")
    for cv in gui.curves():
        row = cli_curvas.set_index("analito").loc[cv["analito"]]
        assert row["a_slope"] == pytest.approx(cv["a_slope"], rel=1e-9)
        assert row["n_pontos"] == cv["n_pontos"]
    cli_q = pd.read_csv(pasta / "saidas" / "resultados" / "concentracoes.csv").set_index("arquivo")
    gui_q = gui.quant_table().set_index("arquivo")
    assert list(cli_q.columns) == list(gui_q.columns)
    for col in gui_q.columns:
        if col.endswith("_faixa"):
            assert (cli_q[col] == gui_q.loc[cli_q.index, col]).all(), col
        else:
            assert np.allclose(cli_q[col], gui_q.loc[cli_q.index, col], equal_nan=True), col
    assert cli_q.loc["Celob_1gl_40.csv", "Glicose_faixa"] == "marcado como ausente"


# ------------------------------------------------------------ Qt
@pytest.fixture
def janela(projeto):
    pytest.importorskip("PySide6")
    pytest.importorskip("pyqtgraph")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from chroma.app.main import MainWindow, setup_app

    app = setup_app()
    w = MainWindow(projeto)
    w.bancada.wait_fits()
    app.processEvents()
    yield w
    w.project.dirty = False
    w.close()


def test_bancada_abre_e_reage(janela, projeto):
    b = janela.bancada
    assert janela.counts.text() == "12 padrões e nenhuma amostra"
    b.open_file(_chrom(projeto, "Celob_1gl_40"))
    assert b.title.text() == "Celob_1gl_40" and b.table.rowCount() == 4
    assert b.selected == projeto.fit(b.current).peaks[1]["peak_index"]   # a celobiose

    b._set_setting(model="emg")
    assert b.cmp.item(2, 3).text() == "atual"
    assert janela.unsaved.isVisibleTo(janela)
    n = b.table.rowCount()
    b._add_peak(15.0)
    assert b.table.rowCount() == n + 1 and b.reset_btn.isVisibleTo(b)
    b._remove_selected()
    assert b.table.rowCount() == n
    b.wait_fits()


def test_quatro_etapas(janela, projeto, pasta):
    from chroma.app.main import CURVAS, IMPORTAR, PICOS, QUANTIFICAR

    janela.go(CURVAS)
    cv = janela.curvas
    assert cv.list.count() == 3 and cv.eq.text().startswith("c = ")
    cv._save_curves()
    assert (pasta / "saidas" / "resultados" / "calibracao.txt").is_file()

    janela.go(QUANTIFICAR)
    q = janela.quant
    assert q.table.rowCount() == 12 and q.table.columnCount() == 4
    assert "1" in q.n_out.text()                      # a "glicose" no Celob_1gl_40
    out = projeto.export_quant(str(pasta / "conc.csv"))
    assert pd.read_csv(out).shape[0] == 12

    janela.go(IMPORTAR)
    imp = janela.importar
    assert imp.grid.rowCount() == 12 and imp.an_table.rowCount() == 3
    projeto.add_analyte("Arabinose", 13.0)
    imp._structural()
    janela.go(PICOS)
    assert janela.bancada.legend.count() >= 7          # chip da arabinose na legenda
