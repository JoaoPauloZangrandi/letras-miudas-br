"""Coletor dos dados abertos de investimentos do Open Finance (passos 1 e 2).

Famílias coletadas (opendata-investments_*) e onde caem na base:
  bank-fixed-incomes    renda fixa bancária (CDB, RDB, LCI, LCA): produtos      -> of_rfb
  funds                 fundos de investimento: produtos                         -> of_fundos
  credit-fixed-incomes  CRI, CRA, debêntures  \\  NÃO são produtos: só as taxas de
  treasure-titles       Tesouro Direto         >  custódia e de carregamento que cada  -> of_tarifas
  variable-incomes      renda variável        /   distribuidor cobra por tipo

Uso:
    uv run python -m coleta.openfinance                      # todas as famílias, hoje
    uv run python -m coleta.openfinance --familias funds     # só algumas (separadas por vírgula)
    uv run python -m coleta.openfinance --sem-baixar         # recarrega a base do bruto de hoje, sem rede
    uv run python -m coleta.openfinance --data 2026-12-15 --sem-baixar

O que faz, nesta ordem:
  1. Lê o diretório público de participantes e guarda a cópia do dia.
  2. Para cada endpoint distinto de cada família, pagina até o fim e guarda TODAS as respostas
     no bruto (um .json.gz por endpoint). Nada é descartado nesta etapa.
  3. Normaliza cada registro numa linha da tabela da família, com a linha original em
     `linha_json` para nenhum campo se perder.
  4. Registra a cobertura de cada endpoint em `of_cobertura` e imprime o resumo.

Paginação, medida em 15/12/2026:
  - a maioria aceita page-size=1000; Sicoob devolve 25 por página, mas pagina;
  - Mercado Pago, PagBank, Sicredi e Stone devolvem tudo de uma vez;
  - em vários servidores o links.next aparece até na última página;
  - Nubank e Sisprime declaram totalRecords=1, mas entregam 26 e 3 linhas;
  - a Caixa (fundos) corta page-size=1000 em 100 sem avisar e devolve o pedaço errado; com o
    page-size padrão (25) vem certo. Por isso, quando faltar registro, o coletor refaz com 25;
  - erro 5xx momentâneo acontece (Banco do Nordeste, Inter): falha desse tipo ganha uma 2ª
    tentativa no fim da família;
  - o Bradesco (e a Ágora, mesma infraestrutura) ignora a paginação: qualquer página, até o
    próprio links.next, devolve a página 1. É um defeito do servidor, e o que falta fica
    registrado como lacuna na cobertura.
Por isso o total declarado não decide quando parar: o coletor segue até uma página vazia ou
repetida e usa o total declarado só para classificar a cobertura.

Dados de exemplo: ASA e Guanabara publicam o exemplo da especificação ("Organização A1", CNPJ
13456789000112) no lugar de produtos reais. Essas linhas ficam com `exemplo = true`, e o endpoint
recebe a situação `so_dados_de_exemplo`.

Espelhos: marcas do mesmo grupo podem publicar exatamente os mesmos registros em URLs
diferentes (ex.: XP e XP Empresas). Nada é apagado: o endpoint repetido recebe `espelho_de`. As
views `of_rfb_unico`, `of_fundos_unico` e `of_tarifas_unico` excluem espelhos e dados de exemplo.

Idempotente: rodar de novo no mesmo dia substitui o bruto e as linhas daquela data e família.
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
PREFIXO_FAMILIA = "opendata-investments_"
PAGE_SIZE = 1000
PAUSA = 0.3  # segundos entre páginas do mesmo endpoint
LIMITE_PAGINAS = 2000
CNPJ_EXEMPLO = "13456789000112"  # CNPJ fictício do exemplo da especificação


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
    s = re.sub(r"^https?://", "", url)
    s = re.sub(r"/opendata-investments/v\d+/[a-z-]+$", "", s)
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


def d(x):
    """O próprio objeto se for dicionário; senão {}. Um campo fora do formato não derruba a carga
    (o valor original continua em `linha_json`)."""
    return x if isinstance(x, dict) else {}


# ---------- 1. diretório ----------

def endpoints(orgs, familia):
    """Uma entrada por URL distinta da família, com todas as marcas que a publicam."""
    por_url = {}
    for org in orgs:
        for srv in org.get("AuthorisationServers") or []:
            for api in srv.get("ApiResources") or []:
                if api.get("ApiFamilyType") != PREFIXO_FAMILIA + familia:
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
    """Pagina um endpoint com page-size grande; se vier menos do que o total declarado ou der
    erro, refaz com o page-size padrão da especificação (25) e fica com o resultado mais completo.

    Motivos (15/12/2026): a Caixa (fundos) corta page-size=1000 em 100 sem avisar e devolve o
    pedaço errado (72 de 172); o Inter (fundos) responde erro 500 a page-size >= 500. Com 25, os
    dois vêm completos.
    """
    reg = pagina_endpoint(ep, PAGE_SIZE)
    total = reg.get("total_declarado")
    incompleto = reg["erro"] is None and isinstance(total, int) and contar(reg) < total
    erro_recuperavel = reg["erro"] is not None and not reg["erro"].startswith("SSLError") \
        and not re.search(r"\b40[34]\b", reg["erro"])
    if incompleto or erro_recuperavel:
        reg25 = pagina_endpoint(ep, 25)
        if reg25["erro"] is None and (reg["erro"] is not None or contar(reg25) > contar(reg)):
            motivo = f"deu erro ({reg['erro'][:60]})" if reg["erro"] else f"trouxe {contar(reg)} de {total}"
            reg25["obs"] = f"page-size {PAGE_SIZE} {motivo}; refeito com 25"
            return reg25
    return reg


def contar(reg):
    return sum(len(p["data"]) for p in reg["paginas"])


def pagina_endpoint(ep, page_size):
    """Pagina um endpoint até o fim real. Devolve o registro bruto com todas as respostas úteis.

    Não para no total declarado: segue até uma página vazia ou repetida, para que um servidor
    que declare menos do que tem não esconda registros (custa uma requisição a mais). Um erro
    ao pedir além do total declarado não invalida o que já veio: vira `aviso`.
    """
    t0 = time.perf_counter()
    reg = {**ep, "coletado_em": datetime.now().isoformat(timespec="seconds"),
           "page_size": page_size, "paginas": [], "erro": None, "aviso": None, "parada": None,
           "total_declarado": None}
    vistas, acumulado, total = set(), 0, None
    for pagina in range(1, LIMITE_PAGINAS + 1):
        if pagina > 1:
            time.sleep(PAUSA)
        try:
            j = get_json(ep["url"], params={"page": pagina, "page-size": page_size})
        except Exception as e:  # noqa: BLE001 - a falha vira linha da cobertura
            msg = f"{type(e).__name__}: {e}"[:300]
            if total is not None and acumulado >= total:
                reg["parada"], reg["aviso"] = "erro_alem_do_total", msg
            else:
                reg["erro"] = msg
            break
        if pagina == 1:
            total = inteiro((j.get("meta") or {}).get("totalRecords"))
            reg["total_declarado"] = total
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


def baixa_tudo(dia, familias):
    orgs = get_json(DIRETORIO)
    grava_gz(pasta_do_dia(dia) / "diretorio.json.gz", orgs)
    print(f"Diretório: {len(orgs)} organizações")
    por_familia = {}
    for familia in familias:
        eps = endpoints(orgs, familia)
        print(f"\n{familia}: {len(eps)} endpoints distintos")
        registros = []
        for i, ep in enumerate(eps, 1):
            reg = baixa_endpoint(ep)
            print(f"  [{i:2}/{len(eps)}] {ep['marcas'][0][:34]:34} {descreve(reg)}")
            registros.append(reg)
        # segunda passada: falha que pode ser momentânea (5xx, tempo esgotado) ganha mais uma chance
        for i, reg in enumerate(registros):
            if transitorio(reg["erro"]):
                time.sleep(5)
                novo = baixa_endpoint({k: reg[k] for k in ("url", "marcas", "organizacao",
                                                           "cnpj_organizacao", "versao_api")})
                print(f"  2ª tentativa {reg['marcas'][0][:30]:30} {descreve(novo)}")
                if novo["erro"] is None:
                    novo["obs"] = f"recuperado na 2ª tentativa (1ª: {reg['erro'][:80]})"
                    registros[i] = novo
        for reg in registros:
            grava_gz(pasta_do_dia(dia) / familia / f"{slug(reg['url'])}.json.gz", reg)
        por_familia[familia] = registros
    return por_familia


def descreve(reg):
    if reg["erro"]:
        return f"ERRO {reg['erro'][:70]} ({reg['segundos']}s)"
    return f"{len(reg['paginas'])} pág., {contar(reg)} linhas ({reg['segundos']}s)"


def transitorio(erro):
    """Erro que pode passar sozinho: 5xx, 429 ou tempo esgotado (não certificado nem 403/404)."""
    if not erro or erro.startswith("SSLError"):
        return False
    return bool(re.search(r"\b(5\d\d|429)\b", erro)) or "Timeout" in erro or "ConnectionError" in erro


def le_bruto(dia, familias):
    por_familia = {}
    for familia in familias:
        pasta = pasta_do_dia(dia) / familia
        if not pasta.exists():
            raise SystemExit(f"Não há bruto em {pasta}. Rode sem --sem-baixar.")
        por_familia[familia] = [le_gz(p) for p in sorted(pasta.glob("*.json.gz"))]
    return por_familia


# ---------- 3. normalização ----------

def colunas_bandas(p):
    """Colunas de uma taxa publicada como mínimo, máximo e 4 faixas (mediana e % das operações)."""
    cols = [(f"{p}_min", "DOUBLE"), (f"{p}_max", "DOUBLE")]
    for k in range(1, 5):
        cols += [(f"{p}_f{k}", "DOUBLE"), (f"{p}_f{k}_ops", "DOUBLE")]
    return cols + [(f"{p}_faixas_vazias", "INTEGER"), (f"{p}_soma_ops", "DOUBLE")]


def bandas(obj, p):
    obj = d(obj)
    out = {f"{p}_min": num(obj.get("minimum")), f"{p}_max": num(obj.get("maximum"))}
    faixas = {}
    precos = obj.get("prices")
    for f in precos if isinstance(precos, list) else []:
        f = d(f)
        m = re.match(r"(\d)_FAIXA", str(f.get("interval", "")))
        if m:
            faixas[int(m.group(1))] = (num(f.get("value")), num(f.get("operationRate")))
    vazias, soma = 0, 0.0
    for k in range(1, 5):
        valor, ops = faixas.get(k, (None, None))
        out[f"{p}_f{k}"], out[f"{p}_f{k}_ops"] = valor, ops
        if not valor and not ops:
            vazias += 1
        soma += ops or 0.0
    out[f"{p}_faixas_vazias"] = vazias
    out[f"{p}_soma_ops"] = round(soma, 6)
    return out


COLUNAS_ORIGEM = [
    ("data_coleta", "DATE"), ("familia", "VARCHAR"), ("endpoint", "VARCHAR"), ("marcas", "VARCHAR"),
    ("organizacao", "VARCHAR"), ("pagina", "INTEGER"), ("posicao", "INTEGER"),
    ("participante_nome", "VARCHAR"), ("participante_marca", "VARCHAR"),
    ("participante_cnpj", "VARCHAR"), ("participante_url", "VARCHAR"), ("exemplo", "BOOLEAN"),
]
FIM = [("linha_json", "VARCHAR")]

COLUNAS_RFB = COLUNAS_ORIGEM + [
    ("emissor_cnpj", "VARCHAR"), ("emissor_nome", "VARCHAR"),
    ("tipo", "VARCHAR"), ("indexador", "VARCHAR"), ("indexador_info", "VARCHAR"),
    *colunas_bandas("taxa"),
    ("valor_minimo", "DOUBLE"), ("prazo_faixa", "VARCHAR"), ("carencia_faixa", "VARCHAR"),
    ("resgate", "VARCHAR"), ("publico", "VARCHAR"),
] + FIM


def normaliza_rfb(p):
    idx = d(p.get("index"))
    cond = d(p.get("investmentConditions"))
    return {
        "emissor_cnpj": so_digitos(p.get("issuerInstitutionCnpjNumber")),
        "emissor_nome": p.get("issuerInstitutionName"),
        "tipo": p.get("investmentType"), "indexador": idx.get("indexer"),
        "indexador_info": idx.get("indexerAdditionalInfo"),
        **bandas(idx.get("issueRemunerationRate"), "taxa"),
        "valor_minimo": num(cond.get("minimumAmount")),
        "prazo_faixa": cond.get("expirationPeriod"), "carencia_faixa": cond.get("gracePeriod"),
        "resgate": cond.get("redemptionTerm"), "publico": p.get("targetAudience"),
    }


COLUNAS_FUNDOS = COLUNAS_ORIGEM + [
    ("fundo_nome", "VARCHAR"), ("fundo_cnpj", "VARCHAR"), ("isin", "VARCHAR"),
    ("administrador_nome", "VARCHAR"), ("administrador_cnpj", "VARCHAR"),
    ("gestor_nome", "VARCHAR"), ("gestor_cnpj", "VARCHAR"), ("categoria_anbima", "VARCHAR"),
    ("taxa_adm_max", "DOUBLE"), ("taxa_entrada", "DOUBLE"), ("taxa_saida", "DOUBLE"),
    ("performance_taxa", "DOUBLE"), ("performance_metodo", "VARCHAR"),
    ("performance_benchmark", "VARCHAR"), ("performance_benchmark_info", "VARCHAR"),
    ("aplicacao_minima", "DOUBLE"), ("moeda", "VARCHAR"),
    ("resgate_cotizacao_dias", "INTEGER"), ("resgate_cotizacao_tipo", "VARCHAR"),
    ("resgate_pagamento_dias", "INTEGER"), ("resgate_pagamento_tipo", "VARCHAR"),
    ("carencia_dias", "INTEGER"),
    ("aplicacao_cotizacao_dias", "INTEGER"), ("aplicacao_cotizacao_tipo", "VARCHAR"),
    ("tipo_cota", "VARCHAR"), ("tributacao", "VARCHAR"),
] + FIM


def normaliza_fundo(p):
    adm = d(p.get("admin"))
    gestor = d(p.get("fundManager"))
    fees = d(p.get("fees"))
    perf = d(fees.get("performanceFee"))
    cond = d(p.get("generalConditions"))
    minimo = cond.get("minimumAmount")
    valor_min, moeda = (minimo.get("value"), minimo.get("currency")) if isinstance(minimo, dict) else (minimo, None)
    resg = d(cond.get("redemption"))
    apl = d(cond.get("application"))
    return {
        "fundo_nome": p.get("name"), "fundo_cnpj": so_digitos(p.get("cnpjNumber")), "isin": p.get("isinCode"),
        "administrador_nome": adm.get("name"), "administrador_cnpj": so_digitos(adm.get("cnpjNumber")),
        "gestor_nome": gestor.get("name"), "gestor_cnpj": so_digitos(gestor.get("cnpjNumber")),
        "categoria_anbima": p.get("anbimaCategory"),
        "taxa_adm_max": num(fees.get("maxAdminFee")), "taxa_entrada": num(fees.get("entryFee")),
        "taxa_saida": num(fees.get("exitFee")),
        "performance_taxa": num(perf.get("amount")), "performance_metodo": perf.get("method"),
        "performance_benchmark": perf.get("benchmark"),
        "performance_benchmark_info": perf.get("benchmarkAdditionalInfo"),
        "aplicacao_minima": num(valor_min), "moeda": moeda,
        "resgate_cotizacao_dias": inteiro(resg.get("quotationDays")),
        "resgate_cotizacao_tipo": resg.get("quotationTerm"),
        "resgate_pagamento_dias": inteiro(resg.get("paymentDays")),
        "resgate_pagamento_tipo": resg.get("paymentTerm"),
        "carencia_dias": inteiro(resg.get("graceDays")),
        "aplicacao_cotizacao_dias": inteiro(apl.get("quotationDays")),
        "aplicacao_cotizacao_tipo": apl.get("quotationTerm"),
        "tipo_cota": cond.get("fundQuotaType"), "tributacao": p.get("taxation"),
    }


COLUNAS_TARIFAS = COLUNAS_ORIGEM + [
    ("tipo", "VARCHAR"), ("publico", "VARCHAR"),
    *colunas_bandas("custodia"), *colunas_bandas("carregamento"),
] + FIM


def normaliza_tarifa(p):
    return {"tipo": p.get("investmentType"), "publico": p.get("targetAudience"),
            **bandas(p.get("custodyFee"), "custodia"), **bandas(p.get("loadingRate"), "carregamento")}


# família -> (tabela, colunas, normalizador)
FAMILIAS = {
    "bank-fixed-incomes": ("of_rfb", COLUNAS_RFB, normaliza_rfb),
    "funds": ("of_fundos", COLUNAS_FUNDOS, normaliza_fundo),
    "credit-fixed-incomes": ("of_tarifas", COLUNAS_TARIFAS, normaliza_tarifa),
    "treasure-titles": ("of_tarifas", COLUNAS_TARIFAS, normaliza_tarifa),
    "variable-incomes": ("of_tarifas", COLUNAS_TARIFAS, normaliza_tarifa),
}


def linhas_do_registro(reg, dia, familia):
    normalizador = FAMILIAS[familia][2]
    origem = {"data_coleta": dia, "familia": familia, "endpoint": reg["url"],
              "marcas": " | ".join(reg["marcas"]), "organizacao": reg["organizacao"]}
    for pag in reg["paginas"]:
        for pos, p in enumerate(pag["data"]):
            p = d(p)
            part = d(p.get("participant"))
            cnpj_part = so_digitos(part.get("cnpjNumber"))
            yield {**origem, "pagina": pag["pagina"], "posicao": pos,
                   "participante_nome": part.get("name"), "participante_marca": part.get("brand"),
                   "participante_cnpj": cnpj_part, "participante_url": part.get("urlComplementaryList"),
                   "exemplo": cnpj_part == CNPJ_EXEMPLO,
                   **normalizador(p),
                   "linha_json": json.dumps(p, ensure_ascii=False, sort_keys=True)}


def assinatura_registros(reg):
    """Hash do conjunto de registros sem o bloco `participant` e sem depender da ordem.

    Dois endpoints com a mesma assinatura publicam a mesma prateleira.
    """
    itens = sorted(hash_json({k: v for k, v in d(p).items() if k != "participant"})
                   for pag in reg["paginas"] for p in pag["data"])
    return hashlib.sha1("".join(itens).encode()).hexdigest() if itens else None


def situacao(ok, linhas, total, linhas_exemplo):
    """Classifica a cobertura de um endpoint e diz quantos registros faltam, se faltam."""
    if not ok:
        return "falhou", None
    if linhas and linhas_exemplo == linhas:
        return "so_dados_de_exemplo", None
    if total is None:
        return "sem_total_declarado", None
    if linhas == total:
        return "completo", 0
    if linhas > total:
        return "completo_total_errado", 0  # o servidor entrega mais do que declara
    return "incompleto", total - linhas


def cobertura(registros, dia, familia):
    linhas = []
    for reg in registros:
        registros_ep = [p for pag in reg["paginas"] for p in pag["data"]]
        n_exemplo = sum(so_digitos(d(d(p).get("participant")).get("cnpjNumber")) == CNPJ_EXEMPLO
                        for p in registros_ep)
        primeira_meta = (reg["paginas"][0]["meta"] if reg["paginas"] else reg.get("meta_da_parada")) or {}
        total = inteiro(primeira_meta.get("totalRecords"))
        sit, faltam = situacao(reg["erro"] is None, len(registros_ep), total, n_exemplo)
        linhas.append({
            "data_coleta": dia, "familia": familia, "endpoint": reg["url"],
            "marcas": " | ".join(reg["marcas"]), "organizacao": reg["organizacao"],
            "cnpj_organizacao": reg.get("cnpj_organizacao"),
            "ok": reg["erro"] is None, "situacao": sit, "faltam": faltam,
            "erro": reg["erro"], "aviso": reg.get("aviso"), "parada": reg["parada"],
            "paginas": len(reg["paginas"]), "linhas": len(registros_ep),
            "linhas_distintas": len({hash_json(p) for p in registros_ep}),
            "linhas_exemplo": n_exemplo, "total_declarado": total,
            "assinatura": assinatura_registros(reg) if reg["erro"] is None else None,
            "espelho_de": None, "segundos": reg.get("segundos"), "obs": reg.get("obs"),
        })
    # espelho: mesma organização E mesmo conteúdo de outro endpoint (ex.: XP e XP Empresas).
    # Só o conteúdo não basta: tabelas de taxa pequenas coincidem entre grupos diferentes (ex.:
    # Tesouro com taxa zero no Itaú e no Inter) sem serem a mesma prateleira.
    # O canônico é o de primeira marca em ordem alfabética.
    canonico = {}
    for c in sorted(linhas, key=lambda x: x["marcas"].lower()):
        if not c["assinatura"] or c["situacao"] == "so_dados_de_exemplo":
            continue
        chave = (c["cnpj_organizacao"] or c["organizacao"], c["assinatura"])
        if chave in canonico:
            c["espelho_de"] = canonico[chave]
        else:
            canonico[chave] = c["marcas"].split(" | ")[0]
    return linhas


# ---------- 4. carga ----------

COLUNAS_COBERTURA = [
    ("data_coleta", "DATE"), ("familia", "VARCHAR"), ("endpoint", "VARCHAR"), ("marcas", "VARCHAR"),
    ("organizacao", "VARCHAR"), ("cnpj_organizacao", "VARCHAR"), ("ok", "BOOLEAN"),
    ("situacao", "VARCHAR"), ("faltam", "INTEGER"), ("erro", "VARCHAR"), ("aviso", "VARCHAR"),
    ("parada", "VARCHAR"), ("paginas", "INTEGER"), ("linhas", "INTEGER"), ("linhas_distintas", "INTEGER"),
    ("linhas_exemplo", "INTEGER"), ("total_declarado", "INTEGER"), ("assinatura", "VARCHAR"),
    ("espelho_de", "VARCHAR"), ("segundos", "DOUBLE"), ("obs", "VARCHAR"),
]


def garante_tabela(con, nome, colunas):
    """Cria a tabela se não existe e acrescenta colunas novas (o esquema pode crescer sem apagar a base)."""
    con.execute(f"CREATE TABLE IF NOT EXISTS {nome} ({', '.join(f'{c} {t}' for c, t in colunas)})")
    for c, t in colunas:
        con.execute(f"ALTER TABLE {nome} ADD COLUMN IF NOT EXISTS {c} {t}")


def insere(con, tabela, colunas, linhas):
    nomes = [c for c, _ in colunas]
    marcadores = ", ".join("?" for _ in nomes)
    con.executemany(f"INSERT INTO {tabela} ({', '.join(nomes)}) VALUES ({marcadores})",
                    [[linha[n] for n in nomes] for linha in linhas])


def carrega(por_familia, dia):
    BASE.parent.mkdir(parents=True, exist_ok=True)
    contagem = {}
    with duckdb.connect(str(BASE)) as con:
        garante_tabela(con, "of_cobertura", COLUNAS_COBERTURA)
        for tabela, colunas, _ in {v[0]: v for v in FAMILIAS.values()}.values():
            garante_tabela(con, tabela, colunas)
            con.execute(f"""
                CREATE OR REPLACE VIEW {tabela}_unico AS
                SELECT t.* FROM {tabela} t
                JOIN of_cobertura c ON c.data_coleta = t.data_coleta AND c.familia = t.familia
                                   AND c.endpoint = t.endpoint
                WHERE c.espelho_de IS NULL AND NOT t.exemplo
            """)
        con.execute("BEGIN")
        for familia, registros in por_familia.items():
            tabela, colunas, _ = FAMILIAS[familia]
            linhas = [linha for reg in registros for linha in linhas_do_registro(reg, dia, familia)]
            con.execute(f"DELETE FROM {tabela} WHERE data_coleta = ? AND familia = ?", [dia, familia])
            con.execute("DELETE FROM of_cobertura WHERE data_coleta = ? AND familia = ?", [dia, familia])
            insere(con, tabela, colunas, linhas)
            insere(con, "of_cobertura", COLUNAS_COBERTURA, cobertura(registros, dia, familia))
            contagem[familia] = len(linhas)
        con.execute("COMMIT")
    return contagem


# ---------- 5. resumo de cobertura ----------

def resumo(dia, familias):
    with duckdb.connect(str(BASE), read_only=True) as con:
        def q(sql, *extra):
            return con.execute(sql, [dia, *extra]).fetchall()

        for familia in familias:
            tabela = FAMILIAS[familia][0]
            print(f"\n=== {familia} em {dia} (tabela {tabela}) ===")
            sits = q("SELECT situacao, count(*) FROM of_cobertura WHERE data_coleta = ? AND familia = ? "
                     "GROUP BY 1 ORDER BY 2 DESC", familia)
            print("Endpoints: " + ", ".join(f"{s} {n}" for s, n in sits))
            for marcas, sit, linhas, tot, faltam, erro in q("""
                    SELECT marcas, situacao, linhas, total_declarado, faltam, erro FROM of_cobertura
                    WHERE data_coleta = ? AND familia = ? AND situacao <> 'completo'
                    ORDER BY situacao, marcas""", familia):
                if sit == "falhou":
                    print(f"  FALHOU        {marcas}: {erro[:100]}")
                elif sit == "incompleto":
                    print(f"  INCOMPLETO    {marcas}: coletados {linhas} de {tot} declarados (faltam {faltam})")
                elif sit == "completo_total_errado":
                    print(f"  total errado  {marcas}: entrega {linhas}, mas declara {tot}")
                elif sit == "so_dados_de_exemplo":
                    print(f"  SÓ EXEMPLO    {marcas}: {linhas} registro(s) fictício(s) da especificação")
                else:
                    print(f"  {sit}  {marcas}: {linhas} linhas")
            for marcas, aviso in q("SELECT marcas, aviso FROM of_cobertura WHERE data_coleta = ? AND familia = ? "
                                   "AND aviso IS NOT NULL ORDER BY 1", familia):
                print(f"  aviso         {marcas}: {aviso[:100]}")
            for marcas, obs in q("SELECT marcas, obs FROM of_cobertura WHERE data_coleta = ? AND familia = ? "
                                 "AND obs IS NOT NULL ORDER BY 1", familia):
                print(f"  obs           {marcas}: {obs[:100]}")
            for marcas, de in q("SELECT marcas, espelho_de FROM of_cobertura WHERE data_coleta = ? AND familia = ? "
                                "AND espelho_de IS NOT NULL ORDER BY 1", familia):
                print(f"  espelho       {marcas} = {de}")
            coletados, faltam = q("SELECT sum(linhas), coalesce(sum(faltam), 0) FROM of_cobertura "
                                  "WHERE data_coleta = ? AND familia = ?", familia)[0]
            unicos, = q(f"SELECT count(*) FROM {tabela}_unico WHERE data_coleta = ? AND familia = ?", familia)[0]
            print(f"Registros: {coletados} coletados, {unicos} sem espelhos nem exemplos; "
                  f"faltam {faltam} em endpoints incompletos")
            {"of_rfb": resumo_rfb, "of_fundos": resumo_fundos, "of_tarifas": resumo_tarifas}[tabela](q, familia)


def resumo_rfb(q, familia):
    distrib, emissores = q("""SELECT count(DISTINCT participante_cnpj), count(DISTINCT emissor_cnpj)
                              FROM of_rfb_unico WHERE data_coleta = ? AND familia = ?""", familia)[0]
    print(f"  {distrib} distribuidores (CNPJ) e {emissores} emissores distintos (CNPJ)")
    for titulo, col in [("tipo", "tipo"), ("indexador", "indexador"), ("faixa de prazo", "prazo_faixa"),
                        ("liquidez", "resgate"), ("público", "publico")]:
        linhas = q(f"SELECT coalesce({col}, '(vazio)'), count(*) FROM of_rfb_unico WHERE data_coleta = ? "
                   f"AND familia = ? GROUP BY 1 ORDER BY 2 DESC", familia)
        print(f"  por {titulo}: " + ", ".join(f"{k} {v}" for k, v in linhas))
    print("  emissores distintos por endpoint (os 12 maiores):")
    for marcas, emis, prod in q("""SELECT split_part(marcas, ' | ', 1), count(DISTINCT emissor_cnpj), count(*)
                                   FROM of_rfb_unico WHERE data_coleta = ? AND familia = ?
                                   GROUP BY 1 ORDER BY 2 DESC, 3 DESC LIMIT 12""", familia):
        print(f"    {marcas[:36]:36} {emis:4} emissores  {prod:6} produtos")
    qual = q("""SELECT count(*) FILTER (WHERE taxa_max = 0), count(*) FILTER (WHERE taxa_min > taxa_max),
                       count(*) FILTER (WHERE emissor_cnpj IS NULL OR emissor_cnpj = '')
                FROM of_rfb_unico WHERE data_coleta = ? AND familia = ?""", familia)[0]
    print(f"  qualidade: máximo = 0 em {qual[0]}; mínimo > máximo em {qual[1]}; sem CNPJ do emissor em {qual[2]}")


def resumo_fundos(q, familia):
    n, fundos, gestores, adms = q("""SELECT count(*), count(DISTINCT fundo_cnpj), count(DISTINCT gestor_cnpj),
                                            count(DISTINCT administrador_cnpj)
                                     FROM of_fundos_unico WHERE data_coleta = ? AND familia = ?""", familia)[0]
    print(f"  {n} ofertas de fundo; {fundos} fundos distintos (CNPJ); {gestores} gestores; {adms} administradores")
    for titulo, col in [("categoria ANBIMA", "categoria_anbima"), ("tributação", "tributacao")]:
        linhas = q(f"SELECT coalesce({col}, '(vazio)'), count(*) FROM of_fundos_unico WHERE data_coleta = ? "
                   f"AND familia = ? GROUP BY 1 ORDER BY 2 DESC", familia)
        print(f"  por {titulo}: " + ", ".join(f"{k} {v}" for k, v in linhas))
    print("  fundos por endpoint:")
    for marcas, qtd in q("""SELECT split_part(marcas, ' | ', 1), count(DISTINCT fundo_cnpj) FROM of_fundos_unico
                            WHERE data_coleta = ? AND familia = ? GROUP BY 1 ORDER BY 2 DESC""", familia):
        print(f"    {marcas[:36]:36} {qtd:6}")
    sem_cnpj, = q("""SELECT count(*) FROM of_fundos_unico WHERE data_coleta = ? AND familia = ?
                     AND (fundo_cnpj IS NULL OR fundo_cnpj = '')""", familia)[0]
    print(f"  qualidade: sem CNPJ do fundo em {sem_cnpj}")


def resumo_tarifas(q, familia):
    linhas = q("""SELECT coalesce(tipo, '(vazio)'), count(*), count(DISTINCT participante_cnpj)
                  FROM of_tarifas_unico WHERE data_coleta = ? AND familia = ? GROUP BY 1 ORDER BY 2 DESC""", familia)
    print("  por tipo: " + ", ".join(f"{k} {v} linhas ({d} distribuidores)" for k, v, d in linhas))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=date.fromisoformat, default=date.today(),
                    help="data da coleta (AAAA-MM-DD); padrão: hoje")
    ap.add_argument("--familias", default=",".join(FAMILIAS),
                    help="famílias separadas por vírgula; padrão: todas")
    ap.add_argument("--sem-baixar", action="store_true",
                    help="não acessa a rede: recarrega a base a partir do bruto da data")
    args = ap.parse_args()
    familias = [f.strip() for f in args.familias.split(",") if f.strip()]
    desconhecidas = [f for f in familias if f not in FAMILIAS]
    if desconhecidas:
        raise SystemExit(f"Família desconhecida: {desconhecidas}. Opções: {list(FAMILIAS)}")
    por_familia = le_bruto(args.data, familias) if args.sem_baixar else baixa_tudo(args.data, familias)
    contagem = carrega(por_familia, args.data)
    print("\nCarregadas: " + ", ".join(f"{f} {n}" for f, n in contagem.items()) + f" linhas em {BASE.relative_to(RAIZ)}")
    resumo(args.data, familias)


if __name__ == "__main__":
    main()
