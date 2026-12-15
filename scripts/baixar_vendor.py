"""Baixa as bibliotecas de front (versões fixas) do registro npm para static/vendor/.

O caixa não pode depender de CDN: os arquivos ficam no repositório. Rode este script só
para atualizar uma versão (ajuste VERSOES) e confira o resultado antes de commitar.

Uso: python scripts/baixar_vendor.py
"""

import io
import shutil
import tarfile
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
VENDOR = RAIZ / "static" / "vendor"

VERSOES = {
    "htmx.org": "2.0.11",
    "alpinejs": "3.17.6",
    "lucide-static": "1.91.0",
    "@fontsource-variable/inter": "5.3.2",
    # Leitura de código pela câmera quando o navegador não tem BarcodeDetector (iPhone,
    # Chrome no Windows). O bundle UMD do @zxing/browser já inclui o @zxing/library.
    "@zxing/browser": "0.2.1",
    "@zxing/library": "0.23.0",
    # Gráficos (fluxo de caixa, relatórios e painel). Licença dupla: grátis ("Community
    # License") para quem fatura menos de US$ 2 milhões por ano; acima disso, paga.
    "apexcharts": "8.10.1",
}

# pacote -> [(caminho dentro do pacote, destino em static/vendor)]
ARQUIVOS = {
    "htmx.org": [("dist/htmx.min.js", "htmx/htmx.min.js"), ("LICENSE", "htmx/LICENSE")],
    "alpinejs": [("dist/cdn.min.js", "alpine/alpine.min.js")],
    "@fontsource-variable/inter": [
        ("files/inter-latin-wght-normal.woff2", "inter/inter-latin-wght-normal.woff2"),
        ("files/inter-latin-ext-wght-normal.woff2", "inter/inter-latin-ext-wght-normal.woff2"),
        ("LICENSE", "inter/LICENSE"),
    ],
    # Ícones: a pasta inteira (SVGs soltos, lidos pela tag {% icon %}).
    "lucide-static": [("icons/", "lucide/"), ("LICENSE", "lucide/LICENSE")],
    "@zxing/browser": [
        ("umd/zxing-browser.min.js", "zxing/zxing-browser.min.js"),
        ("LICENSE", "zxing/LICENSE"),
    ],
    # Só a licença (Apache-2.0): o código já vem dentro do bundle acima.
    "@zxing/library": [("LICENSE", "zxing/LICENSE-library")],
    "apexcharts": [
        ("dist/apexcharts.min.js", "apexcharts/apexcharts.min.js"),
        ("LICENSE.md", "apexcharts/LICENSE.md"),
    ],
}


def baixar_tarball(pacote: str, versao: str) -> tarfile.TarFile:
    nome = pacote.split("/")[-1]
    url = f"https://registry.npmjs.org/{pacote}/-/{nome}-{versao}.tgz"
    print(f"  {pacote}@{versao}")
    with urllib.request.urlopen(url, timeout=120) as resposta:
        return tarfile.open(fileobj=io.BytesIO(resposta.read()), mode="r:gz")


def main() -> None:
    print("Baixando bibliotecas de front para static/vendor/ ...")
    for pacote, versao in VERSOES.items():
        tar = baixar_tarball(pacote, versao)
        membros = {m.name.removeprefix("package/"): m for m in tar.getmembers() if m.isfile()}
        for origem, destino in ARQUIVOS[pacote]:
            alvo = VENDOR / destino
            if origem.endswith("/"):
                if alvo.exists():
                    shutil.rmtree(alvo)
                alvo.mkdir(parents=True)
                for caminho, membro in membros.items():
                    if caminho.startswith(origem) and caminho.endswith(".svg"):
                        nome = Path(caminho).name
                        (alvo / nome).write_bytes(tar.extractfile(membro).read())
                continue
            if origem not in membros:
                raise SystemExit(f"Arquivo {origem} não encontrado em {pacote}@{versao}")
            alvo.parent.mkdir(parents=True, exist_ok=True)
            alvo.write_bytes(tar.extractfile(membros[origem]).read())

    linhas = ["# Bibliotecas vendorizadas", "", "Geradas por `scripts/baixar_vendor.py`.", ""]
    linhas += [f"- `{pacote}` {versao}" for pacote, versao in VERSOES.items()]
    (VENDOR / "README.md").write_text("\n".join(linhas) + "\n", encoding="utf-8")
    print("Pronto.")


if __name__ == "__main__":
    main()
