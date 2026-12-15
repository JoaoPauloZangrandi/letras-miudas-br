"""Passo 1: coletor dos dados abertos do Open Finance, renda fixa bancária (CDB, RDB, LCI, LCA).

Uso:
    uv run python -m coleta.openfinance                  # baixa hoje, grava o bruto, carrega a base
    uv run python -m coleta.openfinance --sem-baixar     # recarrega a base a partir do bruto de hoje
    uv run python -m coleta.openfinance --data 2026-12-15 --sem-baixar

O que faz, nesta ordem:
  1. Lê o diretório público de participantes e guarda a cópia do dia.
  2. Para cada endpoint distinto da família, pagina até o fim e guarda TODAS as respostas no
     bruto (um .json.gz por endpoint). Nada é descartado nesta etapa.
  3. Normaliza cada produto numa linha da tabela `of_rfb` (DuckDB) e guarda a linha original em
     `linha_json`, para nenhum campo se perder.
  4. Registra a cobertura de cada endpoint em `of_cobertura`: ok ou erro, páginas, linhas, total
     declarado e se é espelho de outro endpoint. Depois imprime o resumo.

Paginação, medida em 15/12/2026:
  - a maioria aceita page-size=1000;
  - Bradesco, Sicoob e Ágora ignoram o pedido e devolvem 25 por página;
  - Mercado Pago, PagBank, Sicredi e Stone devolvem tudo de uma vez;
  - em vários servidores o links.next aparece até na última página;
  - Nubank e Sisprime declaram totalRecords=1, mas entregam 26 e 3 linhas.
  - o Bradesco (e a Ágora, mesma infraestrutura) ignora a paginação: qualquer página, até o
    próprio links.next, devolve a página 1. É um defeito do servidor, e o produto que falta fica
    registrado como lacuna na cobertura.
Por isso o total declarado não serve para decidir quando parar: o coletor segue até uma página
vazia ou repetida e usa o total declarado só para classificar a cobertura (completo, completo
com total errado, incompleto com N faltando, falhou).

Espelhos: marcas do mesmo grupo podem publicar exatamente os mesmos produtos em URLs
diferentes (ex.: XP e XP Empresas). Nada é apagado: o endpoint repetido recebe `espelho_de`, e
a view `of_rfb_unico` exclui os espelhos para contagens sem dupla contagem.

Idempotente: rodar de novo no mesmo dia substitui o bruto e as linhas daquela data.
"""
import argparse
import gzip
import hashlib
import json
import re
import time
from datetime import date, datetime
from pathlib import Path

import duckdb

from coleta.http import get_json

RAIZ = Path(__file__).resolve().parents[1]
DADOS = RAIZ / "dados"
BASE = DADOS / "letras.duckdb"
DIRETORIO = "https://data.directory.openbankingbrasil.org.br/participants"
FAMILIA = "opendata-investments_bank-fixed-incomes"
PASTA_FAMILIA = "bank-fixed-incomes"
PAGE_SIZE = 1000
PAUSA = 0.3  # segundos entre páginas do mesmo endpoint
LIMITE_PAGINAS = 2000


# ---------- utilidades ----------

def pasta_do_dia(dia):
    return DADOS / "raw" / dia.isoformat()


def grava_gz(caminho, obj):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(caminho, "wt", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)


def le_gz(caminho):
    with gzip.open(caminho, "rt", encoding="utf-8") as f:
        return json.load(f)


def slug(url):
    s = re.sub(r"^https?://", "", url).replace("/opendata-investments/v1/bank-fixed-incomes", "")
    return re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-").lower()


def so_digitos(x):
    return re.sub(r"\D", "", x) if isinstance(x, str) else None


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def inteiro(x):
    try:
        return int(x)
    except (TypeError, ValueError):
        return None


def hash_json(obj):
    return hashlib.sha1(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


# ---------- 1. diretório ----------

def endpoints(orgs, familia=FAMILIA):
    """Uma entrada por URL distinta, com todas as marcas que a publicam."""
    por_url = {}
    for org in orgs:
        for srv in org.get("AuthorisationServers") or []:
            for api in srv.get("ApiResources") or []:
                if api.get("ApiFamilyType") != familia:
                    continue
                for ep in api.get("ApiDiscoveryEndpoints") or []:
                    url = ep.get("ApiEndpoint")
                    if not url:
                        continue
                    item = por_url.setdefault(url, {
                        "url": url,
                        "marcas": [],
                        "organizacao": org.get("OrganisationName"),
                        "cnpj_organizacao": so_digitos(org.get("RegistrationNumber")),
                        "versao_api": api.get("ApiVersion"),
                    })
                    marca = srv.get("CustomerFriendlyName")
                    if marca and marca not in item["marcas"]:
                        item["marcas"].append(marca)
    for item in por_url.values():
        item["marcas"].sort(key=str.lower)
    return sorted(por_url.values(), key=lambda x: x["marcas"][0].lower() if x["marcas"] else x["url"])


# ---------- 2. paginação ----------

def baixa_endpoint(ep):
    """Pagina um endpoint até o fim real. Devolve o registro bruto com todas as respostas úteis.

    Não para no total declarado: segue até uma página vazia ou repetida, para que um servidor
    que declare menos do que tem não esconda produtos (custa uma requisição a mais). Um erro
    ao pedir além do total declarado não invalida o que já veio: vira `aviso`.
    """
    t0 = time.perf_counter()
    reg = {**ep, "coletado_em": datetime.now().isoformat(timespec="seconds"),
           "page_size": PAGE_SIZE, "paginas": [], "erro": None, "aviso": None, "parada": None}
    vistas, acumulado, total = set(), 0, None
    for pagina in range(1, LIMITE_PAGINAS + 1):
        if pagina > 1:
            time.sleep(PAUSA)
        try:
            j = get_json(ep["url"], params={"page": pagina, "page-size": PAGE_SIZE})
        except Exception as e:  # noqa: BLE001 - a falha vira linha da cobertura
            msg = f"{type(e).__name__}: {e}"[:300]
            if total is not None and acumulado >= total:
                reg["parada"], reg["aviso"] = "erro_alem_do_total", msg
            else:
                reg["erro"] = msg
            break
        if pagina == 1:
            total = inteiro((j.get("meta") or {}).get("totalRecords"))
        dados = j.get("data") or []
        if not dados:
            reg["parada"] = "pagina_vazia"
            reg["meta_da_parada"] = j.get("meta")
            break
        assinatura = hash_json(dados)
        if assinatura in vistas:
            reg["parada"] = "pagina_repetida"
            break
        vistas.add(assinatura)
        reg["paginas"].append({"pagina": pagina, "meta": j.get("meta"),
                               "links": j.get("links"), "data": dados})
        acumulado += len(dados)
    else:
        reg["parada"] = "limite_de_paginas"
    reg["segundos"] = round(time.perf_counter() - t0, 1)
    return reg


def baixa_tudo(dia):
    orgs = get_json(DIRETORIO)
    grava_gz(pasta_do_dia(dia) / "diretorio.json.gz", orgs)
    eps = endpoints(orgs)
    print(f"Diretório: {len(orgs)} organizações; {len(eps)} endpoints distintos de {FAMILIA}")
    registros = []
    for i, ep in enumerate(eps, 1):
        reg = baixa_endpoint(ep)
        grava_gz(pasta_do_dia(dia) / PASTA_FAMILIA / f"{slug(ep['url'])}.json.gz", reg)
        linhas = sum(len(p["data"]) for p in reg["paginas"])
        situacao = f"ERRO {reg['erro'][:70]}" if reg["erro"] else f"{len(reg['paginas'])} pág., {linhas} linhas"
        print(f"  [{i:2}/{len(eps)}] {ep['marcas'][0][:34]:34} {situacao} ({reg['segundos']}s)")
        registros.append(reg)
    return registros


def le_bruto(dia):
    pasta = pasta_do_dia(dia) / PASTA_FAMILIA
    if not pasta.exists():
        raise SystemExit(f"Não há bruto em {pasta}. Rode sem --sem-baixar.")
    return [le_gz(p) for p in sorted(pasta.glob("*.json.gz"))]


# ---------- 3. normalização ----------

COLUNAS_RFB = [
    ("data_coleta", "DATE"), ("endpoint", "VARCHAR"), ("marcas", "VARCHAR"), ("organizacao", "VARCHAR"),
    ("pagina", "INTEGER"), ("posicao", "INTEGER"),
    ("participante_nome", "VARCHAR"), ("participante_marca", "VARCHAR"),
    ("participante_cnpj", "VARCHAR"), ("participante_url", "VARCHAR"),
    ("emissor_cnpj", "VARCHAR"), ("emissor_nome", "VARCHAR"),
    ("tipo", "VARCHAR"), ("indexador", "VARCHAR"), ("indexador_info", "VARCHAR"),
    ("taxa_min", "DOUBLE"), ("taxa_max", "DOUBLE"),
    ("f1_taxa", "DOUBLE"), ("f1_ops", "DOUBLE"), ("f2_taxa", "DOUBLE"), ("f2_ops", "DOUBLE"),
    ("f3_taxa", "DOUBLE"), ("f3_ops", "DOUBLE"), ("f4_taxa", "DOUBLE"), ("f4_ops", "DOUBLE"),
    ("valor_minimo", "DOUBLE"), ("prazo_faixa", "VARCHAR"), ("carencia_faixa", "VARCHAR"),
    ("resgate", "VARCHAR"), ("publico", "VARCHAR"),
    ("n_faixas_vazias", "INTEGER"), ("soma_ops", "DOUBLE"), ("linha_json", "VARCHAR"),
]


def normaliza_produto(p):
    """Um produto do JSON -> dicionário com as colunas analíticas (sem as de origem)."""
    part = p.get("participant") or {}
    idx = p.get("index") or {}
    taxa = idx.get("issueRemunerationRate") or {}
    cond = p.get("investmentConditions") or {}
    faixas = {}
    for f in taxa.get("prices") or []:
        m = re.match(r"(\d)_FAIXA", str(f.get("interval", "")))
        if m:
            faixas[int(m.group(1))] = (num(f.get("value")), num(f.get("operationRate")))
    linha = {
        "participante_nome": part.get("name"), "participante_marca": part.get("brand"),
        "participante_cnpj": so_digitos(part.get("cnpjNumber")),
        "participante_url": part.get("urlComplementaryList"),
        "emissor_cnpj": so_digitos(p.get("issuerInstitutionCnpjNumber")),
        "emissor_nome": p.get("issuerInstitutionName"),
        "tipo": p.get("investmentType"), "indexador": idx.get("indexer"),
        "indexador_info": idx.get("indexerAdditionalInfo"),
        "taxa_min": num(taxa.get("minimum")), "taxa_max": num(taxa.get("maximum")),
        "valor_minimo": num(cond.get("minimumAmount")),
        "prazo_faixa": cond.get("expirationPeriod"), "carencia_faixa": cond.get("gracePeriod"),
        "resgate": cond.get("redemptionTerm"), "publico": p.get("targetAudience"),
    }
    vazias, soma = 0, 0.0
    for k in range(1, 5):
        valor, ops = faixas.get(k, (None, None))
        linha[f"f{k}_taxa"], linha[f"f{k}_ops"] = valor, ops
        if not valor and not ops:
            vazias += 1
        soma += ops or 0.0
    linha["n_faixas_vazias"] = vazias
    linha["soma_ops"] = round(soma, 6)
    linha["linha_json"] = json.dumps(p, ensure_ascii=False, sort_keys=True)
    return linha


def linhas_do_registro(reg, dia):
    origem = {"data_coleta": dia, "endpoint": reg["url"], "marcas": " | ".join(reg["marcas"]),
              "organizacao": reg["organizacao"]}
    for pag in reg["paginas"]:
        for pos, p in enumerate(pag["data"]):
            yield {**origem, "pagina": pag["pagina"], "posicao": pos, **normaliza_produto(p)}


def assinatura_produtos(reg):
    """Hash do conjunto de produtos sem o bloco `participant` e sem depender da ordem.

    Dois endpoints com a mesma assinatura publicam a mesma prateleira.
    """
    itens = sorted(hash_json({k: v for k, v in p.items() if k != "participant"})
                   for pag in reg["paginas"] for p in pag["data"])
    return hashlib.sha1("".join(itens).encode()).hexdigest() if itens else None


def situacao(ok, linhas, total):
    """Classifica a cobertura de um endpoint e diz quantos produtos faltam, se faltam."""
    if not ok:
        return "falhou", None
    if total is None:
        return "sem_total_declarado", None
    if linhas == total:
        return "completo", 0
    if linhas > total:
        return "completo_total_errado", 0  # o servidor entrega mais do que declara
    return "incompleto", total - linhas


def cobertura(registros, dia):
    linhas = []
    for reg in registros:
        produtos = [p for pag in reg["paginas"] for p in pag["data"]]
        primeira_meta = (reg["paginas"][0]["meta"] if reg["paginas"] else reg.get("meta_da_parada")) or {}
        total = inteiro(primeira_meta.get("totalRecords"))
        sit, faltam = situacao(reg["erro"] is None, len(produtos), total)
        linhas.append({
            "data_coleta": dia, "familia": FAMILIA, "endpoint": reg["url"],
            "marcas": " | ".join(reg["marcas"]), "organizacao": reg["organizacao"],
            "cnpj_organizacao": reg.get("cnpj_organizacao"),
            "ok": reg["erro"] is None, "situacao": sit, "faltam": faltam,
            "erro": reg["erro"], "aviso": reg.get("aviso"), "parada": reg["parada"],
            "paginas": len(reg["paginas"]), "linhas": len(produtos),
            "linhas_distintas": len({hash_json(p) for p in produtos}),
            "total_declarado": total,
            "assinatura": assinatura_produtos(reg) if reg["erro"] is None else None,
            "espelho_de": None, "segundos": reg.get("segundos"),
        })
    # espelho: mesma assinatura de outro endpoint; o canônico é o de primeira marca em ordem alfabética
    canonico = {}
    for c in sorted(linhas, key=lambda x: x["marcas"].lower()):
        if not c["assinatura"]:
            continue
        if c["assinatura"] in canonico:
            c["espelho_de"] = canonico[c["assinatura"]]
        else:
            canonico[c["assinatura"]] = c["marcas"].split(" | ")[0]
    return linhas


# ---------- 4. carga ----------

COLUNAS_COBERTURA = [
    ("data_coleta", "DATE"), ("familia", "VARCHAR"), ("endpoint", "VARCHAR"), ("marcas", "VARCHAR"),
    ("organizacao", "VARCHAR"), ("cnpj_organizacao", "VARCHAR"), ("ok", "BOOLEAN"),
    ("situacao", "VARCHAR"), ("faltam", "INTEGER"), ("erro", "VARCHAR"), ("aviso", "VARCHAR"),
    ("parada", "VARCHAR"), ("paginas", "INTEGER"), ("linhas", "INTEGER"), ("linhas_distintas", "INTEGER"),
    ("total_declarado", "INTEGER"), ("assinatura", "VARCHAR"), ("espelho_de", "VARCHAR"),
    ("segundos", "DOUBLE"),
]


def ddl(nome, colunas):
    return f"CREATE TABLE IF NOT EXISTS {nome} ({', '.join(f'{c} {t}' for c, t in colunas)})"


def insere(con, tabela, colunas, linhas):
    nomes = [c for c, _ in colunas]
    marcadores = ", ".join("?" for _ in nomes)
    con.executemany(f"INSERT INTO {tabela} ({', '.join(nomes)}) VALUES ({marcadores})",
                    [[linha[n] for n in nomes] for linha in linhas])


def carrega(registros, dia):
    BASE.parent.mkdir(parents=True, exist_ok=True)
    produtos = [linha for reg in registros for linha in linhas_do_registro(reg, dia)]
    cob = cobertura(registros, dia)
    with duckdb.connect(str(BASE)) as con:
        con.execute(ddl("of_rfb", COLUNAS_RFB))
        con.execute(ddl("of_cobertura", COLUNAS_COBERTURA))
        con.execute("""
            CREATE OR REPLACE VIEW of_rfb_unico AS
            SELECT r.* FROM of_rfb r
            JOIN of_cobertura c ON c.data_coleta = r.data_coleta AND c.endpoint = r.endpoint
            WHERE c.espelho_de IS NULL
        """)
        con.execute("BEGIN")
        con.execute("DELETE FROM of_rfb WHERE data_coleta = ?", [dia])
        con.execute("DELETE FROM of_cobertura WHERE data_coleta = ? AND familia = ?", [dia, FAMILIA])
        insere(con, "of_rfb", COLUNAS_RFB, produtos)
        insere(con, "of_cobertura", COLUNAS_COBERTURA, cob)
        con.execute("COMMIT")
    return len(produtos)


# ---------- 5. resumo de cobertura ----------

def resumo(dia):
    with duckdb.connect(str(BASE), read_only=True) as con:
        def q(sql):
            return con.execute(sql, [dia]).fetchall()

        print(f"\n=== Cobertura em {dia} — {FAMILIA} ===")
        sits = q("SELECT situacao, count(*) FROM of_cobertura WHERE data_coleta = ? GROUP BY 1 ORDER BY 2 DESC")
        print("Endpoints: " + ", ".join(f"{s} {n}" for s, n in sits))
        for marcas, sit, linhas, tot, faltam, erro in q("""
                SELECT marcas, situacao, linhas, total_declarado, faltam, erro FROM of_cobertura
                WHERE data_coleta = ? AND situacao <> 'completo' ORDER BY situacao, marcas"""):
            if sit == "falhou":
                print(f"  FALHOU        {marcas}: {erro[:100]}")
            elif sit == "incompleto":
                print(f"  INCOMPLETO    {marcas}: coletados {linhas} de {tot} declarados (faltam {faltam})")
            elif sit == "completo_total_errado":
                print(f"  total errado  {marcas}: entrega {linhas}, mas declara {tot}")
            else:
                print(f"  {sit}  {marcas}: {linhas} linhas")
        for marcas, aviso in q("SELECT marcas, aviso FROM of_cobertura WHERE data_coleta = ? AND aviso IS NOT NULL ORDER BY 1"):
            print(f"  aviso         {marcas}: {aviso[:100]}")
        coletados, faltam = q("SELECT sum(linhas), coalesce(sum(faltam), 0) FROM of_cobertura WHERE data_coleta = ?")[0]
        sem_acesso, = q("SELECT count(*) FROM of_cobertura WHERE data_coleta = ? AND NOT ok")[0]
        print(f"Produtos coletados: {coletados}; faltam {faltam} em endpoints incompletos; "
              f"{sem_acesso} endpoint(s) sem acesso (quantidade desconhecida)")

        print("\nEspelhos (mesma prateleira publicada em outra URL):")
        for marcas, de in q("SELECT marcas, espelho_de FROM of_cobertura WHERE data_coleta = ? AND espelho_de IS NOT NULL ORDER BY 1") or [("(nenhum)", "")]:
            print(f"  {marcas} = {de}" if de else f"  {marcas}")

        bruto, = q("SELECT count(*) FROM of_rfb WHERE data_coleta = ?")[0]
        n, distrib, emissores = q("""SELECT count(*), count(DISTINCT participante_cnpj), count(DISTINCT emissor_cnpj)
                                     FROM of_rfb_unico WHERE data_coleta = ?""")[0]
        print(f"\nProdutos: {bruto} linhas no total; {n} sem espelhos; "
              f"{distrib} distribuidores (CNPJ) e {emissores} emissores distintos (CNPJ)")

        for titulo, col in [("tipo", "tipo"), ("indexador", "indexador"), ("faixa de prazo", "prazo_faixa"),
                            ("liquidez", "resgate"), ("público", "publico")]:
            linhas = q(f"SELECT coalesce({col}, '(vazio)'), count(*) FROM of_rfb_unico WHERE data_coleta = ? GROUP BY 1 ORDER BY 2 DESC")
            print(f"  por {titulo}: " + ", ".join(f"{k} {v}" for k, v in linhas))

        print("\nEmissores distintos por endpoint (sem espelhos):")
        for marcas, emis, prod in q("""SELECT split_part(marcas, ' | ', 1), count(DISTINCT emissor_cnpj), count(*)
                                       FROM of_rfb_unico WHERE data_coleta = ? GROUP BY 1 ORDER BY 2 DESC, 3 DESC"""):
            print(f"  {marcas[:36]:36} {emis:4} emissores  {prod:6} produtos")

        qual = q("""SELECT count(*) FILTER (WHERE taxa_max = 0), count(*) FILTER (WHERE taxa_min > taxa_max),
                           count(*) FILTER (WHERE n_faixas_vazias > 0), count(*) FILTER (WHERE emissor_cnpj IS NULL OR emissor_cnpj = '')
                    FROM of_rfb_unico WHERE data_coleta = ?""")[0]
        print(f"\nQualidade (sem espelhos): máximo = 0 em {qual[0]}; mínimo > máximo em {qual[1]}; "
              f"alguma faixa vazia em {qual[2]}; sem CNPJ do emissor em {qual[3]}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=date.fromisoformat, default=date.today(),
                    help="data da coleta (AAAA-MM-DD); padrão: hoje")
    ap.add_argument("--sem-baixar", action="store_true",
                    help="não acessa a rede: recarrega a base a partir do bruto da data")
    args = ap.parse_args()
    registros = le_bruto(args.data) if args.sem_baixar else baixa_tudo(args.data)
    n = carrega(registros, args.data)
    print(f"\nCarregadas {n} linhas em {BASE.relative_to(RAIZ)}")
    resumo(args.data)


if __name__ == "__main__":
    main()
