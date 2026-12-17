"""Regras tributárias e do FGC usadas nos cálculos, cada uma com a fonte oficial e a data em que
foi conferida. Regra do projeto (CLAUDE.md): nada disto vem de memória. Se a lei mudar, muda aqui,
com a nova fonte e a nova data; o painel lê estes valores (não há cópia deles no JavaScript).
"""

# IR na fonte sobre o rendimento do CDB, pelo prazo da aplicação em dias corridos.
# Lei 11.033/2004, art. 1º, incisos I a IV (texto compilado no Planalto): 22,5% até 180 dias;
# 20% de 181 a 360; 17,5% de 361 a 720; 15% acima de 720. A MP 1.303/2025, que alterava o
# artigo, aparece na página com "Vigência encerrada". Conferido em 16/12/2026.
IR = {
    "fonte": "https://www.planalto.gov.br/ccivil_03/_ato2004-2006/2004/lei/l11033.htm",
    "conferido_em": "2026-12-16",
    "faixas": [[180, 0.225], [360, 0.20], [720, 0.175], [None, 0.15]],  # [até N dias, alíquota]
}

# IOF no resgate de renda fixa: 1% ao dia limitado ao rendimento, pela tabela do anexo do
# Decreto 6.306/2007 (art. 32): 96% do rendimento no 1º dia, 3% no 29º e zero a partir do 30º.
# O painel não calcula o IOF: avisa quando um resgate cai antes do 30º dia. Conferido em 16/12/2026.
IOF = {
    "fonte": "https://www.planalto.gov.br/ccivil_03/_ato2007-2010/2007/decreto/d6306.htm",
    "conferido_em": "2026-12-16",
    "zera_no_dia": 30,
}

# FGC: até R$ 250 mil por CPF por instituição ou conglomerado financeiro, somando principal e
# rendimentos (o saldo na data da intervenção ou liquidação); teto de R$ 1 milhão por CPF em 4
# anos quando mais de uma associada é liquidada. CDB e RDB estão entre os garantidos.
# Fontes: fgc.org.br/sobre-garantia-fgc e fgc.org.br/faq (perguntas 3, 12, 15 e 36), que citam
# a Resolução CMN 4.222/2013 atualizada. Conferido em 16/12/2026.
FGC = {
    "fonte": "https://www.fgc.org.br/sobre-garantia-fgc",
    "conferido_em": "2026-12-16",
    "limite_por_conglomerado": 250_000.0,
    "teto_4_anos": 1_000_000.0,
}

# CDI: série SGS 4389 do BCB (CDI anualizado, base 252). Conferido em 16/12/2026: o valor bate
# com a série diária (SGS 12) e fica 0,10 ponto abaixo da meta Selic (SGS 432).
CDI = {
    "serie_sgs": 4389,
    "fonte": "https://api.bcb.gov.br/dados/serie/bcdata.sgs.4389/dados/ultimos/10?formato=json",
    "dias_uteis_ano": 252,
}


def para_o_painel():
    """O que o painel precisa, num dicionário que vira JSON."""
    return {"ir": IR, "iof": IOF, "fgc": FGC, "cdi": CDI}
