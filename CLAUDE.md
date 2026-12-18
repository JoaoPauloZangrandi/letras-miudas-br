# Instruções para agentes (Claude / Codex)

- Projeto pessoal (público depois): ofertas de renda fixa com as letras miúdas (ver README).
  O usuário trabalha com risco de mercado no Brasil.
- **Foco: o mapeamento completo dos produtos.** Cobrir todas as instituições e todos os
  produtos, preservando todos os campos (bruto + `linha_json`) e deixando as lacunas explícitas
  ("X de N", quantos faltam, por quê). Interface e UX são secundárias.
- **Foco atual (desde 16/12/2026): só CDB, até cobrir 100% desse universo** (medido por
  `relatorios/cobertura_cdb.py`). Nada de trabalho novo em outros produtos antes disso.
- **Desde 17/12/2026 (decisão do usuário): só Open Finance por enquanto**; a camada com login
  está pausada. O produto é o simulador de migração entre CDBs (`relatorios/painel.py` →
  `dados/painel.html`): quanto o cliente ganha a mais, líquido de IR, migrando para CDBs melhores
  dentro do limite do FGC por conglomerado. A ideia de negócio é cobrar uma % desse ganho extra.
- **Desde 18/12/2026 (decisão do usuário):** as taxas a partir de 110% do CDI são conferidas todo
  dia nas páginas públicas das ofertas (`fontes/promocoes.csv`, `coleta.prateleiras --promocoes`,
  uma leitura por página por dia). Página nova na lista só depois de ler robots.txt e termos de
  uso; a nota de cada página é conferida à mão com o texto dela, e as ofertas lidas com
  `auditoria/audita_ofertas.py`.
- O motor do simulador é um arquivo só, `painel/motor.js`: o painel usa e o pytest testa (via
  Node) contra uma conta refeita em Python. Mudou a regra de cálculo, muda lá e nos testes.
- Restrições: **custo zero**. A coleta é educada: sequencial, com pausa curta e User-Agent do
  projeto.
- **Login (desde 16/12/2026): permitido, com regras.** O objetivo é mapear todos os CDBs do
  mercado, mesmo os que só aparecem logado. Regras:
  - só com contas do próprio usuário, e quem faz o login é ele, na sessão do navegador dele;
  - credenciais nunca no chat nem no repositório (no máximo em `.env`);
  - nada de burlar CAPTCHA, 2FA ou antirrobô, nem criar conta com dado falso;
  - só leitura de prateleira: nenhuma aplicação, resgate ou operação.
  Esgotar antes as fontes públicas (página aberta, API aberta, dado regulatório).
- **Só fonte primária (decisão do usuário, 16/12/2026):** o próprio emissor, o distribuidor onde
  o CDB é vendido (prateleira da corretora ou do banco) e o dado regulatório. Agregadores e
  comparadores (Yubb, Meelion, TradeMap, AUVP e afins) não são fonte, nem para consulta: o
  projeto não pode depender de terceiros.
- Ler os termos de uso e o robots.txt de uma fonte nova antes de coletar.
- Dados em `dados/` (fora do git): bruto diário em `raw/AAAA-MM-DD/` e base `letras.duckdb`.
- Stack: Python + uv + requests + truststore + DuckDB + pytest (Node só para rodar o motor do
  painel nos testes). Evitar dependência nova sem necessidade.
- Ir um passo por vez seguindo o roteiro do README; mostrar o plano antes de construir e esperar
  o OK.
- Nunca afirmar que uma fonte funciona sem rodar `uv run python fontes/teste_fontes.py`.
- Nunca usar regra tributária ou do FGC (IR, IOF, isenções, limites) de memória: só os parâmetros
  datados em `motor/parametros.py`, conferidos na fonte oficial.
- Os dados do Open Finance são do mês anterior (M-1) e trazem o prazo em faixas: apresentar como
  "praticado", nunca como "oferta de hoje".
- Segredos só em `.env`, nunca no repositório.
