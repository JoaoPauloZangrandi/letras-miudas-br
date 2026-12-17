"""Painel do CDB no Open Finance: simulador de migração e ranking, com as taxas praticadas (M-1).

Rodar: `uv run python -m relatorios.painel`. Grava `dados/painel.html`, uma página só, que abre no
navegador sem servidor. Ela embute:
- todos os CDBs do último dia coletado no Open Finance (`of_rfb_unico`), com o emissor ligado ao
  cadastro do BCB e o conglomerado do IF.data (para o limite do FGC);
- o CDI mais recente (`coleta/cdi.py`) e as regras de `motor/parametros.py`;
- o motor `painel/motor.js` (o mesmo que os testes rodam) e a situação de cada endpoint.
Antes: `coleta.openfinance`, `coleta.bcb` e `coleta.cdi`.

Taxa típica de cada linha: a mediana das operações do mês, pelas 4 faixas que o Open Finance
publica (valor e % das operações de cada faixa). Sem faixas com operação, fica a taxa mínima; sem
nenhuma taxa (o Inter publica zero em tudo), a linha fica fora do simulador.
"""
import argparse
import json
from collections import Counter, defaultdict
from datetime import date, datetime

import duckdb

from coleta.openfinance import BASE, RAIZ
from motor.parametros import para_o_painel
from relatorios.cobertura_cdb import (SEGMENTOS_CDB, SISTEMA_COOPERATIVO, assinatura_nome, cnpj8,
                                      resolve_por_nome)

MODELO = RAIZ / "painel" / "modelo.html"
MOTOR = RAIZ / "painel" / "motor.js"
SAIDA = RAIZ / "dados" / "painel.html"

INDEXADOR = {"DI": "CDI"}  # "DI" aparece como sinônimo de CDI (Itaú, Santander, PicPay, BRB)
RESGATE = {"Diário": "DIARIA"}  # um registro usa o texto no lugar do código da especificação
PUBLICO = {"PESSOA_NATURAL": "PF", "PESSOA_JURIDICA": "PJ"}
TAXA_VALIDA = (0.5, 3.0)  # % do CDI aceito no simulador; o motor.js usa o mesmo intervalo

CAMPOS = ["dist", "emissor", "cnpj", "status", "grupo", "grupoNome", "indexador", "taxaMin",
          "taxaTip", "taxaMax", "fonteTip", "prazo", "carencia", "resgate", "valorMin", "publico", "n"]
TEXTOS = {"dist", "emissor", "status", "grupo", "grupoNome", "indexador", "fonteTip", "prazo",
          "carencia", "resgate", "publico"}


def taxas(f, ops, tmin, tmax):
    """(típica, de onde veio, mínima, máxima). f e ops: valor e % das operações das 4 faixas."""
    faixas = sorted((v, o) for v, o in zip(f, ops) if v and v > 0 and o and o > 0)
    positivos = [v for v in f if v and v > 0]
    menor = tmin if tmin and tmin > 0 else (min(positivos) if positivos else None)
    maior = tmax if tmax and tmax > 0 else (max(positivos) if positivos else None)
    if faixas:
        total, acumulado = sum(o for _, o in faixas), 0.0
        for v, o in faixas:
            acumulado += o
            if acumulado >= total / 2:
                return v, "mediana das operações", menor, maior
    if menor:
        return menor, "mínima (sem operações nas faixas)", menor, maior
    return None, "sem taxa publicada", None, None


def cadastro(con):
    """Universo do BCB (em funcionamento, segmentos que emitem CDB), índice por nome e IF.data."""
    dia_bcb = con.execute("SELECT max(data_coleta) FROM bcb_instituicoes").fetchone()[0]
    am = con.execute("SELECT max(anomes) FROM ifdata_cadastro").fetchone()[0]
    if dia_bcb is None or am is None:
        raise SystemExit("A base não tem o cadastro do BCB: rode antes `uv run python -m coleta.bcb`.")
    universo = dict(con.execute(
        f"""SELECT cnpj8, nome FROM bcb_instituicoes
            WHERE data_coleta = ? AND segmento IN ({", ".join("?" for _ in SEGMENTOS_CDB)})""",
        [dia_bcb, *SEGMENTOS_CDB]).fetchall())
    indice = defaultdict(list)
    for c, nome in universo.items():
        indice[assinatura_nome(nome)].append(c)
    cad = {c: {"nome": nome, "cong": cong, "lider": lider, "situacao": sit}
           for c, nome, cong, lider, sit in con.execute(
               """SELECT cnpj8, nome, conglomerado_prudencial, cnpj_lider, situacao
                  FROM ifdata_cadastro WHERE anomes = ?""", [am]).fetchall()}
    return universo, indice, cad, dia_bcb, am


def resolvedor(universo, indice, cad):
    def resolve(cnpj, nome):
        c = cnpj8(cnpj)
        if c in universo:
            return c, ""
        por_nome = resolve_por_nome(nome, indice)
        if por_nome:
            return por_nome, ""
        info = cad.get(c) or {}
        if info.get("situacao") == "LE":
            return c, "emissor em liquidação extrajudicial"
        if info:
            return c, "o CNPJ informado não é de banco ou financeira em funcionamento"
        return c, "emissor não encontrado no cadastro do BCB"

    def grupo(c):
        c = SISTEMA_COOPERATIVO.get(c, c)
        return (cad.get(c) or {}).get("cong") or c

    def nome_grupo(c):
        info = cad.get(SISTEMA_COOPERATIVO.get(c, c)) or {}
        lider = cad.get(cnpj8(info.get("lider"))) if info.get("lider") else None
        return (lider or info or {}).get("nome") or universo.get(c) or c

    return resolve, grupo, nome_grupo


def catalogo(con, dia, universo, indice, cad):
    resolve, grupo, nome_grupo = resolvedor(universo, indice, cad)
    linhas = []
    for (marca, emissor_cnpj, emissor_nome, indexador, tmin, tmax, f1, o1, f2, o2, f3, o3, f4, o4,
         valor_min, prazo, carencia, resgate, publico) in con.execute(
            """SELECT coalesce(nullif(split_part(marcas, ' | ', 1), ''), organizacao), emissor_cnpj, emissor_nome, indexador,
                      taxa_min, taxa_max, taxa_f1, taxa_f1_ops, taxa_f2, taxa_f2_ops,
                      taxa_f3, taxa_f3_ops, taxa_f4, taxa_f4_ops, valor_minimo,
                      prazo_faixa, carencia_faixa, resgate, publico
               FROM of_rfb_unico WHERE data_coleta = ? AND tipo = 'CDB'""", [dia]).fetchall():
        c, status = resolve(emissor_cnpj, emissor_nome)
        tip, fonte, menor, maior = taxas([f1, f2, f3, f4], [o1, o2, o3, o4], tmin, tmax)
        linhas.append({
            "dist": marca, "emissor": universo.get(c) or (cad.get(c) or {}).get("nome") or emissor_nome,
            "cnpj": c, "status": status, "grupo": grupo(c) if not status else None,
            "grupoNome": nome_grupo(c) if not status else None,
            "indexador": INDEXADOR.get(indexador, indexador), "taxaMin": menor, "taxaTip": tip,
            "taxaMax": maior, "fonteTip": fonte, "prazo": prazo, "carencia": carencia,
            "resgate": RESGATE.get(resgate, resgate), "valorMin": valor_min,
            "publico": PUBLICO.get(publico, publico),
        })
    return linhas


def simulavel(l):
    """Entra no simulador: PF, % do CDI, emissor em funcionamento e taxa típica tirada das
    operações do mês, dentro do intervalo válido. Linha sem operação nas faixas (só mínima e
    máxima, ex.: Neon a 207% do CDI em 11/2026) fica só no ranking: não há praticado para ela."""
    return (l["publico"] == "PF" and l["indexador"] == "CDI" and not l["status"]
            and l["fonteTip"] == "mediana das operações"
            and TAXA_VALIDA[0] <= l["taxaTip"] <= TAXA_VALIDA[1])


def junta(linhas):
    """Linhas iguais em tudo menos o distribuidor viram uma só, com os distribuidores juntos e `n` =
    quantos registros do Open Finance ela reúne (a XP repete o Banco XP em Rico, Monte Bravo...)."""
    grupos = {}
    for l in linhas:
        chave = tuple(l[c] for c in CAMPOS if c not in ("dist", "n"))
        g = grupos.get(chave)
        if g is None:
            grupos[chave] = g = dict(l, dist=set(), n=0)
        g["dist"].add(l["dist"])
        g["n"] += 1
    for g in grupos.values():
        g["dist"] = "; ".join(sorted(g["dist"]))
    return list(grupos.values())


def por_distribuidor(linhas):
    tabela = defaultdict(lambda: {"registros": 0, "emissores": set(), "sem_taxa": 0, "simulaveis": 0})
    for l in linhas:
        d = tabela[l["dist"]]
        d["registros"] += 1
        d["sem_taxa"] += l["taxaTip"] is None
        d["simulaveis"] += simulavel(l)
        if not l["status"]:
            d["emissores"].add(l["cnpj"])
    return sorted(({"dist": k, **v, "emissores": len(v["emissores"])} for k, v in tabela.items()),
                  key=lambda x: -x["registros"])


def compacta(linhas):
    """Colunas fixas e textos repetidos trocados por índice: o HTML fica bem menor."""
    textos = {c: [] for c in TEXTOS}
    posicao = {c: {} for c in TEXTOS}
    saida = []
    for l in linhas:
        linha = []
        for c in CAMPOS:
            v = l[c]
            if c in TEXTOS and v is not None:
                if v not in posicao[c]:
                    posicao[c][v] = len(textos[c])
                    textos[c].append(v)
                v = posicao[c][v]
            elif isinstance(v, float):
                v = round(v, 6)
            linha.append(v)
        saida.append(linha)
    return {"campos": CAMPOS, "textos": textos, "linhas": saida}


def endpoints(con, dia):
    return [dict(zip(["organizacao", "marcas", "situacao", "linhas", "total_declarado", "erro", "espelho_de"], r))
            for r in con.execute(
                """SELECT organizacao, marcas, situacao, linhas, total_declarado, erro, espelho_de
                   FROM of_cobertura WHERE data_coleta = ? AND familia = 'bank-fixed-incomes'
                   ORDER BY situacao <> 'completo' DESC, linhas DESC""", [dia]).fetchall()]


def universo_cdb(con):
    r = con.execute(
        """SELECT data_of, count(*) FILTER (WHERE situacao <> 'sem_deposito_a_prazo'),
                  count(*) FILTER (WHERE situacao = 'coberto'),
                  sum(deposito_prazo) FILTER (WHERE situacao <> 'sem_deposito_a_prazo'),
                  sum(deposito_prazo) FILTER (WHERE situacao = 'coberto')
           FROM cobertura_cdb WHERE data_of = (SELECT max(data_of) FROM cobertura_cdb)
           GROUP BY data_of""").fetchone()
    if not r:
        return None
    return {"data_of": str(r[0]), "n": r[1], "no_of": r[2], "saldo_n": r[3], "saldo_no_of": r[4]}


def mes_anterior(d):
    return f"{12 if d.month == 1 else d.month - 1:02d}/{d.year - 1 if d.month == 1 else d.year}"


def gera(dia=None):
    with duckdb.connect(str(BASE), read_only=True) as con:
        dia = dia or con.execute("SELECT max(data_coleta) FROM of_rfb_unico").fetchone()[0]
        cdi = con.execute("SELECT data_ref, cdi_aa FROM cdi ORDER BY data_ref DESC LIMIT 1").fetchone() \
            if con.execute("SELECT count(*) FROM information_schema.tables WHERE table_name = 'cdi'").fetchone()[0] else None
        if not cdi:
            raise SystemExit("A base não tem o CDI: rode antes `uv run python -m coleta.cdi`.")
        universo, indice, cad, dia_bcb, am = cadastro(con)
        linhas = catalogo(con, dia, universo, indice, cad)
        eps = endpoints(con, dia)
        uni = universo_cdb(con)

    fora = Counter((l["emissor"], l["status"]) for l in linhas if l["status"])
    sim = [l for l in linhas if simulavel(l)]
    juntas = junta(linhas)
    resumo = {
        "linhas": len(linhas), "combinacoes": len(juntas), "pf": sum(l["publico"] == "PF" for l in linhas),
        "distribuidores": len({l["dist"] for l in linhas}),
        "emissores": len({l["cnpj"] for l in linhas if not l["status"]}),
        "simulaveis": len(sim), "combinacoes_simulaveis": sum(simulavel(l) for l in juntas),
        "emissores_simulaveis": len({l["cnpj"] for l in sim}),
        "por_indexador": Counter(l["indexador"] for l in linhas).most_common(),
        "sem_taxa": sum(l["taxaTip"] is None for l in linhas),
        "fora_do_simulador": [{"emissor": e, "motivo": m, "linhas": n} for (e, m), n in fora.most_common()],
        "por_distribuidor": por_distribuidor(linhas),
    }
    dados = {
        "gerado_em": datetime.now().isoformat(timespec="minutes"), "dia_of": str(dia),
        "mes_praticado": mes_anterior(dia), "cdi": {"data_ref": str(cdi[0]), "valor": cdi[1]},
        "cadastro": {"bcb": str(dia_bcb), "ifdata_anomes": am}, "parametros": para_o_painel(),
        "taxa_valida": TAXA_VALIDA, "resumo": resumo, "endpoints": eps, "universo": uni,
        "catalogo": compacta(juntas),
    }
    texto = json.dumps(dados, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    pagina = (MODELO.read_text(encoding="utf-8")
              .replace("/*__MOTOR__*/", MOTOR.read_text(encoding="utf-8"))
              .replace("/*__DADOS__*/", f"const DADOS = {texto};"))
    SAIDA.parent.mkdir(parents=True, exist_ok=True)
    SAIDA.write_text(pagina, encoding="utf-8")
    return resumo, dados


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", type=date.fromisoformat, help="dia da coleta do Open Finance (padrão: o último)")
    args = ap.parse_args()
    resumo, dados = gera(args.data)
    print(f"Open Finance de {dados['dia_of']} (praticado em {dados['mes_praticado']}); "
          f"CDI {dados['cdi']['valor']:.2%} em {dados['cdi']['data_ref']}")
    print(f"  {resumo['linhas']} registros de CDB ({resumo['pf']} para pessoa física) em "
          f"{resumo['combinacoes']} combinações distintas; {resumo['distribuidores']} distribuidores, "
          f"{resumo['emissores']} emissores identificados")
    print(f"  no simulador (PF, % do CDI, emissor em funcionamento, com operação no mês, taxa válida): {resumo['simulaveis']} "
          f"registros ({resumo['combinacoes_simulaveis']} combinações) de {resumo['emissores_simulaveis']} emissores")
    print(f"  sem taxa publicada: {resumo['sem_taxa']}; fora do simulador por emissor: "
          f"{sum(f['linhas'] for f in resumo['fora_do_simulador'])} linhas")
    print(f"Gravado {SAIDA.relative_to(RAIZ)} ({SAIDA.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
