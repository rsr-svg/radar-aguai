#!/usr/bin/env python3
"""
Radar Aguai - montagem do site estatico.

Injeta dados.json dentro de index.template.html e escreve site/index.html,
um arquivo unico e autocontido. dados.json tambem e copiado para site/,
porque dado aberto e parte do produto, nao um extra.

Uso:  python3 montar.py
"""

import json
import pathlib
import shutil

AQUI = pathlib.Path(__file__).parent
SAIDA = AQUI / "site"
MARCA = "/*__DADOS__*/ null"


def main():
    dados = json.loads((AQUI / "dados.json").read_text(encoding="utf-8"))
    molde = (AQUI / "index.template.html").read_text(encoding="utf-8")

    if MARCA not in molde:
        raise SystemExit("marcador /*__DADOS__*/ nao encontrado no template")

    # separators sem espaco: o JSON entra no HTML, cada byte conta
    embutido = json.dumps(dados, ensure_ascii=False, separators=(",", ":"))
    # </script> dentro de uma string JSON fecharia a tag no navegador
    embutido = embutido.replace("</", "<\\/")

    SAIDA.mkdir(exist_ok=True)
    (SAIDA / "index.html").write_text(molde.replace(MARCA, embutido), encoding="utf-8")
    shutil.copy(AQUI / "dados.json", SAIDA / "dados.json")

    kb = (SAIDA / "index.html").stat().st_size / 1024
    print(f"site/index.html  {kb:.1f} KB")
    print(f"site/dados.json  {(SAIDA / 'dados.json').stat().st_size / 1024:.1f} KB")


if __name__ == "__main__":
    main()
