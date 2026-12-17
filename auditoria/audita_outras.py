"""Auditoria 7: as outras tabelas (fora do foco atual, mas na base).

  - of_fundos e of_tarifas (coleta de 15/12): bruto -> tabela, com leitor próprio por caminho JSON;
    inclui valor que existe no bruto e virou nulo na tabela (conversão que falhou em silêncio);
  - campos do bruto que não têm coluna (ficam só no linha_json);
  - of_cobertura das outras famílias refeita do bruto;
  - cobertura_cdb (relatório do universo): X e N refeitos de forma independente.
"""
import gzip
import json
import math
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import duckdb

RAIZ = Path(__file__).resolve().parents[1]
con = duckdb.connect(str(RAIZ / "dados" / "letras.duckdb"), read_only=True)


def dig(s):
    return re.sub(r"\D", "", s) if isinstance(s, str) else None


def fl(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def it(x):
    try:
        return int(x)
    except (TypeError, ValueError):
        return None


def caminho(p, *ks):
    for k in ks:
        p = p.get(k) if isinstance(p, dict) else None
    return p


def bandas(obj, pre):
    obj = obj if isinstance(obj, dict) else {}
    out = {f"{pre}_min": fl(obj.get("minimum")), f"{pre}_max": fl(obj.get("maximum"))}
    fx = {}
    for pr in obj.get("prices") or []:
        lab = str((pr or {}).get("interval", ""))
        if re.fullmatch(r"[1-4]_FAIXA", lab):
            fx[int(lab[0])] = (fl(pr.get("value")), fl(pr.get("operationRate")))
    vaz, soma = 0, 0.0
    for k in range(1, 5):
        v, o = fx.get(k, (None, None))
        out[f"{pre}_f{k}"], out[f"{pre}_f{k}_ops"] = v, o
        vaz += (not v) and (not o)
        soma += o or 0.0
    out[f"{pre}_faixas_vazias"], out[f"{pre}_soma_ops"] = vaz, round(soma, 6)
    return out


def fundo(p):
    mn = caminho(p, "generalConditions", "minimumAmount")
    return {
        "fundo_nome": p.get("name"), "fundo_cnpj": dig(p.get("cnpjNumber")), "isin": p.get("isinCode"),
        "administrador_nome": caminho(p, "admin", "name"), "administrador_cnpj": dig(caminho(p, "admin", "cnpjNumber")),
        "gestor_nome": caminho(p, "fundManager", "name"), "gestor_cnpj": dig(caminho(p, "fundManager", "cnpjNumber")),
        "categoria_anbima": p.get("anbimaCategory"),
        "taxa_adm_max": fl(caminho(p, "fees", "maxAdminFee")), "taxa_entrada": fl(caminho(p, "fees", "entryFee")),
        "taxa_saida": fl(caminho(p, "fees", "exitFee")),
        "performance_taxa": fl(caminho(p, "fees", "performanceFee", "amount")),
        "performance_metodo": caminho(p, "fees", "performanceFee", "method"),
        "performance_benchmark": caminho(p, "fees", "performanceFee", "benchmark"),
        "performance_benchmark_info": caminho(p, "fees", "performanceFee", "benchmarkAdditionalInfo"),
        "aplicacao_minima": fl(mn.get("value") if isinstance(mn, dict) else mn),
        "moeda": mn.get("currency") if isinstance(mn, dict) else None,
        "resgate_cotizacao_dias": it(caminho(p, "generalConditions", "redemption", "quotationDays")),
        "resgate_cotizacao_tipo": caminho(p, "generalConditions", "redemption", "quotationTerm"),
        "resgate_pagamento_dias": it(caminho(p, "generalConditions", "redemption", "paymentDays")),
        "resgate_pagamento_tipo": caminho(p, "generalConditions", "redemption", "paymentTerm"),
        "carencia_dias": it(caminho(p, "generalConditions", "redemption", "graceDays")),
        "aplicacao_cotizacao_dias": it(caminho(p, "generalConditions", "application", "quotationDays")),
        "aplicacao_cotizacao_tipo": caminho(p, "generalConditions", "application", "quotationTerm"),
        "tipo_cota": caminho(p, "generalConditions", "fundQuotaType"), "tributacao": p.get("taxation"),
    }, {  # valor bruto de cada coluna numérica, para achar conversão que falhou
        "taxa_adm_max": caminho(p, "fees", "maxAdminFee"), "taxa_entrada": caminho(p, "fees", "entryFee"),
        "taxa_saida": caminho(p, "fees", "exitFee"), "performance_taxa": caminho(p, "fees", "performanceFee", "amount"),
        "aplicacao_minima": mn.get("value") if isinstance(mn, dict) else mn,
        "resgate_cotizacao_dias": caminho(p, "generalConditions", "redemption", "quotationDays"),
        "resgate_pagamento_dias": caminho(p, "generalConditions", "redemption", "paymentDays"),
        "carencia_dias": caminho(p, "generalConditions", "redemption", "graceDays"),
        "aplicacao_cotizacao_dias": caminho(p, "generalConditions", "application", "quotationDays"),
    }


def tarifa(p):
    return {"tipo": p.get("investmentType"), "publico": p.get("targetAudience"),
            **bandas(p.get("custodyFee"), "custodia"), **bandas(p.get("loadingRate"), "carregamento")}, {}


def caminhos(x, pre=""):
    if isinstance(x, dict):
        for k, v in x.items():
            yield from caminhos(v, f"{pre}.{k}" if pre else k)
    elif isinstance(x, list):
        for v in x:
            yield from caminhos(v, pre + "[]")
    else:
        yield pre


MAPEADOS = {
    "funds": {"name", "cnpjNumber", "isinCode", "admin.name", "admin.cnpjNumber", "fundManager.name", "fundManager.cnpjNumber",
              "anbimaCategory", "fees.maxAdminFee", "fees.entryFee", "fees.exitFee", "fees.performanceFee.amount",
              "fees.performanceFee.method", "fees.performanceFee.benchmark", "fees.performanceFee.benchmarkAdditionalInfo",
              "generalConditions.minimumAmount", "generalConditions.minimumAmount.value", "generalConditions.minimumAmount.currency",
              "generalConditions.redemption.quotationDays", "generalConditions.redemption.quotationTerm",
              "generalConditions.redemption.paymentDays", "generalConditions.redemption.paymentTerm",
              "generalConditions.redemption.graceDays", "generalConditions.application.quotationDays",
              "generalConditions.application.quotationTerm", "generalConditions.fundQuotaType", "taxation"},
}
for fam_tab, (tabela, ler) in {"funds": ("of_fundos", fundo), "credit-fixed-incomes": ("of_tarifas", tarifa),
                                "treasure-titles": ("of_tarifas", tarifa), "variable-incomes": ("of_tarifas", tarifa)}.items():
    for pasta in sorted((RAIZ / "dados" / "raw").glob(f"*/{fam_tab}")):
        dia = pasta.parent.name
        cols = [c[0] for c in con.execute(f"DESCRIBE {tabela}").fetchall()]
        base = {}
        for r in con.execute(f"SELECT * FROM {tabela} WHERE data_coleta = ? AND familia = ?", [dia, fam_tab]).fetchall():
            l = dict(zip(cols, r))
            base[(l["endpoint"], l["pagina"], l["posicao"])] = l
        n, difs, perdidos, falta, sem_coluna = 0, Counter(), Counter(), 0, Counter()
        exemplos = {}
        for arq in sorted(pasta.glob("*.json.gz")):
            reg = json.load(gzip.open(arq, "rt", encoding="utf-8"))
            for pag in reg["paginas"]:
                for pos, p in enumerate(pag["data"]):
                    n += 1
                    b = base.pop((reg["url"], pag["pagina"], pos), None)
                    if b is None:
                        falta += 1
                        continue
                    if b["linha_json"] != json.dumps(p, ensure_ascii=False, sort_keys=True):
                        difs["linha_json"] += 1
                    part = p.get("participant") or {}
                    esp, brutos = ler(p)
                    esp.update({"participante_nome": part.get("name"), "participante_marca": part.get("brand"),
                                "participante_cnpj": dig(part.get("cnpjNumber")), "participante_url": part.get("urlComplementaryList")})
                    for c, v in esp.items():
                        bv = b[c]
                        ok = (v is None and bv is None) or (v is not None and bv is not None and
                              (math.isclose(v, bv, abs_tol=1e-12) if isinstance(v, float) else v == bv))
                        if not ok:
                            difs[c] += 1
                            exemplos.setdefault(c, (v, bv))
                    for c, v in brutos.items():
                        if v not in (None, "") and b[c] is None:
                            perdidos[c] += 1
                            exemplos.setdefault("perdido " + c, v)
                    if fam_tab in MAPEADOS:
                        for cm in set(caminhos(p)):
                            if not cm.startswith("participant") and cm not in MAPEADOS[fam_tab]:
                                sem_coluna[cm] += 1
        print(f"{tabela}/{fam_tab} {dia}: bruto {n}, faltam na base {falta}, sobram {len(base)}, colunas diferentes {dict(difs) or 0}, "
              f"valor perdido na conversão {dict(perdidos) or 0}")
        if exemplos:
            print("    exemplos:", {k: v for k, v in list(exemplos.items())[:6]})
        if sem_coluna:
            print("    campos sem coluna (só no linha_json):", dict(sem_coluna.most_common(10)))

# ---------- cobertura_cdb: X e N refeitos ----------
sys.path.insert(0, str(RAIZ))
from relatorios.painel import resolvedor  # noqa: E402
from relatorios.cobertura_cdb import SEGMENTOS_CDB, assinatura_nome  # noqa: E402

for data_of, data_bcb, am, n_tab, x_tab, sn, sx in con.execute(
        """SELECT data_of, any_value(data_bcb), any_value(anomes_ifdata),
                  count(*) FILTER (WHERE situacao <> 'sem_deposito_a_prazo'), count(*) FILTER (WHERE situacao = 'coberto'),
                  sum(deposito_prazo) FILTER (WHERE situacao <> 'sem_deposito_a_prazo'), sum(deposito_prazo) FILTER (WHERE situacao = 'coberto')
           FROM cobertura_cdb GROUP BY 1 ORDER BY 1""").fetchall():
    universo = dict(con.execute(f"""SELECT cnpj8, nome FROM bcb_instituicoes WHERE data_coleta = ?
                                    AND segmento IN ({', '.join('?' for _ in SEGMENTOS_CDB)})""", [data_bcb, *SEGMENTOS_CDB]).fetchall())
    if not universo:
        print(f"cobertura_cdb {data_of}: sem a lista do BCB de {data_bcb} na base (não dá para refazer)")
        continue
    indice = defaultdict(list)
    for c, nome in universo.items():
        indice[assinatura_nome(nome)].append(c)
    cad = {c: {"nome": nm, "cong": cg, "lider": li, "situacao": si} for c, nm, cg, li, si in con.execute(
        "SELECT cnpj8, nome, conglomerado_prudencial, cnpj_lider, situacao FROM ifdata_cadastro WHERE anomes = ?", [am]).fetchall()}
    resolve, _, _ = resolvedor(universo, indice, cad)
    cobertos = set()
    for ec, en in con.execute("SELECT DISTINCT emissor_cnpj, emissor_nome FROM of_rfb_unico WHERE data_coleta = ? AND tipo = 'CDB'",
                              [data_of]).fetchall():
        c, st = resolve(ec, en)
        if c in universo:
            cobertos.add(c)
    dep = {c: s for c, s in con.execute("SELECT cnpj8, saldo FROM ifdata_deposito_prazo WHERE anomes = ?", [am]).fetchall()}
    N = {c for c in universo if (dep.get(c) or 0) > 0 or c in cobertos}
    X = N & cobertos
    saldoN, saldoX = sum(dep.get(c) or 0 for c in N), sum(dep.get(c) or 0 for c in X)
    print(f"cobertura_cdb {data_of} (BCB {data_bcb}, IF.data {am}): N tabela {n_tab} x refeito {len(N)}; X tabela {x_tab} x refeito {len(X)}; "
          f"% do saldo tabela {sx / sn:.4%} x refeito {saldoX / saldoN:.4%}; universo regulatório {len(universo)}")

# ---------- of_cobertura das outras famílias, refeita do bruto ----------
import hashlib  # noqa: E402

EXEMPLO = "13456789000112"
prob_cob = 0
for fam in ("funds", "credit-fixed-incomes", "treasure-titles", "variable-incomes"):
    for pasta in sorted((RAIZ / "dados" / "raw").glob(f"*/{fam}")):
        dia = pasta.parent.name
        cob = {r[0]: r[1:] for r in con.execute(
            """SELECT endpoint, linhas, total_declarado, situacao, linhas_distintas, linhas_exemplo, espelho_de, ok
               FROM of_cobertura WHERE data_coleta = ? AND familia = ?""", [dia, fam]).fetchall()}
        sigs = {}
        for arq in sorted(pasta.glob("*.json.gz")):
            reg = json.load(gzip.open(arq, "rt", encoding="utf-8"))
            regs = [p for pag in reg["paginas"] for p in pag["data"]]
            meta = (reg["paginas"][0]["meta"] if reg["paginas"] else reg.get("meta_da_parada")) or {}
            total = it(meta.get("totalRecords"))
            nex = sum(dig((p.get("participant") or {}).get("cnpjNumber")) == EXEMPLO for p in regs)
            sit = ("falhou" if reg["erro"] else "so_dados_de_exemplo" if regs and nex == len(regs) else
                   "sem_total_declarado" if total is None else "completo" if len(regs) == total else
                   "completo_total_errado" if len(regs) > total else "incompleto")
            distintas = len({json.dumps(p, sort_keys=True, ensure_ascii=False) for p in regs})
            c = cob.pop(reg["url"], None)
            if c is None or tuple(c[:5]) != (len(regs), total, sit, distintas, nex) or c[6] != (reg["erro"] is None):
                prob_cob += 1
                print(f"   COBERTURA difere {fam} {reg['marcas'][0]}: base={c}")
                continue
            itens = sorted(hashlib.sha1(json.dumps({k: v for k, v in p.items() if k != "participant"}, sort_keys=True,
                                                   ensure_ascii=False).encode()).hexdigest() for p in regs)
            sigs[reg["url"]] = ((hashlib.sha1("".join(itens).encode()).hexdigest() if itens else None), reg["marcas"][0],
                                reg.get("cnpj_organizacao") or reg["organizacao"], sit, c[5])
        prob_cob += len(cob)
        grupos = defaultdict(list)
        for s, m, o, si, e in sigs.values():
            if s and si != "so_dados_de_exemplo":
                grupos[(o, s)].append((m.lower(), m, e))
        for eps in grupos.values():
            eps.sort()
            for _, m, e in eps:
                if e != (None if m == eps[0][1] else eps[0][1]):
                    prob_cob += 1
                    print(f"   ESPELHO difere {fam} {m}: base={e}")
        print(f"of_cobertura {fam} {dia}: {len(sigs)} endpoints refeitos do bruto; situações {dict(Counter(v[3] for v in sigs.values()))}")
print("PROBLEMAS na cobertura das outras famílias:", prob_cob)
