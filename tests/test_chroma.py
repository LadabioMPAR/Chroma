"""Testes básicos da biblioteca chroma."""

import os

import numpy as np
import pytest

import chroma
from chroma import calibration, config, fitting, io, models, peaks


def test_pacote_expoe_versao_e_modulos():
    assert isinstance(chroma.__version__, str)
    assert {"gamma", "gaussian"} <= set(models.available_models())


def test_fit_linear_pela_origem():
    a, b, r2, n = calibration.fit_linear([1, 2, 4], [2, 4, 8])
    assert a == pytest.approx(2.0)
    assert b == 0.0
    assert r2 == pytest.approx(1.0)
    assert n == 3


def test_fit_linear_com_intercepto():
    a, b, r2, _ = calibration.fit_linear([0, 1, 2], [1, 3, 5], fit_intercept=True)
    assert (a, b) == (pytest.approx(2.0), pytest.approx(1.0))
    assert r2 == pytest.approx(1.0)


def test_ajuste_gaussiano_recupera_area():
    t = np.linspace(0, 20, 2001)
    area_real = 5.0
    y = area_real / (0.2 * np.sqrt(2 * np.pi)) * np.exp(-0.5 * ((t - 10) / 0.2) ** 2)
    idx = peaks.detect_prominence(y, prominence=0.1)
    assert len(idx) == 1
    (pico,) = fitting.fit_peaks_individual(t, y, idx, model_name="gaussian")
    assert pico["area"] == pytest.approx(area_real, rel=1e-2)
    assert pico["R2"] > 0.999


def test_csv_ida_e_volta(tmp_path):
    t = np.linspace(0, 1, 5)
    y = t ** 2
    caminho = tmp_path / "c.csv"
    io.save_chromatogram(caminho, t, y)
    t2, y2 = io.load_chromatogram(caminho)
    np.testing.assert_allclose(t2, t)
    np.testing.assert_allclose(y2, y)


def test_caminhos_relativos_ao_config(tmp_path, monkeypatch):
    (tmp_path / "config.toml").write_text('[paths]\nresults = "saidas"\n')
    outro = tmp_path / "outro"
    outro.mkdir()
    monkeypatch.chdir(outro)
    cfg = config.load_config(tmp_path / "config.toml")
    assert config.resolve(cfg["paths"]["results"]) == os.path.normpath(tmp_path / "saidas")


def test_config_ausente_da_erro_claro(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv(config.ENV_VAR, raising=False)
    with pytest.raises(FileNotFoundError, match="--config"):
        config.load_config()


# ------------------------------------------------------------
#  Curvas e quantificação (calibration.build_curve / quantify)
# ------------------------------------------------------------
def _picos(*pares):
    """peak_results mínimos: (tempo, área) por pico, como sai de fitting."""
    return [{"peak_time": t, "area": a} for t, a in pares]


def test_build_curve_guarda_a_faixa_dos_padroes():
    c = calibration.build_curve("Glicose", 11.4, [2.0, 4.0, 8.0], [0.5, 1.0, 2.0])
    assert c["a_slope"] == pytest.approx(0.25)
    assert c["b_intercept"] == 0.0
    assert (c["area_min"], c["area_max"]) == (2.0, 8.0)
    assert (c["conc_min"], c["conc_max"]) == (0.5, 2.0)
    assert c["n_pontos"] == 3


def test_build_curve_exige_dois_pontos():
    with pytest.raises(ValueError, match="2 padrões"):
        calibration.build_curve("Glicose", 11.4, [2.0], [0.5])


def test_build_curves_from_areas_pula_padrao_sem_pico():
    import pandas as pd
    areas = pd.DataFrame({
        "arquivo": ["p1.csv", "p2.csv", "p3.csv"],
        "tempo_pico": [11.4, 11.41, 15.0],
        "area": [2.0, 4.0, 8.0],
    })
    analitos = [{"name": "Glicose", "peak_time": 11.4, "points": [
        {"file": "p1.csv", "concentration": 0.5},
        {"file": "p2.csv", "concentration": 1.0},
        {"file": "p3.csv", "concentration": 2.0},   # pico longe demais
    ]}]
    curvas, pontos, avisos = calibration.build_curves_from_areas(areas, analitos, tolerance=0.35)
    assert len(curvas) == 1 and curvas[0]["n_pontos"] == 2
    assert pontos["Glicose"] == ([2.0, 4.0], [0.5, 1.0])
    assert len(avisos) == 1 and "p3.csv" in avisos[0]


def test_padroes_da_ponta_continuam_dentro_da_curva_depois_de_salvar(tmp_path):
    # Regressão: save_txt arredondava area_min/area_max para 10 algarismos e o
    # próprio padrão da ponta, quantificado como amostra, caía "abaixo"/"acima".
    areas = [2.824181458920692, 6.0551, 12.307, 25.019934405402022]
    curva = calibration.build_curve("Glicose", 11.4, areas, [0.75, 1.5, 3.0, 6.0])
    caminho = tmp_path / "calibracao.txt"
    calibration.save_txt(caminho, [curva])
    (lida,) = calibration.load_curves(caminho)
    assert lida["area_min"] == curva["area_min"]
    assert lida["area_max"] == curva["area_max"]
    assert lida["a"] == curva["a_slope"]
    for area in (areas[0], areas[-1]):
        (res,) = calibration.quantify(_picos((11.4, area)), [lida], tolerance=0.35)
        assert res["status"] == "ok"


def test_classify_range_tolera_faixa_gravada_com_10_algarismos():
    area_max = 8.460716052153003
    gravada = float(f"{area_max:.10g}")      # como os calibracao.txt antigos
    assert gravada < area_max
    assert calibration.classify_range(area_max, 0.9, gravada) == "ok"
    assert calibration.classify_range(area_max * 1.001, 0.9, gravada) == "acima"


def test_quantify_status_diluicao_e_pico_usado():
    curva = calibration.build_curve("Glicose", 11.4, [2.0, 8.0], [0.5, 2.0])
    picos = _picos((9.3, 5.0), (11.42, 4.0))
    (res,) = calibration.quantify(picos, [curva], tolerance=0.35, dilution_factor=10)
    assert res["status"] == "ok"
    assert res["peak_index"] == 1
    assert res["area"] == 4.0
    assert res["concentracao"] == pytest.approx(10.0)    # 0.25 · 4 · 10
    assert res["x_menor_padrao"] == pytest.approx(2.0)

    (abaixo,) = calibration.quantify(_picos((11.4, 1.0)), [curva], tolerance=0.35)
    assert abaixo["status"] == "abaixo"

    (ausente,) = calibration.quantify(_picos((13.0, 4.0)), [curva], tolerance=0.35)
    assert ausente["status"] == "ausente" and ausente["peak_index"] is None
    assert np.isnan(ausente["concentracao"])


def test_quantify_aceita_curva_lida_do_txt(tmp_path):
    curva = calibration.build_curve("Glicose", 11.4, [2.0, 8.0], [0.5, 2.0])
    caminho = tmp_path / "c.txt"
    calibration.save_txt(caminho, [curva])
    lidas = calibration.load_curves(caminho)
    picos = _picos((11.4, 4.0))
    a = calibration.quantify(picos, [curva], tolerance=0.35)
    b = calibration.quantify(picos, lidas, tolerance=0.35)
    assert a == b
