"""Auditoria 6: dados embutidos em dados/painel.html x recálculo independente a partir da base.

Decodifica o catálogo como o JavaScript da página faz e refaz cada linha a partir de of_rfb_unico
com um código próprio (mediana ponderada, mínima/máxima, indexador, alertas, junção). O emissor
usa o resolvedor do projeto, auditado à parte (a3).
"""
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

import duckdb

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from relatorios.painel import cadastro, resolvedor  # noqa: E402

html = (RAIZ / "dados" / "painel.html").read_text(encoding="utf-8")
m = re.search(r"const DADOS = (\{.*?\});</script>", html, flags=re.S)
D = json.loads(m.group(1).replace("<\\/", "</"))
C = D["catalogo"]
pag = []
for l in C["linhas"]:
    o = {c: (C["textos"][c][v] if c in C["textos"] and v is not None else v) for c, v in zip(C["campos"], l)}
    pag.append(o)
print(f"página: {len(pag)} linhas no catálogo; dia_of {D['dia_of']}; mês praticado {D['mes_praticado']}; CDI {D['cdi']}")

con = duckdb.connect(str(RAIZ / "dados" / "letras.duckdb"), read_only=True)
dia = con.execute("SELECT max(data_coleta) FROM of_rfb_unico").fetchone()[0]
universo, indice, cad, dia_bcb, am = cadastro(con)
resolve, grupo, nome_grupo = resolvedor(universo, indice, cad)
VAZIA = {"", "NA", "N/A", "NULL", "UNSET", "INFORMACOES ADICIONAIS"}
PRE = {"PRE", "PREFIXADO", "PRE_FIXADO", "PREFIXED"}


def sa(s):
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


def tipica(f, ops):
    bs = sorted((v, o) for v, o in zip(f, ops) if (v or 0) > 0 and (o or 0) > 0)
    if not bs:
        return None
    meio, ac = sum(o for _, o in bs) / 2, 0
    for v, o in bs:
        ac += o
        if ac >= meio:
            return v


def r6(x):
    return round(x, 6) if isinstance(x, float) else x


linhas = []
for (marcas, org, url, ecnpj, enome, idx, info, tmin, tmax, f1, o1, f2, o2, f3, o3, f4, o4, soma, vmin, prazo, car, resg, pub) in con.execute(
        """SELECT marcas, organizacao, participante_url, emissor_cnpj, emissor_nome, indexador, indexador_info, taxa_min, taxa_max,
                  taxa_f1, taxa_f1_ops, taxa_f2, taxa_f2_ops, taxa_f3, taxa_f3_ops, taxa_f4, taxa_f4_ops, taxa_soma_ops,
                  valor_minimo, prazo_faixa, carencia_faixa, resgate, publico
           FROM of_rfb_unico WHERE data_coleta = ? AND tipo = 'CDB'""", [dia]).fetchall():
    dist = (marcas.split(" | ")[0] if marcas else "") or org
    f, ops = [f1, f2, f3, f4], [o1, o2, o3, o4]
    pos = [v for v in f if (v or 0) > 0]
    menor = tmin if (tmin or 0) > 0 else (min(pos) if pos else None)
    maior = tmax if (tmax or 0) > 0 else (max(pos) if pos else None)
    tip = tipica(f, ops)
    fonte = "mediana das operações" if tip is not None else ("mínima (sem operações nas faixas)" if menor else "sem taxa publicada")
    if tip is None:
        tip = menor
    if fonte == "sem taxa publicada":
        menor = maior = None
    inf = (info or "").strip()
    inf = None if sa(inf).upper() in VAZIA else inf
    idx2 = {"DI": "CDI"}.get(idx, idx)
    norma = sa(inf or "").upper().replace("-", "").replace(" ", "")
    todos = [v for v in [tmin, tmax, *f] if (v or 0) > 0]
    idx3 = "PRE_FIXADO" if idx2 == "OUTROS" and norma in PRE and todos and max(todos) < 0.5 else idx2
    al = []
    if not todos:
        al.append("todas as taxas publicadas são zero")
    else:
        if tmax is not None and tmax <= 0:
            al.append("taxa máxima publicada é zero")
        if tmin and tmax and tmin > tmax > 0:
            al.append("taxa mínima maior que a máxima")
        elif (tmin or 0) > 0 and (tmax or 0) > 0 and any((v or 0) > 0 and (v < tmin - 1e-9 or v > tmax + 1e-9) for v in f):
            al.append("faixa com taxa fora da mínima e da máxima publicadas")
    if tip is not None:
        if idx3 in ("CDI", "SELIC") and not 0.5 <= tip <= 3.0:
            al.append("taxa típica fora da escala de % do índice (50% a 300%)")
        elif idx3 not in ("CDI", "SELIC", "OUTROS") and tip >= 0.5:
            al.append("taxa típica acima de 50% ao ano, fora da escala do indexador")
    if soma and soma > 1.5:
        al.append(f"% das operações fora da escala (as faixas somam {soma:g}, não 1)")
    elif soma and not 0.9 <= soma <= 1.1:
        al.append(f"as faixas somam {soma:.0%} das operações, não 100%")
    if not ecnpj:
        al.append("sem CNPJ do emissor")
    c, status = resolve(ecnpj, enome)
    linhas.append({
        "dist": dist, "emissor": universo.get(c) or (cad.get(c) or {}).get("nome") or enome, "cnpj": c, "status": status,
        "grupo": grupo(c) if not status else None, "grupoNome": nome_grupo(c) if not status else None,
        "indexador": idx3, "idxOrig": idx if idx3 != idx2 else None, "info": inf,
        "taxaMin": r6(menor), "taxaTip": r6(tip), "taxaMax": r6(maior), "fonteTip": fonte,
        "faixas": [r6(x) for par in zip(f, ops) for x in par],
        "prazo": prazo, "carencia": car, "resgate": {"Diário": "DIARIA"}.get(resg, resg), "valorMin": r6(vmin),
        "publico": {"PESSOA_NATURAL": "PF", "PESSOA_JURIDICA": "PJ"}.get(pub, pub), "alerta": "; ".join(al) or None,
    })

# junção independente: tudo igual menos o distribuidor
campos = [c for c in C["campos"] if c not in ("dist", "n")]
grupos = defaultdict(lambda: [set(), 0])
for l in linhas:
    k = json.dumps([l[c] for c in campos], ensure_ascii=False)
    grupos[k][0].add(l["dist"])
    grupos[k][1] += 1
meu = Counter(json.dumps([k, "; ".join(sorted(ds)), n], ensure_ascii=False) for k, (ds, n) in grupos.items())
dele = Counter(json.dumps([json.dumps([o[c] for c in campos], ensure_ascii=False), o["dist"], o["n"]], ensure_ascii=False) for o in pag)
so_meu, so_dele = meu - dele, dele - meu
print(f"recálculo: {len(linhas)} registros -> {len(grupos)} linhas; iguais à página: {sum((meu & dele).values())}; "
      f"só no recálculo {sum(so_meu.values())}; só na página {sum(so_dele.values())}")
for x in list(so_meu)[:3]:
    print("   só no recálculo:", x[:400])
for x in list(so_dele)[:3]:
    print("   só na página:  ", x[:400])

# resumo da página x contagens diretas
R = D["resumo"]
sim = [l for l in linhas if l["publico"] == "PF" and l["indexador"] == "CDI" and not l["status"]
       and l["fonteTip"] == "mediana das operações" and 0.5 <= l["taxaTip"] <= 3.0 and not l["alerta"]]
conf = {
    "linhas": len(linhas), "pf": sum(l["publico"] == "PF" for l in linhas), "combinacoes": len(grupos),
    "distribuidores": len({l["dist"] for l in linhas}), "emissores": len({l["cnpj"] for l in linhas if not l["status"]}),
    "simulaveis": len(sim), "emissores_simulaveis": len({l["cnpj"] for l in sim}),
    "sem_taxa": sum(l["taxaTip"] is None for l in linhas), "reclassificados": sum(bool(l["idxOrig"]) for l in linhas),
    "com_alerta": sum(bool(l["alerta"]) for l in linhas),
}
for k, v in conf.items():
    print(f"   resumo.{k}: página {R[k]} | recálculo {v} {'OK' if R[k] == v else 'DIFERENTE'}")

# saúde: emissores e conglomerados embutidos x base
tipo = dict(con.execute("SELECT cnpj8, segmento FROM bcb_instituicoes WHERE data_coleta = ?", [dia_bcb]).fetchall())
sr = dict(con.execute("SELECT cnpj8, sr FROM ifdata_cadastro WHERE anomes = ?", [am]).fetchall())
dep = dict(con.execute("SELECT cnpj8, saldo FROM ifdata_deposito_prazo WHERE anomes = ?", [am]).fetchall())
dif_e = [c for c, v in D["emissores"].items() if v != [tipo.get(c), sr.get(c), dep.get(c)]]
res = defaultdict(dict)
for cod, conta, saldo in con.execute("SELECT codinst, conta, saldo FROM ifdata_resumo WHERE anomes = ?", [am]).fetchall():
    res[cod][conta] = saldo
dif_c = [g for g, v in D["conglomerados"].items() if v != [res[g].get(k) for k in ("140220", "140239", "140246", "79664")]]
faltam_g = {l["grupo"] for l in linhas if l["grupo"]} - set(D["conglomerados"])
print(f"   emissores embutidos: {len(D['emissores'])}, diferentes da base {len(dif_e)}; conglomerados: {len(D['conglomerados'])}, "
      f"diferentes {len(dif_c)}, grupos do catálogo sem dado {len(faltam_g)}")
cdi = con.execute("SELECT data_ref, cdi_aa FROM cdi ORDER BY data_ref DESC LIMIT 1").fetchone()
print(f"   CDI embutido {D['cdi']} x base {cdi}")

# conferência das taxas altas: pares, canal e situação refeitos a partir do recálculo acima e da base
CF = D.get("conferencia")
if CF:
    lim, tol, val = CF["limiar"], CF["tolerancia"], CF["validade_dias"]
    pares = {}
    for l in sim:
        if l["taxaTip"] >= lim - 1e-9:
            k = (l["grupo"], l["dist"])
            pares[k] = max(pares.get(k, 0), l["taxaTip"])
    # grupo do distribuidor: CNPJ do participante no IF.data; fora dele, o único grupo que ele vende
    gd = {}
    for dist, cong, achou in con.execute(
            """SELECT DISTINCT coalesce(nullif(split_part(u.marcas, ' | ', 1), ''), u.organizacao),
                      coalesce(i.conglomerado_prudencial, i.cnpj8), i.cnpj8 IS NOT NULL
               FROM of_rfb_unico u LEFT JOIN ifdata_cadastro i
                 ON i.anomes = ? AND i.cnpj8 = lpad(regexp_replace(u.participante_cnpj, '\\D', '', 'g'), 14, '0')[1:8]
               WHERE u.data_coleta = ? AND u.tipo = 'CDB'""", [am, dia]).fetchall():
        if achou:
            gd[dist] = cong
    vende = defaultdict(set)
    for l in linhas:
        if l["grupo"]:
            vende[l["dist"]].add(l["grupo"])
    ofs = con.execute(
        """SELECT o.distribuidor, coalesce(i.conglomerado_prudencial, o.emissor_cnpj8), o.percentual_cdi / 100
           FROM ofertas o
           JOIN (SELECT url, max(data_coleta) d FROM ofertas WHERE data_coleta BETWEEN ? - INTERVAL (?) DAY AND ?
                 GROUP BY url) u ON o.url = u.url AND o.data_coleta = u.d
           LEFT JOIN ifdata_cadastro i ON i.anomes = ? AND i.cnpj8 = o.emissor_cnpj8
           WHERE o.tipo = 'CDB' AND o.indexador = 'CDI' AND o.emissor_cnpj8 IS NOT NULL""",
        [dia, val, dia, am]).fetchall()
    meus = {}
    for (g, dist), taxa in pares.items():
        proprio = gd[dist] == g if dist in gd else vende[dist] == {g}
        taxas = [t for d, og, t in ofs if og == g and d in (dist, "site do emissor")]
        meus[(g, dist)] = ("terceiros" if not proprio else "não conferida" if not taxas else
                           "confirmada" if max(t or 0 for t in taxas) >= taxa - tol else "taxa menor na página", round(taxa, 6))
    deles = {(p["grupo"], p["dist"]): (p["status"], round(p["taxaTip"], 6)) for p in CF["pares"]}
    dif = {k for k in meus.keys() | deles.keys() if meus.get(k) != deles.get(k)}
    st = Counter(v[0] for v in meus.values())
    print(f"   conferência: {len(meus)} pares recalculados, {len(deles)} na página, diferentes {len(dif)}; "
          f"recálculo {dict(st)}; página {CF['resumo']}")
    for k in sorted(dif, key=str)[:5]:
        print(f"      {k}: recálculo {meus.get(k)} | página {deles.get(k)}")
