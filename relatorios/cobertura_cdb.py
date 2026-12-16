"""Cobertura dos CDBs (passo 3): das instituições que podem emitir CDB, quantas aparecem com CDB
nos dados abertos do Open Finance?

Quem pode emitir CDB: Resolução CMN nº 5.005, de 24/3/2022, art. 1º, § 1º (texto conferido em
16/12/2026 na API de normativos do BCB). Podem captar depósito a prazo com certificado (CDB):
  I bancos múltiplos; II bancos comerciais; III bancos de investimento; IV bancos de
  desenvolvimento; V caixas econômicas; VI sociedades de crédito, financiamento e investimento.
As cooperativas captam depósito a prazo só por RDB (art. 2º) e ficam fora.

Contagem:
  universo regulatório  instituições em funcionamento desses tipos (lista do BCB do dia);
  N (emissores ativos)  as que captam: saldo de depósito a prazo no IF.data ou CDB no Open Finance;
  X (cobertas)          as de N com pelo menos um CDB nos dados abertos do Open Finance.
Também mede a cobertura pelo saldo: % do depósito a prazo de N que está em emissores cobertos.
O saldo soma CDB e RDB, porque o IF.data não separa os dois.

"Coberta" quer dizer que o emissor aparece com CDB em alguma prateleira do Open Finance; não
garante que todos os CDBs dele estejam mapeados. A coluna `canal_proprio_of` diz se o próprio
conglomerado publica renda fixa no Open Finance (onde costumam estar as ofertas do app dele).

CNPJ do emissor errado na fonte: XP, Rico e outros escritórios da XP publicam o CNPJ da XP
Corretora no lugar do Banco XP; o Inter às vezes publica o da Inter DTVM; o Nubank, o da Nu
Pagamentos. Quando o CNPJ declarado não é de uma instituição que pode emitir CDB, o emissor é
procurado pelo nome (sem acento, sem as palavras genéricas como "banco" e "S.A."), e só é aceito
se o nome apontar para uma única instituição do universo. Toda correção, e todo CNPJ que ficou sem
solução, sai em `cobertura/cdb_cnpj_nao_reconhecidos.csv`.

Situação de cada instituição do universo:
  coberto               aparece como emissora de CDB no Open Finance;
  coberto_oferta        não aparece no Open Finance, mas tem CDB numa oferta do dia coletada de
                        uma prateleira pública (tabela `ofertas`, passo 4);
  so_rdb_no_of          capta, mas no Open Finance aparece só com RDB (pode não emitir CDB);
  lacuna                capta e não tem CDB no Open Finance. O motivo diz onde procurar:
                        aparece só com LCA/LCI; o conglomerado publica renda fixa no OF, mas sem
                        CDB deste emissor; o conglomerado participa do OF, mas não publica renda
                        fixa bancária; ou está fora do OF (precisa de fonte externa: passo 4);
  sem_deposito_a_prazo  não tem saldo de depósito a prazo no trimestre: fora de N.

Classificação das lacunas (passo 4): `cobertura/lacunas_cdb.csv`, mantida à mão, com a evidência de
cada emissor (URL, o que a página mostra, data). As classes estão em CLASSES. Com ela o relatório
separa o "N de varejo": tira de N quem declara não atender pessoa física e quem tem indício de que
o CDB não vai ao varejo (as duas classes de indício aparecem separadas no resumo).

Uso:
    uv run python -m relatorios.cobertura_cdb                    # última coleta de cada fonte
    uv run python -m relatorios.cobertura_cdb --data 2026-12-15  # coleta do Open Finance dessa data

Saídas: tabela `cobertura_cdb` na base, os dois CSVs em `cobertura/` (versionados) e o resumo.
"""
import argparse
import csv
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import date

import duckdb

from coleta.bcb import cnpj8
from coleta.openfinance import BASE, RAIZ, garante_tabela, insere, le_gz, pasta_do_dia

# segmento na lista do BCB -> inciso do art. 1º, § 1º, da Resolução CMN nº 5.005/2022
SEGMENTOS_CDB = {
    "Banco Múltiplo": "I - banco múltiplo",
    "Banco do Brasil - Banco Múltiplo": "I - banco múltiplo",
    "Banco Múltiplo Cooperativo": "I - banco múltiplo",
    "Banco Comercial": "II - banco comercial",
    "Banco Comercial Estrangeiro - Filial no país": "II - banco comercial",
    "Banco de Investimento": "III - banco de investimento",
    "Banco de Desenvolvimento": "IV - banco de desenvolvimento",
    "BNDES": "IV - banco de desenvolvimento",
    "Caixa Econômica Federal": "V - caixa econômica",
    "Sociedade de Crédito, Financiamento e Investimento": "VI - financeira (SCFI)",
}
# Os bancos cooperativos ficam num conglomerado próprio no IF.data, mas o sistema deles participa
# do Open Finance pela confederação (diretório conferido em 15/12/2026).
SISTEMA_COOPERATIVO = {
    "01181521": "03795072",  # Banco Cooperativo Sicredi -> Confederação Sicredi
    "02038232": "04891850",  # Banco Sicoob -> Confederação Nacional das Cooperativas do Sicoob
}
GENERICAS = {"S", "A", "SA", "BANCO", "BCO", "BANK", "SOCIEDADE", "SOC", "DE", "DO", "DA", "DOS", "DAS", "E",
             "CREDITO", "FINANCIAMENTO", "INVESTIMENTO", "INVESTIMENTOS", "CFI", "SCFI", "FINANCEIRA",
             "FINANCIADORA", "MULTIPLO", "COMERCIAL", "EM", "LIQUIDACAO", "EXTRAJUDICIAL", "LTDA", "INSTITUICAO"}
MOTIVOS = {
    "so_rdb": "aparece no Open Finance só com RDB (o depósito a prazo pode ser todo RDB)",
    "so_lca_lci": "aparece no Open Finance só com LCA/LCI",
    "conglomerado_publica_rfb": "o conglomerado publica renda fixa no Open Finance, mas sem CDB deste emissor",
    "conglomerado_no_of_sem_rfb": "o conglomerado participa do Open Finance, mas não publica renda fixa bancária",
    "fora_do_of": "fora do Open Finance",
}
PASTA_SAIDA = RAIZ / "cobertura"
CLASSIFICACAO = PASTA_SAIDA / "lacunas_cdb.csv"
# classes de `cobertura/lacunas_cdb.csv`: (rótulo, conta no N de varejo?)
CLASSES = {
    "sem_oferta_varejo": ("o próprio site declara que não atende pessoa física (atacado)", False),
    "grupo_sem_cdb_no_varejo": ("indício: o grupo publica a prateleira completa no OF, sem CDB deste emissor", False),
    "so_lca_lci_no_varejo": ("indício: no varejo aparece só com LCA/LCI, não com CDB", False),
    "varejo_canal_proprio": ("vende CDB à pessoa física no canal próprio (as que seguem lacuna: sem taxa pública)", True),
    "varejo_via_distribuidor": ("tem oferta pública de CDB num distribuidor", True),
    "indeterminado": ("sem evidência ainda (ver evidência no CSV)", True),
}
COLUNAS = [
    ("data_of", "DATE"), ("data_bcb", "DATE"), ("anomes_ifdata", "INTEGER"),
    ("cnpj8", "VARCHAR"), ("nome", "VARCHAR"), ("segmento", "VARCHAR"), ("tipo_cmn_5005", "VARCHAR"),
    ("sr", "VARCHAR"), ("conglomerado", "VARCHAR"), ("deposito_prazo", "DOUBLE"),
    ("cdb_no_of", "INTEGER"), ("cdb_cnpj_corrigido", "INTEGER"), ("outros_no_of", "VARCHAR"),
    ("distribuidores_of", "VARCHAR"), ("canal_proprio", "VARCHAR"), ("canal_proprio_of", "VARCHAR"),
    ("situacao", "VARCHAR"), ("motivo_chave", "VARCHAR"), ("motivo", "VARCHAR"),
    ("ofertas_dia", "INTEGER"), ("fontes_oferta", "VARCHAR"), ("data_ofertas", "DATE"),
    ("classificacao", "VARCHAR"), ("evidencia", "VARCHAR"),
]
# onde está o canal próprio do emissor (o app/site do próprio conglomerado)
CANAIS = {
    "publica_rfb_no_of": "publica renda fixa no Open Finance",
    "no_of_sem_rfb": "participa do Open Finance sem publicar renda fixa",
    "fora_do_of": "fora do Open Finance",
}
COLUNAS_AUDITORIA = ["cnpj8_declarado", "nome_declarado", "linhas_cdb", "distribuidores",
                     "cadastro_ifdata", "lista_bcb_hoje", "resolvido_para", "nome_resolvido"]


def bi(x):
    return f"{(x or 0) / 1e9:,.1f}".replace(",", "X").replace(".", ",").replace("X", ".")


def assinatura_nome(nome):
    """Palavras que distinguem a instituição: sem acento, sem as genéricas ("banco", "S.A.",
    "crédito, financiamento e investimento"...), na ordem, sem repetir. Palavra cortada no fim
    (ex.: "FINANCIA") conta como genérica se é o começo de uma genérica."""
    s = unicodedata.normalize("NFKD", nome or "").encode("ascii", "ignore").decode().upper()
    out = []
    for t in re.findall(r"[A-Z0-9]+", s):
        generica = (t in GENERICAS or (len(t) >= 3 and any(g.startswith(t) for g in GENERICAS))
                    or any(t.startswith(g) for g in GENERICAS if len(g) >= 6))
        if not generica and t not in out:
            out.append(t)
    return tuple(out)


def candidatos_por_nome(nome, indice):
    """Instituições do universo cujo nome bate com `nome`: igual, ou começando por ele (nomes
    cortados). O nome igual tem prioridade sobre o começo."""
    sig = assinatura_nome(nome)
    if not sig:
        return set()
    if indice.get(sig):
        return set(indice[sig])
    return {c for s, cs in indice.items() if s[:len(sig)] == sig for c in cs}


def resolve_por_nome(nome, indice):
    """CNPJ de uma única instituição do universo cujo nome bate com `nome`. Ambíguo ou sem par: None."""
    cands = candidatos_por_nome(nome, indice)
    return cands.pop() if len(cands) == 1 else None


def resolve_oferta(nome, indice, universo):
    """Como resolve_por_nome, mas desempata pelo tipo que o nome indica ("CFI", "SCFI",
    "Financeira" -> financeira; "Banco"/"Bank" -> banco). Ex.: "Omni CFI" é a Omni financeira,
    não o Omni Banco."""
    cands = candidatos_por_nome(nome, indice)
    if len(cands) > 1:
        if re.search(r"\b(S?CFI|FINANCEIRA)\b", nome or "", re.I):
            cands = {c for c in cands if universo[c][1].startswith("Sociedade de Crédito")}
        elif re.search(r"\b(BANCO|BANK|BCO)\b", nome or "", re.I):
            cands = {c for c in cands if not universo[c][1].startswith("Sociedade de Crédito")}
    return cands.pop() if len(cands) == 1 else None


def le_classificacao():
    """Classificação manual das lacunas (cobertura/lacunas_cdb.csv), por CNPJ8."""
    if not CLASSIFICACAO.exists():
        return {}
    with CLASSIFICACAO.open(encoding="utf-8") as f:
        linhas = list(csv.DictReader(f))
    for x in linhas:
        if x["classificacao"] not in CLASSES:
            raise SystemExit(f"{CLASSIFICACAO.name}: classe desconhecida {x['classificacao']!r} ({x['cnpj8']})")
    return {x["cnpj8"].zfill(8): x for x in linhas}


def ofertas_do_dia(con, indice, universo):
    """Ofertas de CDB da coleta mais recente das prateleiras públicas, por emissor do universo.

    Devolve (data, {cnpj8: [n, {fontes}]}, [nomes não reconhecidos])."""
    if not con.execute("SELECT 1 FROM information_schema.tables WHERE table_name = 'ofertas'").fetchone():
        return None, {}, []
    dia = con.execute("SELECT max(data_coleta) FROM ofertas").fetchone()[0]
    tem_cnpj = con.execute("""SELECT 1 FROM information_schema.columns
                              WHERE table_name = 'ofertas' AND column_name = 'emissor_cnpj8'""").fetchone()
    por_emissor, sem_par = defaultdict(lambda: [0, set()]), []
    for nome, fonte, cnpj in con.execute(f"""SELECT emissor_nome, distribuidor, {'emissor_cnpj8' if tem_cnpj else 'NULL'}
                                             FROM ofertas WHERE data_coleta = ? AND tipo = 'CDB'""", [dia]).fetchall():
        # a vitrine do emissor já traz o CNPJ; a prateleira do distribuidor só traz o nome
        c = cnpj if cnpj in universo else resolve_oferta(nome, indice, universo)
        if c:
            por_emissor[c][0] += 1
            por_emissor[c][1].add(fonte)
        else:
            sem_par.append(f"{nome} ({fonte})")
    return dia, por_emissor, sem_par


def produtos_of(con, dia_of, universo, cad, bcb_hoje):
    """Conta os produtos de renda fixa bancária de cada emissor do universo no Open Finance.

    Devolve ({(cnpj8, tipo): [linhas, linhas_por_nome, {distribuidores}]}, auditoria). A
    auditoria lista, só para CDB, cada (CNPJ declarado fora do universo, nome) e como foi
    resolvido. LCI, LCA e RDB fora do universo (ex.: de cooperativas) não entram nela: a
    correção por nome vale para eles, mas fora do universo é o lugar esperado."""
    indice = defaultdict(list)
    for c, (nome, _) in universo.items():
        indice[assinatura_nome(nome)].append(c)
    contagem = defaultdict(lambda: [0, 0, set()])
    auditoria = defaultdict(lambda: [0, set()])
    for emissor, nome, tipo, marca in con.execute(
            """SELECT emissor_cnpj, emissor_nome, tipo, split_part(marcas, ' | ', 1)
               FROM of_rfb_unico WHERE data_coleta = ?""", [dia_of]).fetchall():
        c = cnpj8(emissor)
        por_nome = False
        if c not in universo:
            resolvido = resolve_por_nome(nome, indice)
            if tipo == "CDB":
                a = auditoria[(c, nome, resolvido)]
                a[0] += 1
                a[1].add(marca)
            if not resolvido:
                continue
            c, por_nome = resolvido, True
        item = contagem[(c, tipo)]
        item[0] += 1
        item[1] += por_nome
        item[2].add(marca)
    linhas_aud = []
    for (c, nome, resolvido), (n, marcas) in auditoria.items():
        info = cad.get(c) or {}
        linhas_aud.append({
            "cnpj8_declarado": c, "nome_declarado": nome, "linhas_cdb": n,
            "distribuidores": ", ".join(sorted(marcas)),
            "cadastro_ifdata": (f"{info['nome']} ({info['segmento']}; situação {info['situacao']})"
                                if info else "não está no IF.data"),
            "lista_bcb_hoje": bcb_hoje.get(c, "fora da lista de instituições em funcionamento"),
            "resolvido_para": resolvido, "nome_resolvido": universo[resolvido][0] if resolvido else None,
        })
    linhas_aud.sort(key=lambda x: (x["resolvido_para"] is None, -x["linhas_cdb"]))
    return contagem, linhas_aud


def grupos_open_finance(con, dia_of, grupo):
    """Conglomerados no diretório do Open Finance e, entre eles, os que publicam renda fixa bancária."""
    caminho = pasta_do_dia(dia_of) / "diretorio.json.gz"
    if not caminho.exists():
        raise SystemExit(f"Falta o diretório do Open Finance de {dia_of} ({caminho}).")
    no_of = {grupo(c) for c in (cnpj8(o.get("RegistrationNumber")) for o in le_gz(caminho)) if c}
    rfb = defaultdict(list)
    for org, marcas, sit in con.execute("""SELECT cnpj_organizacao, marcas, situacao FROM of_cobertura
                                           WHERE data_coleta = ? AND familia = 'bank-fixed-incomes'
                                             AND espelho_de IS NULL ORDER BY marcas""", [dia_of]).fetchall():
        rfb[grupo(cnpj8(org))].append(f"{marcas.split(' | ')[0]}: {sit}")
    return no_of, rfb


def calcula(con, dia_of):
    dia_bcb = con.execute("SELECT max(data_coleta) FROM bcb_instituicoes").fetchone()[0]
    am = con.execute("SELECT max(anomes) FROM ifdata_deposito_prazo").fetchone()[0]
    if dia_bcb is None or am is None:
        raise SystemExit("A base não tem o universo do BCB: rode antes `uv run python -m coleta.bcb`.")
    cad = {c: {"sr": sr, "cong": cong, "lider": lider, "segmento": seg, "nome": nome, "situacao": sit}
           for c, sr, cong, lider, seg, nome, sit in con.execute(
               """SELECT cnpj8, sr, conglomerado_prudencial, cnpj_lider, segmento, nome, situacao
                  FROM ifdata_cadastro WHERE anomes = ?""", [am]).fetchall()}
    dep = dict(con.execute("SELECT cnpj8, saldo FROM ifdata_deposito_prazo WHERE anomes = ?", [am]).fetchall())

    def grupo(c):
        c = SISTEMA_COOPERATIVO.get(c, c)
        return (cad.get(c) or {}).get("cong") or c

    def nome_conglomerado(c):
        info = cad.get(c) or {}
        if not info.get("cong"):
            return None
        lider = (cad.get(cnpj8(info.get("lider"))) or {}).get("nome")
        return f"{info['cong']} ({lider})" if lider else info["cong"]

    universo = {c: (nome, seg) for c, nome, seg in con.execute(
        f"""SELECT cnpj8, nome, segmento FROM bcb_instituicoes
            WHERE data_coleta = ? AND segmento IN ({", ".join("?" for _ in SEGMENTOS_CDB)})""",
        [dia_bcb, *SEGMENTOS_CDB]).fetchall()}
    bcb_hoje = dict(con.execute("SELECT cnpj8, segmento FROM bcb_instituicoes WHERE data_coleta = ?",
                                [dia_bcb]).fetchall())
    prod, auditoria = produtos_of(con, dia_of, universo, cad, bcb_hoje)
    no_of, rfb = grupos_open_finance(con, dia_of, grupo)
    indice = defaultdict(list)
    for c, (nome, _) in universo.items():
        indice[assinatura_nome(nome)].append(c)
    dia_ofertas, ofertas, ofertas_sem_par = ofertas_do_dia(con, indice, universo)
    classes = le_classificacao()

    linhas = []
    for c, (nome, seg) in sorted(universo.items()):
        saldo = dep.get(c)
        n_cdb, n_cdb_nome, dist = prod.get((c, "CDB"), (0, 0, set()))
        n_oferta, fontes = ofertas.get(c, (0, set()))
        outros = {t: v for (cc, t), v in prod.items() if cc == c and t != "CDB"}
        proprio = "; ".join(rfb[grupo(c)]) if grupo(c) in rfb else None
        canal = "publica_rfb_no_of" if proprio else ("no_of_sem_rfb" if grupo(c) in no_of else "fora_do_of")
        if n_cdb:
            sit, chave, motivo = "coberto", None, None
        elif n_oferta:
            sit, chave = "coberto_oferta", None
            motivo = f"sem CDB no Open Finance; oferta do dia de {dia_ofertas} em {', '.join(sorted(fontes))}"
        elif not saldo or saldo <= 0:
            sit, chave, motivo = "sem_deposito_a_prazo", None, f"sem saldo de depósito a prazo no IF.data {am}"
        elif "RDB" in outros:
            sit, chave = "so_rdb_no_of", "so_rdb"
            motivo = f"no Open Finance só com RDB ({outros['RDB'][0]} em {', '.join(sorted(outros['RDB'][2]))})"
        else:
            sit = "lacuna"
            if outros:
                chave = "so_lca_lci"
                motivo = "no Open Finance só com " + ", ".join(
                    f"{t} {v[0]} ({', '.join(sorted(v[2]))})" for t, v in sorted(outros.items()))
            elif canal == "publica_rfb_no_of":
                chave, motivo = "conglomerado_publica_rfb", f"{MOTIVOS['conglomerado_publica_rfb']} ({proprio})"
            elif canal == "no_of_sem_rfb":
                chave, motivo = "conglomerado_no_of_sem_rfb", MOTIVOS["conglomerado_no_of_sem_rfb"]
            else:
                chave, motivo = "fora_do_of", MOTIVOS["fora_do_of"]
        linhas.append({
            "data_of": dia_of, "data_bcb": dia_bcb, "anomes_ifdata": am, "cnpj8": c, "nome": nome,
            "segmento": seg, "tipo_cmn_5005": SEGMENTOS_CDB[seg], "sr": (cad.get(c) or {}).get("sr"),
            "conglomerado": nome_conglomerado(c), "deposito_prazo": saldo,
            "cdb_no_of": n_cdb, "cdb_cnpj_corrigido": n_cdb_nome,
            "outros_no_of": ", ".join(f"{t} {v[0]}" for t, v in sorted(outros.items())) or None,
            "distribuidores_of": ", ".join(sorted(dist)) or None, "canal_proprio": canal, "canal_proprio_of": proprio,
            "situacao": sit, "motivo_chave": chave, "motivo": motivo,
            "ofertas_dia": n_oferta, "fontes_oferta": ", ".join(sorted(fontes)) or None,
            "data_ofertas": dia_ofertas if n_oferta else None,
            "classificacao": (classes.get(c) or {}).get("classificacao") if sit != "coberto" else None,
            "evidencia": ((lambda e: f"{e['evidencia']} [{e['evidencia_url']}, {e['verificado_em']}]")(classes[c])
                          if sit != "coberto" and c in classes else None),
        })
    extra = {"dia_ofertas": dia_ofertas, "ofertas_sem_par": ofertas_sem_par,
             "ofertas_cdb": sum(n for n, _ in ofertas.values()) + len(ofertas_sem_par),
             # classificação vencida: o emissor passou a ter CDB no Open Finance ou saiu de N
             "classificados_fora": sorted(set(classes) - {x["cnpj8"] for x in linhas
                                                          if x["situacao"] not in ("coberto", "sem_deposito_a_prazo")})}
    return linhas, auditoria, extra


def grava(linhas, auditoria, dia_of):
    with duckdb.connect(str(BASE)) as con:
        garante_tabela(con, "cobertura_cdb", COLUNAS)
        con.execute("BEGIN")
        con.execute("DELETE FROM cobertura_cdb WHERE data_of = ?", [dia_of])
        insere(con, "cobertura_cdb", COLUNAS, linhas)
        con.execute("COMMIT")
    PASTA_SAIDA.mkdir(parents=True, exist_ok=True)
    with (PASTA_SAIDA / "cdb_emissores.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=[c for c, _ in COLUNAS])
        w.writeheader()
        for linha in sorted(linhas, key=lambda x: (-(x["deposito_prazo"] or 0), x["nome"])):
            saldo = linha["deposito_prazo"]
            w.writerow({**linha, "deposito_prazo": "" if saldo is None else f"{saldo:.0f}"})
    with (PASTA_SAIDA / "cdb_cnpj_nao_reconhecidos.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUNAS_AUDITORIA)
        w.writeheader()
        w.writerows(auditoria)


def resumo(linhas, auditoria, extra):
    l0 = linhas[0]
    ativos = [x for x in linhas if x["situacao"] != "sem_deposito_a_prazo"]
    cob = [x for x in ativos if x["situacao"] == "coberto"]
    mapeados = [x for x in ativos if x["situacao"] in ("coberto", "coberto_oferta")]

    def saldo(xs):
        return sum(x["deposito_prazo"] or 0 for x in xs)

    print(f"Universo do CDB (Resolução CMN 5.005/2022, art. 1º, § 1º); lista do BCB de {l0['data_bcb']}, "
          f"IF.data {l0['anomes_ifdata']}, Open Finance de {l0['data_of']}")
    print(f"  {len(linhas)} instituições em funcionamento podem emitir CDB; {len(ativos)} captam (N); "
          f"{len(linhas) - len(ativos)} sem depósito a prazo no trimestre")
    print(f"  COBERTAS: {len(cob)} de {len(ativos)} ({len(cob) / len(ativos):.0%}); "
          f"pelo saldo de depósito a prazo: {saldo(cob) / saldo(ativos):.1%} "
          f"(R$ {bi(saldo(cob))} de {bi(saldo(ativos))} bi)")
    if extra["dia_ofertas"]:
        com_oferta = [x for x in linhas if x["ofertas_dia"]]
        sem_par = extra["ofertas_sem_par"]
        print(f"  ofertas do dia ({extra['dia_ofertas']}, prateleiras e vitrines públicas): {extra['ofertas_cdb']} "
              f"ofertas de CDB de {len(com_oferta)} emissores reconhecidos"
              + (f"; sem par no universo: {', '.join(sem_par)}" if sem_par else "; todos os nomes reconhecidos"))
    print(f"  MAPEADOS (CDB no Open Finance ou numa oferta do dia): {len(mapeados)} de {len(ativos)}; "
          f"pelo saldo {saldo(mapeados) / saldo(ativos):.1%}")
    faltam_cl = [x for x in ativos if x["situacao"] not in ("coberto", "coberto_oferta")]
    fora_varejo = {x["cnpj8"] for x in faltam_cl if x["classificacao"] and not CLASSES[x["classificacao"]][1]}
    varejo = [x for x in ativos if x["cnpj8"] not in fora_varejo]
    print(f"  N DE VAREJO (N sem quem não vende CDB à pessoa física, por declaração ou indício): {len(varejo)}; "
          f"mapeados {len(mapeados)} ({len(mapeados) / len(varejo):.0%}); pelo saldo "
          f"{saldo(mapeados) / saldo(varejo):.1%}")
    print(f"  lacunas por classificação ({CLASSIFICACAO.relative_to(RAIZ)}):")
    por_classe = defaultdict(list)
    for x in faltam_cl:
        por_classe[x["classificacao"] or "sem_classificacao"].append(x)
    for k, (rotulo, _) in [*CLASSES.items(), ("sem_classificacao", ("ainda não classificada", True))]:
        if por_classe.get(k):
            xs = por_classe[k]
            print(f"    {len(xs):3}  R$ {bi(saldo(xs)):>6} bi  {rotulo}")
    if extra["classificados_fora"]:
        print(f"  REVISAR {CLASSIFICACAO.name}: já têm CDB no Open Finance ou saíram de N: "
              f"{', '.join(extra['classificados_fora'])}")
    print("  canal próprio do emissor (app/site do próprio conglomerado), entre os N:")
    for k, rotulo in CANAIS.items():
        n = [x for x in ativos if x["canal_proprio"] == k]
        c = [x for x in n if x["situacao"] == "coberto"]
        print(f"    {rotulo:50} {len(n):3} emissores; {len(c):3} com CDB em alguma prateleira do OF")
    for titulo, chave in [("por tipo (CMN 5.005)", "tipo_cmn_5005"), ("por segmento prudencial", "sr")]:
        print(f"  {titulo}:")
        for g in sorted({x[chave] or "(sem)" for x in ativos}):
            n = [x for x in ativos if (x[chave] or "(sem)") == g]
            c = [x for x in n if x["situacao"] == "coberto"]
            print(f"    {g:34} {len(c):3} de {len(n):3}   saldo coberto {saldo(c) / (saldo(n) or 1):6.1%}")
    faltam = [x for x in ativos if x["situacao"] not in ("coberto", "coberto_oferta")]
    print(f"  NÃO MAPEADAS: {len(faltam)} (R$ {bi(saldo(faltam))} bi de depósito a prazo), por motivo:")
    por_motivo = defaultdict(list)
    for x in faltam:
        por_motivo[x["motivo_chave"]].append(x)
    for chave, xs in sorted(por_motivo.items(), key=lambda kv: -len(kv[1])):
        print(f"    {len(xs):3}  R$ {bi(saldo(xs)):>7} bi  {MOTIVOS[chave]}")
    print("  as 25 maiores, pelo saldo de depósito a prazo (R$ bi):")
    for x in sorted(faltam, key=lambda x: -(x["deposito_prazo"] or 0))[:25]:
        print(f"    {bi(x['deposito_prazo']):>7}  {x['nome'][:40]:40} {x['sr'] or '':3} "
              f"{(x['classificacao'] or 'sem_classificacao')[:24]:24} {(x['evidencia'] or x['motivo'])[:80]}")
    resolvidos = [a for a in auditoria if a["resolvido_para"]]
    sem = [a for a in auditoria if not a["resolvido_para"]]
    print(f"  CDB com CNPJ do emissor fora do universo: {sum(a['linhas_cdb'] for a in auditoria)} linhas; "
          f"{sum(a['linhas_cdb'] for a in resolvidos)} resolvidas pelo nome, "
          f"{sum(a['linhas_cdb'] for a in sem)} sem solução")
    corr = Counter()
    for a in resolvidos:
        corr[(a["cnpj8_declarado"], a["nome_declarado"], a["resolvido_para"], a["nome_resolvido"])] += a["linhas_cdb"]
    for (c, nome, para, nome_para), n in corr.most_common():
        print(f"    resolvido  {c} {nome[:36]:36} -> {para} {nome_para[:34]:34} {n:5} linhas")
    print("  sem solução:")
    for a in sem:
        print(f"    {a['cnpj8_declarado']} {(a['nome_declarado'] or '')[:30]:30} {a['linhas_cdb']:4}  "
              f"{a['cadastro_ifdata'][:50]:50} hoje: {a['lista_bcb_hoje'][:26]:26} em {a['distribuidores'][:30]}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", type=date.fromisoformat, default=None,
                    help="data da coleta do Open Finance (AAAA-MM-DD); padrão: a mais recente na base")
    args = ap.parse_args()
    with duckdb.connect(str(BASE), read_only=True) as con:
        dia_of = args.data or con.execute("SELECT max(data_coleta) FROM of_rfb").fetchone()[0]
        linhas, auditoria, extra = calcula(con, dia_of)
    grava(linhas, auditoria, dia_of)
    resumo(linhas, auditoria, extra)
    print(f"\nTabela cobertura_cdb atualizada; listas completas em {PASTA_SAIDA.relative_to(RAIZ)}/")


if __name__ == "__main__":
    main()
