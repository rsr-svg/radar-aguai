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
