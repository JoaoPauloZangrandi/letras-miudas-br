"""Auditoria do CDI: tabela `cdi` x bruto do dia x API do BCB, e a série 4389 conferida com a
série diária (SGS 12, anualizada em 252 dias úteis) e com a meta Selic (SGS 432).

Uso: uv run python auditoria/audita_cdi.py [AAAA-MM-DD]  (padrão: o bruto mais recente)
"""
import gzip
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import duckdb
import truststore

truststore.inject_into_ssl()
import requests  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
S = requests.Session()
S.headers["User-Agent"] = "Mozilla/5.0 (letras-miudas-br; coleta de dados abertos)"


def sgs(n, k=12):
    r = S.get(f"https://api.bcb.gov.br/dados/serie/bcdata.sgs.{n}/dados/ultimos/{k}?formato=json", timeout=60)
    r.raise_for_status()
    time.sleep(1)
    return r.json()


def iso(d):
    return datetime.strptime(d, "%d/%m/%Y").date().isoformat()


brutos = sorted((RAIZ / "dados" / "raw").glob("*/cdi.json.gz"))
arq = RAIZ / "dados" / "raw" / sys.argv[1] / "cdi.json.gz" if len(sys.argv) > 1 else brutos[-1]
b = json.load(gzip.open(arq, "rt", encoding="utf-8"))
con = duckdb.connect(str(RAIZ / "dados" / "letras.duckdb"), read_only=True)
tab = {str(d): v for d, v in con.execute("SELECT data_ref, cdi_aa FROM cdi").fetchall()}
bruto = {iso(x["data"]): float(x["valor"]) / 100 for x in b["dados"]}
dif = [d for d, v in bruto.items() if abs(tab.get(d, -1) - v) > 1e-12]
print(f"bruto {arq.parent.name} x tabela: {len(bruto)} datas, diferentes {dif or 'nenhuma'}")
api = {iso(x["data"]): float(x["valor"]) / 100 for x in sgs(4389)}
dif = [(d, api[d], tab[d]) for d in api if d in tab and abs(api[d] - tab[d]) > 1e-12]
print(f"API SGS 4389 agora x tabela: diferentes {dif or 'nenhuma'}; mais recente na API {max(api)} = {api[max(api)]:.4%}, "
      f"na tabela {max(tab)} = {tab[max(tab)]:.4%}")
diario = {iso(x["data"]): float(x["valor"]) for x in sgs(12)}
for d in sorted(diario)[-3:]:
    print(f"   {d}: SGS 12 {diario[d]}% ao dia -> {(1 + diario[d] / 100) ** 252 - 1:.4%} ao ano; SGS 4389 {api.get(d, float('nan')):.4%}")
print(f"   meta Selic (SGS 432): {sgs(432, 1)[-1]}")
