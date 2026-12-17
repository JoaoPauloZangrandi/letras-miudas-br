"""Auditoria 3: identificação do emissor e conglomerado (FGC) de cada CDB do painel.

Para cada par (CNPJ declarado, nome declarado) dos CDBs do último dia:
  - o nome declarado bate com o nome do CNPJ declarado no cadastro do BCB/IF.data?
  - quando o painel troca o CNPJ pelo nome, o nome do escolhido bate?
  - o grupo (chave do FGC) é o conglomerado prudencial do próprio emissor?
  - o nome do grupo é de uma instituição do mesmo conglomerado?
  - conglomerado prudencial x financeiro: os dois agrupam os emissores do painel do mesmo jeito?
Comparação de nomes independente do projeto: palavras de 3+ letras, sem acento e sem as genéricas.
"""
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

import duckdb

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from relatorios.painel import cadastro, resolvedor  # o que está sendo auditado  # noqa: E402

GEN = set("""BANCO BCO BANK SA S/A SOCIEDADE CREDITO FINANCIAMENTO INVESTIMENTO INVESTIMENTOS FINANCEIRA FINANCEIRO
MULTIPLO COMERCIAL LTDA INSTITUICAO PAGAMENTO PAGAMENTOS LIQUIDACAO EXTRAJUDICIAL BRASIL DTVM CFI SCFI DISTRIBUIDORA
TITULOS VALORES MOBILIARIOS CORRETORA CAMBIO DOS DAS COOPERATIVO COOPERATIVA HOLDING""".split())


def palavras(nome):
    s = unicodedata.normalize("NFKD", nome or "").encode("ascii", "ignore").decode().upper()
    return {t for t in re.findall(r"[A-Z0-9]{3,}", s) if t not in GEN}


def parecido(a, b):
    pa, pb = palavras(a), palavras(b)
    return bool(pa & pb) if pa and pb else None


def cnpj8(x):
    s = re.sub(r"\D", "", x or "")
    return (s.zfill(14)[:8] if len(s) > 8 else s.zfill(8)) if s else None


con = duckdb.connect(str(RAIZ / "dados" / "letras.duckdb"), read_only=True)
dia = con.execute("SELECT max(data_coleta) FROM of_rfb_unico").fetchone()[0]
universo, indice, cad, dia_bcb, am = cadastro(con)
resolve, grupo, nome_grupo = resolvedor(universo, indice, cad)
bcb_nome = dict(con.execute("SELECT cnpj8, nome FROM bcb_instituicoes WHERE data_coleta = ?", [dia_bcb]).fetchall())
cad_full = {c: (n, cp, cf, li, si, seg) for c, n, cp, cf, li, si, seg in con.execute(
    """SELECT cnpj8, nome, conglomerado_prudencial, conglomerado_financeiro, cnpj_lider, situacao, segmento
       FROM ifdata_cadastro WHERE anomes = ?""", [am]).fetchall()}
pares = con.execute("""SELECT emissor_cnpj, emissor_nome, count(*), string_agg(DISTINCT split_part(marcas, ' | ', 1), '; ')
                       FROM of_rfb_unico WHERE data_coleta = ? AND tipo = 'CDB' GROUP BY 1, 2 ORDER BY 3 DESC""", [dia]).fetchall()
print(f"{len(pares)} pares (CNPJ declarado, nome declarado) em CDBs de {dia}\n")

suspeitos, por_nome, emissores = [], [], {}
for cnpj, nome, n, dists in pares:
    c0 = cnpj8(cnpj)
    nome_reg = bcb_nome.get(c0) or (cad_full.get(c0) or (None,))[0]
    c, status = resolve(cnpj, nome)
    if c != c0:
        nome_res = universo.get(c) or (cad_full.get(c) or (None,))[0]
        por_nome.append((n, nome, c0, nome_reg, c, nome_res, parecido(nome, nome_res), dists))
    elif not status and parecido(nome, nome_reg) is False:
        suspeitos.append((n, nome, c0, nome_reg, dists))
    if not status:
        emissores.setdefault(c, set()).add(nome)

print("== CNPJ declarado em funcionamento, mas o nome declarado NÃO bate com o do cadastro ==")
for x in suspeitos:
    print(f"  {x[0]:5} linhas | declarado: {x[1]!r} CNPJ {x[2]} | cadastro: {x[3]!r} | {x[4][:60]}")
print("\n== CNPJ trocado pelo nome (o declarado não é de banco/financeira em funcionamento) ==")
for n, nome, c0, nome_reg, c, nome_res, ok, dists in por_nome:
    print(f"  {n:5} | {nome!r} ({c0}: {nome_reg!r}) -> {c} {nome_res!r} | nomes batem: {ok} | {dists[:50]}")

print("\n== grupo do FGC de cada emissor do painel ==")
partic_pru, partic_fin, prob = defaultdict(set), defaultdict(set), 0
for c in sorted(emissores):
    g = grupo(c)
    info = cad_full.get(c)
    cong_pru = info[1] if info else None
    cong_fin = info[2] if info else None
    esperado = cong_pru or c
    if g != esperado:
        prob += 1
        print(f"  GRUPO DIFERENTE: {c} {universo.get(c)!r}: painel usa {g!r} ({nome_grupo(c)!r}), "
              f"o conglomerado prudencial do próprio emissor é {esperado!r}")
    partic_pru[esperado].add(c)
    partic_fin[cong_fin or c].add(c)
    # o nome do grupo é de alguém do mesmo conglomerado?
    li = cnpj8(info[3]) if info and info[3] else None
    if li and cad_full.get(li) and (cad_full[li][1] or li) != esperado:
        print(f"  LÍDER de outro conglomerado: {c} {universo.get(c)!r} líder {li} {cad_full[li][0]!r} ({cad_full[li][1]})")
print(f"  {len(emissores)} emissores do painel; {prob} com grupo diferente do conglomerado prudencial do próprio emissor")

print("\n== conglomerado prudencial x financeiro (só emissores do painel) ==")
dif = 0
for g, membros in partic_pru.items():
    fins = {(cad_full.get(c) or (None,) * 3)[2] or c for c in membros}
    if len(fins) > 1:
        dif += 1
        print(f"  prudencial {g} junta {[(c, universo.get(c)) for c in membros]} que estão em financeiros diferentes {fins}")
for g, membros in partic_fin.items():
    prus = {(cad_full.get(c) or (None,) * 3)[1] or c for c in membros}
    if len(prus) > 1:
        dif += 1
        print(f"  financeiro {g} junta {[(c, universo.get(c)) for c in membros]} que estão em prudenciais diferentes {prus}")
print(f"  diferenças: {dif}")
grupos_multi = {g: m for g, m in partic_pru.items() if len(m) > 1}
print("\n== conglomerados com mais de um emissor no painel (o FGC soma os CDBs deles) ==")
for g, m in sorted(grupos_multi.items()):
    print(f"  {g}: " + "; ".join(f"{c} {universo.get(c)}" for c in sorted(m)))
