"""Leitura de taxa de CDB no texto de uma página (varredura dos sites e vitrines dos emissores)."""
import hashlib
import html
import re

TAXA = re.compile(
    r"\d{2,3}(?:[.,]\d{1,2})?\s*%\s*(?:do\s+|da\s+)?CDI"
    r"|CDI\s*\+\s*\d{1,2}(?:[.,]\d{1,2})?\s*%"
    r"|IPCA\s*\+\s*\d{1,2}(?:[.,]\d{1,2})?\s*%"
    r"|\d{1,2}[.,]\d{1,2}\s*%\s*(?:a\.\s?a\.?|ao\s+ano)", re.I)
PCT_CDI = re.compile(r"\d{2,3}(?:[.,]\d{1,2})?\s*%\s*(?:do\s+|da\s+)?CDI", re.I)
CDB = re.compile(r"\bCDBs?\b", re.I)
# produtos que disputam a taxa com o CDB; poupança e Tesouro ficam de fora porque quase sempre
# aparecem só como comparação ("rende mais que a poupança")
PRODUTO = re.compile(r"\b(CDBs?|LCIs?|LCAs?|LCDs?|LFs?|CRIs?|CRAs?|RDBs?|RDCs?|deb[êe]ntures?)\b", re.I)
EXEMPLO = re.compile(r"exemplo", re.I)
# "CDI de 13,65% ao ano", "taxa DI a 13,65% ao ano": a taxa pré é o próprio índice, não uma oferta
INDICE_ANTES = re.compile(r"\b(?:C?DI|Selic|IPCA|infla[çc][ãa]o)\b\s*(?:atual\s+|anual\s+)?"
                          r"(?:de|a|em|est[áa]\s+em|é\s+de|:|=)\s*$", re.I)
PRE = re.compile(r"a\.\s?a|ao\s+ano", re.I)
# frase hipotética de texto didático: "um CDB que paga 100% do CDI", "como IPCA + 5,5% ao ano"
HIPOTETICO = re.compile(r"(?:\bcomo|\bum\s+CDB\s+(?:que\s+(?:paga|rende)|a|de))\s*[\"“”']?\s*$", re.I)


def produto_mais_perto(texto, pos, raio=150):
    """O produto citado mais perto da posição `pos` (CDB, LCI, LCA...), em maiúsculas, ou None."""
    trecho = texto[max(0, pos - raio): pos + raio]
    perto = [(abs(max(0, pos - raio) + m.start() - pos), m.group(1).upper().rstrip("S")) for m in PRODUTO.finditer(trecho)]
    return min(perto)[1] if perto else None


def visivel(pagina):
    """Texto que aparece na página sem JavaScript (sem scripts, estilos e tags)."""
    sem = re.sub(r"<(script|style|noscript|svg)\b.*?</\1>", " ", pagina or "", flags=re.S | re.I)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", sem))).strip()


def taxas_perto_de_cdb(texto, janela=300, margem=90):
    """[(taxa, contexto, posição da taxa no contexto)] de cada taxa a até `janela` caracteres de uma
    menção a CDB, sem repetir.

    Só fica a taxa cujo produto citado mais perto é o CDB: numa tabela com CDB e LCI lado a lado,
    a taxa da LCI fica de fora. Taxa de exemplo didático ("por exemplo, um CDB de 100% do CDI")
    também fica de fora."""
    achados = {}
    for m in CDB.finditer(texto):
        ini = max(0, m.start() - janela)
        for tx in TAXA.finditer(texto[ini: m.end() + janela]):
            a = ini + tx.start()
            if produto_mais_perto(texto, a) not in (None, "CDB") or EXEMPLO.search(texto[max(0, a - 120): a]):
                continue
            if PRE.search(tx.group(0)) and INDICE_ANTES.search(texto[max(0, a - 40): a]):
                continue
            if HIPOTETICO.search(texto[max(0, a - 40): a]):
                continue
            taxa = re.sub(r"\s+", " ", tx.group(0))
            c = max(0, a - margem)
            achados.setdefault((taxa, a), (texto[c: a + len(tx.group(0)) + margem], a - c))
    return [(taxa, ctx, pos) for (taxa, _), (ctx, pos) in sorted(achados.items(), key=lambda kv: kv[0][1])]


def hash_texto(texto):
    return hashlib.sha1((texto or "").encode("utf-8")).hexdigest()[:16]
