"""Passo 0: testa quais fontes públicas respondem e com que frescor.

Uso:   uv run python fontes/teste_fontes.py
Saída: tabela no terminal + fontes/resultado_teste.json

Dois grupos:
  OPEN FINANCE  os endpoints públicos das 5 famílias de investimentos (opendata-investments_*:
                renda fixa bancária, fundos, crédito privado, Tesouro e renda variável),
                descobertos no diretório de participantes. Sem login e sem consentimento:
                são dados abertos regulados. Uma requisição por endpoint.
  CANDIDATAS    demais fontes: CDI (BCB/SGS), Tesouro Direto, instituições em funcionamento
                (BCB), cadastro, depósitos a prazo e resumo do IF.data (BCB), lista do FGC, a
                prateleira pública da Nova Futura (destaques de renda fixa), as vitrines
                dos emissores (fontes/vitrines_emissores.csv) e as páginas de oferta dos
                distribuidores (fontes/promocoes.csv).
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
FAMILIAS = ["bank-fixed-incomes", "funds", "credit-fixed-incomes", "treasure-titles", "variable-incomes"]
HEADERS = {"User-Agent": "Mozilla/5.0 (letras-miudas-br; teste de fontes)"}
TIMEOUT = 30
SAIDA = Path(__file__).with_name("resultado_teste.json")


def get(url, **kw):
    return requests.get(url, headers=HEADERS, timeout=TIMEOUT, **kw)


# ---------- grupo OPEN FINANCE: as 5 famílias de investimentos ----------

def diretorio():
    r = get(DIRETORIO)
    r.raise_for_status()
    return r.json()


def endpoints_familia(orgs, familia):
    """[(familia, marca, organizacao, url)] sem URL repetida.

    Várias marcas do mesmo grupo apontam para o mesmo endpoint (ex.: Itaú, Íon e Itaú
    Empresas); a URL é a unidade testada.
    """
    vistos, lista = set(), []
    for org in orgs:
        for srv in org.get("AuthorisationServers") or []:
            for api in srv.get("ApiResources") or []:
                if api.get("ApiFamilyType") != f"opendata-investments_{familia}":
                    continue
                for ep in api.get("ApiDiscoveryEndpoints") or []:
                    url = ep.get("ApiEndpoint")
                    if url and url not in vistos:
                        vistos.add(url)
                        lista.append((familia, srv.get("CustomerFriendlyName"), org.get("OrganisationName"), url))
    return sorted(lista, key=lambda x: (x[1] or "").lower())


def testa_endpoint(item):
    familia, marca, org, url = item
    t0 = time.perf_counter()
    res = {"grupo": "OPEN FINANCE", "familia": familia, "fonte": marca, "organizacao": org, "url": url}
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


def bcb_instituicoes():
    base = "https://olinda.bcb.gov.br/olinda/servico/Instituicoes_em_funcionamento/versao/v1/odata/"
    n = {}
    for lista in ("SedesBancoComMultCE", "SedesSociedades"):
        r = get(base + lista + "?$format=json")
        r.raise_for_status()
        n[lista] = len(r.json()["value"])
    return (f"{n['SedesBancoComMultCE']} bancos e {n['SedesSociedades']} sociedades em funcionamento "
            "(atualização diária)"), None, None


def ifdata_deposito_prazo():
    # o $filter vai com %20: o Olinda recusa o espaço codificado como "+"
    for am in trimestres_recentes(date.today(), 4):
        r = get("https://olinda.bcb.gov.br/olinda/servico/IFDATA/versao/v1/odata/"
                "IfDataValores(AnoMes=@AnoMes,TipoInstituicao=@TipoInstituicao,Relatorio=@Relatorio)"
                f"?@AnoMes={am}&@TipoInstituicao=3&@Relatorio='3'&$format=json&$top=1"
                "&$filter=Conta%20eq%20'140225'")
        r.raise_for_status()
        if r.json().get("value"):
            return "saldo de depósitos a prazo por instituição (relatório Passivo)", str(am), None
    raise RuntimeError("nenhum dos últimos 4 trimestres tem dados")


def ifdata_resumo():
    # relatório 1 (Resumo) por conglomerado prudencial; a conta 79664 é o Índice de Basileia
    for am in trimestres_recentes(date.today(), 4):
        r = get("https://olinda.bcb.gov.br/olinda/servico/IFDATA/versao/v1/odata/"
                "IfDataValores(AnoMes=@AnoMes,TipoInstituicao=@TipoInstituicao,Relatorio=@Relatorio)"
                f"?@AnoMes={am}&@TipoInstituicao=1&@Relatorio='1'&$format=json&$top=1"
                "&$filter=Conta%20eq%20'79664'")
        r.raise_for_status()
        if r.json().get("value"):
            return "ativo, captações, PL e Índice de Basileia por conglomerado (relatório Resumo)", str(am), None
    raise RuntimeError("nenhum dos últimos 4 trimestres tem dados")


def fgc():
    r = get("https://www.fgc.org.br/instituicoes-associadas-e-conglomerados")
    r.raise_for_status()
    aviso = ("a lista é um painel do Power BI embutido (app.powerbi.com), sem dado aberto; "
             "o universo do CDB vem da lista do BCB")
    return "página de associadas responde", None, aviso


def novafutura_destaques():
    """Prateleira pública da Nova Futura (passo 4): linhas da tabela de ofertas em destaque."""
    r = get("https://www.novafutura.com.br/renda-fixa")
    r.raise_for_status()
    linhas = r.text.count('role="row"') - 1  # menos o cabeçalho
    if linhas < 5:
        raise RuntimeError(f"só {linhas} linhas na tabela de destaques (a página mudou?)")
    aviso = "só os destaques (a lista completa fica no portal, com login)"
    return f"{linhas} ofertas em destaque, sem login", None, aviso


def vitrines_emissores():
    """Vitrines dos emissores (passo 4): quantas da lista conferida mostram taxa de CDB hoje."""
    import csv
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from coleta.texto import taxas_perto_de_cdb, visivel
    with Path(__file__).with_name("vitrines_emissores.csv").open(encoding="utf-8") as f:
        lista = list(csv.DictReader(f))
    sem_taxa, falhas = [], []
    for x in lista:  # uma por vez, com pausa
        try:
            r = get(x["url"])
            r.raise_for_status()
            if "charset" not in r.headers.get("content-type", "").lower():
                r.encoding = r.apparent_encoding
            if not taxas_perto_de_cdb(visivel(r.text)):
                sem_taxa.append(x["emissor"])
        except requests.HTTPError as e:
            falhas.append(f"{x['emissor']} (HTTP {e.response.status_code})")
        except requests.RequestException as e:
            falhas.append(f"{x['emissor']} ({type(e).__name__})")
        time.sleep(1)
    ok = len(lista) - len(sem_taxa) - len(falhas)
    if not ok:
        raise RuntimeError("nenhuma vitrine mostrou taxa de CDB")
    avisos = ([f"sem taxa hoje: {', '.join(sem_taxa)}"] if sem_taxa else []) + (
        [f"não responderam: {', '.join(falhas)}"] if falhas else [])
    return f"{ok} de {len(lista)} vitrines com taxa de CDB", None, "; ".join(avisos) or None


def paginas_promocoes():
    """Páginas de oferta dos distribuidores (fontes/promocoes.csv): quantas mostram taxa de CDB hoje,
    pelo mesmo leitor da coleta. As de `minimo` 0 (página que não mostra CDB) só precisam responder."""
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from coleta.prateleiras import fontes, linhas_vitrine, permitido
    lista = {k: c for k, c in fontes().items() if c.get("campanha")}
    robots, com_taxa, sem_taxa, falhas = {}, 0, [], []
    for fonte, cfg in lista.items():  # uma por vez, com pausa
        try:
            if not permitido(cfg["url"], robots):
                falhas.append(f"{cfg['distribuidor']} (robots.txt não permite)")
                continue
            r = get(cfg["url"])
            r.raise_for_status()
            if "charset" not in r.headers.get("content-type", "").lower():
                r.encoding = r.apparent_encoding
            n = len(linhas_vitrine(fonte, cfg, {"html": r.text, "url_final": r.url}, date.today()))
            if n:
                com_taxa += 1
            elif cfg["minimo"]:
                sem_taxa.append(cfg["distribuidor"])
        except requests.HTTPError as e:
            falhas.append(f"{cfg['distribuidor']} (HTTP {e.response.status_code})")
        except requests.RequestException as e:
            falhas.append(f"{cfg['distribuidor']} ({type(e).__name__})")
        time.sleep(1)
    if not com_taxa:
        raise RuntimeError("nenhuma página de oferta mostrou taxa de CDB")
    avisos = ([f"sem taxa hoje: {', '.join(sem_taxa)}"] if sem_taxa else []) + (
        [f"não responderam: {', '.join(falhas)}"] if falhas else [])
    return f"{com_taxa} de {len(lista)} páginas com taxa de CDB", None, "; ".join(avisos) or None


CANDIDATAS = [
    ("CDI anualizado (BCB SGS 4389)", cdi),
    ("Tesouro Direto (taxas)", tesouro),
    ("BCB instituições em funcionamento", bcb_instituicoes),
    ("IF.data cadastro (BCB)", ifdata_cadastro),
    ("IF.data depósitos a prazo (BCB)", ifdata_deposito_prazo),
    ("IF.data resumo (BCB)", ifdata_resumo),
    ("FGC associadas", fgc),
    ("Nova Futura, destaques de renda fixa", novafutura_destaques),
    ("Vitrines dos emissores", vitrines_emissores),
    ("Páginas de oferta (promoções)", paginas_promocoes),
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
    orgs = diretorio()
    eps = [e for fam in FAMILIAS for e in endpoints_familia(orgs, fam)]
    print(f"Diretório do Open Finance: {len(orgs)} organizações; "
          f"{len(eps)} endpoints nas {len(FAMILIAS)} famílias de investimentos\n")

    with ThreadPoolExecutor(max_workers=12) as ex:  # 1 requisição por endpoint
        of = list(ex.map(testa_endpoint, eps))
    cand = [testa_candidata(n, f) for n, f in CANDIDATAS]

    print("Falhas no Open Finance (todas as demais responderam):")
    for r in of:
        if not r["ok"]:
            print(f"  XX {r['familia']:22} {(r['fonte'] or '?')[:32]:32} {r['detalhe']}")
    resumo_of = {}
    for fam in FAMILIAS:
        rs = [r for r in of if r["familia"] == fam]
        resumo_of[fam] = {"ok": sum(r["ok"] for r in rs), "total": len(rs)}
        print(f"  {fam:22} {resumo_of[fam]['ok']}/{resumo_of[fam]['total']} OK")

    print("\nCandidatas:")
    for r in cand:
        marca = "OK" if r["ok"] else "XX"
        extra = f"  [data: {r['data_mais_recente']}]" if r.get("data_mais_recente") else ""
        print(f"  {marca} {r['fonte'][:30]:30} {r['segundos']:>5}  {r['detalhe']}{extra}")
        if r.get("aviso"):
            print(f"  {'':39}aviso: {r['aviso']}")

    ok_of = sum(r["ok"] for r in of)
    ok_cand = sum(r["ok"] for r in cand)
    print(f"\nOpen Finance: {ok_of}/{len(of)} OK | Candidatas: {ok_cand}/{len(cand)} OK")

    SAIDA.write_text(json.dumps({
        "executado_em": inicio.isoformat(timespec="seconds"),
        "organizacoes_no_diretorio": len(orgs),
        "resumo": {"open_finance": resumo_of, "open_finance_ok": ok_of, "open_finance_total": len(of),
                   "candidatas_ok": ok_cand, "candidatas_total": len(cand)},
        "resultados": of + cand,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Resultado salvo em {SAIDA}")


if __name__ == "__main__":
    main()
