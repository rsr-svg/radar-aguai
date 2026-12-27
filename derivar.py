#!/usr/bin/env python3
"""
Radar Aguai - camada de derivacao.

Le dados_brutos.json (o que o coletor trouxe da Camara, sem interpretacao)
e escreve dados.json (o que o site consome).

Nada aqui inventa dado: tudo e calculado a partir do bruto. Se uma regra
mudar, apague dados.json e rode de novo - o bruto fica intacto.

Uso:  python3 derivar.py [dados_brutos.json] [dados.json]
"""

import json
import re
import sys
import unicodedata
from collections import defaultdict
from datetime import date

# ---------------------------------------------------------------- 1. classificacao

# O tipo oficial faz quase todo o trabalho. Esta tabela e o criterio
# completo do site - ela e publicada junto, de proposito.
BALDES = {
    "INDICACAO": "pedido",
    "REQUERIMENTO": "cobranca",
    "MOCAO": "homenagem",
    "PROJETO DE LEI": "lei",
    "PROJETO DE LEI ORDINARIA": "lei",
    "PROJETO DE LEI COMPLEMENTAR": "lei",
    "PROJETO SUBSTITUTIVO": "lei",
    "PROP. EMENDA A L.O.M.": "lei",
    "PROJETO DE RESOLUCAO": "interna",
    "PROJETO DE DECRETO LEGISLATIVO": "interna",
    "EMENDA": "emenda",
    "SUBEMENDA": "emenda",
    "VETO": "executivo",
}

ROTULO_BALDE = {
    "pedido": "Pedidos ao Executivo",
    "cobranca": "Perguntas e cobrancas",
    "homenagem": "Homenagens",
    "lei": "Propostas de lei",
    "interna": "Regras internas e honrarias",
    "emenda": "Alteracoes de propostas",
    "executivo": "Vetos do Executivo",
    "outro": "Outros",
}

# ---------------------------------------------------------------- 2. temas

TEMAS = [
    ("transito", ["sinalizacao", "placa", "pare", "lombada", "redutor de velocidade",
                  "faixa de pedestre", "mao unica", "transito", "semaforo", "rotatoria",
                  "pintura de solo", "viaria", "estacionamento"]),
    ("drenagem", ["bueiro", "drenagem", "aguas pluviais", "galeria", "alagamento",
                  "enchente", "boca de lobo"]),
    ("limpeza", ["limpeza", "rocagem", "mato alto", "entulho", "poda", "capina",
                 "varricao", "descartados"]),
    ("asfalto", ["asfalto", "buraco", "recape", "pavimentacao", "calcada", "guia e sarjeta"]),
    ("iluminacao", ["iluminacao", "lampada", "poste", "luminaria"]),
    ("lazer", ["praca", "parque", "quadra", "academia ao ar livre", "playground",
               "esporte", "basquetebol", "campo de futebol"]),
    ("mobilidade", ["onibus", "ponto de parada", "transporte", "acessibilidade",
                    "rampa", "circular"]),
    ("saude", ["saude", "ubs", "posto de saude", "farmacia", "laboratorio",
               "clinica", "hospital"]),
    ("educacao", ["escola", "creche", "cemeia", "educacao", "aluno", "educacional"]),
    ("ambiente", ["arvore", "floresta", "area verde", "ambiental", "lixao", "reciclagem"]),
]

ROTULO_TEMA = {
    "transito": "Transito e sinalizacao",
    "drenagem": "Drenagem e agua de chuva",
    "limpeza": "Limpeza e poda",
    "asfalto": "Asfalto e calcada",
    "iluminacao": "Iluminacao publica",
    "lazer": "Pracas, esporte e lazer",
    "mobilidade": "Transporte e acessibilidade",
    "saude": "Saude",
    "educacao": "Educacao",
    "ambiente": "Meio ambiente",
    "outro": "Outros assuntos",
}

# ---------------------------------------------------------------- 3. lugar

TIPOS_VIA = (r"(?:Ruas|Rua|R\.|Avenidas|Avenida|Av\.|Travessas|Travessa|Pracas|Praças|"
             r"Praca|Praça|Alamedas|Alameda|Estrada Vicinal|Estradas|Estrada|Rodovias|Rodovia)")
PREFIXOS_BAIRRO = r"(?:Jardim|Jd\.?|Vila|Vl\.?|Parque|Pq\.?|N[úu]cleo|Conjunto|Ch[áa]cara|Distrito|Residencial)"

PALAVRA = r"[A-ZÀ-Úa-zà-ú0-9][\wÀ-ÿ'’\.-]*"
LIGACAO = r"(?:d[aeo]s?|e|da|de|do)"

RE_VIA = re.compile(
    rf"\b({TIPOS_VIA})\s+((?:{PALAVRA})(?:\s+(?:{LIGACAO}|[A-ZÀ-Ú0-9]{PALAVRA}))*)"
)
RE_BAIRRO = re.compile(
    rf"\b({PREFIXOS_BAIRRO}\s+(?:{PALAVRA})(?:\s+(?:{LIGACAO}|[A-ZÀ-Ú0-9]{PALAVRA}))*)"
)

# Pontos de referencia que aparecem sem rua nenhuma. Sem esta lista, esses
# pedidos sumiriam do mapa. Cresce conforme o parser roda em mais ementas.
REFERENCIAS = [
    "Parque Interlagos", "Igreja Matriz", "Mina do Curtume", "Farmacia Municipal",
    "CEMEIA", "Laboratorio Clinico Municipal", "Memorial 9 de Julho",
    "Jardim Rosas I", "Jardim Rosas II", "Represa Municipal", "Pacos Municipal",
]

ABREVIATURAS = {
    "r.": "rua", "av.": "avenida", "jd.": "jardim", "jd": "jardim",
    "pq.": "parque", "pq": "parque", "vl.": "vila", "vl": "vila",
}

# Palavras que nunca sao nome de via, mas aparecem logo depois do tipo
LIXO_VIA = {"municipal", "municipais", "vicinal", "publica", "publicas"}

SINGULAR = {
    "ruas": "Rua", "rua": "Rua", "r.": "Rua",
    "avenidas": "Avenida", "avenida": "Avenida", "av.": "Avenida",
    "travessas": "Travessa", "travessa": "Travessa",
    "pracas": "Praca", "praca": "Praca",
    "alamedas": "Alameda", "alameda": "Alameda",
    "estradas": "Estrada", "estrada": "Estrada", "estrada vicinal": "Estrada Vicinal",
    "rodovias": "Rodovia", "rodovia": "Rodovia",
}


MES_CURTO = ["jan", "fev", "mar", "abr", "mai", "jun",
             "jul", "ago", "set", "out", "nov", "dez"]


def data_br(iso):
    """'2025-03-14' -> '14 mar 2025'. Devolve None se a data nao veio."""
    if not iso:
        return None
    try:
        a, m, d = str(iso)[:10].split("-")
        return f"{int(d)} {MES_CURTO[int(m) - 1]} {a}"
    except (ValueError, IndexError):
        return None


def periodo_br(datas):
    """'de jan 2025 a out 2026' a partir de uma lista de datas ISO ordenada."""
    if not datas:
        return ""
    def mes_ano(iso):
        a, m, _ = str(iso)[:10].split("-")
        return f"{MES_CURTO[int(m) - 1]} {a}"
    try:
        inicio, fim = mes_ano(datas[0]), mes_ano(datas[-1])
    except (ValueError, IndexError):
        return ""
    return f"em {inicio}" if inicio == fim else f"de {inicio} a {fim}"


def sem_acento(texto):
    return "".join(
        c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c)
    )


def normalizar(texto):
    """Chave de agrupamento: sem acento, minusculo, abreviatura expandida."""
    t = sem_acento(texto).lower().strip(" .,;:-\u201c\u201d\"'")
    partes = []
    for p in t.split():
        partes.append(ABREVIATURAS.get(p, p))
    return " ".join(partes)


def limpar_nome(bruto):
    """Corta o nome da via onde a frase claramente deixou de ser o nome."""
    t = re.split(r"\s+(?:com|no|na|nas|nos|proximo|próximo|pr[oó]ximidades|visando|"
                 r"onde|que|para|entre|altura)\b", bruto, maxsplit=1)[0]
    t = t.strip(" .,;:-\u201c\u201d\"'()")
    return t


def extrair_lugares(ementa):
    """Devolve (vias, bairros, referencias) encontrados na ementa."""
    vias, bairros, refs = [], [], []

    for m in RE_VIA.finditer(ementa):
        tipo, nome = m.group(1), limpar_nome(m.group(2))
        if not nome or normalizar(nome) in LIXO_VIA:
            continue
        plural = normalizar(tipo).endswith("s") and normalizar(tipo) != "praca"
        tipo_cheio = SINGULAR.get(normalizar(tipo), tipo)
        # "no cruzamento das Ruas X e Y" sao duas vias, nao uma
        nomes = [n.strip() for n in re.split(r"\s+e\s+", nome)] if plural else [nome]
        for n in nomes:
            if n and normalizar(n) not in LIXO_VIA:
                vias.append(f"{tipo_cheio} {n}")

    for m in RE_BAIRRO.finditer(ementa):
        nome = limpar_nome(m.group(1))
        if nome:
            bairros.append(nome)

    alvo = normalizar(ementa)
    for ref in REFERENCIAS:
        if normalizar(ref) in alvo:
            refs.append(ref)

    # um bairro citado tambem como referencia nao conta duas vezes
    refs = [r for r in refs if normalizar(r) not in {normalizar(b) for b in bairros}]

    return dedup(vias), dedup(bairros), dedup(refs)


def dedup(itens):
    vistos, saida = set(), []
    for i in itens:
        k = normalizar(i)
        if k and k not in vistos:
            vistos.add(k)
            saida.append(i)
    return saida


def classificar_tema(ementa):
    alvo = normalizar(ementa)
    for chave, palavras in TEMAS:
        if any(p in alvo for p in palavras):
            return chave
    return "outro"


RE_REITERA = re.compile(r"^\s*reitera\s+indicac", re.IGNORECASE)


def e_reiteracao(ementa):
    return bool(RE_REITERA.match(sem_acento(ementa)))


# ---------------------------------------------------------------- 4. pipeline


def derivar(bruto):
    vereadores = {v["id"]: dict(v) for v in bruto["vereadores"]}
    for v in vereadores.values():
        v.update(presencas=0, sessoes_possiveis=0, ausencias=[],
                 propostas=defaultdict(int), total_propostas=0,
                 reiteracoes=0, bairros=defaultdict(int))

    # --- presenca -------------------------------------------------
    sessoes = []
    for s in bruto["sessoes"]:
        presentes = set(s.get("presentes") or [])
        registrada = len(presentes) > 0
        s = dict(s, registrada=registrada, presentes=sorted(presentes))
        s["ausentes"] = sorted(set(vereadores) - presentes) if registrada else []
        sessoes.append(s)
        if not registrada:
            continue
        for vid, v in vereadores.items():
            v["sessoes_possiveis"] += 1
            if vid in presentes:
                v["presencas"] += 1
            else:
                v["ausencias"].append({"sessao_id": s["id"], "data": s["data"],
                                       "numero": s.get("numero")})

    # --- materias -------------------------------------------------
    materias = []
    temas = defaultdict(int)
    bairros = defaultdict(int)
    vias = defaultdict(lambda: {"nome": "", "pedidos": 0, "temas": defaultdict(int)})

    for m in bruto["materias"]:
        # O coletor passa o tipo como a Camara escreve ("INDICAÇÃO"), e as
        # chaves de BALDES sao sem acento. Comparar cru joga tudo em "outro".
        balde = BALDES.get(sem_acento(m["tipo"]).upper(), "outro")
        v_list, b_list, r_list = extrair_lugares(m["ementa"])
        tema = classificar_tema(m["ementa"]) if balde == "pedido" else None
        reitera = e_reiteracao(m["ementa"])
        tem_lugar = bool(v_list or b_list or r_list)

        item = dict(
            m,
            balde=balde,
            balde_rotulo=ROTULO_BALDE[balde],
            tema=tema,
            tema_rotulo=ROTULO_TEMA.get(tema) if tema else None,
            vias=v_list,
            bairros=b_list,
            referencias=r_list,
            tem_lugar=tem_lugar,
            reiteracao=reitera,
            # O cracha e a lista mostram o primeiro lugar citado; a lista
            # completa continua em vias/bairros, para quem quiser conferir.
            via=(v_list or r_list or [None])[0],
            bairro=(b_list or [None])[0],
            # autores sempre lista: hoje a Camara publica um autor por materia,
            # mas mocoes e decretos podem ter varios. A pagina ja espera a lista.
            autores=[m["autor_id"]] if m.get("autor_id") is not None else [],
            data_br=data_br(m.get("data")),
            # "Indicação 619/2025" - como a materia e citada na lista
            rotulo=f"{m['tipo'].capitalize()} {m['numero']}/{m['ano']}",
            url=f"https://aguai.sp.leg.br/Docs/materias/{m['id']}",
            pdf=f"https://aguai.sp.leg.br/_SISCAM/?arq={m['id']}."
                f"{m['tipo'].lower().replace(' ', '')}.{m['ano']}.{m['numero']}.pdf",
        )
        materias.append(item)

        autor = vereadores.get(m.get("autor_id"))
        if autor:
            autor["propostas"][balde] += 1
            autor["total_propostas"] += 1
            if reitera:
                autor["reiteracoes"] += 1
            for b in b_list:
                autor["bairros"][normalizar(b)] += 1

        if balde == "pedido":
            if tema:
                temas[tema] += 1
            for b in b_list:
                bairros[normalizar(b)] += 1
            for via in v_list:
                k = normalizar(via)
                vias[k]["nome"] = vias[k]["nome"] or via
                vias[k]["pedidos"] += 1
                if tema:
                    vias[k]["temas"][tema] += 1

    # --- reincidencia ---------------------------------------------
    cadeias = defaultdict(lambda: {"local": "", "tema": None, "materias": []})
    for m in materias:
        if m["balde"] != "pedido":
            continue
        local = (m["vias"] + m["referencias"] + m["bairros"] or [None])[0]
        if not local:
            continue
        chave = (normalizar(local), m["tema"])
        c = cadeias[chave]
        c["local"] = c["local"] or local
        c["tema"] = m["tema"]
        c["materias"].append({
            "id": m["id"], "numero": m["numero"], "ano": m["ano"],
            "ementa": m["ementa"], "autor_id": m.get("autor_id"),
            "autores": m["autores"], "balde": m["balde"], "rotulo": m.get("rotulo"),
            "tema_rotulo": m.get("tema_rotulo"), "data_br": m.get("data_br"),
            "situacao": m.get("situacao"), "data": m.get("data"),
            "declarada": m["reiteracao"], "url": m["url"],
        })
        c["bairro"] = c.get("bairro") or (m["bairros"] or [None])[0]

    reincidencias = []
    for (chave, _tema), c in cadeias.items():
        declaradas = sum(1 for x in c["materias"] if x["declarada"])
        if len(c["materias"]) < 2 and declaradas == 0:
            continue
        datas = sorted(x["data"] for x in c["materias"] if x.get("data"))
        autores = {a for x in c["materias"] for a in (x.get("autores") or [])}
        reincidencias.append({
            "local": c["local"],
            "via": c["local"],
            "bairro": c.get("bairro"),
            "vereadores": len(autores),
            "periodo": periodo_br(datas),
            "tema": c["tema"],
            "tema_rotulo": ROTULO_TEMA.get(c["tema"], "Outros assuntos"),
            "vezes": len(c["materias"]),
            "declaradas": declaradas,
            "tipo_prova": "declarada" if declaradas else "indicio",
            # O vereador declarou que esta reiterando, mas o pedido original
            # nao esta na base coletada. Nao inventamos a contagem: avisamos.
            "origem_fora_da_base": bool(declaradas) and len(c["materias"]) == declaradas,
            "materias": sorted(c["materias"], key=lambda x: (x["ano"], x["numero"])),
        })
    reincidencias.sort(key=lambda r: (-r["declaradas"], -r["vezes"]))

    # --- votacoes -------------------------------------------------
    votos = bruto.get("votacoes", [])
    # So contam as votacoes cujo placar foi realmente lido. Tratar placar
    # ausente como "nao = 0" transformaria uma falha de leitura em afirmacao
    # sobre a Camara, que e pior do que nao ter o dado.
    com_placar = [v for v in votos if v.get("nao") is not None]
    unanimes = sum(1 for v in com_placar if v["nao"] == 0)

    # --- voto nominal ---------------------------------------------
    #
    # bruto["votos_nominais"] e {id da materia: [{vereador_id, voto, turno}]}.
    # Viramos isso em {id do vereador: {sim, nao, abstencao, contrarias}},
    # onde "contrarias" lista as materias em que ele nao votou sim - e o que
    # o cracha mostra no "ver quando nao votou sim".
    votos_de = {}
    por_materia = {m["id"]: m for m in materias}
    for mid, linhas in (bruto.get("votos_nominais") or {}).items():
        for linha in linhas:
            vid = linha.get("vereador_id")
            voto = linha.get("voto")
            if vid is None or not voto:
                continue
            d = votos_de.setdefault(vid, {"sim": 0, "nao": 0, "abstencao": 0,
                                          "ausente": 0, "contrarias": []})
            d[voto] = d.get(voto, 0) + 1
            if voto in ("nao", "abstencao"):
                m = por_materia.get(int(mid))
                d["contrarias"].append({
                    "id": int(mid),
                    "voto": voto,
                    "turno": linha.get("turno"),
                    "rotulo": m.get("rotulo") if m else None,
                    "ementa": m.get("ementa") if m else None,
                    "data_br": m.get("data_br") if m else None,
                    "url": m.get("url") if m else
                           f"https://aguai.sp.leg.br/Docs/materias/{mid}",
                })
    for d in votos_de.values():
        d["contrarias"].sort(key=lambda x: x["id"], reverse=True)

    # --- fechamento dos vereadores --------------------------------
    saida_vereadores = []
    for vid, v in sorted(vereadores.items(), key=lambda kv: kv[1]["nome"]):
        poss = v["sessoes_possiveis"]
        saida_vereadores.append({
            "id": vid,
            # nome = como a pessoa aparece na urna e no plenario;
            # nome_legal = nome completo da ficha oficial.
            "nome": v.get("nome_campanha") or v["nome"],
            "nome_legal": v.get("nome_legal") or v["nome"],
            "partido": v.get("partido"),
            "cargo": v.get("cargo"),
            # URL da foto oficial no servidor da propria Camara. O site
            # aponta para la; nada e copiado para dentro deste projeto.
            "foto": v.get("foto"),
            "votos_eleicao": v.get("votos_eleicao"),
            "votos": votos_de.get(vid),
            "url": f"https://aguai.sp.leg.br/Vereadores/vereador.php?id={vid}",
            "presencas": v["presencas"],
            "sessoes": poss,
            "presenca_pct": round(100 * v["presencas"] / poss) if poss else None,
            "ausencias": v["ausencias"],
            "propostas": dict(v["propostas"]),
            "total_propostas": v["total_propostas"],
            "reiteracoes": v["reiteracoes"],
            "bairros_top": sorted(v["bairros"].items(), key=lambda kv: -kv[1])[:3],
        })

    por_balde = defaultdict(int)
    for m in materias:
        por_balde[m["balde"]] += 1

    com_lugar = sum(1 for m in materias if m["balde"] == "pedido" and m["tem_lugar"])
    pedidos = por_balde.get("pedido", 0)

    return {
        "meta": {
            "cidade": "Aguai", "uf": "SP",
            "camara": "Camara Municipal de Aguai",
            "fonte": bruto["fonte"],
            "coletado_em": bruto["coletado_em"],
            "derivado_em": date.today().isoformat(),
            "amostra": bool(bruto.get("amostra", False)),
            # Projeto de Resolucao no 7/2023, protocolado em 01/12/2023 e
            # marcado pelo sistema como transformado em norma: fixa o subsidio
            # mensal em R$ 6.315,50 de 01/01/2025 a 31/12/2028.
            #
            # Duas regras do mesmo texto impedem tratar isso como valor pago:
            #   Art. 1o, §1o - o subsidio e PROPORCIONAL: cai com falta nao
            #                  justificada em sessao ordinaria;
            #   Art. 2o      - sessoes extraordinarias e solenes nao sao
            #                  remuneradas nem geram desconto.
            # A Camara nao publica quais ausencias foram justificadas, entao
            # nao da para calcular o valor real. A pagina mostra o teto e diz
            # que e teto.
            "salario_mensal": 6315.50,
            "salario_fonte": "Projeto de Resolução nº 7/2023",
            "salario_url": "https://aguai.sp.leg.br/Docs/materias/58581",
            "aviso": bruto.get("_nota", ""),
            "vereadores": len(saida_vereadores),
            "sem_voto_nominal": True,
        },
        "vereadores": saida_vereadores,
        "sessoes": sorted(sessoes, key=lambda s: s["data"], reverse=True),
        "materias": sorted(materias, key=lambda m: (m["ano"], m["numero"]), reverse=True),
        "reincidencias": reincidencias,
        "agregados": {
            "por_balde": [
                {"balde": k, "rotulo": ROTULO_BALDE[k], "total": n}
                for k, n in sorted(por_balde.items(), key=lambda kv: -kv[1])
            ],
            "temas": [
                {"tema": k, "rotulo": ROTULO_TEMA[k], "total": n}
                for k, n in sorted(temas.items(), key=lambda kv: -kv[1])
            ],
            "bairros": [
                {"bairro": k, "total": n}
                for k, n in sorted(bairros.items(), key=lambda kv: -kv[1])
            ],
            "vias": [
                {"via": v["nome"], "pedidos": v["pedidos"]}
                for v in sorted(vias.values(), key=lambda v: -v["pedidos"])
            ],
            "pedidos_com_lugar": com_lugar,
            "pedidos_total": pedidos,
            "taxa_extracao": round(100 * com_lugar / pedidos) if pedidos else None,
            "sessoes_total": len(sessoes),
            "votacoes": len(votos),
            "votacoes_com_placar": len(com_placar),
            "votacoes_unanimes": unanimes,
            "sessoes_sem_registro": sum(1 for s in sessoes if not s["registrada"]),
        },
    }


def main():
    entrada = sys.argv[1] if len(sys.argv) > 1 else "dados_brutos.json"
    saida = sys.argv[2] if len(sys.argv) > 2 else "dados.json"
    with open(entrada, encoding="utf-8") as f:
        bruto = json.load(f)
    resultado = derivar(bruto)
    with open(saida, "w", encoding="utf-8") as f:
        json.dump(resultado, f, ensure_ascii=False, indent=1)

    ag = resultado["agregados"]
    print(f"vereadores            {len(resultado['vereadores'])}")
    print(f"sessoes               {len(resultado['sessoes'])}")
    print(f"materias              {len(resultado['materias'])}")
    print(f"pedidos com lugar     {ag['pedidos_com_lugar']}/{ag['pedidos_total']} "
          f"({ag['taxa_extracao']}%)")
    print(f"vias distintas        {len(ag['vias'])}")
    print(f"bairros distintos     {len(ag['bairros'])}")
    print(f"reincidencias         {len(resultado['reincidencias'])}")
    print(f"votacoes unanimes     {ag['votacoes_unanimes']}/{ag['votacoes']}")
    print("baldes:")
    for b in ag["por_balde"]:
        print(f"  {b['rotulo']:34s} {b['total']}")
    # Se quase tudo cair em "outro", a tabela de tipos deixou de casar com os
    # nomes que a Camara usa. Ja aconteceu (acento) e o site saiu com todos os
    # contadores zerados, sem nada falhar. Melhor gritar no log.
    fora = next((b["total"] for b in ag["por_balde"] if b["balde"] == "outro"), 0)
    if resultado["materias"] and fora > len(resultado["materias"]) / 2:
        print(f"\nAVISO: {fora} de {len(resultado['materias'])} materias ficaram em "
              '"outro". Os nomes de tipo da Camara provavelmente mudaram; '
              "confira a tabela BALDES.")
    print(f"-> {saida}")


if __name__ == "__main__":
    main()
