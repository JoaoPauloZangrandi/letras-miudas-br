"""Prateleiras e vitrines públicas de CDB (passo 4): as ofertas do dia que aparecem sem login.

O Open Finance mostra o praticado do mês anterior, com o prazo em faixas. A oferta do dia, com as
letras miúdas (prazo, aplicação mínima, teto, "só para conta nova"), fica onde o CDB é vendido: na
prateleira de cada distribuidor e no site do próprio emissor. Este módulo coleta o que é público,
direto na fonte. Agregadores e comparadores não são fonte (ver CLAUDE.md).

Fontes:
  novafutura_destaques  Nova Futura, página pública de renda fixa, tabela "Ofertas de renda fixa em
                        destaque" (10 ofertas; a lista completa fica no portal, com login). Leitor
                        próprio: emissor, taxa, vencimento (mês e ano), aplicação mínima e FGC.
  site_<cnpj8>          vitrine do próprio emissor, da lista conferida à mão em
                        fontes/vitrines_emissores.csv (achada com fontes/varre_sites_emissores.py).
                        Leitor genérico: cada taxa cujo produto mais próximo no texto é o CDB, com o
                        trecho em volta. Prazo e aplicação mínima só são lidos quando estão colados
                        na taxa; o trecho guarda o resto (teto, condições).

Uso:
    uv run python -m coleta.prateleiras               # baixa hoje e carrega
    uv run python -m coleta.prateleiras --sem-baixar  # recarrega a base a partir do bruto de hoje

O bruto (HTML inteiro) fica em dados/raw/AAAA-MM-DD/prateleiras/<fonte>.json.gz. Tabela `ofertas`:
uma linha por oferta, com o texto original (em `linha_json`) e a versão numérica.
"""
import argparse
import csv
import html
import json
import re
import time
import urllib.robotparser
from datetime import date
from urllib.parse import urlsplit

import duckdb
import requests

from coleta.bcb import agora
from coleta.http import get_texto
from coleta.openfinance import BASE, RAIZ, garante_tabela, grava_gz, insere, le_gz, pasta_do_dia
from coleta.texto import TAXA, hash_texto, taxas_perto_de_cdb, visivel

FONTES_FIXAS = {
    "novafutura_destaques": {"distribuidor": "Nova Futura", "url": "https://www.novafutura.com.br/renda-fixa",
                             "leitor": "novafutura", "minimo": 5},
}
VITRINES = RAIZ / "fontes" / "vitrines_emissores.csv"
AGENTE_ROBOTS = "letras-miudas-br"
PAUSA = 1.0
MESES = {"jan": 1, "fev": 2, "mar": 3, "abr": 4, "mai": 5, "jun": 6,
         "jul": 7, "ago": 8, "set": 9, "out": 10, "nov": 11, "dez": 12}
COLUNAS = [
    ("data_coleta", "DATE"), ("fonte", "VARCHAR"), ("distribuidor", "VARCHAR"), ("emissor_nome", "VARCHAR"),
    ("tipo", "VARCHAR"), ("indexador", "VARCHAR"), ("taxa_texto", "VARCHAR"), ("percentual_cdi", "DOUBLE"),
    ("taxa_aa", "DOUBLE"), ("spread_aa", "DOUBLE"), ("vencimento_texto", "VARCHAR"),
    ("vencimento_mes", "VARCHAR"), ("vencimento", "DATE"), ("aplicacao_minima", "DOUBLE"),
    ("fgc", "BOOLEAN"), ("produto_id", "VARCHAR"), ("url", "VARCHAR"), ("linha_json", "VARCHAR"),
    ("emissor_cnpj8", "VARCHAR"), ("aplicacao_maxima", "DOUBLE"), ("condicoes", "VARCHAR"),
]
PRAZO = re.compile(r"(\d{1,3}(?:\.\d{3})+|\d{1,4})\s*(dias|meses|m[êe]s|anos?)\b", re.I)
VALOR = r"R\$\s*([\d.]+(?:,\d{2})?)(\s*mil\b)?"
MINIMO = re.compile(r"(?:m[íi]nim[oa]|a partir de)\D{0,25}" + VALOR, re.I)
MAXIMO = re.compile(r"(?:m[áa]xim[oa]|limite|at[ée])\D{0,25}" + VALOR, re.I)
NOVOS = re.compile(r"novos?\s+clientes?|conta\s+nova|primeira\s+aplica", re.I)
POR_PERIODO = re.compile(r"\s*,?\s*(?:durante|por)\s+(?:os\s+primeiros\s+)?(\d{1,3})\s+(dias|meses|m[êe]s|anos?)\b", re.I)


def numero_br(s):
    """'1.234,56' -> 1234.56; None se não for número."""
    try:
        return float(s.replace(".", "").replace(",", "."))
    except (AttributeError, ValueError):
        return None


def le_taxa(texto):
    """Texto da taxa -> (indexador, % do CDI, taxa pré a.a., spread a.a.), em pontos percentuais."""
    t = texto or ""
    if m := re.search(r"CDI\s*\+\s*([\d.,]+)\s*%", t, re.I):
        return "CDI+", None, None, numero_br(m.group(1))
    if m := re.search(r"IPCA\s*\+\s*([\d.,]+)\s*%", t, re.I):
        return "IPCA+", None, None, numero_br(m.group(1))
    if m := re.search(r"([\d.,]+)\s*%\s*(?:do\s+|da\s+)?CDI", t, re.I):
        return "CDI", numero_br(m.group(1)), None, None
    if m := re.search(r"([\d.,]+)\s*%\s*(?:a\.?\s*a\.?|ao\s+ano)", t, re.I):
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
    return [p.strip() for p in html.unescape(sem_tags).split(sep.strip()) if p.strip()]


def parse_novafutura(pagina):
    """Linhas da tabela "Ofertas de renda fixa em destaque" (role="row"/role="cell")."""
    ofertas = []
    for bloco in pagina.split('role="row"')[1:]:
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


def linhas_novafutura(fonte, cfg, b, dia):
    linhas = []
    for item in parse_novafutura(b["html"]):
        indexador, pct, pre, spread = le_taxa(item["taxa"])
        produto = re.search(r"produto=(\d+)", item.get("link") or "")
        linhas.append({
            "data_coleta": dia, "fonte": fonte, "distribuidor": cfg["distribuidor"],
            "emissor_nome": item["emissor"], "emissor_cnpj8": None, "aplicacao_maxima": None, "condicoes": None,
            "tipo": (item["tipo"] or "").upper() or None,
            "indexador": indexador, "taxa_texto": item["taxa"], "percentual_cdi": pct, "taxa_aa": pre,
            "spread_aa": spread, "vencimento_texto": item["vencimento"], "vencimento_mes": le_mes(item["vencimento"]),
            "vencimento": None,
            "aplicacao_minima": numero_br(re.sub(r"[^\d.,]", "", item["aplicacao_minima"] or "")),
            "fgc": "FGC" in [s.upper() for s in item["selos"]], "produto_id": produto.group(1) if produto else None,
            "url": cfg["url"], "linha_json": json.dumps(item, ensure_ascii=False, sort_keys=True),
        })
    return linhas


def prazo_colado(contexto, i, taxa, distancia=60):
    """O prazo ('181 dias', '6 meses', '2 anos') mais perto da taxa (na posição i), se estiver colado nela."""
    perto = [(min(abs(m.end() - i), abs(m.start() - (i + len(taxa)))), m.group(0)) for m in PRAZO.finditer(contexto)]
    perto = [p for p in perto if p[0] <= distancia]
    return min(perto)[1] if perto else None


def valor(m):
    """Valor em reais de um casamento de VALOR ('R$ 10.000', 'R$ 5 mil')."""
    if not m:
        return None
    v = numero_br(m.group(1))
    return v * 1000 if v is not None and m.group(2) else v


def teto(depois):
    """Teto de aplicação; 'garantido pelo FGC até R$ 250 mil' não é teto da oferta."""
    for m in MAXIMO.finditer(depois):
        if not re.search(r"FGC|garant", depois[max(0, m.start() - 60): m.start() + 20], re.I):
            return valor(m)
    return None


def letras_miudas(depois):
    """Do texto logo depois da taxa (até a taxa seguinte): mínimo, teto e condições."""
    condicoes = []
    if NOVOS.search(depois):
        condicoes.append("só para novos clientes")
    if m := POR_PERIODO.match(depois):
        condicoes.append(f"taxa só nos primeiros {m.group(1)} {m.group(2).lower()}")
    return valor(MINIMO.search(depois)), teto(depois), "; ".join(condicoes) or None


def linhas_vitrine(fonte, cfg, b, dia):
    texto = visivel(b["html"])
    h = hash_texto(texto)
    linhas, vistas = [], {}
    for taxa, ctx, pos in taxas_perto_de_cdb(texto, margem=160):
        indexador, pct, pre, spread = le_taxa(taxa)
        depois = ctx[pos + len(taxa):]
        if proxima := TAXA.search(depois):
            depois = depois[:proxima.start()]
        minimo, maximo, condicoes = letras_miudas(depois)
        prazo = prazo_colado(ctx, pos, taxa)
        chave = (indexador, pct, pre, spread, (prazo or "").lower().replace(".", ""))
        if chave in vistas:  # o mesmo bloco repetido na página (versão de celular, carrossel): completa
            x = vistas[chave]
            x["aplicacao_minima"] = x["aplicacao_minima"] or minimo
            x["aplicacao_maxima"] = x["aplicacao_maxima"] or maximo
            juntas = [c for c in (x["condicoes"] or "").split("; ") + (condicoes or "").split("; ") if c]
            x["condicoes"] = "; ".join(dict.fromkeys(juntas)) or None
            continue
        linhas.append({
            "data_coleta": dia, "fonte": fonte, "distribuidor": cfg["distribuidor"],
            "emissor_nome": cfg["emissor_nome"], "emissor_cnpj8": cfg["emissor_cnpj8"], "tipo": "CDB",
            "indexador": indexador, "taxa_texto": taxa, "percentual_cdi": pct, "taxa_aa": pre, "spread_aa": spread,
            "vencimento_texto": prazo, "vencimento_mes": None, "vencimento": None,
            "aplicacao_minima": minimo, "aplicacao_maxima": maximo, "condicoes": condicoes,
            "fgc": None, "produto_id": None, "url": b.get("url_final") or cfg["url"],
            "linha_json": json.dumps({"taxa": taxa, "contexto": ctx, "hash_texto": h}, ensure_ascii=False),
        })
        vistas[chave] = linhas[-1]
    return linhas


LEITORES = {"novafutura": linhas_novafutura, "vitrine": linhas_vitrine}


def fontes():
    """Fontes do dia: as fixas mais as vitrines conferidas em fontes/vitrines_emissores.csv."""
    todas = dict(FONTES_FIXAS)
    if VITRINES.exists():
        with VITRINES.open(encoding="utf-8") as f:
            for x in csv.DictReader(f):
                c = x["cnpj8"].zfill(8)
                chave, n = f"site_{c}", 2
                while chave in todas:  # mais de uma página do mesmo emissor
                    chave, n = f"site_{c}_{n}", n + 1
                todas[chave] = {"distribuidor": "site do emissor", "url": x["url"], "leitor": "vitrine",
                                "minimo": 1, "emissor_nome": x["emissor"], "emissor_cnpj8": c}
    return todas


def permitido(url, cache):
    """O robots.txt do site permite ler a página? (Sem robots.txt legível, vale o permitido.)"""
    p = urlsplit(url)
    if p.netloc not in cache:
        rp = urllib.robotparser.RobotFileParser()
        try:
            texto, _ = get_texto(f"{p.scheme}://{p.netloc}/robots.txt")
            rp.parse(texto.splitlines())
        except requests.HTTPError as e:
            rp.disallow_all = e.response is not None and e.response.status_code in (401, 403)
            rp.allow_all = not rp.disallow_all
        except requests.RequestException:
            rp.allow_all = True
        cache[p.netloc] = rp
        time.sleep(PAUSA)
    return cache[p.netloc].can_fetch(AGENTE_ROBOTS, url)


def baixa(dia, so=None):
    pasta = pasta_do_dia(dia) / "prateleiras"
    bruto, robots = {}, {}
    for fonte, cfg in fontes().items():
        if so and fonte not in so:
            continue
        if not permitido(cfg["url"], robots):
            print(f"  {fonte}: o robots.txt não permite {cfg['url']}; pulada")
            continue
        try:
            pagina, final = get_texto(cfg["url"])
        except Exception as e:  # noqa: BLE001 - uma fonte fora do ar não derruba as outras
            print(f"  {fonte}: falhou ({type(e).__name__}: {str(e)[:90]})")
            continue
        finally:
            time.sleep(PAUSA)
        bruto[fonte] = {"cfg": cfg, "url": cfg["url"], "url_final": final, "coletado_em": agora(), "html": pagina}
        grava_gz(pasta / f"{fonte}.json.gz", bruto[fonte])
    return bruto


def le_bruto(dia):
    bruto = {}
    for arq in sorted((pasta_do_dia(dia) / "prateleiras").glob("*.json.gz")):
        fonte = arq.name.removesuffix(".json.gz")
        b = le_gz(arq)
        b.setdefault("cfg", FONTES_FIXAS.get(fonte))  # o bruto de 16/12/2026 não guardava a configuração
        if b["cfg"]:
            bruto[fonte] = b
    return bruto


def carrega(bruto, dia):
    linhas, avisos = [], []
    for fonte, b in bruto.items():
        novas = LEITORES[b["cfg"]["leitor"]](fonte, b["cfg"], b, dia)
        if len(novas) < b["cfg"].get("minimo", 1):
            avisos.append(f"{fonte}: só {len(novas)} ofertas lidas (a página pode ter mudado de formato)")
        linhas += novas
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
    ap.add_argument("--fonte", action="append",
                    help="só esta fonte (ex.: site_58160789); pode repetir. Evita reler sites no mesmo dia")
    args = ap.parse_args()
    bruto = le_bruto(args.data) if args.sem_baixar else baixa(args.data, args.fonte)
    linhas, avisos = carrega(bruto, args.data)
    print(f"Carregadas em {BASE.relative_to(RAIZ)}: {len(linhas)} ofertas de {len(bruto)} fontes ({args.data})")
    for x in linhas:
        venc = x["vencimento_mes"] or x["vencimento_texto"] or "-"
        minimo = f"R$ {x['aplicacao_minima']:,.0f}" if x["aplicacao_minima"] else "-"
        teto = f" teto R$ {x['aplicacao_maxima']:,.0f}" if x["aplicacao_maxima"] else ""
        print(f"  {x['distribuidor'][:15]:15} {(x['emissor_nome'] or '')[:22]:22} {x['taxa_texto'][:16]:16} "
              f"prazo {venc[:12]:12} mín. {minimo}{teto}{'  [' + x['condicoes'] + ']' if x['condicoes'] else ''}")
    for a in avisos:
        print("  AVISO:", a)


if __name__ == "__main__":
    main()
