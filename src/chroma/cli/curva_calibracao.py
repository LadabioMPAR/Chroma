"""Ferramenta: curvas de calibração lineares por analito.

Lê um CSV de áreas já gerado (por ajuste_individual ou analisar) e, para cada
analito informado em [calibration], monta uma reta de calibração
concentração = a * área + b (b = 0 por padrão; opção de estimar b).

Para cada analito você informa o nome, o tempo do pico, o detector e os pontos
da curva (cada padrão com a concentração do analito naquele padrão). O script
casa o analito ao pico pelo tempo de retenção e o padrão à sua área, ajusta a
reta e gera o gráfico.

O `detector` de cada analito é obrigatório quando o mesmo padrão foi lido em
mais de um detector (RID e UV), senão as áreas se confundem. Cada curva guarda
também a faixa de área/concentração coberta pelos padrões, que
calcular_concentracoes.py usa para avisar sobre extrapolação.

Uso:
    chroma-calibracao [--config config.toml]
"""

import os


import pandas as pd

from chroma.cli import load_config_from_args
from chroma import config, calibration, plotting


def main(argv=None):
    cfg = load_config_from_args(argv, __doc__)
    c = cfg["calibration"]

    areas_df = pd.read_csv(config.resolve(c["areas_csv"]))
    tol = c.get("peak_tolerance", 0.5)
    fit_intercept = c.get("fit_intercept", False)
    plots_dir = config.ensure_dir(c["plots_dir"])

    print(f"Áreas: {config.resolve(c['areas_csv'])}")
    print(f"Reta: concentração = a·área + b   (b {'estimado' if fit_intercept else '= 0'})\n")

    registros = []
    for an in c["analytes"]:
        nome = an["name"]
        peak_time = float(an["peak_time"])
        detector = an.get("detector", "")

        xs, ys = [], []   # x = area, y = concentracao
        for pt in an["points"]:
            area, err = calibration.match_area(
                areas_df, pt["file"], peak_time, tol, detector=detector or None)
            if err:
                print(f"  [{nome}] pulando '{pt['file']}': {err}")
                continue
            xs.append(area)
            ys.append(float(pt["concentration"]))

        if len(xs) < 2:
            print(f"  [{nome}] pontos validos insuficientes ({len(xs)}); analito ignorado.")
            continue

        a, b, r2, n = calibration.fit_linear(xs, ys, fit_intercept=fit_intercept)
        registros.append({
            "analito": nome, "tempo_pico": peak_time,
            "a_slope": a, "b_intercept": b, "R2": r2, "n_pontos": n,
            "detector": detector,
            # faixa coberta pelos padroes: fora dela, quantificar e extrapolar
            "area_min": min(xs), "area_max": max(xs),
            "conc_min": min(ys), "conc_max": max(ys),
        })

        plotting.plot_calibration(
            xs, ys, a, b, r2, nome,
            os.path.join(plots_dir, f"calibracao_{nome}.png"),
            xlabel="Area", ylabel="Concentracao",
        )
        det_txt = f" [{detector}]" if detector else ""
        print(f"  [{nome}]{det_txt}  conc = {a:.5g}*area + {b:.5g}   "
              f"R2={r2:.4f}  (n={n})")
        print(f"      faixa dos padroes: area {min(xs):.4g}..{max(xs):.4g}  "
              f"-> conc {min(ys):.4g}..{max(ys):.4g}")

    output_csv = config.resolve(c["output_csv"])
    output_txt = config.resolve(c["output_txt"])
    os.makedirs(os.path.dirname(output_csv), exist_ok=True)
    os.makedirs(os.path.dirname(output_txt), exist_ok=True)
    pd.DataFrame(registros).to_csv(output_csv, index=False)
    calibration.save_txt(output_txt, registros)

    print(f"\nConcluído! {len(registros)} curva(s).")
    print(f"Tabela (csv): {output_csv}")
    print(f"Curvas (txt): {output_txt}")
    print(f"Gráficos:     {plots_dir}")


if __name__ == "__main__":
    main()
