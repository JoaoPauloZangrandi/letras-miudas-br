"""Prateleiras públicas de renda fixa (passo 4): as ofertas do dia que aparecem sem login.

O Open Finance mostra o praticado do mês anterior, com o prazo em faixas. A oferta do dia, com as
letras miúdas (vencimento, aplicação mínima, taxa), fica na prateleira de cada distribuidor, e quase
todas só aparecem com login. Este módulo coleta as que são públicas.

Fontes (conferidas em 16/12/2026):
  novafutura_destaques  Nova Futura, página pública de renda fixa, tabela "Ofertas de renda fixa em
                        destaque": 10 ofertas. A lista completa (a página fala em mais de 200
                        produtos) fica no portal, que exige login. O robots.txt só bloqueia /api/.

Ficam de fora, de propósito, os agregadores (Yubb, Meelion, TradeMap e afins). Os termos de uso
deles proíbem a coleta automática ou o uso dos dados para alimentar comparador ou ranking
(conferido em 16/12/2026; ver README).

Uso:
    uv run python -m coleta.prateleiras               # baixa hoje e carrega
    uv run python -m coleta.prateleiras --sem-baixar  # recarrega a base a partir do bruto de hoje

O bruto (HTML inteiro) fica em dados/raw/AAAA-MM-DD/prateleiras/<fonte>.json.gz. Tabela `ofertas`:
uma linha por oferta, com o texto original de cada campo (em `linha_json`) e a versão numérica.
"""
import argparse
import html
import json
import re
from datetime import date

import duckdb

from coleta.bcb import agora
from coleta.http import get_texto
from coleta.openfinance import BASE, RAIZ, garante_tabela, grava_gz, insere, le_gz, pasta_do_dia

FONTES = {
    "novafutura_destaques": {"distribuidor": "Nova Futura", "url": "https://www.novafutura.com.br/renda-fixa"},
}
MESES = {"jan": 1, "fev": 2, "mar": 3, "abr": 4, "mai": 5, "jun": 6,
         "jul": 7, "ago": 8, "set": 9, "out": 10, "nov": 11, "dez": 12}
COLUNAS = [
    ("data_coleta", "DATE"), ("fonte", "VARCHAR"), ("distribuidor", "VARCHAR"), ("emissor_nome", "VARCHAR"),
    ("tipo", "VARCHAR"), ("indexador", "VARCHAR"), ("taxa_texto", "VARCHAR"), ("percentual_cdi", "DOUBLE"),
    ("taxa_aa", "DOUBLE"), ("spread_aa", "DOUBLE"), ("vencimento_texto", "VARCHAR"),
    ("vencimento_mes", "VARCHAR"), ("vencimento", "DATE"), ("aplicacao_minima", "DOUBLE"),
    ("fgc", "BOOLEAN"), ("produto_id", "VARCHAR"), ("url", "VARCHAR"), ("linha_json", "VARCHAR"),
]
MINIMO_ESPERADO = {"novafutura_destaques": 5}  # menos linhas que isso = a página mudou de formato


def numero_br(s):
    """'1.234,56' -> 1234.56; None se não for número."""
    try:
        return float(s.replace(".", "").replace(",", "."))
    except (AttributeError, ValueError):
        return None


def le_taxa(texto):
    """Texto da taxa -> (indexador, % do CDI, taxa pré a.a., spread a.a.), em pontos percentuais."""
    t = texto or ""
    if m := re.search(r"([\d.,]+)\s*%\s*do\s*CDI", t, re.I):
        return "CDI", numero_br(m.group(1)), None, None
    if m := re.search(r"CDI\s*\+\s*([\d.,]+)\s*%", t, re.I):
        return "CDI+", None, None, numero_br(m.group(1))
    if m := re.search(r"IPCA\s*\+\s*([\d.,]+)\s*%", t, re.I):
        return "IPCA+", None, None, numero_br(m.group(1))
    if m := re.search(r"([\d.,]+)\s*%\s*a\.?\s*a\.?", t, re.I):
        return "PRE", None, numero_br(m.group(1)), None
    return None, None, None, None


def le_mes(texto):
    """'Dez/31' -> '2031-12' (só mês e ano: a página não mostra o dia)."""
    m = re.fullmatch(r"\s*([A-Za-zç]{3})/(\d{2})\s*", texto or "")
    if not m or m.group(1).lower() not in MESES:
        return None
    return f"20{m.group(2)}-{MESES[m.group(1).lower()]:02d}"


def texto_de(fragmento, sep=" | "):
    sem_tags = re.sub(r"<[^>]+>", sep, fragmento)
    partes = [p.strip() for p in html.unescape(sem_tags).split(sep.strip()) if p.strip()]
    return partes


def parse_novafutura(pagina):
    """Linhas da tabela "Ofertas de renda fixa em destaque" (role="row"/role="cell")."""
    ofertas = []
    blocos = pagina.split('role="row"')[1:]
    for bloco in blocos:
        if 'role="columnheader"' in bloco:
            continue
        inicios = [m.start() for m in re.finditer(r'role="cell"', bloco)]
        # cada célula vai até o "<" que abre a tag da célula seguinte
        fins = [bloco.rfind("<", 0, i) for i in inicios[1:]] + [len(bloco)]
        celulas = [bloco[a:b] for a, b in zip(inicios, fins)]
        if len(celulas) < 5:
            continue
        cel = [texto_de(c.split(">", 1)[1] if ">" in c else c) for c in celulas]
        href = re.search(r'href="([^"]+)"', celulas[5] if len(celulas) > 5 else "")
        ofertas.append({
            "emissor": cel[0][0] if cel[0] else None,
            "selos": cel[0][1:],
            "tipo": cel[1][0] if cel[1] else None,
            "taxa": " ".join(cel[2]),
            "vencimento": " ".join(cel[3]),
            "aplicacao_minima": " ".join(cel[4]),
            "link": html.unescape(href.group(1)) if href else None,
        })
    return ofertas


PARSERS = {"novafutura_destaques": parse_novafutura}


def baixa(dia):
    pasta = pasta_do_dia(dia) / "prateleiras"
    bruto = {}
    for fonte, cfg in FONTES.items():
        pagina, final = get_texto(cfg["url"])
        bruto[fonte] = {"url": cfg["url"], "url_final": final, "coletado_em": agora(), "html": pagina}
        grava_gz(pasta / f"{fonte}.json.gz", bruto[fonte])
        print(f"  {fonte}: {len(pagina):,} caracteres de HTML")
    return bruto


def le_bruto(dia):
    pasta = pasta_do_dia(dia) / "prateleiras"
    return {f: le_gz(pasta / f"{f}.json.gz") for f in FONTES if (pasta / f"{f}.json.gz").exists()}


def normaliza(fonte, item, dia, url):
    indexador, pct, pre, spread = le_taxa(item["taxa"])
    produto = re.search(r"produto=(\d+)", item.get("link") or "")
    return {
        "data_coleta": dia, "fonte": fonte, "distribuidor": FONTES[fonte]["distribuidor"],
        "emissor_nome": item["emissor"], "tipo": (item["tipo"] or "").upper() or None,
        "indexador": indexador, "taxa_texto": item["taxa"], "percentual_cdi": pct, "taxa_aa": pre,
        "spread_aa": spread, "vencimento_texto": item["vencimento"], "vencimento_mes": le_mes(item["vencimento"]),
        "vencimento": None, "aplicacao_minima": numero_br(re.sub(r"[^\d.,]", "", item["aplicacao_minima"] or "")),
        "fgc": "FGC" in [s.upper() for s in item["selos"]], "produto_id": produto.group(1) if produto else None,
        "url": url, "linha_json": json.dumps(item, ensure_ascii=False, sort_keys=True),
    }


def carrega(bruto, dia):
    linhas, avisos = [], []
    for fonte, b in bruto.items():
        itens = PARSERS[fonte](b["html"])
        if len(itens) < MINIMO_ESPERADO.get(fonte, 1):
            avisos.append(f"{fonte}: só {len(itens)} ofertas lidas (a página pode ter mudado de formato)")
        linhas += [normaliza(fonte, i, dia, b["url"]) for i in itens]
    BASE.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(BASE)) as con:
        garante_tabela(con, "ofertas", COLUNAS)
        con.execute("BEGIN")
        for fonte in bruto:
            con.execute("DELETE FROM ofertas WHERE data_coleta = ? AND fonte = ?", [dia, fonte])
        insere(con, "ofertas", COLUNAS, linhas)
        con.execute("COMMIT")
    return linhas, avisos


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=date.fromisoformat, default=date.today(),
                    help="data da coleta (AAAA-MM-DD); padrão: hoje")
    ap.add_argument("--sem-baixar", action="store_true",
                    help="não acessa a rede: recarrega a base a partir do bruto da data")
    args = ap.parse_args()
    bruto = le_bruto(args.data) if args.sem_baixar else baixa(args.data)
    linhas, avisos = carrega(bruto, args.data)
    print(f"Carregadas em {BASE.relative_to(RAIZ)}: {len(linhas)} ofertas ({args.data})")
    for x in linhas:
        print(f"  {x['distribuidor']:12} {x['tipo'] or '':4} {(x['emissor_nome'] or '')[:24]:24} "
              f"{x['taxa_texto'][:16]:16} venc. {x['vencimento_mes'] or x['vencimento_texto']}  "
              f"mín. R$ {x['aplicacao_minima'] or 0:,.0f}")
    for a in avisos:
        print("  AVISO:", a)


if __name__ == "__main__":
    main()
