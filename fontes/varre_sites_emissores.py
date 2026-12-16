"""Varredura dos sites dos emissores de CDB (passo 4): quem mostra a taxa do CDB sem login?

Para cada emissor de N (as instituições que captam depósito a prazo; ver relatorios/cobertura_cdb.py),
lê o site cadastrado no BCB: a página inicial e até 4 páginas do mesmo domínio ligadas a CDB, renda
fixa ou investimentos. Respeita o robots.txt; uma requisição por vez, com pausa. Sites repetidos
(o mesmo site para vários CNPJs do grupo) são lidos uma vez só.

Classes (coluna `classe`):
  taxa_publica       a página mostra taxa (% do CDI, CDI+, IPCA+ ou % a.a.) perto da palavra CDB
  cdb_sem_taxa       fala de CDB, sem taxa à vista
  rende_sem_cdb      mostra rendimento em % do CDI sem falar de CDB (conta remunerada, RDB...)
  sem_cdb            não fala de CDB nem de rendimento
  precisa_navegador  a página quase não tem texto sem JavaScript, ou o CDB só aparece nos scripts
  bloqueado          o site recusou o acesso (HTTP 401, 403 ou 429)
  robots_proibe      o robots.txt não permite ler a página
  erro_ssl           certificado inválido (não contornado)
  erro               outra falha de conexão ou HTTP
  sem_site           sem site utilizável no cadastro do BCB

É uma triagem automática: `taxa_publica` e `rende_sem_cdb` precisam de conferência antes de virar
fonte de coleta, e `precisa_navegador` precisa ser aberto no navegador.

Uso:
    uv run python -m fontes.varre_sites_emissores    # grava fontes/sites_emissores.csv
O HTML lido fica em dados/raw/AAAA-MM-DD/sites_emissores/ (fora do git).
"""
import argparse
import csv
import html
import re
import time
import urllib.robotparser
from collections import Counter
from datetime import date
from urllib.parse import urljoin, urlsplit

import duckdb
import requests

from coleta.http import HEADERS  # importar coleta.http também liga o truststore
from coleta.openfinance import BASE, RAIZ, grava_gz, pasta_do_dia
from coleta.texto import CDB, PCT_CDI, taxas_perto_de_cdb, visivel

SAIDA = RAIZ / "fontes" / "sites_emissores.csv"
AGENTE_ROBOTS = "letras-miudas-br"
PAUSA, TIMEOUT, MAX_PAGINAS = 1.0, 25, 4
CAMINHOS_PADRAO = ["/investimentos", "/cdb"]  # só quando a página inicial não tem link útil
# o campo de site do BCB às vezes aponta para um chat de terceiro, não para o site da instituição
SEM_SITE = ("whatsapp", "wa.me", "rebrand.ly", "blip.ai", "altubots.com")
# site da marca quando o cadastro aponta para chat; Pan: o site está no cadastro da Pan Financeira
SITE_CORRIGIDO = {"59285411": "www.bancopan.com.br"}
LINK = re.compile(r"<a\b[^>]*?href\s*=\s*[\"']([^\"'#]+)[\"'][^>]*>(.*?)</a>", re.S | re.I)
COLUNAS = ["cnpj8", "nome", "situacao_cobertura", "deposito_prazo", "site_bcb", "url_final", "classe",
           "url_cdb", "taxas", "contexto", "paginas_lidas", "detalhe", "verificado_em"]


def dominio(host):
    partes = (host or "").lower().removeprefix("www.").split(".")
    n = 3 if len(partes) >= 3 and partes[-1] == "br" and len(partes[-2]) <= 3 else 2
    return ".".join(partes[-n:])


def nota(url, texto):
    """Quanto um link promete levar à taxa do CDB."""
    s = f"{url} {texto}".lower()
    if urlsplit(url).path.lower().endswith((".pdf", ".jpg", ".png", ".zip", ".doc", ".docx")):
        return 0
    n = 4 if "cdb" in s else 0
    n += 2 if re.search(r"renda[\s_-]?fixa|rendafixa", s) else 0
    n += 1 if "invest" in s else 0
    n += 1 if re.search(r"aplica|rentab|render|poupar", s) else 0
    n -= 1 if re.search(r"investidor|//ri\.", s) else 0  # relações com investidores não é investimento
    return n


def normaliza(url):
    p = urlsplit(url.split("#")[0])
    caminho = re.sub(r"/{2,}", "/", p.path).rstrip("/")
    return f"{p.scheme}://{p.netloc}{caminho}" + (f"?{p.query}" if p.query else "")


def links_candidatos(pagina, base):
    dom = dominio(urlsplit(base).hostname)
    notas = {}
    for href, texto in LINK.findall(pagina):
        url = urljoin(base, html.unescape(href.strip()))
        if urlsplit(url).scheme not in ("http", "https") or dominio(urlsplit(url).hostname) != dom:
            continue
        url = normaliza(url)
        notas[url] = max(notas.get(url, 0), nota(url, visivel(texto)))
    bons = sorted((u for u, n in notas.items() if n >= 2), key=lambda u: -notas[u])
    if not bons:
        bons = sorted((u for u, n in notas.items() if n == 1), key=lambda u: -notas[u])[:2]
    return [u for u in bons if u != normaliza(base)][:MAX_PAGINAS]


def robots_de(sessao, base):
    rp = urllib.robotparser.RobotFileParser()
    try:
        r = sessao.get(urljoin(base, "/robots.txt"), timeout=TIMEOUT)
        if r.status_code in (401, 403):
            rp.disallow_all = True
        elif r.status_code >= 400:
            rp.allow_all = True
        else:
            rp.parse(r.text.splitlines())
    except requests.RequestException:
        rp.allow_all = True
    finally:
        time.sleep(PAUSA)
    return rp


def baixa(sessao, url):
    try:
        r = sessao.get(url, timeout=TIMEOUT, allow_redirects=True)
    except requests.exceptions.SSLError as e:
        return {"url": url, "erro": "erro_ssl", "detalhe": f"certificado: {str(e)[:100]}"}
    except requests.RequestException as e:
        return {"url": url, "erro": "erro", "detalhe": f"{type(e).__name__}: {str(e)[:100]}"}
    finally:
        time.sleep(PAUSA)
    tipo = r.headers.get("content-type", "")
    if "charset" not in tipo.lower():
        r.encoding = r.apparent_encoding  # sem charset no cabeçalho, o requests supõe latin-1
    pagina = r.text if ("html" in tipo or not tipo) else ""
    out = {"url": url, "url_final": r.url, "status": r.status_code, "html": pagina}
    if r.status_code in (401, 403, 429):
        out.update(erro="bloqueado", detalhe=f"HTTP {r.status_code}")
    elif r.status_code >= 400:
        out.update(erro="erro", detalhe=f"HTTP {r.status_code}")
    return out


def analisa(pagina):
    t = visivel(pagina)
    achados = taxas_perto_de_cdb(t, margem=70)
    scripts = " ".join(re.findall(r"<script\b.*?</script>", pagina, flags=re.S | re.I))
    return {"chars": len(t), "n_cdb": len(CDB.findall(t)), "taxas": list(dict.fromkeys(tx for tx, _, _ in achados)),
            "contexto": achados[0][1] if achados else None, "pct_cdi": list(dict.fromkeys(PCT_CDI.findall(t)))[:5],
            "cdb_no_script": bool(CDB.search(scripts))}


def varre_site(sessao, site):
    url = site.strip().lower()
    url = url if url.startswith("http") else "https://" + url
    rp = robots_de(sessao, url)
    if not rp.can_fetch(AGENTE_ROBOTS, url):
        return {"classe": "robots_proibe", "url_final": url, "detalhe": "robots.txt não permite a página inicial",
                "paginas": []}
    inicio = baixa(sessao, url)
    paginas = [inicio]
    if inicio.get("erro"):
        return {"classe": inicio["erro"], "url_final": inicio.get("url_final", url), "detalhe": inicio["detalhe"],
                "paginas": paginas}
    final = inicio["url_final"]
    rp_final = rp if dominio(urlsplit(final).hostname) == dominio(urlsplit(url).hostname) else robots_de(sessao, final)
    cands = links_candidatos(inicio["html"], final) or [urljoin(final, c) for c in CAMINHOS_PADRAO]
    pulados = 0
    for c in cands:
        if rp_final.can_fetch(AGENTE_ROBOTS, c):
            paginas.append(baixa(sessao, c))
        else:
            pulados += 1
    analises = [(p, analisa(p["html"])) for p in paginas if not p.get("erro") and p.get("html")]
    com_taxa = [(p, a) for p, a in analises if a["taxas"]]
    com_cdb = sorted([(p, a) for p, a in analises if a["n_cdb"]], key=lambda pa: -pa[1]["n_cdb"])
    detalhe = f"{pulados} página(s) proibidas pelo robots.txt" if pulados else None
    base = {"url_final": final, "paginas": paginas, "detalhe": detalhe}
    if com_taxa:
        p, a = com_taxa[0]
        taxas = list(dict.fromkeys(t for _, x in com_taxa for t in x["taxas"]))
        return {**base, "classe": "taxa_publica", "url_cdb": p["url_final"], "taxas": taxas, "contexto": a["contexto"]}
    if com_cdb:
        return {**base, "classe": "cdb_sem_taxa", "url_cdb": com_cdb[0][0]["url_final"]}
    pct = list(dict.fromkeys(t for _, a in analises for t in a["pct_cdi"]))
    if pct:
        return {**base, "classe": "rende_sem_cdb", "taxas": pct}
    if max((a["chars"] for _, a in analises), default=0) < 600 or any(a["cdb_no_script"] for _, a in analises):
        return {**base, "classe": "precisa_navegador"}
    return {**base, "classe": "sem_cdb"}


def emissores(con):
    return con.execute("""
        WITH sites AS (SELECT cnpj8, any_value(site) AS site FROM bcb_instituicoes
                       WHERE data_coleta = (SELECT max(data_coleta) FROM bcb_instituicoes) GROUP BY cnpj8)
        SELECT t.cnpj8, t.nome, t.situacao, t.deposito_prazo, s.site
        FROM cobertura_cdb t LEFT JOIN sites s USING (cnpj8)
        WHERE t.data_of = (SELECT max(data_of) FROM cobertura_cdb) AND t.situacao <> 'sem_deposito_a_prazo'
        ORDER BY t.deposito_prazo DESC NULLS LAST""").fetchall()


def chave_site(site):
    """Só o domínio: o cadastro às vezes traz o caminho de uma página de chat ou ouvidoria."""
    s = re.sub(r"^https?://", "", (site or "").strip().lower())
    return s.split("/")[0].split("?")[0].removeprefix("www.")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=date.fromisoformat, default=date.today(), help="data da varredura")
    args = ap.parse_args()
    with duckdb.connect(str(BASE), read_only=True) as con:
        lista = [(c, n, sit, saldo, SITE_CORRIGIDO.get(c, site)) for c, n, sit, saldo, site in emissores(con)]
    sessao = requests.Session()
    sessao.headers.update({**HEADERS, "Accept-Language": "pt-BR,pt;q=0.9"})
    pasta = pasta_do_dia(args.data) / "sites_emissores"
    por_site = {}
    sites = list(dict.fromkeys(chave_site(s) for *_, s in lista if s and not any(x in s.lower() for x in SEM_SITE)))
    print(f"{len(lista)} emissores em N; {len(sites)} sites distintos para ler")
    for i, k in enumerate(sites, 1):
        res = varre_site(sessao, k)
        grava_gz(pasta / f"{re.sub(r'[^a-z0-9.]+', '_', k)}.json.gz",
                 {"site": k, "data": str(args.data), **{x: v for x, v in res.items()}})
        por_site[k] = res
        print(f"  {i:3}/{len(sites)} {k[:34]:34} {res['classe']:17} {'; '.join(res.get('taxas', []))[:60]}", flush=True)
    linhas = []
    for cnpj8, nome, situacao, saldo, site in lista:
        r = por_site.get(chave_site(site)) if site else None
        if not r:
            r = {"classe": "sem_site", "detalhe": f"site no cadastro do BCB: {site or 'vazio'}", "paginas": []}
        linhas.append({
            "cnpj8": cnpj8, "nome": nome, "situacao_cobertura": situacao,
            "deposito_prazo": "" if saldo is None else f"{saldo:.0f}", "site_bcb": site or "",
            "url_final": r.get("url_final", ""), "classe": r["classe"], "url_cdb": r.get("url_cdb", ""),
            "taxas": "; ".join(r.get("taxas", [])[:10]), "contexto": (r.get("contexto") or "")[:200],
            "paginas_lidas": sum(1 for p in r["paginas"] if p.get("html")), "detalhe": r.get("detalhe") or "",
            "verificado_em": str(args.data)})
    with SAIDA.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUNAS)
        w.writeheader()
        w.writerows(linhas)
    print(f"\nGravado {SAIDA.relative_to(RAIZ)}: {len(linhas)} emissores")
    for classe, n in Counter(x["classe"] for x in linhas).most_common():
        print(f"  {n:4}  {classe}")


if __name__ == "__main__":
    main()
