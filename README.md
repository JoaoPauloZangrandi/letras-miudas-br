# letras-miudas-br

Ofertas de renda fixa com as letras miúdas, atualizadas todo dia. Para cada oferta (CDB, LCI, LCA,
RDB…), mostra quanto ela rende **de verdade para o seu caso**, em % do CDI líquido, e quais
pegadinhas ela tem: prazo curto (IR maior), teto de valor, "só para conta nova", taxa promocional
que vale por pouco tempo, carência e limite do FGC.

Projeto pessoal, para virar público depois. Restrições: **custo zero** e **nada que exija login**.

## Como funciona
1. **Praticado:** os dados abertos do Open Finance mostram o que cada instituição pagou de fato no
   mês anterior: taxa mínima, máxima e 4 faixas, valor mínimo, faixa de prazo e liquidez.
2. **Anunciado:** as páginas de promoção e os regulamentos, lidos todo dia, dão o teto de valor,
   quem pode aplicar e a validade da oferta.
3. **Motor:** recebe a oferta e o seu perfil e devolve o % do CDI líquido e as pegadinhas.
4. **Página:** ranking e calculadora.

## Roteiro
0. ✅ Teste das fontes (`fontes/teste_fontes.py`)
1. Coletor do Open Finance (renda fixa bancária)
2. Relatório "anunciado × praticado"
3. Motor de taxa efetiva, com testes
4. Letras miúdas do dia (promoções)
5. Página com ranking e calculadora
6. Rodada diária automática

## Resultado do teste de fontes (15/12/2026)

**Fonte principal: dados abertos do Open Finance, 42 de 44 endpoints OK.** O diretório público
(`data.directory.openbankingbrasil.org.br/participants`) lista 104 organizações. Delas saem 44
endpoints distintos da família `opendata-investments_bank-fixed-incomes`.

| Situação | Endpoints |
|---|---|
| OK (42) | BB, Itaú, Bradesco, next, Caixa, Santander, Safra, BTG, XP, Rico, Clear, Ágora, Toro, Nubank, Inter, PicPay, PagBank, Mercado Pago, Neon, Pan, BMG, Digio, BRB, Banrisul, BNB, Sicoob, Sicredi, Unicred, Stone, InfinitePay e outros |
| Falha (2) | Midway: o servidor recusa (HTTP 403). Mercantil: certificado do servidor **vencido** |

Volume declarado (`totalRecords`): 26.824 registros, dos quais XP 9.303, Itaú 1.726, Rico 1.468,
Monte Bravo 1.008, Inter 890, BTG 737 e Sicoob 574. **XP e XP Empresas** declaram o mesmo total, e
**BTG Banking e BTG Investimentos** também: provável conjunto espelhado, a confirmar no Passo 1.

O que cada registro traz: distribuidor, emissor, tipo (CDB/RDB/LCI/LCA), indexador, taxa
mínima e máxima, 4 faixas (mediana e % das operações), valor mínimo, faixa de prazo (`1_360`,
`361_1080`, `1081+`), carência, liquidez e público-alvo. As taxas são do **mês anterior fechado**:
mostram o que foi praticado, não a oferta do dia.

**Fontes candidatas para os próximos passos: 4 de 4 OK.**

| Fonte | Uso | Frescor no teste |
|---|---|---|
| BCB SGS 4389 (CDI) | CDI do motor (Passo 3) | 14/12/2026: 13,65% a.a. |
| Tesouro Transparente (CKAN), CSV de preços e taxas | Tesouro Direto (depois do MVP) | atualizado em 15/12/2026 |
| BCB IF.data, cadastro | universo de instituições e conglomerados (limite do FGC) | trimestre 2026-09 |
| FGC, associadas | cobertura do FGC | a página responde, mas a lista vem por JavaScript (API a descobrir) |

O JSON antigo do site do Tesouro Direto (`treasurybondsinfo.json`) responde **410 (desativado)**.
A fonte é o CSV do Tesouro Transparente.

**Certificados ICP-Brasil:** Bradesco, Caixa, PagBank, Sicoob, Inter e outros usam certificado da
ICP-Brasil. O Windows confia nele; o Python puro não. O pacote `truststore` faz o Python usar o
repositório do sistema. Sem ele o teste cai para 34 de 44. Num servidor Linux, a raiz da
ICP-Brasil precisa estar instalada no sistema.

## Rodar
```
uv run python fontes/teste_fontes.py
```
