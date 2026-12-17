"""Auditoria 4: tabelas do BCB (instituições em funcionamento e IF.data) x bruto x API.

  - bruto -> tabela, campo a campo (bcb_instituicoes dos dois dias; ifdata_* do trimestre);
  - API agora -> bruto (as duas listas, o resumo, o depósito a prazo e o cadastro do IF.data);
  - semântica: TipoInstituicao=1 é mesmo o conglomerado prudencial (os códigos batem com o
    cadastro?), as contas têm os nomes esperados, e as unidades (reais) fecham entre relatórios.
"""
import gzip
import json
import math
import re
import time
from collections import Counter
from pathlib import Path

import duckdb
import truststore

truststore.inject_into_ssl()
import requests  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
S = requests.Session()
S.headers["User-Agent"] = "Mozilla/5.0 (letras-miudas-br; coleta de dados abertos)"
OLINDA = "https://olinda.bcb.gov.br/olinda/servico/"
prob = 0


def raiz(x):
    s = re.sub(r"\D", "", x or "") if isinstance(x, str) else ""
    return (s.zfill(14)[:8] if len(s) > 8 else s.zfill(8)) if s else None


def gz(p):
    return json.load(gzip.open(p, "rt", encoding="utf-8"))


def canon(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False)


con = duckdb.connect(str(RAIZ / "dados" / "letras.duckdb"), read_only=True)

# ---------- bruto -> tabela: instituições em funcionamento ----------
for pasta in sorted((RAIZ / "dados" / "raw").glob("*/bcb")):
    dia = pasta.parent.name
    esperado = Counter()
    for lista in ("SedesBancoComMultCE", "SedesSociedades"):
        for x in gz(pasta / f"{lista}.json.gz")["value"]:
            esperado[(lista, raiz(x.get("CNPJ")), x.get("NOME_INSTITUICAO"), x.get("SEGMENTO"),
                      x.get("CARTEIRA_COMERCIAL"), x.get("UF"), x.get("MUNICIPIO"), x.get("SITIO_NA_INTERNET"), canon(x))] += 1
    base = Counter(con.execute("""SELECT lista, cnpj8, nome, segmento, carteira_comercial, uf, municipio, site, linha_json
                                  FROM bcb_instituicoes WHERE data_coleta = ?""", [dia]).fetchall())
    d = sum((esperado - base).values()) + sum((base - esperado).values())
    print(f"bcb_instituicoes {dia}: bruto {sum(esperado.values())}, base {sum(base.values())}, diferenças {d}")
    prob += d
    cnpjs = Counter(k[1] for k in esperado)
    rep = {c: n for c, n in cnpjs.items() if n > 1}
    if rep:
        print(f"   raiz de CNPJ repetida na lista do BCB: {rep}")

# ---------- bruto -> tabela: IF.data ----------
# o bruto mais recente do BCB (com o relatório Resumo, que entrou em 17/12/2026)
ULTIMO = [p.parent for p in sorted((RAIZ / "dados" / "raw").glob("*/bcb/ifdata.json.gz")) if "resumo" in gz(p)][-1]
b = gz(ULTIMO / "ifdata.json.gz")
am = b["anomes"]
esp = Counter((am, raiz(x.get("CodInst")), x.get("NomeInstituicao"), x.get("SegmentoTb"), x.get("Tcb"), x.get("Sr"),
               x.get("CodConglomeradoPrudencial"), x.get("CodConglomeradoFinanceiro"), x.get("CnpjInstituicaoLider"),
               x.get("Situacao"), canon(x)) for x in b["cadastro"])
bas = Counter(con.execute("""SELECT anomes, cnpj8, nome, segmento, tcb, sr, conglomerado_prudencial, conglomerado_financeiro,
                                    cnpj_lider, situacao, linha_json FROM ifdata_cadastro WHERE anomes = ?""", [am]).fetchall())
d = sum((esp - bas).values()) + sum((bas - esp).values())
print(f"ifdata_cadastro {am}: bruto {len(b['cadastro'])}, base {sum(bas.values())}, diferenças {d}")
prob += d
codinst = Counter(x["CodInst"] for x in b["cadastro"])
fora_do_padrao = sum(1 for c in codinst if not re.fullmatch(r"[0-9]{8}", c))
print(f"   CodInst repetido no cadastro: {sum(1 for n in codinst.values() if n > 1)}; CodInst que não é raiz de 8 dígitos: {fora_do_padrao}")
for nome, regs, sql in [
    ("ifdata_deposito_prazo", b["deposito_prazo"], "SELECT anomes, cnpj8, saldo FROM ifdata_deposito_prazo WHERE anomes = ?"),
    ("ifdata_resumo", b["resumo"], "SELECT anomes, codinst, conta, nome, saldo FROM ifdata_resumo WHERE anomes = ?"),
]:
    if nome == "ifdata_deposito_prazo":
        e = Counter((am, raiz(x["CodInst"]), float(x["Saldo"]) if x["Saldo"] is not None else None) for x in regs)
    else:
        e = Counter((am, x["CodInst"], str(x["Conta"]), x["NomeColuna"], float(x["Saldo"]) if x["Saldo"] is not None else None)
                    for x in regs)
    bb = Counter(con.execute(sql, [am]).fetchall())
    d = sum((e - bb).values()) + sum((bb - e).values())
    print(f"{nome} {am}: bruto {len(regs)}, base {sum(bb.values())}, diferenças {d}")
    prob += d
    chaves = Counter(k[1:3] if nome == "ifdata_resumo" else k[1] for k in e.elements())
    print(f"   chaves repetidas: {sum(1 for n in chaves.values() if n > 1)}; saldo nulo: {sum(1 for k in e.elements() if k[-1] is None)}")

# ---------- semântica ----------
pru = {x["CodConglomeradoPrudencial"] for x in b["cadastro"] if x.get("CodConglomeradoPrudencial")}
fin = {x["CodConglomeradoFinanceiro"] for x in b["cadastro"] if x.get("CodConglomeradoFinanceiro")}
cods = {x["CodInst"] for x in b["resumo"]}
conglom = {c for c in cods if c.startswith("C")}
indep = cods - conglom
print(f"\nresumo: {len(conglom)} códigos de conglomerado, {len(indep)} instituições independentes")
print(f"   conglomerados do resumo que são prudenciais no cadastro: {len(conglom & pru)}; que são financeiros: {len(conglom & fin)}; "
      f"de nenhum: {len(conglom - pru - fin)}")
cad = {x["CodInst"]: x for x in b["cadastro"]}
sem_cad = [c for c in indep if c not in cad]
com_cong = [c for c in indep if c in cad and cad[c].get("CodConglomeradoPrudencial")]
print(f"   independentes fora do cadastro: {len(sem_cad)}; independentes que têm conglomerado prudencial: {len(com_cong)} {com_cong[:5]}")
falta = pru - conglom
print(f"   conglomerados prudenciais do cadastro sem linha no resumo: {len(falta)}")

# unidades: depósito a prazo (individual) dos membros <= captações (consolidado) do conglomerado
dep = {raiz(x["CodInst"]): float(x["Saldo"]) for x in b["deposito_prazo"] if x["Saldo"] is not None}
cap = {x["CodInst"]: float(x["Saldo"]) for x in b["resumo"] if x["Conta"] == "140239" and x["Saldo"] is not None}
soma = Counter()
for c, v in dep.items():
    g = (cad.get(c) or {}).get("CodConglomeradoPrudencial") or c
    soma[g] += v
razoes = sorted((soma[g] / cap[g], g) for g in soma if g in cap and cap[g] > 0)
acima = [(round(r, 3), g) for r, g in razoes if r > 1.02]
print(f"   depósito a prazo dos membros / captações do conglomerado: mediana {razoes[len(razoes) // 2][0]:.2f}; "
      f"acima de 1,02 em {len(acima)} de {len(razoes)}: {acima[:8]}")
bas_ = [float(x["Saldo"]) for x in b["resumo"] if x["Conta"] == "79664" and x["Saldo"] is not None]
print(f"   Índice de Basileia: {len(bas_)} valores; mediana {sorted(bas_)[len(bas_) // 2]:.3f} (fração); "
      f"entre 0,08 e 0,5: {sum(0.08 <= v <= 0.5 for v in bas_)}")

# ---------- API agora -> bruto ----------
print(f"\nAPI agora x bruto de {ULTIMO.parent.name}:")
for lista in ("SedesBancoComMultCE", "SedesSociedades"):
    v = S.get(OLINDA + "Instituicoes_em_funcionamento/versao/v1/odata/" + lista, params={"$format": "json"}, timeout=120).json()["value"]
    br = gz(ULTIMO / f"{lista}.json.gz")["value"]
    a, c_ = Counter(map(canon, v)), Counter(map(canon, br))
    print(f"   {lista}: API {len(v)}, bruto {len(br)}, só na API {sum((a - c_).values())}, só no bruto {sum((c_ - a).values())}")
    time.sleep(1)
url = OLINDA + "IFDATA/versao/v1/odata/IfDataValores(AnoMes=@AnoMes,TipoInstituicao=@TipoInstituicao,Relatorio=@Relatorio)"
filtro = "%20or%20".join(f"Conta%20eq%20'{c}'" for c in ("140220", "140239", "140246", "79664"))
for nome, q, br in [
    ("resumo", f"@AnoMes={am}&@TipoInstituicao=1&@Relatorio='1'&$format=json&$filter={filtro}", b["resumo"]),
    ("depósito a prazo", f"@AnoMes={am}&@TipoInstituicao=3&@Relatorio='3'&$format=json&$filter=Conta%20eq%20'140225'", b["deposito_prazo"]),
]:
    v = S.get(url, params=q, timeout=600).json()["value"]
    a, c_ = Counter(map(canon, v)), Counter(map(canon, br))
    print(f"   IF.data {nome}: API {len(v)}, bruto {len(br)}, só na API {sum((a - c_).values())}, só no bruto {sum((c_ - a).values())}")
    time.sleep(1)
t0 = time.perf_counter()
v = S.get(OLINDA + "IFDATA/versao/v1/odata/IfDataCadastro(AnoMes=@AnoMes)", params={"@AnoMes": am, "$format": "json"}, timeout=900).json()["value"]
a, c_ = Counter(map(canon, v)), Counter(map(canon, b["cadastro"]))
print(f"   IF.data cadastro: API {len(v)}, bruto {len(b['cadastro'])}, só na API {sum((a - c_).values())}, "
      f"só no bruto {sum((c_ - a).values())} ({time.perf_counter() - t0:.0f}s)")
# trimestre mais recente publicado: há algo depois de 202609?
for prox in ((am // 100 + (am % 100 == 12)) * 100 + (am % 100) % 12 + 3,):
    q = f"@AnoMes={prox}&@TipoInstituicao=3&@Relatorio='3'&$format=json&$top=1&$filter=Conta%20eq%20'140225'"
    v = S.get(url, params=q, timeout=120).json()["value"]
    print(f"   IF.data {prox} já publicado? {bool(v)}")
print("\nPROBLEMAS (bruto x base):", prob)
