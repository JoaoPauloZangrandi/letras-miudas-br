"""Universo de instituições do Banco Central (passo 3): quem pode emitir CDB e quanto capta.

Fontes, todas dados abertos do BCB (sem login):
  - Instituições em funcionamento no país (API Olinda, atualizada todo dia): sedes dos bancos
    (SedesBancoComMultCE) e das sociedades (SedesSociedades: bancos de investimento e de
    desenvolvimento, financeiras, corretoras, instituições de pagamento...)    -> bcb_instituicoes
  - IF.data, cadastro do trimestre mais recente: segmento prudencial (S1 a S5) e conglomerado
    de cada instituição                                                         -> ifdata_cadastro
  - IF.data, relatório "Passivo" das instituições individuais: saldo de depósitos a prazo de
    cada instituição no mesmo trimestre. O saldo soma CDB e RDB (o IF.data não separa)
                                                                                -> ifdata_deposito_prazo
  - IF.data, relatório "Resumo" dos conglomerados prudenciais e das instituições independentes:
    ativo total, captações, patrimônio líquido e Índice de Basileia, no mesmo trimestre. A chave
    (CodInst) é o código do conglomerado prudencial (ex.: C0080075) ou a raiz do CNPJ de quem não
    tem conglomerado: a mesma do limite do FGC no painel                   -> ifdata_resumo

Uso:
    uv run python -m coleta.bcb                 # baixa hoje e carrega
    uv run python -m coleta.bcb --sem-baixar    # recarrega a base a partir do bruto de hoje

O bruto fica em dados/raw/AAAA-MM-DD/bcb/. Idempotente: rodar de novo substitui a data (listas)
e o trimestre (IF.data).
"""
import argparse
import json
from datetime import date, datetime

import duckdb

from coleta.http import get_json
from coleta.openfinance import BASE, RAIZ, garante_tabela, grava_gz, insere, le_gz, pasta_do_dia, so_digitos

OLINDA = "https://olinda.bcb.gov.br/olinda/servico/"
INSTITUICOES = OLINDA + "Instituicoes_em_funcionamento/versao/v1/odata/"
IFDATA = OLINDA + "IFDATA/versao/v1/odata/"
LISTAS = ["SedesBancoComMultCE", "SedesSociedades"]  # bancos; sociedades (inclui bancos de investimento e financeiras)
CONTA_DEPOSITO_PRAZO = "140225"  # IF.data, relatório Passivo: "Depósitos a Prazo (a4)"
INDIVIDUAL = 3  # IF.data: instituições individuais (1 e 2 são conglomerados)
PRUDENCIAL = 1  # IF.data: conglomerados prudenciais e instituições independentes
CONTAS_RESUMO = {  # IF.data, relatório 1 (Resumo); conferidas no trimestre 202609
    "140220": "Ativo Total", "140239": "Captações", "140246": "Patrimônio Líquido", "79664": "Índice de Basileia",
}

COLUNAS_INSTITUICOES = [
    ("data_coleta", "DATE"), ("lista", "VARCHAR"), ("cnpj8", "VARCHAR"), ("nome", "VARCHAR"),
    ("segmento", "VARCHAR"), ("carteira_comercial", "VARCHAR"), ("uf", "VARCHAR"), ("municipio", "VARCHAR"),
    ("site", "VARCHAR"), ("linha_json", "VARCHAR"),
]
COLUNAS_CADASTRO = [
    ("anomes", "INTEGER"), ("cnpj8", "VARCHAR"), ("nome", "VARCHAR"), ("segmento", "VARCHAR"),
    ("tcb", "VARCHAR"), ("sr", "VARCHAR"), ("conglomerado_prudencial", "VARCHAR"),
    ("conglomerado_financeiro", "VARCHAR"), ("cnpj_lider", "VARCHAR"), ("situacao", "VARCHAR"),
    ("linha_json", "VARCHAR"),
]
COLUNAS_DEPOSITO = [("anomes", "INTEGER"), ("cnpj8", "VARCHAR"), ("saldo", "DOUBLE")]
COLUNAS_RESUMO = [("anomes", "INTEGER"), ("codinst", "VARCHAR"), ("conta", "VARCHAR"), ("nome", "VARCHAR"),
                  ("saldo", "DOUBLE")]


def cnpj8(x):
    """Raiz do CNPJ (8 dígitos), que identifica a instituição. Aceita a raiz ou o CNPJ completo."""
    s = so_digitos(x) if isinstance(x, str) else None
    if not s:
        return None
    return s.zfill(14)[:8] if len(s) > 8 else s.zfill(8)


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


def agora():
    return datetime.now().isoformat(timespec="seconds")


def deposito_prazo(am):
    # O Olinda recusa (HTTP 400) o espaço codificado como "+" no $filter, que é como o requests
    # codifica um dicionário; por isso a query vai pronta, com %20.
    query = (f"@AnoMes={am}&@TipoInstituicao={INDIVIDUAL}&@Relatorio='3'&$format=json"
             f"&$filter=Conta%20eq%20'{CONTA_DEPOSITO_PRAZO}'")
    url = IFDATA + "IfDataValores(AnoMes=@AnoMes,TipoInstituicao=@TipoInstituicao,Relatorio=@Relatorio)"
    return get_json(url, params=query)["value"]


def resumo(am):
    """Relatório Resumo do IF.data, só as contas de CONTAS_RESUMO (mesmo cuidado com o %20)."""
    filtro = "%20or%20".join(f"Conta%20eq%20'{c}'" for c in CONTAS_RESUMO)
    query = f"@AnoMes={am}&@TipoInstituicao={PRUDENCIAL}&@Relatorio='1'&$format=json&$filter={filtro}"
    url = IFDATA + "IfDataValores(AnoMes=@AnoMes,TipoInstituicao=@TipoInstituicao,Relatorio=@Relatorio)"
    return get_json(url, params=query)["value"]


def baixa(dia):
    pasta = pasta_do_dia(dia) / "bcb"
    bruto = {}
    for lista in LISTAS:
        url = INSTITUICOES + lista
        v = get_json(url, params={"$format": "json"})["value"]
        bruto[lista] = {"url": url, "coletado_em": agora(), "value": v}
        grava_gz(pasta / f"{lista}.json.gz", bruto[lista])
        print(f"  {lista}: {len(v)} instituições")
    for am in trimestres_recentes(dia, 4):  # o trimestre mais recente já publicado
        dep = deposito_prazo(am)
        if dep:
            cad = get_json(IFDATA + "IfDataCadastro(AnoMes=@AnoMes)", params={"@AnoMes": am, "$format": "json"})["value"]
            res = resumo(am)
            bruto["ifdata"] = {"anomes": am, "coletado_em": agora(), "cadastro": cad, "deposito_prazo": dep,
                               "resumo": res}
            grava_gz(pasta / "ifdata.json.gz", bruto["ifdata"])
            print(f"  IF.data {am}: cadastro de {len(cad)} instituições; depósito a prazo de {len(dep)}; "
                  f"resumo de {len({x.get('CodInst') for x in res})} conglomerados e independentes")
            break
    else:
        raise RuntimeError("o IF.data não tem depósito a prazo em nenhum dos últimos 4 trimestres")
    return bruto


def le_bruto(dia):
    pasta = pasta_do_dia(dia) / "bcb"
    return {nome: le_gz(pasta / f"{nome}.json.gz") for nome in [*LISTAS, "ifdata"]}


def carrega(bruto, dia):
    js = lambda x: json.dumps(x, ensure_ascii=False, sort_keys=True)  # noqa: E731
    inst = [{"data_coleta": dia, "lista": lista, "cnpj8": cnpj8(x.get("CNPJ")), "nome": x.get("NOME_INSTITUICAO"),
             "segmento": x.get("SEGMENTO"), "carteira_comercial": x.get("CARTEIRA_COMERCIAL"), "uf": x.get("UF"),
             "municipio": x.get("MUNICIPIO"), "site": x.get("SITIO_NA_INTERNET"), "linha_json": js(x)}
            for lista in LISTAS for x in bruto[lista]["value"]]
    am = bruto["ifdata"]["anomes"]
    cad = [{"anomes": am, "cnpj8": cnpj8(x.get("CodInst")), "nome": x.get("NomeInstituicao"),
            "segmento": x.get("SegmentoTb"), "tcb": x.get("Tcb"), "sr": x.get("Sr"),
            "conglomerado_prudencial": x.get("CodConglomeradoPrudencial"),
            "conglomerado_financeiro": x.get("CodConglomeradoFinanceiro"),
            "cnpj_lider": x.get("CnpjInstituicaoLider"), "situacao": x.get("Situacao"), "linha_json": js(x)}
           for x in bruto["ifdata"]["cadastro"]]
    dep = [{"anomes": am, "cnpj8": cnpj8(x.get("CodInst")),
            "saldo": float(x["Saldo"]) if x.get("Saldo") is not None else None}
           for x in bruto["ifdata"]["deposito_prazo"]]
    res = [{"anomes": am, "codinst": x.get("CodInst"), "conta": str(x.get("Conta")), "nome": x.get("NomeColuna"),
            "saldo": float(x["Saldo"]) if x.get("Saldo") is not None else None}
           for x in bruto["ifdata"].get("resumo", [])]  # bruto antigo (antes de 17/12/2026) não tem resumo
    BASE.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(BASE)) as con:
        garante_tabela(con, "bcb_instituicoes", COLUNAS_INSTITUICOES)
        garante_tabela(con, "ifdata_cadastro", COLUNAS_CADASTRO)
        garante_tabela(con, "ifdata_deposito_prazo", COLUNAS_DEPOSITO)
        garante_tabela(con, "ifdata_resumo", COLUNAS_RESUMO)
        con.execute("BEGIN")
        con.execute("DELETE FROM bcb_instituicoes WHERE data_coleta = ?", [dia])
        con.execute("DELETE FROM ifdata_cadastro WHERE anomes = ?", [am])
        con.execute("DELETE FROM ifdata_deposito_prazo WHERE anomes = ?", [am])
        if res:
            con.execute("DELETE FROM ifdata_resumo WHERE anomes = ?", [am])
        insere(con, "bcb_instituicoes", COLUNAS_INSTITUICOES, inst)
        insere(con, "ifdata_cadastro", COLUNAS_CADASTRO, cad)
        insere(con, "ifdata_deposito_prazo", COLUNAS_DEPOSITO, dep)
        insere(con, "ifdata_resumo", COLUNAS_RESUMO, res)
        con.execute("COMMIT")
    return len(inst), len(cad), len(dep), len(res), am


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=date.fromisoformat, default=date.today(),
                    help="data da coleta (AAAA-MM-DD); padrão: hoje")
    ap.add_argument("--sem-baixar", action="store_true",
                    help="não acessa a rede: recarrega a base a partir do bruto da data")
    args = ap.parse_args()
    bruto = le_bruto(args.data) if args.sem_baixar else baixa(args.data)
    n_inst, n_cad, n_dep, n_res, am = carrega(bruto, args.data)
    print(f"Carregadas em {BASE.relative_to(RAIZ)}: {n_inst} instituições em funcionamento ({args.data}); "
          f"IF.data {am}: cadastro {n_cad}, depósito a prazo {n_dep}, resumo {n_res} valores")


if __name__ == "__main__":
    main()
