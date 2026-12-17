"""CDI do BCB (série SGS 4389, anualizado base 252), usado pelo painel para projetar rendimento.

Rodar: `uv run python -m coleta.cdi`. Guarda o bruto do dia em `dados/raw/AAAA-MM-DD/cdi.json.gz`
e as últimas leituras na tabela `cdi` (uma linha por data de referência; reler não duplica).
"""
import argparse
from datetime import date, datetime

import duckdb

from coleta.bcb import agora
from coleta.http import get_json
from coleta.openfinance import BASE, garante_tabela, grava_gz, insere, pasta_do_dia
from motor.parametros import CDI

COLUNAS = [("data_ref", "DATE"), ("cdi_aa", "DOUBLE"), ("serie_sgs", "INTEGER"), ("coletado_em", "VARCHAR")]


def baixa(dia):
    dados = get_json(CDI["fonte"])
    bruto = {"url": CDI["fonte"], "coletado_em": agora(), "dados": dados}
    grava_gz(pasta_do_dia(dia) / "cdi.json.gz", bruto)
    return bruto


def carrega(bruto):
    linhas = [{"data_ref": datetime.strptime(d["data"], "%d/%m/%Y").date(),
               "cdi_aa": float(d["valor"]) / 100, "serie_sgs": CDI["serie_sgs"],
               "coletado_em": bruto["coletado_em"]} for d in bruto["dados"]]
    with duckdb.connect(str(BASE)) as con:
        garante_tabela(con, "cdi", COLUNAS)
        con.execute(f"DELETE FROM cdi WHERE data_ref IN ({', '.join('?' for _ in linhas)})",
                    [l["data_ref"] for l in linhas])
        insere(con, "cdi", COLUNAS, linhas)
        return con.execute("SELECT data_ref, cdi_aa FROM cdi ORDER BY data_ref DESC LIMIT 1").fetchone()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", type=date.fromisoformat, default=date.today())
    args = ap.parse_args()
    data_ref, cdi = carrega(baixa(args.data))
    print(f"CDI (SGS {CDI['serie_sgs']}): {cdi:.2%} ao ano em {data_ref:%d/%m/%Y}")


if __name__ == "__main__":
    main()
