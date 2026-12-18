"""Rodada diária do painel: Open Finance (CDB) + cadastro do BCB e IF.data + CDI + páginas de oferta +
painel.

Feita para a tarefa agendada do Windows (`configurar_tarefa.ps1`), que chama este arquivo com o
`pythonw.exe` do projeto, sem janela. Também roda à mão: `uv run python atualizar.py`.

- Idempotente: cada coletor apaga o que já tinha da mesma data antes de gravar, e o painel é
  regravado inteiro. Rodar duas vezes no mesmo dia não duplica nada.
- O Open Finance só mostra o dado de hoje: dia perdido não se recupera. O CDI vem com os
  últimos 10 dias, então se recupera sozinho.
- As páginas de oferta (fontes/promocoes.csv) conferem as taxas a partir de 110% do CDI: uma
  leitura por página, por dia. Página que falha num dia fica com a última leitura (até 7 dias).
- Um passo que falha não impede os outros: o painel é refeito com o último dado que houver.
- Log em `atualizacao.log` (fora do git).
"""
from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
LOG = RAIZ / "atualizacao.log"
PY = RAIZ / ".venv" / "Scripts" / "python.exe"
PASSOS = [
    ("Open Finance, CDB", ["-m", "coleta.openfinance", "--familias", "bank-fixed-incomes"]),
    # cadastro do BCB (quem está em funcionamento ou em liquidação) e IF.data (conglomerado e saúde
    # do emissor): sem isso, um banco liquidado continuaria no simulador
    ("cadastro do BCB e IF.data", ["-m", "coleta.bcb"]),
    ("CDI do BCB", ["-m", "coleta.cdi"]),
    # conferência das taxas a partir de 110% do CDI nas páginas públicas de oferta
    ("páginas de oferta", ["-m", "coleta.prateleiras", "--promocoes"]),
    ("painel", ["-m", "relatorios.painel"]),
]
SEM_JANELA = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def registra(msg: str) -> None:
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}  {msg}\n")


def main() -> int:
    python = str(PY if PY.exists() else sys.executable)
    ambiente = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    registra("início da rodada")
    falhas = []
    for nome, args in PASSOS:
        try:
            r = subprocess.run([python, *args], cwd=RAIZ, env=ambiente, capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=40 * 60,
                               creationflags=SEM_JANELA)
            saida = (r.stdout + r.stderr).strip().splitlines()
            codigo = r.returncode
        except subprocess.TimeoutExpired:
            saida, codigo = ["passou de 40 minutos"], -1
        registra(f"{nome}: {'ok' if codigo == 0 else f'FALHOU (código {codigo})'}")
        for linha in saida[-12:]:
            registra(f"    {linha}")
        if codigo != 0:
            falhas.append(nome)
    registra("fim: " + ("tudo ok" if not falhas else "falhou " + ", ".join(falhas)))
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
