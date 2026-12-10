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
