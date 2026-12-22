"""Ferramenta: ajuste individual por pico (livre).

Ferramenta independente para estimar a área dos picos de cada cromatograma
ajustando um modelo com todos os parâmetros LIVRES. O modelo é escolhido em
[individual_fit].model — pode ser `gamma`, `gaussian` ou qualquer outro
registrado em chroma/models.py (não está preso ao gamma).

Exporta, por pico, os parâmetros do modelo escolhido + área + R², com uma
coluna `detector` identificando de qual pasta veio o cromatograma.

Processa uma ou mais pastas ([[individual_fit.inputs]]), cada uma podendo ter
o seu próprio bloco `peaks` — detectores diferentes pedem sensibilidades
diferentes.

Uso:
    chroma-ajuste [--config config.toml]
"""

import os
import glob
import warnings


import numpy as np
import pandas as pd
from tqdm import tqdm

from chroma.cli import load_config_from_args
from chroma import config, io, peaks, fitting, plotting, edits

warnings.filterwarnings("ignore", category=RuntimeWarning)


def entradas_do_config(fit_cfg):
    """Lista de pastas a processar, cada uma com o seu bloco de detecção.

    Aceita os dois formatos:
      - [[individual_fit.inputs]] com `dir` e, opcionalmente, `peaks` próprio
        (necessário quando detectores diferentes pedem sensibilidades
        diferentes — p.ex. RID e UV);
      - [individual_fit].input_dir, o formato antigo de uma pasta só.
    """
    peaks_padrao = fit_cfg.get("peaks", {})
    entradas = fit_cfg.get("inputs")
    if entradas:
        return [
            {"dir": e["dir"], "peaks": e.get("peaks", peaks_padrao)}
            for e in entradas
        ]
    return [{"dir": fit_cfg["input_dir"], "peaks": peaks_padrao}]


def main(argv=None):
    cfg = load_config_from_args(argv, __doc__)
    paths = cfg["paths"]
    fit_cfg = cfg["individual_fit"]

    model_name = fit_cfg.get("model", "gamma")
    results_dir = config.ensure_dir(paths["results"])
    entradas = entradas_do_config(fit_cfg)

    registros = []
    for entrada in entradas:
        input_dir = config.resolve(entrada["dir"])
        nome_pasta = os.path.basename(input_dir.rstrip("/\\"))
        plots_dir = config.ensure_dir(os.path.join(paths["plots"], nome_pasta))
        residuos_dir = config.ensure_dir(os.path.join(plots_dir, "residuos"))

        arquivos = sorted(glob.glob(os.path.join(input_dir, "*.csv")))
        print(f"[{nome_pasta}] modelo={model_name}, {len(arquivos)} arquivo(s), "
              f"deteccao={entrada['peaks']}")

        for caminho in tqdm(arquivos, desc=f"Ajustando {nome_pasta}", unit="arquivo"):
            nome = os.path.basename(caminho)
            nome_base = os.path.splitext(nome)[0]

            time, signal = io.load_chromatogram(caminho)
            idxs = peaks.detect(signal, entrada["peaks"])
            # picos marcados/retirados à mão ([peak_edits] do config)
            idxs = edits.apply_peak_edits(time, signal, idxs, edits.file_edits(cfg, nome))
            if len(idxs) == 0:
                continue

            peak_results = fitting.fit_peaks(
                time, signal, idxs,
                mode=fit_cfg.get("fit_mode", "individual"),
                model_name=model_name,
                extra_window=fit_cfg.get("extra_window", 10),
                fixed=None,
                guess_opts={"randomize_k": fit_cfg.get("randomize_k", True)},
            )

            # Saída genérica: uma coluna por parâmetro do modelo + área + R²
            for pr in peak_results:
                row = {"arquivo": nome, "detector": nome_pasta,
                       "tempo_pico": round(pr["peak_time"], 2)}
                row.update(pr["params"])
                row["area"] = pr["area"]
                row["R2"] = pr["R2"]
                registros.append(row)

            fit_total = (np.sum([pr["curve"] for pr in peak_results], axis=0)
                         + fitting.local_baseline_curve(time, peak_results))
            plotting.plot_individual_fit(
                time, signal, peak_results, f"{nome} [{nome_pasta}]",
                os.path.join(plots_dir, f"{nome_base}_ajuste_{model_name}.png"),
                show_area=True,
            )
            plotting.plot_residuals(
                time, signal, fit_total, f"{nome} [{nome_pasta}]",
                os.path.join(residuos_dir, f"{nome_base}_residuos.png"),
            )

    sufixo = "_".join(os.path.basename(config.resolve(e["dir"]).rstrip("/\\"))
                      for e in entradas)
    csv_saida = os.path.join(results_dir, f"parametros_ajuste_{model_name}_{sufixo}.csv")
    pd.DataFrame(registros).to_csv(csv_saida, index=False)

    print("\nConcluido!")
    print(f"Picos ajustados: {len(registros)}")
    print(f"Resultados:      {csv_saida}")


if __name__ == "__main__":
    main()
