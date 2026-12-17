"""Auditoria 1: bruto do Open Finance (renda fixa bancária) x tabela of_rfb, campo a campo.

Leitor escrito do zero a partir da especificação (não importa o normalizador do projeto).
Confere, para cada dia com bruto: número de linhas por endpoint, a chave (endpoint, página,
posição), cada coluna e o linha_json. Depois confere of_cobertura e a view of_rfb_unico.
"""
import gzip
import hashlib
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

import duckdb

RAIZ = Path(__file__).resolve().parents[1]
BASE = RAIZ / "dados" / "letras.duckdb"
EXEMPLO = "13456789000112"


def digitos(s):
    return "".join(ch for ch in s if ch.isdigit()) if isinstance(s, str) else None


def f(x):
    if x is None:
        return None
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def esperado(reg, pag, pos, p, dia):
    part = p.get("participant") or {}
    idx = p.get("index") if isinstance(p.get("index"), dict) else {}
    rate = idx.get("issueRemunerationRate") if isinstance(idx.get("issueRemunerationRate"), dict) else {}
    cond = p.get("investmentConditions") if isinstance(p.get("investmentConditions"), dict) else {}
    faixas = {}
    for pr in rate.get("prices") or []:
        lab = str(pr.get("interval", ""))
        if lab in ("1_FAIXA", "2_FAIXA", "3_FAIXA", "4_FAIXA"):
            k = int(lab[0])
            assert k not in faixas, ("faixa repetida", reg["url"], pag["pagina"], pos)
            faixas[k] = (f(pr.get("value")), f(pr.get("operationRate")))
    linha = {
        "data_coleta": dia, "familia": "bank-fixed-incomes", "endpoint": reg["url"],
        "marcas": " | ".join(reg["marcas"]), "organizacao": reg["organizacao"],
        "pagina": pag["pagina"], "posicao": pos,
        "participante_nome": part.get("name"), "participante_marca": part.get("brand"),
        "participante_cnpj": digitos(part.get("cnpjNumber")), "participante_url": part.get("urlComplementaryList"),
        "exemplo": digitos(part.get("cnpjNumber")) == EXEMPLO,
        "emissor_cnpj": digitos(p.get("issuerInstitutionCnpjNumber")), "emissor_nome": p.get("issuerInstitutionName"),
        "tipo": p.get("investmentType"), "indexador": idx.get("indexer"), "indexador_info": idx.get("indexerAdditionalInfo"),
        "taxa_min": f(rate.get("minimum")), "taxa_max": f(rate.get("maximum")),
        "valor_minimo": f(cond.get("minimumAmount")), "prazo_faixa": cond.get("expirationPeriod"),
        "carencia_faixa": cond.get("gracePeriod"), "resgate": cond.get("redemptionTerm"),
        "publico": p.get("targetAudience"),
        "linha_json": json.dumps(p, ensure_ascii=False, sort_keys=True),
    }
    vazias, soma = 0, 0.0
    for k in range(1, 5):
        v, o = faixas.get(k, (None, None))
        linha[f"taxa_f{k}"], linha[f"taxa_f{k}_ops"] = v, o
        vazias += (not v) and (not o)
        soma += o or 0.0
    linha["taxa_faixas_vazias"], linha["taxa_soma_ops"] = vazias, round(soma, 6)
    return linha


def igual(a, b):
    if isinstance(a, float) or isinstance(b, float):
        if a is None or b is None:
            return a is b
        return math.isclose(a, b, rel_tol=0, abs_tol=1e-12)
    return a == b


def main():
    con = duckdb.connect(str(BASE), read_only=True)
    cols = [c[0] for c in con.execute("DESCRIBE of_rfb").fetchall()]
    problemas = 0
    for pasta in sorted((RAIZ / "dados" / "raw").glob("*/bank-fixed-incomes")):
        dia = pasta.parent.name
        base = {}
        for r in con.execute("SELECT * FROM of_rfb WHERE data_coleta = ?", [dia]).fetchall():
            linha = dict(zip(cols, r))
            linha["data_coleta"] = str(linha["data_coleta"])
            chave = (linha["endpoint"], linha["pagina"], linha["posicao"])
            assert chave not in base, ("chave repetida na base", chave)
            base[chave] = linha
        n_bruto, difs, faltam = 0, Counter(), []
        por_ep = Counter()
        for arq in sorted(pasta.glob("*.json.gz")):
            reg = json.load(gzip.open(arq, "rt", encoding="utf-8"))
            for pag in reg["paginas"]:
                for pos, p in enumerate(pag["data"]):
                    n_bruto += 1
                    por_ep[reg["url"]] += 1
                    e = esperado(reg, pag, pos, p, dia)
                    b = base.pop((reg["url"], pag["pagina"], pos), None)
                    if b is None:
                        faltam.append((reg["url"], pag["pagina"], pos))
                        continue
                    for c, v in e.items():
                        if not igual(v, b[c]):
                            difs[c] += 1
                            if difs[c] <= 3:
                                print(f"    {dia} DIF {c}: bruto={v!r:.80} base={b[c]!r:.80} ({reg['url'][:50]} p{pag['pagina']} #{pos})")
        sobram = len(base)
        print(f"{dia}: bruto {n_bruto} registros em {len(por_ep)} endpoints; base {n_bruto - len(faltam) + sobram}; "
              f"faltam na base {len(faltam)}; sobram na base {sobram}; colunas diferentes: {dict(difs) or 'nenhuma'}")
        problemas += len(faltam) + sobram + sum(difs.values())
        # cobertura do dia, refeita do bruto
        cob = {r[0]: r[1:] for r in con.execute(
            """SELECT endpoint, linhas, total_declarado, situacao, linhas_distintas, linhas_exemplo, espelho_de, ok
               FROM of_cobertura WHERE data_coleta = ? AND familia = 'bank-fixed-incomes'""", [dia]).fetchall()}
        assinaturas, org = {}, {}
        for arq in sorted(pasta.glob("*.json.gz")):
            reg = json.load(gzip.open(arq, "rt", encoding="utf-8"))
            regs = [p for pag in reg["paginas"] for p in pag["data"]]
            meta = (reg["paginas"][0]["meta"] if reg["paginas"] else reg.get("meta_da_parada")) or {}
            try:
                total = int(meta.get("totalRecords"))
            except (TypeError, ValueError):
                total = None
            n_ex = sum(digitos((p.get("participant") or {}).get("cnpjNumber")) == EXEMPLO for p in regs)
            if reg["erro"]:
                sit = "falhou"
            elif regs and n_ex == len(regs):
                sit = "so_dados_de_exemplo"
            elif total is None:
                sit = "sem_total_declarado"
            elif len(regs) == total:
                sit = "completo"
            elif len(regs) > total:
                sit = "completo_total_errado"
            else:
                sit = "incompleto"
            distintas = len({json.dumps(p, sort_keys=True, ensure_ascii=False) for p in regs})
            c = cob.pop(reg["url"], None)
            if c is None:
                print(f"    {dia} endpoint sem linha na cobertura: {reg['url']}")
                problemas += 1
                continue
            esp = (len(regs), total, sit, distintas, n_ex)
            if tuple(c[:5]) != esp or c[6] != (reg["erro"] is None):
                print(f"    {dia} COBERTURA difere {reg['marcas'][0]}: base={c} refeito={esp}")
                problemas += 1
            if distintas != len(regs):
                print(f"    {dia} REPETIDOS no endpoint {reg['marcas'][0]}: {len(regs) - distintas} registros iguais")
            # assinatura sem participant, para conferir espelhos
            itens = sorted(hashlib.sha1(json.dumps({k: v for k, v in p.items() if k != "participant"}, sort_keys=True,
                                                   ensure_ascii=False).encode()).hexdigest() for p in regs)
            assinaturas[reg["url"]] = (hashlib.sha1("".join(itens).encode()).hexdigest() if itens else None, reg["marcas"],
                                      reg.get("cnpj_organizacao") or reg["organizacao"], sit, c[5])
        if cob:
            print(f"    {dia} cobertura com endpoint sem bruto: {list(cob)}")
            problemas += len(cob)
        # espelhos: refaz a regra (mesma organização e mesmo conteúdo; canônico = 1ª marca em ordem alfabética)
        grupos = defaultdict(list)
        for url, (sig, marcas, o, sit, esp_base) in assinaturas.items():
            if sig and sit != "so_dados_de_exemplo":
                grupos[(o, sig)].append((marcas[0].lower(), marcas[0], url, esp_base))
        for (o, sig), eps in grupos.items():
            eps.sort()
            canon = eps[0][1]
            for _, m, url, esp_base in eps:
                deveria = None if m == canon else canon
                if esp_base != deveria:
                    print(f"    {dia} ESPELHO difere {m}: base={esp_base} refeito={deveria}")
                    problemas += 1
        for url, (sig, marcas, o, sit, esp_base) in assinaturas.items():
            if (not sig or sit == "so_dados_de_exemplo") and esp_base:
                print(f"    {dia} ESPELHO indevido {marcas[0]}")
                problemas += 1
        esp_list = [(m[0], e) for u, (s, m, o, si, e) in assinaturas.items() if e]
        print(f"    espelhos: {esp_list}")
        # view _unico = base - espelhos - exemplos
        n_unico = con.execute("SELECT count(*) FROM of_rfb_unico WHERE data_coleta = ?", [dia]).fetchone()[0]
        n_calc = con.execute("""SELECT count(*) FROM of_rfb t JOIN of_cobertura c USING (data_coleta, familia, endpoint)
                                WHERE t.data_coleta = ? AND c.espelho_de IS NULL AND NOT t.exemplo""", [dia]).fetchone()[0]
        print(f"    of_rfb_unico {n_unico} (refeito {n_calc})")
        problemas += n_unico != n_calc
    print("PROBLEMAS:", problemas)
    sys.exit(1 if problemas else 0)


if __name__ == "__main__":
    main()
