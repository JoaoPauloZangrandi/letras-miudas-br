# Instruções para agentes (Claude / Codex)

- Projeto pessoal (público depois): ofertas de renda fixa com as letras miúdas (ver README).
  O usuário trabalha com risco de mercado no Brasil.
- Restrições: **custo zero** e **nada que exija login** em site ou app de instituição. A coleta
  é educada: sequencial, com pausa curta e User-Agent do projeto.
- Stack: Python + uv + requests + truststore (DuckDB e pytest entram nos passos 1 e 3). Evitar
  dependência nova sem necessidade.
- Ir um passo por vez seguindo o roteiro do README; mostrar o plano antes de construir e esperar
  o OK.
- Nunca afirmar que uma fonte funciona sem rodar `uv run python fontes/teste_fontes.py`.
- Nunca usar regra tributária ou do FGC (IR, IOF, isenções, limites) de memória: só os parâmetros
  datados em `motor/parametros.py`, conferidos na fonte oficial.
- Os dados do Open Finance são do mês anterior (M-1) e trazem o prazo em faixas: apresentar como
  "praticado", nunca como "oferta de hoje".
- Segredos só em `.env`, nunca no repositório.
