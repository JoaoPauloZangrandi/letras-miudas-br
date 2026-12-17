"""Auditoria da tabela `ofertas` (prateleiras e vitrines públicas, camada pausada desde 17/12/2026):
cada oferta tem de estar, literalmente, na página guardada no bruto (texto da taxa, do prazo e o
nome do emissor), e o número gravado tem de ser o do texto.

Uso: uv run python auditoria/audita_ofertas.py
"""
import gzip
import json
import re
import unicodedata
from pathlib import Path

import duckdb

RAIZ = Path(__file__).resolve().parents[1]
con = duckdb.connect(str(RAIZ / "dados" / "letras.duckdb"), read_only=True)


def texto(o):
    if isinstance(o, dict):
        return " ".join(texto(v) for v in o.values())
    if isinstance(o, list):
        return " ".join(texto(v) for v in o)
    return str(o)


def limpo(s):
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", s.replace("\xa0", " ")))


prob = 0
for dia, in con.execute("SELECT DISTINCT data_coleta FROM ofertas ORDER BY 1").fetchall():
    pasta = RAIZ / "dados" / "raw" / str(dia) / "prateleiras"
    paginas = {p.name.replace(".json.gz", ""): limpo(texto(json.load(gzip.open(p, "rt", encoding="utf-8"))))
               for p in pasta.glob("*.json.gz")}
    n = 0
    for fonte, taxa_txt, pc, aa, sp, venc, emissor in con.execute(
            """SELECT fonte, taxa_texto, percentual_cdi, taxa_aa, spread_aa, vencimento_texto, emissor_nome
               FROM ofertas WHERE data_coleta = ?""", [dia]).fetchall():
        n += 1
        t = paginas.get(fonte, "")
        numero = float(re.search(r"(\d+(?:[.,]\d+)?)", taxa_txt).group(1).replace(".", "").replace(",", "."))
        gravado = pc if pc is not None else aa if aa is not None else sp
        ok = taxa_txt in t and gravado == numero and (venc is None or venc in t) and (emissor in t or emissor.split()[0] in t)
        if not ok:
            prob += 1
            print(f"   PROBLEMA {fonte} {emissor}: {taxa_txt!r} gravado {gravado} prazo {venc!r}")
    print(f"ofertas de {dia}: {n} conferidas com a página do bruto")
print("PROBLEMAS:", prob)
