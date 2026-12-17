"""Auditoria 2: baixa de novo, com um cliente independente, os endpoints de renda fixa bancária e
compara o conjunto de registros (com repetição) de cada endpoint com o bruto do dia.
Uso: uv run python auditoria/audita_api.py [AAAA-MM-DD]  (padrão: hoje; ~5 min, ~300 requisições)

Independente do coletor: lê o diretório por conta própria, pagina com page-size=100 (o coletor usa
1000, ou 25 quando 1000 falha) e para em página vazia, página repetida ou além de totalPages.
Sequencial, com pausa, mesmo User-Agent do projeto. Grava o que baixou em dados/auditoria/api_<data>/.
"""
import gzip
import hashlib
import json
import sys
import time
from collections import Counter
from datetime import date
from pathlib import Path

import truststore

truststore.inject_into_ssl()
import requests  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
AQUI = Path(__file__).resolve().parent
DIA = sys.argv[1] if len(sys.argv) > 1 else date.today().isoformat()
FAMILIA = "opendata-investments_bank-fixed-incomes"
PAGE_SIZE = 100
PAUSA = 0.5
S = requests.Session()
S.headers["User-Agent"] = "Mozilla/5.0 (letras-miudas-br; coleta de dados abertos)"


def canon(p):
    return json.dumps(p, sort_keys=True, ensure_ascii=False)


def get(url, params=None):
    for t in range(3):
        try:
            r = S.get(url, params=params, timeout=90)
            if r.status_code in (429, 500, 502, 503, 504) and t < 2:
                time.sleep(3 * (t + 1))
                continue
            return r
        except requests.exceptions.SSLError as e:
            return e
        except (requests.ConnectionError, requests.Timeout) as e:
            if t == 2:
                return e
            time.sleep(3 * (t + 1))


def endpoints():
    r = get("https://data.directory.openbankingbrasil.org.br/participants")
    orgs = r.json()
    urls = {}
    for org in orgs:
        for srv in org.get("AuthorisationServers") or []:
            for api in srv.get("ApiResources") or []:
                if api.get("ApiFamilyType") == FAMILIA:
                    for ep in api.get("ApiDiscoveryEndpoints") or []:
                        if ep.get("ApiEndpoint"):
                            urls.setdefault(ep["ApiEndpoint"], set()).add(srv.get("CustomerFriendlyName"))
    return urls


def baixa(url, page_size):
    regs, vistas, info = [], set(), {"paginas": 0, "total": None, "totalPages": None, "parada": None, "erro": None}
    for pagina in range(1, 3000):
        if pagina > 1:
            time.sleep(PAUSA)
        r = get(url, {"page": pagina, "page-size": page_size})
        if not isinstance(r, requests.Response):
            info["erro"] = f"{type(r).__name__}: {str(r)[:120]}"
            break
        if r.status_code != 200:
            info["erro"] = f"HTTP {r.status_code}"
            break
        j = r.json()
        meta = j.get("meta") or {}
        if pagina == 1:
            info["total"], info["totalPages"] = meta.get("totalRecords"), meta.get("totalPages")
        dados = j.get("data") or []
        if not dados:
            info["parada"] = "vazia"
            break
        h = hashlib.sha1(canon(dados).encode()).hexdigest()
        if h in vistas:
            info["parada"] = "repetida"
            break
        vistas.add(h)
        regs.extend(dados)
        info["paginas"] += 1
        tp = info["totalPages"]
        if isinstance(tp, int) and pagina >= tp and len(regs) >= (info["total"] or 0):
            # já passou da última página declarada e tem o total: pede só mais uma para conferir
            r2 = get(url, {"page": pagina + 1, "page-size": page_size})
            if isinstance(r2, requests.Response) and r2.status_code == 200:
                extra = (r2.json().get("data") or [])
                h2 = hashlib.sha1(canon(extra).encode()).hexdigest()
                if extra and h2 not in vistas:
                    regs.extend(extra)
                    info["paginas"] += 1
                    info["parada"] = "seguiu_alem"  # raro: continua no laço
                    vistas.add(h2)
                    continue
            info["parada"] = "fim_declarado"
            break
    return regs, info


def bruto_do_dia(url):
    from re import sub
    s = sub(r"^https?://", "", url)
    s = sub(r"/opendata-investments/v\d+/[a-z-]+$", "", s)
    nome = sub(r"[^A-Za-z0-9]+", "-", s).strip("-").lower()
    arq = RAIZ / "dados" / "raw" / DIA / "bank-fixed-incomes" / f"{nome}.json.gz"
    if not arq.exists():
        return None, None
    reg = json.load(gzip.open(arq, "rt", encoding="utf-8"))
    return [p for pag in reg["paginas"] for p in pag["data"]], reg


def main():
    saida = RAIZ / "dados" / "auditoria" / f"api_{DIA}"  # fora do git, como o resto de dados/
    saida.mkdir(parents=True, exist_ok=True)
    eps = endpoints()
    print(f"diretório agora: {len(eps)} endpoints de renda fixa bancária")
    brutos = {p.name for p in (RAIZ / "dados" / "raw" / DIA / "bank-fixed-incomes").glob("*.json.gz")}
    print(f"bruto de {DIA}: {len(brutos)} arquivos")
    resumo = []
    for i, (url, marcas) in enumerate(sorted(eps.items(), key=lambda x: sorted(x[1])[0].lower()), 1):
        t0 = time.perf_counter()
        regs, info = baixa(url, PAGE_SIZE)
        if info["erro"] and not regs and "HTTP 4" not in info["erro"]:
            pass
        if info["erro"] and "HTTP 4" in (info["erro"] or "") and info["paginas"] == 0:
            regs25, info25 = baixa(url, 25)  # page-size 100 recusado: tenta o padrão
            if not info25["erro"]:
                regs, info = regs25, dict(info25, obs="page-size 100 recusado; refeito com 25")
        with gzip.open(saida / (hashlib.sha1(url.encode()).hexdigest()[:10] + ".json.gz"), "wt", encoding="utf-8") as f:
            json.dump({"url": url, "marcas": sorted(marcas), "info": info, "data": regs}, f, ensure_ascii=False)
        bruto, reg = bruto_do_dia(url)
        a, b = Counter(map(canon, regs)), Counter(map(canon, bruto or []))
        so_api, so_bruto = sum((a - b).values()), sum((b - a).values())
        ok = (bruto is not None) and so_api == 0 and so_bruto == 0
        linha = (sorted(marcas)[0][:30], len(regs), info["total"], len(bruto) if bruto is not None else None,
                 so_api, so_bruto, info["parada"], info["erro"], round(time.perf_counter() - t0, 1))
        resumo.append((ok, linha))
        print(f"[{i:2}/{len(eps)}] {'OK ' if ok else 'DIF'} {linha[0]:30} api={linha[1]:6} declarado={str(linha[2]):6} "
              f"bruto={str(linha[3]):6} só_api={so_api} só_bruto={so_bruto} parada={info['parada']} erro={info['erro']} ({linha[8]}s)",
              flush=True)
    print("\nendpoints iguais ao bruto:", sum(ok for ok, _ in resumo), "de", len(resumo))


if __name__ == "__main__":
    main()
