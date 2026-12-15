"""Passo 0: testa quais fontes públicas respondem e com que frescor.

Uso:   uv run python fontes/teste_fontes.py
Saída: tabela no terminal + fontes/resultado_teste.json

Dois grupos:
  MVP        os endpoints públicos de renda fixa bancária do Open Finance (família
             opendata-investments_bank-fixed-incomes), descobertos no diretório de
             participantes. Sem login e sem consentimento: são dados abertos regulados.
  CANDIDATAS fontes dos passos seguintes: CDI (BCB/SGS, usado pelo motor no Passo 3),
             Tesouro Direto, cadastro de instituições do IF.data (BCB) e lista do FGC.
"""
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path

import truststore

# Vários bancos (Bradesco, Caixa, PagBank, Sicoob, Inter...) usam certificado da ICP-Brasil
# (raiz "Autoridade Certificadora Raiz Brasileira v10"). O Windows confia nela; a lista
# embutida do Python (certifi) não. truststore faz o Python usar o repositório do sistema.
# Num servidor Linux, a raiz da ICP-Brasil precisa estar instalada no sistema.
truststore.inject_into_ssl()

import requests  # noqa: E402 - precisa vir depois do inject_into_ssl()

DIRETORIO = "https://data.directory.openbankingbrasil.org.br/participants"
FAMILIA = "opendata-investments_bank-fixed-incomes"
HEADERS = {"User-Agent": "Mozilla/5.0 (letras-miudas-br; teste de fontes)"}
TIMEOUT = 30
SAIDA = Path(__file__).with_name("resultado_teste.json")


def get(url, **kw):
    return requests.get(url, headers=HEADERS, timeout=TIMEOUT, **kw)


# ---------- grupo MVP: Open Finance, renda fixa bancária ----------

def endpoints_renda_fixa():
    """Lê o diretório e devolve (n_organizacoes, [(marca, organizacao, url)]) sem URL repetida.

    Várias marcas do mesmo grupo apontam para o mesmo endpoint (ex.: Itaú, Íon e Itaú
    Empresas); a URL é a unidade testada.
    """
    r = get(DIRETORIO)
    r.raise_for_status()
    orgs = r.json()
    vistos, lista = set(), []
    for org in orgs:
        for srv in org.get("AuthorisationServers") or []:
            for api in srv.get("ApiResources") or []:
                if api.get("ApiFamilyType") != FAMILIA:
                    continue
                for ep in api.get("ApiDiscoveryEndpoints") or []:
                    url = ep.get("ApiEndpoint")
                    if url and url not in vistos:
                        vistos.add(url)
                        lista.append((srv.get("CustomerFriendlyName"), org.get("OrganisationName"), url))
    return len(orgs), sorted(lista, key=lambda x: (x[0] or "").lower())


def testa_endpoint(item):
    marca, org, url = item
    t0 = time.perf_counter()
    res = {"grupo": "MVP", "fonte": marca, "organizacao": org, "url": url}
    try:
        r = get(url)
        r.raise_for_status()
        j = r.json()
        linhas = len(j.get("data") or [])
        total = (j.get("meta") or {}).get("totalRecords")
        res.update(ok=True, linhas_pag1=linhas, total_registros=total,
                   detalhe=f"{linhas} linhas na pág. 1; totalRecords={total}")
    except Exception as e:  # noqa: BLE001 - qualquer falha vira linha do relatório
        res.update(ok=False, detalhe=f"{type(e).__name__}: {str(e)[:90]}")
    res["segundos"] = round(time.perf_counter() - t0, 1)
    return res


# ---------- grupo CANDIDATAS: cada teste devolve (amostra, data_mais_recente, aviso) ----------

def cdi():
    r = get("https://api.bcb.gov.br/dados/serie/bcdata.sgs.4389/dados/ultimos/1?formato=json")
    r.raise_for_status()
    d = r.json()[-1]
    return f"CDI {d['valor']}% a.a. (SGS 4389)", d["data"], None


def tesouro():
    r = get("https://www.tesourotransparente.gov.br/ckan/api/3/action/package_show"
            "?id=df56aa42-484a-4a59-8184-7676580c81e3")
    r.raise_for_status()
    csv = next(x for x in r.json()["result"]["resources"] if (x.get("format") or "").upper() == "CSV")
    return "CSV de preços e taxas (Tesouro Transparente)", csv.get("last_modified"), None


def trimestres_recentes(hoje, n):
    """Últimos n fins de trimestre fechados, do mais recente para trás (AAAAMM)."""
    ano, mes = hoje.year, (hoje.month - 1) // 3 * 3
    out = []
    for _ in range(n):
        if mes == 0:
            ano, mes = ano - 1, 12
        out.append(ano * 100 + mes)
        mes -= 3
    return out


def ifdata_cadastro():
    for am in trimestres_recentes(date.today(), 4):
        r = get("https://olinda.bcb.gov.br/olinda/servico/IFDATA/versao/v1/odata/"
                f"IfDataCadastro(AnoMes=@AnoMes)?@AnoMes={am}&$top=1&$format=json")
        r.raise_for_status()
        if r.json().get("value"):
            return "cadastro de instituições: CNPJ, segmento, conglomerado", str(am), None
    raise RuntimeError("nenhum dos últimos 4 trimestres tem dados")


def fgc():
    r = get("https://www.fgc.org.br/instituicoes-associadas-e-conglomerados")
    r.raise_for_status()
    aviso = ("a lista não vem no HTML (é carregada por JavaScript); "
             "descobrir a API da página quando esta fonte for usada")
    return "página de associadas responde", None, aviso


CANDIDATAS = [
    ("CDI diário (BCB SGS)", cdi),
    ("Tesouro Direto (taxas)", tesouro),
    ("IF.data cadastro (BCB)", ifdata_cadastro),
    ("FGC associadas", fgc),
]


def testa_candidata(nome, fn):
    t0 = time.perf_counter()
    res = {"grupo": "CANDIDATA", "fonte": nome}
    try:
        amostra, data_ref, aviso = fn()
        res.update(ok=True, detalhe=amostra, data_mais_recente=data_ref, aviso=aviso)
    except Exception as e:  # noqa: BLE001
        res.update(ok=False, detalhe=f"{type(e).__name__}: {str(e)[:90]}")
    res["segundos"] = round(time.perf_counter() - t0, 1)
    return res


# ---------- execução ----------

def main():
    inicio = datetime.now()
    n_orgs, eps = endpoints_renda_fixa()
    print(f"Diretório do Open Finance: {n_orgs} organizações; "
          f"{len(eps)} endpoints distintos de {FAMILIA}\n")

    with ThreadPoolExecutor(max_workers=12) as ex:  # 1 requisição por endpoint
        mvp = list(ex.map(testa_endpoint, eps))
    cand = [testa_candidata(n, f) for n, f in CANDIDATAS]

    print(f"{'':2} {'fonte':40} {'seg':>5}  detalhe")
    for r in mvp + cand:
        marca = "OK" if r["ok"] else "XX"
        extra = f"  [data: {r['data_mais_recente']}]" if r.get("data_mais_recente") else ""
        print(f"{marca:2} {(r['fonte'] or '?')[:40]:40} {r['segundos']:>5}  {r['detalhe']}{extra}")
        if r.get("aviso"):
            print(f"{'':49}aviso: {r['aviso']}")

    ok_mvp = sum(r["ok"] for r in mvp)
    ok_cand = sum(r["ok"] for r in cand)
    print(f"\nMVP (Open Finance, renda fixa bancária): {ok_mvp}/{len(mvp)} OK")
    print(f"Candidatas: {ok_cand}/{len(cand)} OK")

    SAIDA.write_text(json.dumps({
        "executado_em": inicio.isoformat(timespec="seconds"),
        "organizacoes_no_diretorio": n_orgs,
        "resumo": {"mvp_ok": ok_mvp, "mvp_total": len(mvp),
                   "candidatas_ok": ok_cand, "candidatas_total": len(cand)},
        "resultados": mvp + cand,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Resultado salvo em {SAIDA}")


if __name__ == "__main__":
    main()
