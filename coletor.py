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

# Quantas janelas de detalhe de materia abrir por execucao (data + voto
# nominal, uma requisicao cada). Com PAUSA de 1s, 1200 sao cerca de 20
# minutos. A primeira coleta se completa em poucos dias e depois sobra
# orcamento de sobra para as materias novas do dia.
ORCAMENTO_DETALHE = 1200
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

    # O servidor da Camara as vezes derruba a conexao no meio de uma coleta
    # longa (sao centenas de requisicoes). Uma queda dessas nao pode levar
    # junto a coleta inteira: tentamos de novo, esperando mais a cada vez.
    TENTATIVAS = 3

    def pegar(self, caminho, **kw):
        url = urljoin(BASE, caminho)
        ultima = None
        for tentativa in range(1, self.TENTATIVAS + 1):
            self._esperar()
            try:
                r = self.s.get(url, timeout=40, **kw)
                r.raise_for_status()
            except (requests.ConnectionError, requests.Timeout) as e:
                ultima = e
            except requests.HTTPError as e:
                codigo = e.response.status_code if e.response is not None else 0
                # 404 e 403 nao melhoram com insistencia; 5xx e 429 podem
                if codigo < 500 and codigo != 429:
                    raise
                ultima = e
            else:
                self._arquivar(url, r.text)
                return LH.fromstring(r.text)
            if tentativa < self.TENTATIVAS:
                espera = 2 ** tentativa
                print(f"    rede falhou ({type(ultima).__name__}); "
                      f"tentativa {tentativa + 1} em {espera}s", flush=True)
                time.sleep(espera)
        raise ultima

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
    # Montagem da busca de materias ------------------------------------
    #
    # A pagina chama index_frame.php por JavaScript. Os seletores existem,
    # mas FORA de qualquer <form> (o unico <form> da pagina e a busca do
    # topo do site), entao nao adianta procurar dentro de um formulario.
    #
    # Os nomes dos parametros sao t, autor, num, a, s, p. O tipo e um codigo
    # numerico lido do proprio <select id="t">. Como nao da para saber de fora
    # qual combinacao o PHP aceita (com s=n ele devolve 500), tentamos algumas
    # formas e ficamos com a primeira que traz registros.
    # A chamada completa, lida do JavaScript da propria pagina em 27/12/2026:
    #   index_frame.php?t=&autor=&num=&a=&s=&p=&o=&pag=&numLinhas=&z=
    # Faltar "pag" ou "numLinhas" faz o PHP calcular o LIMIT com valor vazio:
    # ora devolve zero registros, ora estoura em erro 500. Era isso que
    # derrubava a coleta de materias. As outras formas ficam como rede, caso a
    # Camara mude a assinatura.
    # as mesmas palavras do seletor "Situacao" da pagina de busca
    RE_SITUACAO = re.compile(
        r"\b(Tramitando|Rejeitado|Aprovado|Tranf\.\s*Norma|Respondido|"
        r"Encaminhado|Retirado|Prejudicado|Arquivado|Vetado)\b")

    PRIMEIRA_PAGINA = 1
    LINHAS_POR_PAGINA = 100
    FORMAS = [
        {"autor": "n", "num": "", "s": "n", "p": "", "o": "d",
         "pag": 1, "numLinhas": LINHAS_POR_PAGINA},
        {"autor": "n", "num": "", "s": "n", "p": "", "o": "d",
         "pag": 0, "numLinhas": LINHAS_POR_PAGINA},
        {"autor": "n", "num": "", "s": "n", "p": "", "o": "c",
         "pag": 1, "numLinhas": 20},
        {"autor": "n", "num": "", "p": "", "o": "d", "pag": 1, "numLinhas": 20},
        {"autor": "n", "num": "", "p": ""},
        {},
    ]

    # Ficha de cada vereador -------------------------------------------
    #
    # /Vereadores/vereador.php?id=N traz, em texto corrido, "Partido - X",
    # "Quantidade Votos - N" e "Nome de Campanha - Y", mais a foto oficial.
    # E a unica fonte do site para partido e votos; a lista de presenca so
    # tem o nome.
    # O valor costuma estar num elemento separado do rotulo ("Partido -" num
    # no, "PODE" no seguinte). Por isso achatamos a pagina inteira numa linha
    # so e paramos a captura no proximo rotulo conhecido, em vez de no fim da
    # linha - que nao existe mais.
    ATE_PROXIMO = (r"(?=\s*(?:Partido|Quantidade|Nome\s+de\s+Campanha|Profiss|"
                   r"Idade|Vereador|Contato|E-?mail|Telefone|Biografia|\*|$))")
    CAMPOS_FICHA = {
        "partido": re.compile(r"Partido\s*[-–:]\s*(.{2,40}?)" + ATE_PROXIMO),
        "votos_eleicao": re.compile(r"Quantidade\s+Votos\s*[-–:]\s*([\d.]{1,9})"),
        "nome_campanha": re.compile(r"Nome\s+de\s+Campanha\s*[-–:]\s*(.{2,60}?)"
                                    + ATE_PROXIMO),
        "profissao": re.compile(r"Profiss[ãa]o\s*[-–:]\s*(.{2,80}?)" + ATE_PROXIMO),
    }

    def ficha_vereador(self, vid):
        doc = self.pegar(f"/Vereadores/vereador.php?id={vid}")
        texto = " ".join(" ".join(t.split())
                         for t in doc.itertext() if t and t.strip())
        ficha = {"id": vid}

        for campo, padrao in self.CAMPOS_FICHA.items():
            achado = padrao.search(texto)
            if not achado:
                continue
            valor = achado.group(1).strip(" .;")
            if campo == "votos_eleicao":
                try:
                    valor = int(valor.replace(".", ""))
                except ValueError:
                    continue
            ficha[campo] = valor

        titulo = doc.xpath("//h2/text()")
        if titulo:
            # o h2 vem como "VER. Armando Geraldo Gaspar"
            ficha["nome_legal"] = re.sub(r"^\s*VER(?:EADOR[A]?)?\.?\s*", "",
                                         " ".join(titulo[0].split()), flags=re.I)

        # Foto oficial: guardamos so o endereco no servidor da Camara. O site
        # aponta para la; nenhuma imagem e copiada para dentro do projeto.
        for img in doc.xpath("//img"):
            alt = (img.get("alt") or "").strip().lower()
            src = img.get("src") or ""
            if alt == "foto" or "/_fotos" in src.lower() or "/vereador" in src.lower():
                if src and "logo" not in src.lower():
                    ficha["foto"] = urljoin(BASE + "/Vereadores/", src)
                    break
        return ficha

    def mesa_diretora(self):
        """{nome normalizado -> cargo} da pagina da Mesa. Sem ela, sem cargo."""
        try:
            doc = self.pegar("/Camara/mesa.php")
        except requests.HTTPError as e:
            print(f"  aviso: mesa diretora indisponivel ({e})", flush=True)
            return {}
        texto = " ".join(" ".join(t.split())
                         for t in doc.itertext() if t and t.strip())
        cargos = {}
        # mesma armadilha da ficha: o nome pode estar em outro elemento, entao
        # a captura para no proximo cargo em vez de no fim da linha
        padrao = re.compile(
            r"(Presidente|Vice[- ]Presidente|1[ºo]?\s*Secret[áa]rio|2[ºo]?\s*Secret[áa]rio)"
            r"\s*[:\-–]\s*(.{3,60}?)"
            r"(?=\s*(?:Presidente|Vice|1[ºo]|2[ºo]|Mesa|Legislatura|$))", re.I)
        for cargo, nome in padrao.findall(texto):
            cargos[sem_acento(nome).strip().lower()] = " ".join(cargo.split())
        return cargos

    def diagnostico_ficha(self, vid):
        """Despeja o que a pagina do vereador traz, quando nada foi reconhecido."""
        print(f"\n--- diagnostico da ficha do vereador {vid} ---", flush=True)
        try:
            doc = self.pegar(f"/Vereadores/vereador.php?id={vid}")
        except Exception as e:
            print(f"  nem abriu: {e}", flush=True)
            return
        texto = " ".join(" ".join(t.split())
                         for t in doc.itertext() if t and t.strip())
        print("  texto da pagina (1200 primeiros caracteres):", flush=True)
        print("  " + texto[:1200], flush=True)
        print("  imagens:", flush=True)
        for img in doc.xpath("//img")[:12]:
            print(f"    alt={img.get('alt')!r} src={img.get('src')!r}", flush=True)

    def tipos_disponiveis(self, doc=None):
        """Mapa {nome do tipo -> codigo} lido do seletor da propria pagina."""
        doc = doc if doc is not None else self.pegar("/Docs/materias/")
        sel = doc.xpath("//select[@id='t'] | //select[@name='t']")
        if not sel:
            raise RuntimeError(
                "nao achei o seletor de tipo (select#t) na pagina de materias")
        mapa = {}
        for o in sel[0].xpath(".//option"):
            texto = " ".join(o.text_content().split())
            mapa[texto] = o.get("value") if o.get("value") is not None else texto
        return mapa

    def anos_disponiveis(self, doc=None):
        doc = doc if doc is not None else self.pegar("/Docs/materias/")
        sel = doc.xpath("//select[@id='a'] | //select[@name='a']")
        if not sel:
            return []
        saida = []
        for o in sel[0].xpath(".//option"):
            texto = " ".join(o.text_content().split())
            saida.append(o.get("value") if o.get("value") is not None else texto)
        return saida

    @staticmethod
    def _tem_registros(doc):
        return bool(doc.xpath("//a[contains(@href,'_SISCAM/?arq=')]"))

    def descobrir_forma(self, codigo, ano):
        """Acha a combinacao de parametros que o index_frame.php aceita.

        Testa um tipo e ano que sabidamente tem registros. Devolve o dicionario
        extra que funcionou, ou None - e nesse caso imprime o que cada tentativa
        devolveu, para o proximo ajuste ser informado em vez de chutado.
        """
        relato = []
        for extra in self.FORMAS:
            params = {"t": codigo, "a": ano, **extra}
            try:
                doc = self.pegar("/Docs/materias/index_frame.php", params=params,
                                 headers={"Referer": BASE + "/Docs/materias/",
                                          "X-Requested-With": "XMLHttpRequest"})
            except requests.HTTPError as e:
                relato.append(f"  {params} -> HTTP {e.response.status_code}")
                continue
            n = len(doc.xpath("//a[contains(@href,'_SISCAM/?arq=')]"))
            relato.append(f"  {params} -> {n} registro(s)")
            if n:
                print("forma de busca que funciona:", params, flush=True)
                return extra
        print("nenhuma combinacao trouxe registros:", flush=True)
        for r in relato:
            print(r, flush=True)
        return None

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

        print("\nopcoes do seletor de tipo (texto -> value):", flush=True)
        for el in doc.xpath("//select[@id='t'] | //select[@name='t']"):
            for o in el.xpath(".//option"):
                print(f"  {o.text_content().strip()!r} -> {o.get('value')!r}",
                      flush=True)

        print("\nprimeiras opcoes dos outros selects:", flush=True)
        for el in doc.xpath("//select"):
            if el.get("id") == "t":
                continue
            opcoes = [(o.text_content().strip(), o.get("value"))
                      for o in el.xpath(".//option")[:4]]
            print(f"  select id={el.get('id')!r}: {opcoes}", flush=True)

        print("\nscripts carregados:", flush=True)
        for s in doc.xpath("//script[@src]"):
            print("  ", s.get("src"), flush=True)

        print("\n.php mencionados no fonte:", flush=True)
        for p in sorted(set(re.findall(r"[\w/\.-]*\.php", fonte))):
            print("  ", p, flush=True)

        # A linha que monta a chamada e a informacao mais valiosa daqui:
        # imprimimos ela inteira, sem cortar, porque foi justamente o fim dela
        # que faltou da primeira vez.
        print("\nchamadas a index_frame no JavaScript (inteiras):", flush=True)
        for m in list(re.finditer(r".{0,150}index_frame.{0,700}", fonte, re.S))[:6]:
            print("  >>>", " ".join(m.group(0).split()), flush=True)
            print(flush=True)
        print("--- fim do diagnostico ---\n", flush=True)

    def materias(self, anos, tipos=TIPOS_QUE_IMPORTAM):
        pagina_busca = self.pegar("/Docs/materias/")
        codigos = self.tipos_disponiveis(pagina_busca)
        print(f"  {len(codigos)} tipo(s) no seletor da Camara", flush=True)

        # casa os tipos que queremos com os nomes que a Camara usa
        alvo = {}
        for queremos in tipos:
            for nome, codigo in codigos.items():
                if sem_acento(nome).lower() == sem_acento(queremos).lower():
                    alvo[nome] = codigo
        if not alvo:   # nenhum nome bateu: leva todos, filtrar depois e barato
            alvo = dict(codigos)

        # descobre a forma da chamada usando o primeiro par que tiver registros
        # Descobrir a forma com um tipo que certamente tem registros: indicacao
        # e o que a Camara mais produz. Comecar por um tipo vazio faria o teste
        # concluir "nao funciona" quando na verdade so nao havia o que trazer.
        def cheio_primeiro(item):
            return "indicac" not in sem_acento(item[0]).lower()

        forma = None
        for ano in anos:
            for nome, codigo in sorted(alvo.items(), key=cheio_primeiro):
                forma = self.descobrir_forma(codigo, ano)
                if forma is not None:
                    break
            if forma is not None:
                break
        if forma is None:
            raise RuntimeError(
                "index_frame.php respondeu, mas nenhuma combinacao de parametros "
                "trouxe registros. O relato de cada tentativa esta acima.")

        achadas = {}
        for ano in anos:
            for nome, codigo in alvo.items():
                cab = {"Referer": BASE + "/Docs/materias/",
                       "X-Requested-With": "XMLHttpRequest"}
                # A paginacao e pelo parametro "pag", nao por link de "proxima":
                # /Docs/materias/2 devolve 404. Andamos ate a pagina nao trazer
                # nada novo.
                pag = forma.get("pag", self.PRIMEIRA_PAGINA)
                primeira, trazidas = pag, 0
                while pag < primeira + 200:          # trava contra laco infinito
                    params = {"t": codigo, "a": ano, **forma, "pag": pag}
                    try:
                        doc = self.pegar("/Docs/materias/index_frame.php",
                                         params=params, headers=cab)
                    except requests.HTTPError as e:
                        print(f"  {nome} {ano} pag {pag}: HTTP "
                              f"{e.response.status_code}", flush=True)
                        break
                    novas = 0
                    for m in self._linhas(doc, nome, ano):
                        if m["id"] not in achadas:
                            novas += 1
                        achadas[m["id"]] = m
                    if not novas:
                        break      # pagina vazia ou repetida: acabou este tipo
                    trazidas += novas
                    pag += 1
                if trazidas:
                    print(f"  {nome} {ano}: {trazidas} registro(s)", flush=True)
        print(f"  total: {len(achadas)} materia(s)", flush=True)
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
            # A situacao fica numa coluna irma da propositura. Procuramos uma
            # das palavras que o proprio seletor da Camara usa, para nao
            # confundir com texto solto da ementa.
            situacao = None
            linha = bloco.getparent() if bloco is not None else None
            if linha is not None:
                achou = Camara.RE_SITUACAO.search(linha.text_content())
                if achou:
                    situacao = achou.group(1)

            saida.append({
                "id": int(m.group(1)),
                "tipo": tipo,
                "numero": int(m.group(4)),
                "ano": int(m.group(3)),
                "ementa": " ".join(ementa.split()),
                "autor_nome": autor.group(1).strip() if autor else None,
                "situacao": situacao,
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

    # -- detalhe de cada materia --------------------------------------
    #
    # A janela de detalhe de uma materia tem abas com endereco proprio:
    #   /Docs/materias/doc_janela.php?id=<id>        -> cabecalho e abas
    #   /Docs/materias/pagAbas/votacao.php?id=<id>   -> voto de cada vereador
    #   /Docs/materias/pagAbas/autores.php?id=<id>   -> autores
    # E dali que saem a data e o voto nominal, que a linha da busca nao traz.
    VOTO = {"favoravel": "sim", "contrario": "nao",
            "abstencao": "abstencao", "ausente": "ausente"}

    def data_materia(self, mid):
        """Data de criacao, em ISO. None se a janela nao trouxer."""
        doc = self.pegar("/Docs/materias/doc_janela.php", params={"id": mid})
        # o link da aba Tramitacao carrega dataCriacao=DD/MM/AAAA, que e mais
        # seguro de ler do que o texto do cabecalho
        for href in doc.xpath("//a/@href"):
            m = re.search(r"dataCriacao=(\d{2})/(\d{2})/(\d{4})", href)
            if m:
                return f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
        return None

    def votos_nominais(self, mid):
        """[{turno, vereador_id, voto}] - voto de cada vereador na materia."""
        doc = self.pegar("/Docs/materias/pagAbas/votacao.php", params={"id": mid})
        saida = []
        for a in doc.xpath("//a[contains(@href,'vereador.php?id=')]"):
            alvo = re.search(r"vereador\.php\?id=(\d+)", a.get("href", ""))
            if not alvo:
                continue
            linha = a.getparent()
            if linha is None:
                continue
            # o voto vem no alt da imagem ("Favorável" / "Contrário")
            rotulos = [img.get("alt") or img.get("title") or ""
                       for img in linha.xpath(".//img")]
            voto = None
            for r in rotulos:
                voto = self.VOTO.get(sem_acento(r).strip().lower())
                if voto:
                    break
            # o turno e a primeira celula da linha; "1", "2" ou vazio.
            # Lemos a celula em si: no texto corrido da linha ela cola no nome
            # ("1Juan Landiva") e nao da para separar com segurança.
            celulas = linha.xpath("./*")
            cru = " ".join(celulas[0].text_content().split()) if celulas else ""
            turno = re.match(r"^(\d)$", cru)
            saida.append({
                "materia_id": mid,
                "vereador_id": int(alvo.group(1)),
                "voto": voto,
                "turno": int(turno.group(1)) if turno else None,
            })
        return saida

    def ordem_do_dia(self, sessao_id):
        """Materias votadas e placar agregado de cada votacao."""
        doc = self.pegar("/Sessoes/index_frame_od.php", params={"i": sessao_id})
        saida = []
        for a in doc.xpath("//a[contains(@href,'openMateria')]"):
            m = re.search(r"openMateria\((\d+)\)", a.get("href", ""))
            if not m:
                continue
            linha = a.getparent()
            # O placar ("12 X 0") pode estar no texto da linha ou so no title
            # de um link/imagem. Procuramos nos dois, senao o numero vira None
            # e o site mostraria "0 unanimes", que e mentira diferente de
            # "nao consegui ler".
            alvos = [linha.text_content()]
            for el in linha.iter():
                alvos += [el.get("title") or "", el.get("alt") or ""]
            placar = None
            for alvo in alvos:
                placar = re.search(r"(\d+)\s*[Xx]\s*(\d+)", alvo)
                if placar:
                    break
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
    # Numa coleta incremental as sessoes ja conhecidas nao sao relidas, e era
    # delas que saiam os nomes dos vereadores. Sem semear daqui, o dicionario
    # ficava vazio e nenhuma ficha era buscada.
    vereadores = {int(v["id"]): v["nome"] for v in anterior.get("vereadores", [])
                  if v.get("id") is not None and v.get("nome")}
    conhecidas = {s["id"]: s for s in anterior.get("sessoes", [])}

    falhas = []
    for s in sessoes:
        if args.incremental and conhecidas.get(s["id"], {}).get("presentes"):
            s.update(conhecidas[s["id"]])
            continue
        try:
            presentes, nomes = c.presenca(s["id"])
        except requests.RequestException as e:
            # ja foi tentado tres vezes dentro de pegar(); desistir desta
            # sessao e melhor do que perder a coleta inteira
            falhas.append(f"presenca da sessao {s['id']}: {e}")
            s["presentes"] = []
            continue
        s["presentes"] = presentes
        s["np_declarado"] = None
        vereadores.update(nomes)
    print(f"  {len(sessoes)} sessao(oes)", flush=True)

    print("fichas dos vereadores...", flush=True)
    mesa = c.mesa_diretora()
    fichas_antes = {str(f["id"]): f for f in anterior.get("fichas", [])}
    fichas = []
    for vid in sorted(vereadores):
        try:
            f = c.ficha_vereador(vid)
        except Exception as e:
            # Sem a ficha o cracha perde partido e foto, mas o resto do site
            # continua de pe: aproveitamos a ficha da coleta anterior.
            falhas.append(f"ficha do vereador {vid}: {e}")
            f = fichas_antes.get(str(vid), {"id": vid})
        nome = f.get("nome_legal") or vereadores.get(vid, "")
        cargo = mesa.get(sem_acento(nome).strip().lower())
        if cargo:
            f["cargo"] = cargo + " da Camara"
        fichas.append(f)
    com_partido = sum(1 for f in fichas if f.get("partido"))
    com_foto = sum(1 for f in fichas if f.get("foto"))
    print(f"  {len(fichas)} ficha(s), {com_partido} com partido, "
          f"{com_foto} com foto", flush=True)
    if fichas and not com_partido:
        c.diagnostico_ficha(fichas[0]["id"])

    print("votacoes...", flush=True)
    votacoes = []
    for s in sessoes:
        try:
            votacoes.extend(c.ordem_do_dia(s["id"]))
        except requests.RequestException as e:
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

    # --- data e voto nominal de cada materia --------------------------
    #
    # Sao duas requisicoes por materia, e sao mais de mil materias. Fazer tudo
    # de uma vez seria meia hora de coleta e, se a conexao caisse no meio,
    # tudo perdido. Entao: orcamento por execucao e gravacao parcial a cada
    # 100 itens. A primeira coleta se completa em poucos dias; depois so
    # entram as materias novas do dia.
    print("datas e votos nominais...", flush=True)
    votadas = {v["materia_id"] for v in votacoes if v.get("materia_id")}
    votos_nominais = {str(k): v for k, v in
                      (anterior.get("votos_nominais") or {}).items()}
    datas_antes = {m["id"]: m.get("data") for m in anterior.get("materias", [])
                   if m.get("data")}
    for m in materias:
        if not m.get("data") and datas_antes.get(m["id"]):
            m["data"] = datas_antes[m["id"]]

    def montar_saida():
        return {
            "_nota": "Coletado automaticamente do site da Camara Municipal de Aguai.",
            "coletado_em": datetime.now().isoformat(timespec="seconds"),
            "fonte": BASE + "/",
            "vereadores": [dict({"id": i, "nome": n},
                                **{k: v for k, v in
                                   next((f for f in fichas if f["id"] == i), {}).items()
                                   if k != "id"})
                           for i, n in sorted(vereadores.items())],
            "fichas": fichas,
            "sessoes": sorted(sessoes, key=lambda s: s["data"], reverse=True),
            "materias": sorted(materias, key=lambda m: (m["ano"], m["numero"]),
                               reverse=True),
            "votacoes": votacoes,
            "votos_nominais": votos_nominais,
        }

    def gravar_parcial():
        # Se a conexao cair no meio de uma coleta longa, o que ja veio fica
        # salvo e a proxima execucao continua de onde parou.
        SAIDA.write_text(json.dumps(montar_saida(), ensure_ascii=False, indent=1),
                         encoding="utf-8")

    orcamento, feitos = ORCAMENTO_DETALHE, 0
    sem_data = [m for m in materias if not m.get("data")]
    sem_voto = [i for i in sorted(votadas) if str(i) not in votos_nominais]
    print(f"  faltam {len(sem_data)} data(s) e {len(sem_voto)} votacao(oes) nominal(is)",
          flush=True)

    for m in sem_data:
        if orcamento <= 0:
            break
        try:
            m["data"] = c.data_materia(m["id"])
        except requests.RequestException as e:
            falhas.append(f"data da materia {m['id']}: {e}")
        orcamento -= 1
        feitos += 1
        if feitos % 100 == 0:
            gravar_parcial()
            print(f"    {feitos} buscadas (parcial gravada)", flush=True)

    for mid in sem_voto:
        if orcamento <= 0:
            break
        try:
            votos_nominais[str(mid)] = c.votos_nominais(mid)
        except requests.RequestException as e:
            falhas.append(f"voto nominal da materia {mid}: {e}")
        orcamento -= 1
        feitos += 1
        if feitos % 100 == 0:
            gravar_parcial()
            print(f"    {feitos} buscadas (parcial gravada)", flush=True)

    com_data = sum(1 for m in materias if m.get("data"))
    print(f"  {com_data}/{len(materias)} materias com data, "
          f"{len(votos_nominais)}/{len(votadas)} votacoes com voto nominal", flush=True)
    if orcamento <= 0:
        print("  orcamento desta execucao esgotado; o resto entra amanha", flush=True)

    saida = montar_saida()
    SAIDA.write_text(json.dumps(saida, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"-> {SAIDA.name}: {len(saida['vereadores'])} vereadores, "
          f"{len(saida['sessoes'])} sessoes, {len(saida['materias'])} materias")
    if falhas:
        print(f"\n{len(falhas)} parte(s) nao vieram (a coleta seguiu sem elas):")
        for f in falhas[:20]:
            print("  -", f)


if __name__ == "__main__":
    main()
