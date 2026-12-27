# Radar da Câmara de Aguaí

Fiscalizador cidadão da Câmara Municipal de Aguaí-SP. Lê o site da própria
Câmara, deriva presença, pedidos por bairro e reincidência, e publica um site
estático. Atualiza sozinho toda sexta-feira.

Inspirado no [Radar PTlândia](https://radarptlandia.org/) (Hortolândia-SP), com
três correções de método descritas no fim deste arquivo.

## Como roda

```
coletor.py   →  dados_brutos.json   (o que a Câmara publica, sem interpretação)
derivar.py   →  dados.json          (classificação, lugar, reincidência, presença)
montar.py    →  site/               (index.html autocontido + dados.json)
```

Rodar tudo:

```bash
pip install requests lxml
python coletor.py --anos 2025 2026
python derivar.py
python montar.py
# abra site/index.html
```

Para a atualização semanal, `--incremental` mantém o que já foi coletado e busca
só o que falta.

## O que a fonte oferece, e o que não oferece

Verificado em 27/12/2026 no site da Câmara.

| Dado | Situação |
| --- | --- |
| Propostas com ementa, tipo, autor e ano | Disponível, desde 1977 |
| Indicações com rua e bairro no texto | Disponível — 618 só em 2025 |
| Reincidência | **Declarada no texto**: "Reitera indicação que solicitou…" |
| Presença por vereador | Disponível, lista nominal por sessão |
| **Voto nominal** | **Não publicado.** Só o placar: "12 X 0" |
| Ata e vídeo da sessão | Disponíveis (PDF e YouTube) |

A ausência de voto nominal é a diferença mais importante em relação a
Hortolândia. O crachá do vereador não tem coluna de voto, e o site diz isso na
cara do leitor em vez de omitir.

## Armadilhas já encontradas

- **`np` mente.** A URL da lista de presença traz `np=<numero>`, mas ele não
  bate com a lista. A sessão 1643 traz `np=1` e lista 13 vereadores; a 1654 traz
  `np=12` e lista 13. O coletor conta os nomes, nunca o parâmetro.
- **Sessão sem lista.** Algumas sessões não têm presença registrada. Elas ficam
  fora do cálculo, como faz o Radar PTlândia, e o site informa quantas foram.
- **Nome de campo não se adivinha.** O coletor lê o formulário de consulta do
  próprio HTML e o submete com os nomes que ele declara. Se a Câmara mudar o
  site, o script falha alto em vez de coletar lixo em silêncio.
- **Cruzamento são duas ruas.** "no cruzamento das Ruas X e Y" gera dois
  registros de via, não um.

## Pendências antes de ir para o ar

- [ ] Confirmar a rota da página de detalhe de uma matéria (abrir um id fora do
      contexto da busca devolveu 404)
- [ ] Confirmar se a paginação da consulta exige cookie de sessão
- [ ] Achar a norma que fixa o subsídio dos vereadores 2025-2028, nas
      [leis compiladas](https://aguai.cespro.com.br/), antes de exibir qualquer
      contador de salário
- [ ] Verificar se moções e projetos de decreto têm mais de um autor
- [ ] Coletar o partido de cada vereador (não aparece na lista de presença)
- [ ] Trocar `SEU-EMAIL-AQUI` em `coletor.py` por um contato real

## Automação

`.github/workflows/coleta-semanal.yml` roda **toda sexta-feira às 08:12 de
Brasília**, coleta, deriva, monta, confere e publica no GitHub Pages.

A conferência antes de publicar é o detalhe que mais importa: se a coleta vier
com menos de 9 vereadores, menos de 50 matérias, nenhuma sessão, ou se a taxa de
extração de endereço despencar, o job falha e **não** publica. Uma página vazia
por cima de uma que funcionava é pior do que uma página desatualizada.

## O que fizemos diferente do Radar PTlândia

1. **Autor e coautor separados.** No original, somar os crachás dá 11.550
   propostas contra 10.250 da cidade, porque cada homenagem assinada em conjunto
   é creditada a todos os assinantes — o ranking "quem mais propôs" fica
   incomparável entre pessoas. Aqui a autoria é registrada com ordem.
2. **Critério publicado.** A tabela `BALDES` em `derivar.py` é o critério
   completo de classificação, e está no repositório. Um fiscalizador que não
   pode ser fiscalizado tem um problema de legitimidade.
3. **Fato e indício com rótulos diferentes.** Reincidência declarada pelo
   vereador aparece como fato. Repetição inferida por cruzamento de rua e tema
   aparece como indício, porque pode ser outro trecho da mesma via.

## Cuidados

- Uma requisição por segundo, User-Agent com contato, robots.txt respeitado.
- O HTML bruto de cada coleta fica versionado em `bruto/`. Isso permite
  reprocessar quando uma regra melhorar e registra o que a Câmara mudou depois
  de publicar.
- Nomes de pessoas privadas que aparecem nas ementas (moções de pesar e de
  aplauso) não entram no índice de busca. O texto segue visível na matéria, como
  está na fonte, mas o site não vira um índice pesquisável de particulares.
- Sem brasão da Câmara e sem domínio parecido com `.leg.br`: o projeto é
  independente e precisa parecer independente.

## Licença

Código e dados derivados: CC-BY 4.0. Os dados originais são públicos e vêm da
Câmara Municipal de Aguaí.

## Layout (dez/2026)

A página foi refeita para seguir o Radar PTlândia componente a componente:
mesma ordem de seções, mesma paleta, mesmos crachás. As cores saíram de
amostragem de pixel das capturas do site original, não de estimativa:

| token        | valor     | onde aparece                          |
|--------------|-----------|---------------------------------------|
| `--tinta`    | `#0f1821` | texto, painel escuro, pílula partido  |
| `--superficie`| `#f6f7f9`| contadores, ladrilhos, transparência  |
| `--azul`     | `#1c5fe1` | pedidos nos bairros, links            |
| `--laranja`  | `#d9570b` | perguntas e cobranças                 |
| `--rosa`     | `#d12674` | homenagens                            |
| `--verde`    | `#039362` | propostas de lei                      |
| `--ardosia`  | `#44525f` | outros                                |

A fonte é a pilha `system-ui`, igual à do original: nenhum dos dois carrega
webfont, então os dois renderizam com a mesma fonte no mesmo aparelho.

O cabeçalho do crachá usa sete tons pastéis em rodízio (`TONS` no template),
pela posição do vereador na lista — não pelo partido.

Acrescentei um tema escuro por `prefers-color-scheme`, que o original não tem.
É a única diferença deliberada; para tirar, apague o bloco
`@media (prefers-color-scheme:dark)`.

### O que fica vazio, e por quê

Três lugares do layout existem mas não têm dado em Aguaí:

- **Contador de salário no painel escuro.** Sem a norma que fixa o subsídio
  2025-2028, o painel mostra sessões em vez de reais. Para ligar: preencha
  `meta.salario_mensal` em `derivar.py`.
- **"Como votou" no crachá.** A Câmara publica só o placar ("12 X 0"), não o
  voto de cada um. O bloco explica isso em vez de mostrar número.
- **Cargo na Mesa.** Lido de `/Camara/mesa.php`; se a página mudar de formato,
  o crachá fica sem a pílula de cargo e o resto continua.

Nenhum dos três é preenchido por estimativa.

## Endpoints descobertos em 27/12/2026

- `/Vereadores/vereador.php?id=N` — partido, "Quantidade Votos", nome de
  campanha, profissão, foto oficial. É a **única** fonte do site para partido:
  a lista de presença traz só o nome.
- `/Vereadores/pagProjetos.php?ver=N&primA=2025&ultA=2026` — matérias por
  vereador. Caminho alternativo se a busca global continuar falhando.
- `/Vereadores/pagVotacao.php?ver=N&...` — "Como Votou" por vereador. Ainda não
  verificado; se trouxer voto nominal, o bloco vazio do crachá é preenchido.
- `/Camara/mesa.php` — composição da Mesa Diretora.

### Fotos

O crachá aponta `<img src>` para a foto oficial no servidor da própria Câmara.
Nenhuma imagem é copiada para dentro deste repositório. Se a foto não carregar,
o crachá cai para as iniciais do nome, sem buraco no layout.

## A busca de matérias, resolvida em 27/12/2026

Levou três rodadas falhas. O endpoint é:

```
/Docs/materias/index_frame.php
    ?t=<codigo do tipo>   51=indicação, 52=moção, 57=requerimento, 0=projeto de lei…
    &autor=n              n = todos
    &num=                 número da matéria, vazio = todas
    &a=<ano>              0 = todos os anos
    &s=n                  situação; n = todas
    &p=                   texto livre
    &o=d                  ordem; d = mais recente
    &pag=<n>              página, começando em 1
    &numLinhas=<n>        registros por página
```

Três armadilhas, todas já contornadas no `coletor.py`:

1. **Os seletores ficam fora de qualquer `<form>`.** O único `<form>` da página é
   a busca do topo do site. Procurar os campos dentro de um formulário devolve
   lista vazia — foi o primeiro erro.
2. **Faltar `pag` ou `numLinhas` quebra o PHP.** Ele monta o `LIMIT` com valor
   vazio: ora devolve "nenhum registro", ora estoura em erro 500. Foi o que fez
   parecer que os parâmetros estavam errados quando só estavam incompletos.
3. **Os códigos de tipo não são adivinháveis** e já mudaram de leitura entre
   duas inspeções. O coletor lê o mapa do próprio `<select id="t">` a cada
   coleta, em vez de guardar os números.

A paginação é pelo parâmetro `pag`. Não tente seguir o link "próxima": ele
aponta para `/Docs/materias/2`, que devolve 404.

O que a linha de resultado **não** traz: a data da matéria. Por isso `data_br`
fica nulo e a lista não mostra dia. Para ter data seria preciso abrir a página
de tramitação de cada matéria, uma a uma — mais de mil requisições por semana.
Não vale o custo enquanto a data não for pedida.
