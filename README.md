# letras-miudas-br

Mapeamento diário dos produtos de investimento oferecidos no Brasil, com as letras miúdas. A meta é
cobrir todas as instituições (bancos, corretoras, securitizadoras, cooperativas…) e todos os
produtos, deixando as lacunas explícitas. Para cada oferta (CDB, LCI, LCA, RDB…), o objetivo final
é mostrar quanto ela rende **de verdade para o seu caso**, em % do CDI líquido, e quais pegadinhas
ela tem: prazo curto (IR maior), teto de valor, "só para conta nova", taxa promocional que vale
por pouco tempo, carência e limite do FGC.

Projeto pessoal, para virar público depois. Restrição: **custo zero**. Desde 16/12/2026 o login é
permitido, com regras: só nas contas do próprio usuário, com o login feito por ele, sem contornar
CAPTCHA ou 2FA e só para ler a prateleira, sem nenhuma operação (ver `CLAUDE.md`). As fontes
públicas vêm antes. **Foco: o mapeamento completo; a interface é secundária.**

**Foco atual (desde 17/12/2026): só CDB e só Open Finance.** A camada com login está pausada.
O produto em construção é o **simulador de migração**: quem tem, por exemplo, R$ 100 mil num CDB a
100% do CDI vê quanto ganharia a mais, já descontado o IR, migrando para os CDBs que pagam mais,
até o limite do FGC por conglomerado. A ideia de negócio é cobrar uma parte desse ganho extra.
Fundos, LCI/LCA, crédito privado e Tesouro ficam para depois; o que o Passo 2 coletou continua na
base. Desde 18/12/2026, as taxas a partir de 110% do CDI são conferidas todo dia nas páginas
públicas das ofertas (ver "Conferência das taxas altas", abaixo).

## Como funciona
1. **Praticado:** os dados abertos do Open Finance mostram o que cada instituição oferece e
   praticou no mês anterior. Para renda fixa bancária: taxa mínima, máxima e 4 faixas, valor
   mínimo, faixa de prazo e liquidez. Para fundos: o catálogo completo de cada distribuidor.
2. **Anunciado:** as páginas de promoção e os regulamentos, lidos todo dia, dão o teto de valor,
   quem pode aplicar e a validade da oferta.
3. **Motor:** recebe a oferta e o seu perfil e devolve o % do CDI líquido e as pegadinhas.
4. **Página:** ranking e calculadora.

## Roteiro (revisto em 16/12/2026: cobertura antes de interface, só CDB)
0. ✅ Teste das fontes (`fontes/teste_fontes.py`)
1. ✅ Coletor do Open Finance, renda fixa bancária (`coleta/openfinance.py`)
2. ✅ Demais famílias de investimento do Open Finance: fundos (produtos) e tabelas de taxas de
   crédito privado, Tesouro e renda variável. Coletadas, mas fora do foco atual
3. ✅ Universo dos emissores de CDB e cobertura "X de N" (`coleta/bcb.py`,
   `relatorios/cobertura_cdb.py`)
4. Fechar as lacunas do CDB fora do Open Finance. Feito: fontes públicas varridas, as 68 lacunas
   classificadas com evidência (`cobertura/lacunas_cdb.csv`) e o coletor das prateleiras
   públicas (`coleta/prateleiras.py`). **Pausado em 17/12/2026** (o foco passou a ser só o Open
   Finance); falta a camada com login, nas contas do usuário
5. ✅ Painel do CDB no Open Finance (17/12/2026): simulador de migração, ranking com o praticado
   (mínima, típica e máxima) e cobertura. Motor com testes (`painel/motor.js`, `tests/`), regras
   conferidas na fonte (`motor/parametros.py`) e CDI do BCB (`coleta/cdi.py`)
6. ✅ Rodada diária automática (17/12/2026): `atualizar.py` (Open Finance + cadastro do BCB e
   IF.data + CDI + páginas de oferta, desde 18/12 + painel) na
   tarefa `letras-miudas-atualizar` do Windows, às 8h (`configurar_tarefa.ps1`)
7. Pré e IPCA+ no simulador, comparados pela curva de juros (hoje só entram no ranking)
8. Letras miúdas das promoções (teto, "só conta nova") ao lado do praticado. ✅ Desde 18/12/2026,
   para as taxas a partir de 110% do CDI vendidas no canal do próprio grupo: páginas públicas
   lidas todo dia (`fontes/promocoes.csv`). Falta a prateleira de terceiros (42 pares, só com
   login)

Depois de 100% dos CDBs: os outros produtos.

## Painel do CDB no Open Finance (17/12/2026)

`uv run python -m relatorios.painel` grava `dados/painel.html`: uma página só, com os dados
embutidos, que abre no navegador sem servidor. Ela tem três abas.

- **Simulador de migração.** Entram o CDB atual do cliente (saldo bruto, valor aplicado, há
  quantos dias, % do CDI, se tem liquidez) e o prazo em que o dinheiro vai ficar aplicado. Saem:
  - o valor líquido no fim ficando e migrando, e o ganho extra;
  - a nossa taxa (uma % do ganho extra, ajustável) e quanto fica com o cliente;
  - o plano: um CDB por conglomerado, onde comprar cada um, e quanto aplicar em cada, de modo que
    principal + rendimento bruto não passem do limite do FGC no fim do prazo;
  - a curva do ganho extra por prazo, que mostra a partir de quando compensa migrar.

  Migrar paga hoje o IR do que o CDB atual já rendeu, e a contagem do IR recomeça no CDB novo.
  Por isso a migração pode não compensar em prazo curto. Cada opção tem o botão "Descartar"
  (para promoção com teto ou só para conta nova), e o plano é refeito sem ela.
- **Ranking.** Todos os CDBs do Open Finance, com filtros, a faixa praticada (mínima, típica e
  máxima) e o líquido em N dias para cada R$ 10 mil.
- **Cobertura e regras.** Os endpoints, a prateleira de cada distribuidor, os emissores fora do
  simulador, as regras e o método.

**Números da coleta de 16/12/2026 (praticado em 11/2026; CDI de 13,65% ao ano em 16/12/2026):**

| | Registros | Combinações* | Emissores |
|---|---|---|---|
| CDB no Open Finance | 12.964 (9.453 para pessoa física) | 8.015 | 113 identificados |
| No simulador | 1.672 | 1.049 | 105 |

\* Linhas iguais em tudo menos o distribuidor viram uma só. A XP, por exemplo, repete o Banco XP
em Rico, Monte Bravo, Azimut, WHG e Clear.

Entram no simulador os CDBs que atendem a todas estas condições:
- são para pessoa física;
- pagam % do CDI (o "DI" de alguns bancos conta como CDI);
- o emissor está em funcionamento no cadastro do BCB;
- a taxa típica vem das operações do mês e fica entre 50% e 300% do CDI;
- o dado publicado não tem problema (desde 17/12; ver "Detalhes de cada CDB", abaixo).

Ficam de fora:
- **Sem taxa nenhuma:** 864 registros. O Inter publica todos os 842 CDBs dele com as taxas zeradas.
- **Emissor que não dá para usar:** 92 registros, todos listados na aba de cobertura.
  - 40 de bancos em liquidação extrajudicial (Pleno, Simpala, Will e Master), 39 deles no Itaú.
  - 25 com o CNPJ de quem não é banco ou financeira em funcionamento: instituição de pagamento,
    distribuidora, cooperativa. O Nubank, por exemplo, informa a Nu Pagamentos.
  - 27 com um CNPJ que não está no cadastro do BCB, 25 deles no Itaú, com nomes abreviados
    ("CARREFOU", "PAGMENOS", "MERCADO LIVRE CFI").
- **Sem operação no mês:** linhas que só trazem mínima e máxima. A Neon, por exemplo, publicou
  207% do CDI sem nenhuma operação nas faixas em 11/2026.
- **Prefixados e IPCA+:** aparecem no ranking, mas compará-los exige a curva de juros.

**Exemplos (prazo de 365 dias, taxa típica):**
- **R$ 100 mil:** aplicados há 400 dias a 100% do CDI, dos quais R$ 10 mil são rendimento.
  - Ficando, o cliente tem R$ 110.102,50 no fim.
  - Migrando para o CDB da Neon Financeira a 121% do CDI (vendido no Itaú, vencimento entre 361
    e 1080 dias), tem R$ 111.822,25.
  - O ganho extra é de R$ 1.719,75; com taxa de 20%, ficam R$ 343,95 para nós.
- **R$ 1,2 milhão:** o plano usa 6 CDBs de 6 conglomerados (Neon, Banco XP, C6, Facta, RPW e
  Paulista), e o ganho extra é de R$ 18.264,98.

**Limites (o painel mostra cada um):**
- **Praticado, não oferta de hoje:** as taxas são as praticadas no mês anterior, e o Open Finance
  não traz teto de valor, "só para novos clientes" nem validade. As maiores taxas de prazo curto
  (XP/Rico a 200% do CDI, Stone a 160%) têm cara de promoção: é preciso conferir na prateleira e
  descartar se for o caso. Desde 18/12, o painel faz essa conferência nas páginas públicas (seção
  seguinte).
- **Prazo em faixas:** o vencimento vem só como "até 360", "361 a 1080" ou "mais de 1080" dias.
  Um CDB sem liquidez diária entra quando o prazo escolhido cai na faixa do vencimento, e a conta
  supõe que ele vence no fim do prazo.
- **Premissas da conta:**
  - o CDI fica constante;
  - os dias úteis são estimados por dias corridos × 252/365;
  - o IOF não é calculado (o painel avisa quando o resgate cai antes do 30º dia).
- **Regras:** IR, IOF e FGC estão em `motor/parametros.py`, cada uma com a fonte oficial e a data
  em que foi conferida.

**Detalhes de cada CDB (coleta de 17/12/2026, praticado em 11/2026):**
- **Botão "Detalhes" no ranking:** mostra tudo o que o Open Finance publica da linha:
  - mínima, típica e máxima, e as 4 faixas com a % das operações de cada uma;
  - a informação adicional do indexador;
  - vencimento, carência, resgate, aplicação mínima e público;
  - o link do distribuidor (só 14 dos 36 distribuidores publicam um).
- **Saúde do emissor** (`coleta.bcb`, IF.data de 09/2026):
  - do emissor: tipo de instituição, segmento prudencial (S1 a S5) e depósito a prazo captado;
  - do conglomerado prudencial, o mesmo do limite do FGC: Índice de Basileia, ativo total,
    patrimônio líquido e captações (relatório Resumo).
  Cobre os 101 conglomerados do painel. Basileia e ativo aparecem também embaixo do emissor, no
  ranking e no plano. É o dado contábil do trimestre, não uma nota de risco.
- **Indexador reclassificado:** 22 registros vêm como "OUTROS", mas a informação adicional diz
  prefixado e as taxas ficam entre 9,4% e 15,2% ao ano (Safra 14 com "PRE", Caixa 8 com
  "Prefixado"). Viram prefixado, e o detalhe mostra o que foi publicado. Os 16 "PREFIXED" do Itaú
  (todos PJ, com taxas de 99% a 103%, cara de % do CDI) continuam "OUTROS".
- **Alertas do dado publicado:** 1.170 dos 12.958 registros. Cada alerta aparece na linha, que
  vai para depois das demais no ranking e fica fora do simulador. São eles:
  - **Todas as taxas zeradas:** 861 (Inter 840, Itaú 17, Santander 4).
  - **Mínima e máxima zeradas com 100% numa faixa só:** 135 no BTG Banking. Destes, 105 são IPCA,
    o que daria IPCA + 100% ao ano.
  - **Taxa típica fora da escala do indexador:**
    - IPCA ou prefixado acima de 50% ao ano: os 105 do BTG, 19 do Itaú e 1 do BV;
    - % do CDI fora de 50% a 300%: 88. Abaixo de 50% estão Neon 34, Itaú 28, Stone 10 e outros;
      acima de 300%, XP e Rico com 9.
  - **% das operações que não fecha 100%:** 41 (XP e Rico 26, Azimut 6, Monte Bravo 5, Itaú 4).
  - **% das operações em outra escala:** 3, que somam 4 ou 100 em vez de 1 (InfinitePay 2,
    Sicoob 1). O painel normaliza para mostrar.
  - **Mínima maior que a máxima:** 3 (Mercantil, Bradesco e Itaú).
  - **Faixa fora da mínima e da máxima da própria linha:** 22 (Caixa 20, Itaú 1, Sisprime 1). A
    Caixa reparte o produto em linhas com mínima e máxima próprias (93,5% a 95,1% do CDI, 95,1% a
    96,8%...) e repete nelas as mesmas 4 faixas, então a típica tirada das faixas não é a da linha.
- **No simulador:** 1.616 registros (1.035 combinações) de 105 emissores. Os 54 que saíram por
  alerta tinham taxa típica de no máximo 106% do CDI, então os planos dos exemplos não mudam.

É uma simulação informativa, não uma recomendação de investimento.

## Conferência das taxas altas nas páginas públicas (18/12/2026)

O Open Finance não diz se uma taxa alta é promoção, prêmio de indicação ou oferta só para conta
nova. Para as taxas a partir de 110% do CDI, o painel mostra o que a página pública da oferta
anuncia hoje.

**O universo (coleta de 18/12/2026, praticado em 11/2026):** no simulador, 192 combinações (245
registros) têm taxa típica a partir de 110% do CDI. São 53 pares conglomerado do emissor ×
distribuidor, de 46 conglomerados em 13 distribuidores:
- **11 no canal do próprio grupo** (o distribuidor é do conglomerado do emissor): costumam ter
  página pública da oferta;
- **42 em prateleira de terceiros:** 40 no Itaú e no BTG Banking, mais o Banco Original no PicPay
  e a Neon no Mercado Pago. A oferta e as condições só aparecem no app, com login, e não foram
  lidas.

O grupo do distribuidor vem do CNPJ do participante no diretório do Open Finance, ligado ao
conglomerado do IF.data. O PagBank publica um CNPJ malformado (00856170100010) e conta como canal
próprio porque só vende CDB de um conglomerado (BancoSeguro).

**Situação de cada par** (`relatorios/painel.py`, `conferencia`):
- **taxa confirmada:** uma página pública do distribuidor (ou o site do emissor), lida nos
  últimos 7 dias, anuncia CDB em % do CDI do mesmo conglomerado a pelo menos a maior taxa típica
  do par, com tolerância de 0,5 ponto por arredondamento;
- **a página anuncia taxa menor:** a página mostra CDB do emissor, mas abaixo do praticado;
- **não conferida:** canal próprio sem página pública da oferta, ou página lida sem CDB do emissor;
- **prateleira de terceiros:** ver acima.

No plano e no ranking, cada linha é comparada também pelo prazo: o anúncio de 120% do CDI por 180
dias não confirma a linha do Banco XP que vence em mais de 1080 dias.

**Resultado em 18/12/2026, nos 11 pares do canal próprio:**

| Par (típica em 11/2026) | O que a página anuncia | Situação |
|---|---|---|
| Stone SCFI na Stone e Ton (160%) | Big Rendimento: 160% do CDI por 3 meses, até R$ 10 mil, só para quem tem Conta Stone; acima do limite, 100%; depois dos 3 meses, o CDB de melhor taxa disponível | confirmada |
| BancoSeguro no PagBank (130%) | 130% do CDI (carência de 1 dia, mínimo de R$ 500) para novos clientes ou quem não investe há mais de 6 meses, até R$ 2 milhões; o PagBank pode antecipar o vencimento | confirmada |
| Banco XP na Rico (200%) | 120% do CDI, de R$ 1 mil a R$ 50 mil por CPF, 180 dias, só para quem abriu conta no mês ou é cliente inativo e não investiu nesse CDB pela XP, Clear ou Modal | taxa menor |
| Banco XP na XP (150%) | 120% do CDI para novos clientes, de R$ 1 mil a R$ 50 mil, 180 dias | taxa menor |
| Safra no Banco Safra (143,5%) | 110% do CDI para novos clientes; o regulamento exige aporte de R$ 300 mil numa aplicação só, carência e vencimento de 12 meses e contratação pelo gerente, até 31/12/2026 | taxa menor |
| BMG no Banco Bmg (114%) | site do emissor, lido em 16/12: 107% do CDI (CDB Super Poup, na simulação da página) | taxa menor |
| Mercado Crédito no Mercado Pago (140%) | Cofrinhos até 140% do CDI, mas a página não diz que é CDB (ver abaixo) | não conferida |
| Banco XP na Monte Bravo (150%), na Azimut (115%) e na Clear (112%); PicPay Bank no PicPay (116%) | sem página pública da oferta | não conferida |

- **XP e Rico, 150% e 400% do CDI no Open Finance:** a explicação provável é o prêmio do programa
  de indicação. Os regulamentos achados no site da XP são de 2025 (XP de 29/08 a 30/09/2025, Rico
  de 01 a 31/10/2025): para quem indica, uma vez só, CDB Banco XP de 400% do CDI por 30 dias (de
  R$ 100 a R$ 3 mil) e de 150% por 60 dias (de R$ 20 mil a R$ 60 mil na XP, de R$ 10 mil na Rico).
  Não achei regulamento de 2026.
- **Mercado Pago:** a página dos Cofrinhos anuncia até 140% do CDI, mas 140% só até R$ 10 mil; o
  Cofrinho Mercado Livre paga 140% até R$ 2 mil, até 31/12, com rendimento só para compras no
  Mercado Livre; 120% com o Meli+; 115% trazendo R$ 1.000 por mês. A página não diz que o Cofrinho
  é CDB, e o Open Finance publica o 140% com resgate só no vencimento (o Cofrinho tem resgate a
  qualquer momento): a página não confere a linha.
- **BMG:** a página do BMG recusou leituras repetidas em 16/12 (HTTP 403) e os termos de uso dela
  não foram lidos; por isso ela não está na lista diária. A leitura de 16/12 vale até 23/12.
- **Safra:** a mesma página era vitrine (`site_58160789`) e agora é fonte de promoções; o painel
  usa a leitura mais nova de cada página.

**As páginas** (`fontes/promocoes.csv`): lista conferida à mão, com o robots.txt e os termos de
uso lidos em 18/12/2026, e uma nota com o que foi conferido à mão (o painel mostra a nota no
detalhe da linha). `coleta.prateleiras --promocoes` lê cada página uma vez por dia, na rodada
diária. Termos de uso:
- **XP, Rico e Stone:** não achei termos de uso gerais dos sites. O PDF de regras da Rico recusa
  leitor automático (HTTP 403), e isso não foi contornado. Os termos do conteúdo da XP vedam
  reproduzir para terceiros sem autorização.
- **PagBank** (Regras de Uso, 1.5, n) e **Safra** (Termos de Uso): vedam copiar ou reproduzir
  conteúdo do site.
- **Mercado Pago** (Termos e Condições de Uso): nada sobre leitura automática ou cópia.

Em todos os casos o projeto só lê. O bruto fica fora do git (`dados/`), e o painel mostra os dados
da oferta (taxa, prazo, valores, condições) com o link. O trecho da página aparece só ao passar o
mouse, como prova; antes de publicar o painel, isso precisa ser revisto.

**Leitor** (`coleta/prateleiras.py`, fontes `promo_<distribuidor>`): é o leitor genérico das
vitrines, com ajustes para página de campanha:
- trecho maior em volta da taxa;
- o mesmo bloco repetido na página vira uma oferta só;
- a manchete antes da taxa ("EXCLUSIVO PARA NOVOS CLIENTES CDB 120% do CDI") conta como condição;
- "de R$ 1 mil a R$ 50 mil" vira mínimo e teto, e "prazo de 180 dias" vira prazo;
- "160% do CDI por 3 meses" é o período da taxa, não o prazo do CDB;
- "novos investidores" e "não investem há mais de 6 meses" contam como "só para novos clientes".

O leitor pega a taxa perto da palavra CDB. Na tabela do PagBank, pega só 4 das 9 linhas (130%,
105%, 104% e 103%), sem carência nem mínimo. Para a conferência basta a de 130%; um leitor próprio
da tabela fica para depois.

**Verificação (18/12/2026):**
- `fontes/teste_fontes.py`, candidata nova "Páginas de oferta": 5 de 6 páginas com taxa de CDB. A
  do Mercado Pago não mostra CDB, como esperado (`minimo` 0 na lista).
- `auditoria/audita_ofertas.py` agora confere cada oferta só com o HTML da página (o bruto guarda
  também a nota escrita à mão, que não pode servir de prova), incluindo mínimo, teto e condições:
  56 de 56 (47 de 16/12 e 9 de 18/12).
- `auditoria/audita_painel.py` refaz os 53 pares por outro caminho (SQL direto na base): 0
  diferenças.
- pytest: 23 testes (7 novos, da regra de conferência e do leitor).

## Universo dos CDBs (16/12/2026)

**Quem pode emitir CDB:** a Resolução CMN nº 5.005/2022, art. 1º, § 1º, autoriza bancos
múltiplos, comerciais, de investimento e de desenvolvimento, caixas econômicas e financeiras
(SCFI). As cooperativas captam a prazo só por RDB (art. 2º) e ficam fora. O texto foi conferido
na API de normativos do BCB.

**Fontes:**
- lista de instituições em funcionamento do BCB, atualizada todo dia;
- IF.data do trimestre 2026-09, com o saldo de depósito a prazo de cada instituição. O saldo
  soma CDB e RDB, porque o IF.data não separa os dois.

| | Instituições |
|---|---|
| Podem emitir CDB e estão em funcionamento | 249 |
| Captam depósito a prazo ou têm CDB no Open Finance (N) | 181 |
| **Com CDB no Open Finance (X)** | **113 de 181 (62%), com 95,8% do saldo de depósito a prazo** |

**Atenção ao que "com CDB no Open Finance" quer dizer.** Basta um CDB do emissor em alguma
prateleira do Open Finance. Isso não garante que todos os CDBs dele estejam mapeados. As ofertas
do app do próprio emissor só aparecem quando o conglomerado dele publica renda fixa:

| Canal próprio do emissor | Emissores em N | Com CDB em alguma prateleira |
|---|---|---|
| publica renda fixa no Open Finance | 42 | 33 |
| participa do Open Finance, sem publicar renda fixa (ex.: C6, Agibank, Sofisa, Banestes) | 24 | 14 |
| fora do Open Finance (ex.: Daycoval, Original, J.P. Morgan) | 115 | 66 |

**Para chegar a 100%, faltam fontes fora do Open Finance para o canal próprio de 139 emissores**
(24 + 115). É o trabalho do Passo 4.

**Por tipo de instituição:**

| Tipo (CMN 5.005) | Com CDB no OF | Saldo coberto |
|---|---|---|
| I banco múltiplo | 67 de 106 | 95,3% |
| II banco comercial | 5 de 10 | 73,4% |
| III banco de investimento | 4 de 7 | 89,5% |
| IV banco de desenvolvimento | 1 de 3 | 68,3% |
| V caixa econômica | 1 de 1 | 100% |
| VI financeira (SCFI) | 35 de 54 | 98,9% |

**Por segmento prudencial:**

| Segmento | Com CDB no OF | Saldo coberto |
|---|---|---|
| S1 | 9 de 15 | 99,6% |
| S2 | 12 de 14 | 97,4% |
| S3 | 32 de 56 | 75,2% |
| S4 | 55 de 86 | 82,2% |
| S5 | 5 de 10 | 64,3% |

**As 68 sem CDB no Open Finance** somam R$ 166,5 bi de depósito a prazo:

| Motivo | Emissores | R$ bi | Exemplos |
|---|---|---|---|
| fora do Open Finance | 45 | 95,4 | J.P. Morgan, Bank of America, Inbursa, BNP Paribas, HSBC, bancos de montadora (Scania, Mercedes-Benz, Toyota) |
| o conglomerado participa do OF, mas não publica renda fixa | 10 | 44,7 | Banestes, Banpará, Banese, Banco da Amazônia |
| aparece só com LCA/LCI | 7 | 16,7 | Banco Cooperativo Sicredi, Banco Sicoob, BRDE |
| o conglomerado publica renda fixa, mas sem CDB deste emissor | 6 | 9,7 | Banco Nacional, BESA e Sistema (BTG); Mercantil de Investimentos (o endpoint do Mercantil falha) |

A maior parte do saldo "fora do Open Finance" está em bancos estrangeiros de atacado e em bancos
de montadora. O Passo 4 conferiu um a um (seção seguinte): 11 declaram no próprio site que não
atendem pessoa física.

**CNPJ do emissor errado na fonte.** 10.109 linhas de CDB trazem um CNPJ de emissor que não é de
uma instituição que pode emitir CDB:
- **XP:** XP, Rico, Clear e os escritórios da XP publicam o CNPJ da XP Corretora no lugar do
  Banco XP (9.982 linhas).
- **Inter:** em 14 linhas publica o CNPJ da Inter DTVM no lugar do emissor (Digimais e Neon).
- **Nubank:** publica o CNPJ da Nu Pagamentos em todos os produtos (9 CDBs) e não informa o
  emissor real.

Para essas linhas, o relatório procura o emissor pelo nome. A correção só é aceita quando o nome
aponta para uma única instituição. Foram resolvidas 10.017 linhas, e 92 ficaram sem solução.

Dois casos chamam atenção:
- **CDB de instituição em liquidação extrajudicial** ainda aparece nos dados do Itaú e, em um
  caso, da Santander Corretora. São 40 linhas de 5 instituições: Banco Master, Banco Master de
  Investimento, Banco Pleno (ex-Voiter/Indusval), Will Financeira e Simpala. Todas têm a situação
  "LE" no cadastro do IF.data.
- **Banco Modal** aparece como emissor, mas tem situação "I" no IF.data e está fora da lista de
  instituições em funcionamento.

**Arquivos:**
- `cobertura/cdb_emissores.csv`: uma linha por instituição do universo, com situação, motivo,
  distribuidores e canal próprio;
- `cobertura/cdb_cnpj_nao_reconhecidos.csv`: cada CNPJ declarado fora do universo e como foi
  resolvido.

## Lacunas do CDB fora do Open Finance (Passo 4, 16/12/2026)

**Não existe base oficial aberta com todos os CDBs** (conferido nas normas em 16/12/2026):
- todo CDB é registrado, com todas as condições, numa registradora autorizada pelo BCB, como a B3
  (Resolução CMN nº 4.593/2017, art. 3º). Mas esse registro não é público: a B3 divulga só totais
  por tipo de instrumento;
- o CDB não é valor mobiliário (Lei nº 6.385/1976, art. 2º, § 1º, II), então a CVM não registra
  a oferta e não tem dado de CDB;
- o BCB publica o saldo de depósito a prazo de cada instituição (IF.data, trimestral) e uma taxa
  média mensal do mercado inteiro, não a taxa por emissor;
- o único canal regulatório aberto com a oferta por emissor é o Open Finance, que este projeto já
  coleta. Ele é obrigatório só para os segmentos S1 e S2 (Resolução Conjunta nº 1/2020) e traz o
  praticado do mês anterior.

Além disso, o registro guarda o CDB já vendido. **A oferta do dia só existe onde o CDB é vendido:**
no app do emissor e na prateleira de cada distribuidor, cada um com a sua taxa para o mesmo
emissor. Essas são as fontes primárias da oferta.

**Onde mais procurar CDB por emissor, sem login.** Fontes públicas checadas:
- **B3:** os arquivos públicos de estoque e de registro trazem o CDB só agregado por tipo de
  instrumento, sem emissor. O cadastro de instrumentos, com um registro por título, emissor e
  taxa, cobre LF, CRA, CRI, debênture e COE, mas não CDB.
- **Agregadores** (Yubb, Meelion, TradeMap, AUVP Analítica e afins): **não são fonte, por
  princípio.** O projeto só usa dado de primeira mão (emissor, distribuidor e regulador), para não
  depender de terceiros. Os termos de uso de Yubb e Meelion, aliás, proíbem a coleta.
- **Prateleiras das corretoras:** quase todas exigem login. Genial, Rico, C6 e Paraná Banco têm
  páginas de marketing sem lista de ofertas. A Órama redireciona para o BTG e a Toro, para a
  Santander Corretora. Os endereços de renda fixa de Guide, XP, Ágora e Agibank deram 404. A
  exceção é a **Nova Futura**: a página de renda fixa mostra 10 ofertas em destaque sem login, e a
  lista completa (mais de 200 produtos) fica no portal. É a primeira fonte de
  `coleta/prateleiras.py`, com emissor, taxa, vencimento (mês e ano), aplicação mínima e FGC.
- **Vitrines dos emissores:** `fontes/varre_sites_emissores.py` lê o site de cada emissor de N
  (a página inicial e até 4 páginas de CDB, renda fixa ou investimentos), respeitando o
  robots.txt, e classifica o que achou (`fontes/sites_emissores.csv`). As páginas que mostram
  taxa de CDB foram conferidas à mão e entraram em `fontes/vitrines_emissores.csv`: são 10 (DM,
  Neon, Guanabara, Caruana, Digio, Mérito, BMG, BV, Bari e Safra), coletadas por
  `coleta/prateleiras.py`. Elas já mostram letras miúdas que o Open Finance não tem, por exemplo:
  - DM: 120% do CDI, mas por 181 dias (IR de 20%) e com teto de R$ 10 mil;
  - Neon: 150% do CDI em 2 meses, só para novos clientes;
  - BV: 110% do CDI só nos primeiros 6 meses;
  - Safra: 110% do CDI, só para novos clientes (com regulamento próprio).

  PicPay e Mercado Pago anunciam "cofrinhos" que rendem até 121% e 140% do CDI, mas as páginas
  não dizem que o produto é CDB; ficaram de fora até haver essa evidência.

  O leitor das vitrines é genérico: fica a taxa cujo produto mais próximo no texto é o CDB, e o
  prazo, o mínimo, o teto e as condições só são lidos quando estão colados na taxa. O trecho
  original vai junto (`linha_json`) para conferir. Taxa de texto didático ("por exemplo",
  "um CDB que paga 100% do CDI") e o próprio CDI ("CDI de 13,65% ao ano") ficam de fora. Os sites
  dos grandes bancos e das corretoras não mostram taxa sem login, nem abertos no navegador
  (conferidos no Chrome: Inter, que só tem um simulador com 100% do CDI, Sofisa Direto, Midway e
  Tricury).
- **Bloqueio por excesso de acesso:** BV, Guanabara e BMG passaram a responder HTTP 403 depois de
  várias leituras no mesmo dia (duas varreduras, a coleta e o teste). Não foi contornado. A
  coleta normal é uma por dia.
- **Open Finance com falha:** a Midway bloqueia no firewall (HTTP 403), sem contorno. O Mercantil,
  com o certificado do servidor vencido desde 12/12/2026, voltou a responder em 16/12.

**Classificação das lacunas.** `cobertura/lacunas_cdb.csv` é mantido à mão. Para cada emissor sem
CDB no Open Finance, traz a classe, a URL da evidência, o que a página mostra e a data. O relatório
de cobertura lê o arquivo e avisa quando uma classificação vence (o emissor passou a aparecer).

Das 68 sem CDB no Open Finance, 3 já têm oferta do dia coletada: Valor SCFI (Nova Futura),
Digio e Mérito (vitrines próprias). O Digio estava como indício de não vender CDB ao varejo, e o
site dele mostra o contrário. As outras 65 (situação em 16/12/2026, com o Open Finance do dia):

| Classe | Emissores | R$ bi | O que quer dizer | Exemplos |
|---|---|---|---|---|
| `sem_oferta_varejo` | 11 | 55,4 | o próprio site declara que não atende pessoa física | J.P. Morgan, Bank of America, HSBC, Deutsche, Scotiabank, Morgan Stanley |
| `grupo_sem_cdb_no_varejo` | 5 | 9,7 | indício: o grupo publica a prateleira completa no OF, sem CDB deste emissor | Banco Nacional, BESA, Sistema e Pan Financeira (BTG); Mercantil de Investimentos |
| `so_lca_lci_no_varejo` | 7 | 16,7 | indício: no varejo aparece só com LCA/LCI | Sicredi, Sicoob, BRDE, John Deere |
| `varejo_canal_proprio` | 7 | 37,8 | vende CDB à pessoa física no canal próprio, sem taxa pública | Banestes, Banpará, Banese, Santinvest, HS Financeira |
| `indeterminado` | 35 | 46,8 | ainda sem evidência (site fora do ar, certificado inválido, sem produto de investimento à vista) | Inbursa, BNP Paribas, Banco da Amazônia, MUFG, bancos de montadora |

**Resultado:**

| | Emissores | Saldo de depósito a prazo |
|---|---|---|
| N: captam depósito a prazo | 181 | R$ 3.961,1 bi |
| Mapeados: CDB no Open Finance (113) ou numa oferta do dia coletada (3) | 116 de 181 (64%) | 95,8% |
| N de varejo: N sem as 23 que declaram, ou têm indício, que não vendem CDB à pessoa física | 158 | R$ 3.879,3 bi |
| **Mapeados no varejo** | **116 de 158 (73%)** | **97,8%** |

Ofertas do dia coletadas em 16/12/2026: 47, de 18 emissores (10 da Nova Futura e 37 das 10
vitrines; Caruana e Guanabara aparecem nas duas).

"Mapeado" ainda quer dizer só que há pelo menos um CDB visível do emissor. A oferta do dia
completa de cada distribuidor está nas prateleiras das corretoras, e quase todas exigem login.

**O que falta para 100%:**
- as prateleiras completas das corretoras e dos bancos, na camada com login. Criar conta exige
  CPF, senha, código e selfie, então quem abre as contas é o usuário; o Open Finance indica as
  prateleiras com mais emissores: Itaú (126 CNPJs de emissor), BTG (53), Inter (23) e Ágora (13);
- os 7 emissores que vendem CDB só no canal próprio, sem taxa pública: exigem conta no banco;
- os 35 indeterminados: as prateleiras com login mostram emissores de terceiros e devem resolver
  parte deles;
- os sites que só mostram conteúdo com JavaScript (ver `fontes/sites_emissores.csv`): abrir no
  navegador e ver se há taxa pública.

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
| Bradesco e Ágora: o servidor ignora a paginação e sempre devolve a página 1. Em 17/12, a página 2 (o próprio links.next), a última página, o pedido sem cache e os parâmetros em outra ordem devolveram os mesmos 25 registros | faltam 119 + 5 | faltam 434 + 183 |
| Mercantil: certificado do servidor vencido em 15/12 | resolvido: responde desde 16/12 (4 de 4) | sem acesso em 15/12 (não testado de novo) |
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
- O Inter publica máximo = 0 em todas as 888 linhas de renda fixa. Nos CDBs (842 linhas em
  16/12/2026), também a mínima e as 4 faixas vêm zeradas: não há taxa do Inter no Open Finance.
- Os pré-fixados (10.614) se concentram em XP, Rico, Monte Bravo e Itaú.
- O % de operações das 4 faixas nem sempre soma 1.
- Uma linha usa "Diário" no lugar do valor padrão "DIARIA".
- O BTG publicou 1 CRI, 1 CRA e 1 debênture na família de renda fixa bancária, que é a errada
  (nas duas marcas, BTG Banking e BTG Investimentos). Não são CDB e não entram no painel.
- **Registros repetidos:** vários endpoints repetem registros idênticos na mesma resposta (em
  17/12/2026: Banco XP 3.029, Rico 348, Inter 273, BTG 186, Monte Bravo 185, os espelhos de XP e
  BTG com o mesmo número, e mais 6 com até 22). A repetição é da fonte: volta igual com outro tamanho de página. A base guarda tudo, a
  contagem de registros do painel inclui as repetições e as combinações não.
- **Inter:** o total muda ao longo do dia (888 em 15/12, 897 em 16/12, 911 às 14h de 17/12 e 884
  numa releitura mais tarde no mesmo dia), e a paginação de 25 dele não é estável (duas leituras
  seguidas trazem conjuntos diferentes). Com página de 1.000 vem tudo de uma vez, e é o que o
  coletor usa. Como todas as taxas do Inter vêm zeradas, isso não muda o simulador.

## Auditoria da base (17/12/2026)

Os scripts de `auditoria/` refazem cada tabela por um caminho independente do código do projeto
e comparam o resultado com a base: qualquer diferença aparece como problema. Em 17/12/2026,
**nenhuma divergência**.

| Script | O que confere | Resultado em 17/12/2026 |
|---|---|---|
| `audita_bruto.py` | bruto do Open Finance → `of_rfb`, coluna a coluna, em todos os dias; `of_cobertura`, espelhos e `of_rfb_unico` | 26.725, 26.738 e 26.749 registros (15, 16 e 17/12), 0 diferenças |
| `audita_api.py` (rede, ~5 min) | baixa de novo os 44 endpoints de renda fixa bancária, com página de 100, e compara com o bruto do dia | 43 de 44 iguais, inclusive nas repetições; o Inter mudou no meio do dia (acima) |
| `audita_emissores.py` | CNPJ e nome de cada emissor contra o cadastro do BCB, correções pelo nome e grupo do FGC | as 7 correções pelo nome conferem; 113 de 113 emissores no conglomerado prudencial próprio |
| `audita_bcb.py` (rede) | tabelas do BCB e do IF.data contra o bruto e contra a API; unidades (reais; Basileia em fração) | 0 diferenças |
| `audita_cdi.py` (rede) | CDI contra o bruto, a API (SGS 4389), a série diária (SGS 12) e a meta Selic (SGS 432) | 13,65% em 16/12, 0 diferenças |
| `audita_painel.py` | refaz do zero o catálogo do painel e compara com os dados embutidos em `dados/painel.html` | 8.039 de 8.039 linhas iguais; resumo, emissores e conglomerados iguais |
| `audita_outras.py` | fundos e tarifas (bruto → tabela), cobertura das outras famílias e `cobertura_cdb` | 0 diferenças |
| `audita_ofertas.py` | cada oferta das prateleiras contra o texto da página guardada no bruto | 47 de 47 |

As regras de `motor/parametros.py` foram conferidas de novo nas fontes oficiais em 17/12/2026 e
batem: IR (Lei 11.033, art. 1º), IOF (Decreto 6.306, art. 32 e anexo) e limites do FGC.

O que a auditoria corrigiu no painel (sem mudar nenhum plano dos exemplos):
- **Grupo do FGC do Banco Sicoob e do Banco Sicredi:** o painel trocava esses bancos pela
  Confederação do sistema, que não tem conglomerado. Agora usa o conglomerado prudencial do
  próprio banco. Hoje não muda nada, porque nenhum dos dois aparece como emissor de CDB.
- **Banco em liquidação:** o CNPJ em liquidação passa a ser conferido antes do nome, para que o
  CDB de um banco liquidado não vire, por nome parecido, CDB de outro banco. Hoje não muda nada.
- **Alerta novo**, faixa fora da mínima e da máxima: 22 registros. Quatro CDBs da Caixa a 94%
  do CDI saíram do simulador.

Dúvida que fica: 2 CDBs no Itaú informam como emissor o CNPJ 10608405, que não está no cadastro do
BCB, com o nome "BARI". O painel usa o Banco Bari. O outro Bari do cadastro, a companhia
hipotecária, é do mesmo conglomerado prudencial, então o grupo do FGC sai igual nos dois casos.

## Resultado do teste de fontes (16/12/2026)

**Open Finance (dados abertos): 139 de 140 endpoints responderam** nas 5 famílias (teste das
19h09). O diretório público (`data.directory.openbankingbrasil.org.br/participants`) lista 104
organizações.

| Família | OK |
|---|---|
| Renda fixa bancária | 43/44 |
| Fundos | 31/31 |
| Crédito privado | 20/20 |
| Tesouro | 21/21 |
| Renda variável | 24/24 |

Só a Midway falhou (HTTP 403). O Mercantil, que de manhã ainda falhava com o certificado vencido,
voltou a responder. O Banco do Nordeste, que falhou em 15/12 com erro 500, também voltou.

**Demais fontes: 8 de 8 OK.**

| Fonte | Uso | Frescor no teste |
|---|---|---|
| BCB SGS 4389 (CDI) | CDI do motor | 15/12/2026: 13,65% a.a. |
| Tesouro Transparente (CKAN), CSV de preços e taxas | títulos do Tesouro Direto (fora do foco atual) | atualizado em 16/12/2026 |
| BCB, instituições em funcionamento (Olinda) | universo do CDB | atualização diária: 153 bancos e 702 sociedades |
| BCB IF.data, cadastro | segmento (S1 a S5) e conglomerado | trimestre 2026-09 |
| BCB IF.data, depósitos a prazo (relatório Passivo) | quem capta a prazo e quanto | trimestre 2026-09 |
| BCB IF.data, resumo (relatório 1, por conglomerado) | saúde do emissor no painel: ativo, captações, PL e Índice de Basileia | trimestre 2026-09 (testado em 17/12) |
| FGC, associadas | — | a lista é um painel do Power BI, sem dado aberto; não é usada |
| Nova Futura, página de renda fixa | ofertas do dia, sem login (só os destaques) | 16/12/2026: 10 ofertas |
| Vitrines dos emissores (`fontes/vitrines_emissores.csv`) | ofertas do dia no site do próprio emissor | 16/12/2026: 6 de 9 com taxa; BV, Guanabara e BMG responderam 403 depois de várias leituras no dia |

A API do IF.data é lenta às vezes: no teste de 16/12, o cadastro levou 5 minutos para responder.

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
uv run python -m coleta.openfinance --familias bank-fixed-incomes   # só renda fixa bancária (CDB)
uv run python -m coleta.openfinance --sem-baixar         # recarrega a base do bruto do dia, sem rede
uv run python -m coleta.bcb                              # universo do BCB: instituições + IF.data
uv run python -m coleta.prateleiras                      # ofertas do dia: prateleiras e vitrines públicas
uv run python -m coleta.prateleiras --promocoes          # só as páginas de oferta (conferência das taxas a partir de 110%)
uv run python -m fontes.varre_sites_emissores            # varre os sites dos emissores (descoberta, ~1 h)
uv run python -m relatorios.cobertura_cdb                # cobertura dos CDBs ("X de N") + CSVs
uv run python -m coleta.cdi                              # CDI do BCB (SGS 4389)
uv run python -m relatorios.painel                       # gera dados/painel.html (abre no navegador)
uv run pytest                                            # testes do motor, do gerador do painel e do leitor (precisa do Node)
uv run python auditoria/audita_bruto.py                  # auditoria da base (um script por camada; ver "Auditoria da base")
uv run python atualizar.py                               # rodada diária: Open Finance (CDB) + BCB/IF.data + CDI + páginas de oferta + painel
powershell -File configurar_tarefa.ps1                   # registra a tarefa diária do Windows (8h)
```
A rodada diária grava o log em `atualizacao.log`. A tarefa `letras-miudas-atualizar` roda só com
o usuário logado: não guarda senha e não precisa de administrador. Se o computador estiver
desligado às 8h, ela roda assim que der.
