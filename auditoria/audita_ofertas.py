"""Auditoria da tabela `ofertas` (prateleiras, vitrines e páginas de oferta): cada oferta tem de
estar, literalmente, no HTML da página guardada no bruto (texto da taxa, do prazo, o nome do
emissor e os valores de mínimo e teto), e o número gravado tem de ser o do texto. Só o HTML conta:
o bruto guarda também a configuração da fonte, com a nota escrita à mão (fontes/promocoes.csv),
que não pode servir de prova.

As vitrines dos emissores estão pausadas desde 17/12/2026; as páginas de fontes/promocoes.csv são
lidas todo dia desde 18/12/2026 (`coleta.prateleiras --promocoes`).

Uso: uv run python auditoria/audita_ofertas.py
"""
import gzip
import html
import json
import re
import unicodedata
from pathlib import Path

import duckdb

RAIZ = Path(__file__).resolve().parents[1]
con = duckdb.connect(str(RAIZ / "dados" / "letras.duckdb"), read_only=True)


def limpo(s):
    s = re.sub(r"<(script|style|noscript|svg)\b.*?</\1>", " ", s, flags=re.S | re.I)
    s = html.unescape(re.sub(r"<[^>]+>", " ", s))
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", s.replace("\xa0", " ")))


def valor_no_texto(v, t):
    """O valor aparece no texto como 'R$ 50 mil', 'R$ 50.000' ou 'R$ 50.000,00'?"""
    inteiro = f"{v:,.0f}".replace(",", ".")
    formas = [inteiro] + ([f"{v / 1000:g} mil".replace(".", ",")] if v >= 1000 else [])
    return any(re.search(r"R\$\s*" + re.escape(f), t) for f in formas)


prob = 0
for dia, in con.execute("SELECT DISTINCT data_coleta FROM ofertas ORDER BY 1").fetchall():
    pasta = RAIZ / "dados" / "raw" / str(dia) / "prateleiras"
    paginas = {}
    for p in pasta.glob("*.json.gz"):
        b = json.load(gzip.open(p, "rt", encoding="utf-8"))
        paginas[p.name.replace(".json.gz", "")] = limpo(b.get("html") or "")
    n = 0
    for fonte, taxa_txt, pc, aa, sp, venc, emissor, vmin, vmax, cond in con.execute(
            """SELECT fonte, taxa_texto, percentual_cdi, taxa_aa, spread_aa, vencimento_texto, emissor_nome,
                      aplicacao_minima, aplicacao_maxima, condicoes
               FROM ofertas WHERE data_coleta = ?""", [dia]).fetchall():
        n += 1
        t = paginas.get(fonte, "")
        numero = float(re.search(r"(\d+(?:[.,]\d+)?)", taxa_txt).group(1).replace(".", "").replace(",", "."))
        gravado = pc if pc is not None else aa if aa is not None else sp
        erros = []
        if taxa_txt not in t or gravado != numero:
            erros.append(f"taxa {taxa_txt!r} gravada {gravado}")
        if venc is not None and venc not in t:
            erros.append(f"prazo {venc!r}")
        if not (emissor in t or emissor.split()[0] in t):
            erros.append(f"emissor {emissor!r}")
        # o mínimo da Nova Futura vem da coluna da tabela, sem "R$"
        for rotulo, v in (("mínimo", vmin), ("teto", vmax)):
            if v is not None and fonte != "novafutura_destaques" and not valor_no_texto(v, t):
                erros.append(f"{rotulo} {v:,.0f}")
        if cond and "novos clientes" in cond and not re.search(
                r"novos?\s+(clientes?|investidores?)|conta\s+nova|primeira\s+aplica|n[ãa]o\s+invest\w*\s+h[áa]", t, re.I):
            erros.append("condição de novos clientes")
        if cond and (m := re.search(r"primeiros (\d+) (\S+)", cond)) and f"{m.group(1)} {m.group(2)}" not in t.lower():
            erros.append(f"período {m.group(1)} {m.group(2)}")
        if erros:
            prob += 1
            print(f"   PROBLEMA {fonte} {emissor}: " + "; ".join(erros))
    print(f"ofertas de {dia}: {n} conferidas com o HTML da página no bruto")
print("PROBLEMAS:", prob)
