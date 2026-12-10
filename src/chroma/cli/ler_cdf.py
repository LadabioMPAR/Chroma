"""Ferramenta: ler CDF -> CSV.

Converte os arquivos .cdf de [paths].raw_cdf em cromatogramas CSV (colunas
time, signal), um PNG por arquivo, e um resumo com os metadados.

Com [read_cdf].split = true, separa as injeções por detector (RID, UV ...) em
subpastas, usando o mapa [read_cdf.detectors].

Uso:
    chroma-ler-cdf [--config config.toml]
"""

import collections
import os


from tqdm import tqdm
from chroma.cli import load_config_from_args
from chroma import config, io


def main(argv=None):
    cfg = load_config_from_args(argv, __doc__)
    paths = cfg["paths"]

    raw_dir = config.resolve(paths["raw_cdf"])
    chrom_dir = config.ensure_dir(paths["chromatograms"])
    plots_dir = config.ensure_dir(paths["plots"])
    resumo_path = config.resolve(paths["summary_csv"])

    leitura = cfg.get("read_cdf", {})
    detectores = leitura.get("detectors", {})
    separar = leitura.get("split", False)

    n_cdf = len([f for f in os.listdir(raw_dir) if f.lower().endswith(".cdf")])
    print(f"Encontrados {n_cdf} arquivos .cdf em '{raw_dir}'.")
    if separar:
        print("Separando por detector: " + ", ".join(sorted(set(detectores.values()))))

    barra = tqdm(total=n_cdf, desc="Lendo CDF", unit="arquivo")
    criados = io.convert_cdf_folder(
        raw_dir, chrom_dir,
        plots_dir=plots_dir,
        summary_csv=resumo_path,
        on_progress=lambda i, total, nome: barra.update(1),
        detector_labels=detectores,
        split_by_detector=separar,
    )
    barra.close()

    print(f"\nOK! {len(criados)} cromatograma(s) gerado(s).")
    if separar:
        por_pasta = collections.Counter(
            os.path.basename(os.path.dirname(c)) for c in criados
        )
        for pasta, n in sorted(por_pasta.items()):
            print(f"    {pasta:<12} {n:>3} cromatograma(s)")
    print(f"- Resumo:        {resumo_path}")
    print(f"- Cromatogramas: {chrom_dir}/")
    print(f"- Plots:         {plots_dir}/")


if __name__ == "__main__":
    main()
