#!/usr/bin/env python3
"""
Radar Aguai - camada de coleta.

Le o site da Camara Municipal de Aguai e escreve dados_brutos.json, sem
interpretar nada. Toda interpretacao fica em derivar.py.

Principios que valem a pena manter:

  * Nao adivinhar nomes de campo. O formulario de materias e lido do HTML e
    submetido com os nomes que ele mesmo declara. Se a Camara trocar o site,
    o script quebra alto em vez de coletar lixo em silencio.
  * Nao confiar no parametro np da lista de presenca. Verificado em 27/12/2026:
    a sessao 1643 traz np=1 e lista 13 vereadores; a 1654 traz np=12 e lista 13.
    So a lista vale.
  * Guardar o HTML bruto de tudo. E o que permite reprocessar quando uma regra
    melhorar, e e o unico jeito de provar o que o site dizia num dia.
  * Uma requisicao por segundo e User-Agent com contato.

Uso:
    python3 coletor.py --anos 2025 2026
    python3 coletor.py --anos 2026 --incremental    # so o que falta

Dependencias: requests, lxml
"""

import argparse
import json
import pathlib
import re
import sys
import time
from datetime import date, datetime
from urllib.parse import urljoin

try:
    import requests
    from lxml import html as LH
except ImportError:
    sys.exit("faltam dependencias: pip install requests lxml")

BASE = "https://aguai.sp.leg.br"
CONTATO = "radar-aguai (projeto cidadao de transparencia; contato: SEU-EMAIL-AQUI)"
PAUSA = 1.0

AQUI = pathlib.Path(__file__).parent
BRUTO = AQUI / "bruto"           # HTML como veio, por data
SAIDA = AQUI / "dados_brutos.json"

TIPOS_QUE_IMPORTAM = [
    "INDICACAO", "REQUERIMENTO", "MOCAO",
    "PROJETO DE LEI", "PROJETO DE LEI ORDINARIA", "PROJETO DE LEI COMPLEMENTAR",
    "PROJETO DE RESOLUCAO", "PROJETO DE DECRETO LEGISLATIVO",
]


def sem_acento(t):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", t)
                   if not unicodedata.combining(c))


class Camara:
    def __init__(self, guardar=True):
        self.s = requests.Session()
        self.s.headers["User-Agent"] = CONTATO
        self.guardar = guardar
        self.dia = date.today().isoformat()
        self.ultimo = 0.0

    # -- rede ---------------------------------------------------------
    def _esperar(self):
        delta = time.time() - self.ultimo
        if delta < PAUSA:
            time.sleep(PAUSA - delta)
        self.ultimo = time.time()

    def pegar(self, caminho, **kw):
        self._esperar()
        url = urljoin(BASE, caminho)
        r = self.s.get(url, timeout=40, **kw)
        r.raise_for_status()
        self._arquivar(url, r.text)
        return LH.fromstring(r.text)

    def postar(self, caminho, dados):
        self._esperar()
        url = urljoin(BASE, caminho)
        r = self.s.post(url, data=dados, timeout=40)
        r.raise_for_status()
        self._arquivar(url + "#" + json.dumps(dados, sort_keys=True), r.text)
        return LH.fromstring(r.text)

    def _arquivar(self, url, texto):
        if not self.guardar:
            return
        pasta = BRUTO / self.dia
        pasta.mkdir(parents=True, exist_ok=True)
        nome = re.sub(r"[^a-zA-Z0-9]+", "_", url.replace(BASE, ""))[:150] + ".html"
        (pasta / nome).write_text(texto, encoding="utf-8")

    # -- materias -----------------------------------------------------
    def formulario_materias(self):
        """Le o formulario de consulta e devolve (acao, metodo, campos, opcoes).

        Nada de nome de campo chutado: sai do proprio HTML.
        """
        doc = self.pegar("/Docs/materias/")
        forms = doc.xpath("//form")
        if not forms:
            raise RuntimeError(
                "nenhum <form> em /Docs/materias/. O site mudou: confira a pagina "
                "antes de seguir, nao tente adivinhar os campos.")
        f = forms[0]
        campos, opcoes = {}, {}
        for el in f.xpath(".//input|.//select|.//textarea"):
            nome = el.get("name")
            if not nome:
                continue
            if el.tag == "select":
                vals = [o.get("value", o.text_content().strip())
                        for o in el.xpath(".//option")]
                textos = [o.text_content().strip() for o in el.xpath(".//option")]
                opcoes[nome] = dict(zip(textos, vals))
                campos[nome] = vals[0] if vals else ""
            else:
                campos[nome] = el.get("value", "")
        # mesma armadilha das sessoes: o action pode vir relativo
        acao = urljoin(BASE + "/Docs/materias/", f.get("action") or "")
        return acao, (f.get("method") or "get").lower(), campos, opcoes

    def diagnostico_materias(self):
        """Mostra como a pagina de materias e feita, para ajustar o coletor.

        Roda quando a leitura do formulario falha. Em vez de adivinhar nomes
        de parametro, imprime o que a pagina realmente tem: os campos, os
        scripts que ela carrega e os .php que ela menciona.
        """
        print("\n--- diagnostico da pagina de materias ---", flush=True)
        try:
            doc = self.pegar("/Docs/materias/")
        except Exception as e:
            print("nao consegui nem abrir a pagina:", e, flush=True)
            return
        fonte = LH.tostring(doc, encoding="unicode")

        print("\ncampos do formulario (tag id name class):", flush=True)
        for el in doc.xpath("//select|//input|//textarea|//form"):
            print(f"  <{el.tag}> id={el.get('id')!r} name={el.get('name')!r} "
                  f"class={el.get('class')!r} action={el.get('action')!r}", flush=True)

        print("\nprimeiras opcoes de cada select (texto -> value):", flush=True)
        for el in doc.xpath("//select")[:4]:
            opcoes = [(o.text_content().strip(), o.get("value"))
                      for o in el.xpath(".//option")[:4]]
            print(f"  select id={el.get('id')!r}: {opcoes}", flush=True)

        print("\nscripts carregados:", flush=True)
        for s in doc.xpath("//script[@src]"):
            print("  ", s.get("src"), flush=True)

        print("\n.php mencionados no fonte:", flush=True)
        for p in sorted(set(re.findall(r"[\w/\.-]*\.php", fonte))):
            print("  ", p, flush=True)

        print("\ntrechos com 'index_frame' ou 'ajax' (ate 10):", flush=True)
        for m in list(re.finditer(r".{90}(?:index_frame|ajax|\$\.post|\$\.get).{140}",
                                  fonte, re.S))[:10]:
            print("  ...", " ".join(m.group(0).split()), flush=True)
        print("--- fim do diagnostico ---\n", flush=True)

    def materias(self, anos, tipos=TIPOS_QUE_IMPORTAM):
        acao, metodo, base_campos, opcoes = self.formulario_materias()

        campo_tipo = self._achar_campo(opcoes, tipos[0])
        campo_ano = self._achar_campo(opcoes, str(anos[0]))
        if not campo_tipo or not campo_ano:
            raise RuntimeError(
                "nao achei os seletores de tipo e ano no formulario. "
                f"Campos disponiveis: {list(opcoes)}")

        achadas = {}
        for ano in anos:
            for tipo in tipos:
                valor_tipo = self._valor(opcoes[campo_tipo], tipo)
                valor_ano = self._valor(opcoes[campo_ano], str(ano))
                if valor_tipo is None or valor_ano is None:
                    continue
                campos = dict(base_campos)
                campos[campo_tipo] = valor_tipo
                campos[campo_ano] = valor_ano
                doc = (self.postar(acao, campos) if metodo == "post"
                       else self.pegar(acao, params=campos))
                total = self._total(doc)
                print(f"  {tipo} {ano}: {total} registro(s)", flush=True)
                pagina = 1
                while True:
                    for m in self._linhas(doc, tipo, ano):
                        achadas[m["id"]] = m
                    pagina += 1
                    prox = self._proxima(doc, pagina)
                    if not prox:
                        break
                    try:
                        # a pagina 2 vem como href="2", relativo a /Docs/materias/
                        doc = self.pegar(urljoin(acao.rstrip("/") + "/", prox))
                    except requests.HTTPError as e:
                        # uma pagina que nao responde nao pode derrubar a coleta
                        # inteira: fica o que ja veio, com o aviso no log
                        print(f"    aviso: parei na pagina {pagina} ({e})", flush=True)
                        break
        return list(achadas.values())

    @staticmethod
    def _achar_campo(opcoes, procurado):
        alvo = sem_acento(procurado).lower()
        for nome, mapa in opcoes.items():
            for texto in mapa:
                if sem_acento(texto).lower() == alvo:
                    return nome
        return None

    @staticmethod
    def _valor(mapa, procurado):
        alvo = sem_acento(procurado).lower()
        for texto, val in mapa.items():
            if sem_acento(texto).lower() == alvo:
                return val
        return None

    @staticmethod
    def _total(doc):
        t = doc.text_content()
        m = re.search(r"Encontrou\s+([\d\.]+)\s+registro", t)
        return int(m.group(1).replace(".", "")) if m else 0

    @staticmethod
    def _proxima(doc, pagina):
        for a in doc.xpath("//a[normalize-space()=$n]", n=str(pagina)):
            href = a.get("href")
            if href and href not in ("#",):
                return href
        return None

    @staticmethod
    def _linhas(doc, tipo, ano):
        saida = []
        # cada resultado traz um link para o PDF, de onde sai o id de forma segura
        for a in doc.xpath("//a[contains(@href,'_SISCAM/?arq=')]"):
            href = a.get("href", "")
            m = re.search(r"arq=(\d+)\.([a-z]+)\.(\d{4})\.(\d+)\.pdf", href)
            if not m:
                continue
            bloco = a.getparent()
            for _ in range(4):
                if bloco is None or re.search(r"Autor:", bloco.text_content()):
                    break
                bloco = bloco.getparent()
            texto = bloco.text_content() if bloco is not None else ""
            # o nome do autor mora no seu proprio elemento; pegar do texto do
            # bloco inteiro colaria o rotulo do link seguinte no nome
            autor = None
            if bloco is not None:
                for el in bloco.iter():
                    proprio = " ".join((el.text or "").split())
                    if proprio.startswith("Autor:"):
                        autor = re.match(r"Autor:\s*(.+)", proprio)
                        break
            if autor is None:
                autor = re.search(r"Autor:\s*([^\n|]+?)(?=\s*(?:Resumo|texto em pdf"
                                  r"|destacar|\||$))", texto)
            cabeca = re.search(r"(.+?)\s+N[ºo°]\s*(\d+)\s*/\s*(\d{4})\s*(.*)",
                               texto.strip(), re.S)
            ementa = ""
            if cabeca:
                ementa = re.split(r"\s*Autor:", cabeca.group(4))[0].strip()
            saida.append({
                "id": int(m.group(1)),
                "tipo": tipo,
                "numero": int(m.group(4)),
                "ano": int(m.group(3)),
                "ementa": " ".join(ementa.split()),
                "autor_nome": autor.group(1).strip() if autor else None,
                "situacao": None,
            })
        return saida

    # -- sessoes ------------------------------------------------------
    def endpoint_sessoes(self):
        """Descobre o endereco que preenche a tabela de sessoes.

        A tabela chega por AJAX, entao o endereco esta no JavaScript da pagina.
        Procuramos no fonte em vez de fixar um palpite.

        Atencao ao caminho: os nomes no JavaScript sao relativos a /Sessoes/,
        nao a raiz do site. Resolver contra a raiz da 404 - foi o primeiro erro
        que este coletor cometeu em producao.
        """
        doc = self.pegar("/Sessoes/")
        fonte = LH.tostring(doc, encoding="unicode")
        candidatos = set(re.findall(r"['\"]([\w/\.-]*index_frame[\w\.-]*\.php)", fonte))
        candidatos |= set(re.findall(r"['\"]([\w/\.-]*lista[\w\.-]*\.php)", fonte))
        for c in sorted(candidatos):
            if "presenc" in c.lower() or "_od" in c or "_exp" in c:
                continue
            return urljoin(BASE + "/Sessoes/", c)
        # Confirmado no site em 27/12/2026; so serve de rede de seguranca.
        return BASE + "/Sessoes/index_frame.php"

    def sessoes(self, anos):
        alvo = self.endpoint_sessoes()
        if not alvo:
            raise RuntimeError(
                "nao achei o endereco que lista as sessoes. Abra /Sessoes/ com o "
                "inspetor de rede, veja qual .php responde a busca e passe o "
                "caminho em --endpoint-sessoes.")
        achadas = []
        for ano in anos:
            doc = self.pegar(alvo, params={"ano": ano})
            for a in doc.xpath("//a[contains(@href,'TVCMA/?id=')]"):
                m = re.search(r"id=(\d+)", a.get("href", ""))
                rotulo = " ".join(a.text_content().split())
                d = re.match(r"(\d{2})/(\d{2})/(\d{4})\s*-\s*(.+)", rotulo)
                if not m or not d:
                    continue
                numero = re.match(r"(\d+)", d.group(4))
                achadas.append({
                    "id": int(m.group(1)),
                    "data": f"{d.group(3)}-{d.group(2)}-{d.group(1)}",
                    "tipo": re.sub(r"^\d+[ªa]\s*", "", d.group(4)).strip(),
                    "numero": int(numero.group(1)) if numero else None,
                })
        return achadas

    def presenca(self, sessao_id):
        """Lista nominal de presentes. Devolve ids de vereador.

        O parametro np da URL NAO e confiavel (ver cabecalho deste arquivo):
        contamos os nomes que a pagina realmente traz.
        """
        doc = self.pegar("/Sessoes/index_frame_listaPresenca.php",
                         params={"i": sessao_id})
        ids, nomes = [], {}
        for a in doc.xpath("//a[contains(@href,'vereador.php?id=')]"):
            m = re.search(r"id=(\d+)", a.get("href", ""))
            if m:
                vid = int(m.group(1))
                ids.append(vid)
                nomes[vid] = " ".join(a.text_content().split())
        return sorted(set(ids)), nomes

    def ordem_do_dia(self, sessao_id):
        """Materias votadas e placar. Aguai nao publica voto nominal."""
        doc = self.pegar("/Sessoes/index_frame_od.php", params={"i": sessao_id})
        saida = []
        for a in doc.xpath("//a[contains(@href,'openMateria')]"):
            m = re.search(r"openMateria\((\d+)\)", a.get("href", ""))
            if not m:
                continue
            linha = a.getparent()
            placar = re.search(r"(\d+)\s*[Xx]\s*(\d+)", linha.text_content())
            saida.append({
                "sessao_id": sessao_id,
                "materia_id": int(m.group(1)),
                "sim": int(placar.group(1)) if placar else None,
                "nao": int(placar.group(2)) if placar else None,
            })
        return saida


def main():
    p = argparse.ArgumentParser(description="Coleta o site da Camara de Aguai")
    p.add_argument("--anos", nargs="+", type=int, default=[date.today().year])
    p.add_argument("--incremental", action="store_true",
                   help="mantem o que ja esta em dados_brutos.json e so busca o novo")
    p.add_argument("--sem-bruto", action="store_true", help="nao guarda o HTML")
    args = p.parse_args()

    anterior = {}
    if args.incremental and SAIDA.exists():
        anterior = json.loads(SAIDA.read_text(encoding="utf-8"))

    c = Camara(guardar=not args.sem_bruto)
    print(f"coletando {args.anos} em {BASE}", flush=True)

    print("sessoes...", flush=True)
    sessoes = c.sessoes(args.anos)
    vereadores = {}
    conhecidas = {s["id"]: s for s in anterior.get("sessoes", [])}

    falhas = []
    for s in sessoes:
        if args.incremental and conhecidas.get(s["id"], {}).get("presentes"):
            s.update(conhecidas[s["id"]])
            continue
        try:
            presentes, nomes = c.presenca(s["id"])
        except requests.HTTPError as e:
            falhas.append(f"presenca da sessao {s['id']}: {e}")
            s["presentes"] = []
            continue
        s["presentes"] = presentes
        s["np_declarado"] = None
        vereadores.update(nomes)
    print(f"  {len(sessoes)} sessao(oes)", flush=True)

    print("votacoes...", flush=True)
    votacoes = []
    for s in sessoes:
        try:
            votacoes.extend(c.ordem_do_dia(s["id"]))
        except requests.HTTPError as e:
            falhas.append(f"ordem do dia da sessao {s['id']}: {e}")
    print(f"  {len(votacoes)} votacao(oes)", flush=True)

    print("materias...", flush=True)
    try:
        materias = c.materias(args.anos)
    except Exception as e:
        # As sessoes e a presenca ja vieram; perder isso tambem por causa das
        # materias seria tolice. Salva o que ha e mostra como a pagina e feita.
        print(f"  materias falharam: {e}", flush=True)
        falhas.append(f"materias: {e}")
        materias = [dict(m) for m in anterior.get("materias", [])]
        print(f"  mantendo {len(materias)} materia(s) da coleta anterior", flush=True)
        c.diagnostico_materias()

    # liga autor pelo nome; o site nao devolve o id do autor na listagem
    por_nome = {sem_acento(n).lower(): i for i, n in vereadores.items()}
    for v in anterior.get("vereadores", []):
        por_nome.setdefault(sem_acento(v["nome"]).lower(), v["id"])
        vereadores.setdefault(v["id"], v["nome"])
    for m in materias:
        nome = m.pop("autor_nome", None)
        if nome is None:
            continue          # veio da coleta anterior, ja tem autor_id resolvido
        m["autor_id"] = por_nome.get(sem_acento(nome).lower())
        if m["autor_id"] is None:
            m["autor_externo"] = nome      # Executivo, Mesa Diretora, ex-vereador

    saida = {
        "_nota": "Coletado automaticamente do site da Camara Municipal de Aguai.",
        "coletado_em": datetime.now().isoformat(timespec="seconds"),
        "fonte": BASE + "/",
        "vereadores": [{"id": i, "nome": n, "partido": None}
                       for i, n in sorted(vereadores.items())],
        "sessoes": sorted(sessoes, key=lambda s: s["data"], reverse=True),
        "materias": sorted(materias, key=lambda m: (m["ano"], m["numero"]), reverse=True),
        "votacoes": votacoes,
    }
    SAIDA.write_text(json.dumps(saida, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"-> {SAIDA.name}: {len(saida['vereadores'])} vereadores, "
          f"{len(saida['sessoes'])} sessoes, {len(saida['materias'])} materias")
    if falhas:
        print(f"\n{len(falhas)} parte(s) nao vieram (a coleta seguiu sem elas):")
        for f in falhas[:20]:
            print("  -", f)


if __name__ == "__main__":
    main()
