# letras-miudas-br

Mapeamento diário dos produtos de investimento oferecidos no Brasil, com as letras miúdas. A meta é
cobrir todas as instituições (bancos, corretoras, securitizadoras, cooperativas…) e todos os
produtos, deixando as lacunas explícitas. Para cada oferta (CDB, LCI, LCA, RDB…), o objetivo final
é mostrar quanto ela rende **de verdade para o seu caso**, em % do CDI líquido, e quais pegadinhas
ela tem: prazo curto (IR maior), teto de valor, "só para conta nova", taxa promocional que vale
por pouco tempo, carência e limite do FGC.

Projeto pessoal, para virar público depois. Restrições: **custo zero** e **nada que exija login**.
**Foco: o mapeamento completo; a interface é secundária.**

## Como funciona
1. **Praticado:** os dados abertos do Open Finance mostram o que cada instituição oferece e
   praticou no mês anterior. Para renda fixa bancária: taxa mínima, máxima e 4 faixas, valor
   mínimo, faixa de prazo e liquidez. Para fundos: o catálogo completo de cada distribuidor.
2. **Anunciado:** as páginas de promoção e os regulamentos, lidos todo dia, dão o teto de valor,
   quem pode aplicar e a validade da oferta.
3. **Motor:** recebe a oferta e o seu perfil e devolve o % do CDI líquido e as pegadinhas.
4. **Página:** ranking e calculadora.

## Roteiro (ordem revista em 15/12/2026: cobertura antes de interface)
0. ✅ Teste das fontes (`fontes/teste_fontes.py`)
1. ✅ Coletor do Open Finance, renda fixa bancária (`coleta/openfinance.py`)
2. ✅ Demais famílias de investimento do Open Finance: fundos (produtos) e tabelas de taxas de
   crédito privado, Tesouro e renda variável
3. Universo de instituições (BCB IF.data, FGC, CVM: corretoras, DTVMs, securitizadoras) e
   cobertura "X de N"
4. Fora do Open Finance: promoções com as letras miúdas e prateleiras públicas (ex.: terceiros
   da XP; CRI/CRA/debêntures pela CVM)
5. Relatório "anunciado × praticado"
6. Motor de taxa efetiva, com testes
7. Página mínima: ranking e calculadora
8. Rodada diária automática

## Cobertura do coletor do Open Finance (15/12/2026)

`uv run python -m coleta.openfinance` coleta as 5 famílias de investimentos dos dados abertos em
cerca de 6 minutos. O bruto do dia fica em `dados/raw/AAAA-MM-DD/<família>/`, e a base é
`dados/letras.duckdb`:

| Família | Tabela | O que vem | Registros únicos* |
|---|---|---|---|
| Renda fixa bancária | `of_rfb` | **produtos**: CDB 12.950, LCA 2.513, LCI 783, RDB 434 | **16.683 produtos, 477 emissores** |
| Fundos | `of_fundos` | **produtos**: cada fundo oferecido por cada distribuidor, com taxas, aplicação mínima, cotização, carência, tributação, gestor e administrador | **18.568 ofertas, 14.335 fundos, 785 gestores** |
| Crédito privado | `of_tarifas` | **só taxas** de custódia e de carregamento por tipo (CRI, CRA, debêntures); os títulos em si não estão no Open Finance | 872 |
| Tesouro Direto | `of_tarifas` | só taxas | 31 |
| Renda variável | `of_tarifas` | só taxas (ações e ETFs) | 48 |

\* Sem espelhos e sem dados de exemplo. Espelho é a mesma organização publicando o mesmo conteúdo
em duas URLs (XP e XP Empresas; BTG Banking e BTG Investimentos). A tabela `of_cobertura` guarda
a situação de cada endpoint em cada família, e as views `of_rfb_unico`, `of_fundos_unico` e
`of_tarifas_unico` já trazem o conjunto filtrado. Cada linha guarda o registro original em
`linha_json`.

**Fundos por categoria ANBIMA** (fundos distintos): multimercado 8.156, renda fixa 3.160, ações
3.003, cambial 35. Os maiores catálogos são BTG (10.409 fundos), Itaú (1.769), Santander (740),
Safra (685) e XP (626).

**Lacunas: o que ainda não está mapeado e por quê**

| Lacuna | Renda fixa bancária | Fundos |
|---|---|---|
| Bradesco e Ágora: o servidor ignora a paginação e sempre devolve a página 1 | faltam 119 + 5 | faltam 434 + 183 |
| Mercantil: certificado do servidor vencido | sem acesso | sem acesso |
| Midway: o servidor recusa (HTTP 403) | sem acesso | — |
| ASA e Guanabara: publicam só os dados fictícios do exemplo da especificação ("Organização A1") | sem dado real | sem dado real |
| Clear e modalmais: declaram 1 fundo e entregam 0 | — | faltam 1 + 1 |

Outras lacunas:
- XP, Rico e os escritórios ligados à XP (Monte Bravo, Azimut, WHG) só publicam o Banco XP como
  emissor de renda fixa. A prateleira de terceiros da XP não está nos dados abertos.
- CRI, CRA, debêntures, Tesouro e ações aparecem só como tabela de taxas. Os produtos virão de
  outras fontes (Passo 4).

**Defeitos de servidor que o coletor contorna:**
- **Total declarado errado:** Nubank e Sisprime entregam mais do que declaram. Por isso o coletor
  pagina até uma página vazia ou repetida, sem confiar no total.
- **Página grande:** a Caixa (fundos) corta a página grande e devolve o pedaço errado (72 de 172),
  e o Inter (fundos) dá erro 500 com página de 500 ou mais. Nos dois casos o coletor refaz com
  página de 25 e registra isso em `obs`.
- **Erro momentâneo:** erro 5xx ganha uma 2ª tentativa no fim da família.

**Observações sobre os dados, para a normalização (Passo 5 em diante):**
- "DI" aparece como sinônimo de CDI (Itaú, Santander, PicPay, BRB).
- O Inter publica máximo = 0 em todas as 888 linhas de renda fixa; para ele valem só as faixas.
- Os pré-fixados (10.614) se concentram em XP, Rico, Monte Bravo e Itaú.
- O % de operações das 4 faixas nem sempre soma 1.
- Uma linha usa "Diário" no lugar do valor padrão "DIARIA".
- O BTG publicou 1 CRI, 1 CRA e 1 debênture na família de renda fixa bancária, que é a errada.

## Resultado do teste de fontes (15/12/2026)

**Open Finance (dados abertos): 135 de 140 endpoints responderam** nas 5 famílias. O diretório
público (`data.directory.openbankingbrasil.org.br/participants`) lista 104 organizações.

| Família | OK |
|---|---|
| Renda fixa bancária | 41/44 |
| Fundos | 29/31 |
| Crédito privado | 20/20 |
| Tesouro | 21/21 |
| Renda variável | 24/24 |

As falhas foram:
- Mercantil (certificado vencido, 2 famílias);
- Midway (HTTP 403);
- Banco do Nordeste (erro 500 momentâneo, 2 famílias; respondeu na coleta).

**Fontes candidatas para os próximos passos: 4 de 4 OK.**

| Fonte | Uso | Frescor no teste |
|---|---|---|
| BCB SGS 4389 (CDI) | CDI do motor | 14/12/2026: 13,65% a.a. |
| Tesouro Transparente (CKAN), CSV de preços e taxas | títulos do Tesouro Direto | atualizado em 15/12/2026 |
| BCB IF.data, cadastro | universo de instituições e conglomerados (limite do FGC) | trimestre 2026-09 |
| FGC, associadas | cobertura do FGC | a página responde, mas a lista vem por JavaScript (API a descobrir) |

O JSON antigo do site do Tesouro Direto (`treasurybondsinfo.json`) responde **410 (desativado)**.
A fonte é o CSV do Tesouro Transparente.

**Certificados ICP-Brasil:** Bradesco, Caixa, PagBank, Sicoob, Inter e outros usam certificado da
ICP-Brasil. O Windows confia nele; o Python puro não. O pacote `truststore` faz o Python usar o
repositório do sistema; sem ele, 8 dos 44 endpoints de renda fixa falham. Num servidor Linux, a
raiz da ICP-Brasil precisa estar instalada no sistema.

## Rodar
```
uv run python fontes/teste_fontes.py                     # testa as fontes
uv run python -m coleta.openfinance                      # coleta do dia, todas as famílias (~6 min)
uv run python -m coleta.openfinance --familias funds     # só algumas famílias
uv run python -m coleta.openfinance --sem-baixar         # recarrega a base do bruto do dia, sem rede
```
