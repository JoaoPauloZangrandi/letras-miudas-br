"""Regras do gerador do painel (relatorios/painel.py): taxa típica, reclassificação do indexador
e alertas do dado publicado. Os casos vêm dos dados reais de 17/12/2026."""
from relatorios.painel import alertas, info_indexador, reclassifica, taxas


def test_taxa_tipica_e_a_mediana_das_operacoes():
    assert taxas([1.0, 1.1, 1.2, None], [0.2, 0.5, 0.3, None], 0.95, 1.3) == (1.1, "mediana das operações", 0.95, 1.3)


def test_sem_operacao_fica_a_minima():
    # Neon, 11/2026: 207% do CDI publicado sem nenhuma operação nas faixas
    assert taxas([2.07, None, None, None], [0, None, None, None], 1.0, 2.07)[:2] == (1.0, "mínima (sem operações nas faixas)")


def test_reclassifica_outros_com_informacao_de_prefixado():
    assert reclassifica("OUTROS", "Prefixado", [0.1185, 0.1303, 0.12, None]) == "PRE_FIXADO"  # Caixa
    assert reclassifica("OUTROS", "PRE", [0.0938, 0.152]) == "PRE_FIXADO"  # Safra
    # Itaú: "PREFIXED" com taxa de até 103%, cara de % do CDI: não mexe
    assert reclassifica("OUTROS", "PREFIXED", [0.0, 1.03]) == "OUTROS"
    assert reclassifica("CDI", "Prefixado", [1.0]) == "CDI"


def test_informacao_adicional_vazia_some():
    for vazio in ["NA", "N/A", "NULL", "UNSET", "Informações adicionais", "  ", None]:
        assert info_indexador(vazio) is None
    assert info_indexador("Prefixado") == "Prefixado"


def test_alertas_do_dado_publicado():
    assert alertas("123", "CDI", None, 0, 0, [0, 0, 0, 0], 0) == "todas as taxas publicadas são zero"  # Inter
    assert alertas("123", "CDI", 1.15, 1.2, 1.1, [1.15, None, None, None], 1.0) == "taxa mínima maior que a máxima"
    assert "fora da escala" in alertas("123", "CDI", 1.1, 1.0, 1.2, [1.1, None, None, None], 100.0)  # Sicoob
    assert alertas("123", "CDI", 1.1, 1.0, 1.2, [1.1, None, None, None], 1.0) is None
    assert alertas(None, "CDI", 1.1, 1.0, 1.2, [1.1, None, None, None], 1.0) == "sem CNPJ do emissor"


def test_alerta_de_escala_do_indexador():
    # BTG, 12/2026: IPCA com 100% numa faixa só, mínima e máxima zeradas
    a = alertas("123", "IPCA", 1.0, 0, 0, [1.0, 0, 0, 0], 1.0)
    assert a == "taxa máxima publicada é zero; taxa típica acima de 50% ao ano, fora da escala do indexador"
    assert "fora da escala de % do índice" in alertas("123", "CDI", 0.02, 0.02, 0.03, [0.02, None, None, None], 1.0)
    assert alertas("123", "IPCA", 0.07, 0.06, 0.08, [0.07, None, None, None], 1.0) is None
    assert alertas("123", "OUTROS", 1.03, 0.5, 1.03, [1.03, None, None, None], 1.0) is None  # sem escala conhecida
