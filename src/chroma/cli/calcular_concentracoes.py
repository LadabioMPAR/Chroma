"""Ferramenta: calcular concentracoes das amostras.

Para cada curva de calibracao ([quantify].curves_txt, gerado por
curva_calibracao.py), ajusta os picos das amostras e aplica
concentracao = a*area + b.

Cada curva guarda o DETECTOR em que foi construida, e as amostras sao lidas da
subpasta daquele detector. E assim que glicose/xilose (RID) e HMF/furfural (UV)
sao quantificados na mesma rodada, cada um no seu detector.

Avisa quando a area da amostra cai FORA da faixa coberta pelos padroes: ali a
concentracao e extrapolacao da reta, nao interpolacao, e nao deve ser usada sem
refazer a curva ou diluir/concentrar a amostra.

Aplica [quantify].dilution_factor a concentracao final, para desfazer uma
diluicao feita antes da injecao. O fator entra depois da curva, entao as areas
e os avisos de faixa continuam se referindo ao que foi de fato injetado.

Gera tambem um PNG do cromatograma ajustado por amostra, com os picos dos
analitos identificados.

Uso:
    chroma-quantificar [--config config.toml]
"""

import os
import glob
import warnings


import numpy as np
import pandas as pd
from tqdm import tqdm

from chroma.cli import load_config_from_args
from chroma import config, io, peaks, fitting, calibration, plotting, edits

warnings.filterwarnings("ignore", category=RuntimeWarning)

# Texto da coluna *_faixa do CSV, por status de calibration.quantify
ROTULO_FAIXA = calibration.ROTULO_FAIXA


def main(argv=None):
    cfg = load_config_from_args(argv, __doc__)
    q = cfg["quantify"]
    paths = cfg["paths"]
    model_name = q.get("model", "gamma")
    tol = q.get("peak_tolerance", 0.5)
    borderline = q.get("borderline_factor", 1.0)
    zoom_pad = q.get("zoom_padding")
    # Fator multiplicativo aplicado a concentracao DEPOIS da curva: serve para
    # desfazer uma diluicao feita antes da injecao. Nao afeta a area nem o
    # julgamento de faixa, que valem para o que foi de fato injetado.
    fator = float(q.get("dilution_factor", 1.0))

    curves = calibration.load_curves(config.resolve(q["curves_txt"]))
    filtro = q.get("analytes")
    if filtro:
        curves = [c for c in curves if c["analito"] in filtro]
    if not curves:
        raise SystemExit("Nenhuma curva carregada. Rode curva_calibracao.py "
                         "ou ajuste [quantify].analytes.")

    raiz = config.resolve(q.get("chromatograms_root", paths["chromatograms"]))
    amostras_cfg = q.get("samples")
    peaks_padrao = q.get("peaks", {})
    peaks_por_det = q.get("peaks_by_detector", {})
    plots_dir = config.ensure_dir(
        os.path.join(paths["plots"], q.get("plots_subdir", "quantificacao")))

    # uma curva por analito, agrupadas pelo detector onde foram construidas
    por_detector = {}
    for c in curves:
        por_detector.setdefault(c["detector"], []).append(c)

    print("Curvas carregadas:")
    for det, cs in sorted(por_detector.items()):
        nomes = ", ".join(f"{c['analito']}(t~{c['tempo_pico']})" for c in cs)
        print(f"  [{det or 'sem detector'}] {nomes}")

    resultados, avisos = {}, []
    ordem_colunas = []

    for det, curvas_det in sorted(por_detector.items()):
        pasta = os.path.join(raiz, det) if det else raiz
        if amostras_cfg:
            arquivos = [os.path.join(pasta, a) for a in amostras_cfg]
        else:
            arquivos = sorted(glob.glob(os.path.join(pasta, "*.csv")))
        pk = peaks_por_det.get(det, peaks_padrao)
        print(f"\n[{det or 'sem detector'}] {len(arquivos)} amostra(s) em '{pasta}'"
              f"  deteccao={pk}")

        for caminho in tqdm(arquivos, desc=f"Quantificando {det}", unit="amostra"):
            nome = os.path.basename(caminho)
            nome_base = os.path.splitext(nome)[0]
            linha = resultados.setdefault(nome, {"arquivo": nome})

            if not os.path.isfile(caminho):
                avisos.append(f"{nome} [{det}]: arquivo nao encontrado em {pasta}")
                for c in curvas_det:
                    linha[c["analito"]] = np.nan
                    linha[f"{c['analito']}_faixa"] = "arquivo ausente"
                continue

            time, signal = io.load_chromatogram(caminho)
            idxs = peaks.detect(signal, pk)
            correcoes = edits.file_edits(cfg, nome)
            idxs = edits.apply_peak_edits(time, signal, idxs, correcoes)
            peak_results = fitting.fit_peaks(
                time, signal, idxs, mode=q.get("fit_mode", "individual"),
                model_name=model_name,
                extra_window=q.get("extra_window", 10), fixed=None,
            )

            rotulos = [None] * len(peak_results)
            resultados_amostra = calibration.quantify(
                peak_results, curvas_det, tol,
                dilution_factor=fator, borderline_factor=borderline,
                overrides=edits.analyte_overrides(correcoes))
            for c, res in zip(curvas_det, resultados_amostra):
                an = c["analito"]
                if an not in ordem_colunas:
                    ordem_colunas.append(an)

                status = res["status"]
                if status in ("ausente", "retirado"):
                    linha[an] = np.nan
                    linha[f"{an}_faixa"] = ROTULO_FAIXA[status]
                    if status == "ausente":
                        avisos.append(f"{nome} [{det}] {an}: nenhum pico a menos de "
                                      f"{tol} min de t={c['tempo_pico']}")
                    continue

                area = res["area"]
                linha[an] = res["concentracao"]
                linha[f"{an}_faixa"] = ROTULO_FAIXA[status]
                linha[f"{an}_area"] = area
                # quantas vezes a area da amostra vale o menor padrao: <1 e
                # extrapolacao para baixo, ~1 e borda, >>1 e interpolacao folgada
                linha[f"{an}_x_menor_padrao"] = res["x_menor_padrao"]
                rotulos[res["peak_index"]] = an

                if status == "limite":
                    avisos.append(
                        f"{nome} [{det}] {an}: area {area:.4g} esta no LIMITE da curva "
                        f"({area / c['area_min']:.2f}x o menor padrao "
                        f"{c['area_min']:.4g} = {c['conc_min']:.4g} g/L) "
                        f"-> conc {linha[an]:.4g} g/L com incerteza maior")

                if status == "abaixo":
                    avisos.append(
                        f"{nome} [{det}] {an}: area {area:.4g} ABAIXO do menor padrao "
                        f"({c['area_min']:.4g} = {c['conc_min']:.4g} g/L) "
                        f"-> conc {linha[an]:.4g} g/L e extrapolacao")
                elif status == "acima":
                    avisos.append(
                        f"{nome} [{det}] {an}: area {area:.4g} ACIMA do maior padrao "
                        f"({c['area_max']:.4g} = {c['conc_max']:.4g} g/L) "
                        f"-> conc {linha[an]:.4g} g/L e extrapolacao")

            det_dir = config.ensure_dir(os.path.join(plots_dir, det) if det else plots_dir)
            plotting.plot_individual_fit(
                time, signal, peak_results, f"{nome} [{det}]",
                os.path.join(det_dir, f"{nome_base}_ajuste_{model_name}.png"),
                show_area=True, peak_labels=rotulos,
            )
            # Segundo PNG recortado nos analitos: no RID a frente de injecao e
            # ~20x maior que a glicose e achata tudo no grafico inteiro.
            if zoom_pad:
                tempos = [c["tempo_pico"] for c in curvas_det]
                plotting.plot_individual_fit(
                    time, signal, peak_results, f"{nome} [{det}] — zoom",
                    os.path.join(det_dir, f"{nome_base}_ajuste_{model_name}_zoom.png"),
                    show_area=True, peak_labels=rotulos,
                    xlim=(min(tempos) - zoom_pad, max(tempos) + zoom_pad),
                )

    colunas = ["arquivo"]
    for an in ordem_colunas:
        colunas += [an, f"{an}_area", f"{an}_x_menor_padrao", f"{an}_faixa"]
    df = pd.DataFrame(list(resultados.values()))
    df = df.reindex(columns=[c for c in colunas if c in df.columns])

    output_csv = config.resolve(q["output_csv"])
    os.makedirs(os.path.dirname(output_csv), exist_ok=True)
    df.to_csv(output_csv, index=False)

    print("\nConcluido!")
    if fator != 1.0:
        print(f"Fator aplicado as concentracoes: x{fator:g} "
              f"(a coluna *_area e a faixa seguem no valor medido/injetado)")
    print(f"Concentracoes: {output_csv}")
    print(f"Graficos:      {plots_dir}\n")
    sufixos = ("_faixa", "_area", "_x_menor_padrao")
    conc_cols = ["arquivo"] + [c for c in df.columns
                               if not c.endswith(sufixos) and c != "arquivo"]
    print(df[conc_cols].to_string(index=False))

    if avisos:
        print(f"\n{'=' * 70}")
        print(f"ATENCAO — {len(avisos)} aviso(s) de faixa/ajuste:")
        for a in avisos:
            print(f"  - {a}")
        print("=" * 70)
    else:
        print("\nTodas as amostras caíram dentro da faixa dos padroes.")


if __name__ == "__main__":
    main()
