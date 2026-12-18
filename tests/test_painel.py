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


def test_faixa_fora_da_minima_e_da_maxima():
    # Caixa, 12/2026: a linha vai de 93,5% a 95,1% do CDI, mas repete as faixas do produto (94% a 100%)
    a = alertas("123", "CDI", 0.94, 0.935, 0.95125, [0.94, 0.955, 0.97, 1.0], 1.0)
    assert a == "faixa com taxa fora da mínima e da máxima publicadas"
    assert alertas("123", "CDI", 0.95, 0.94, 1.0, [0.94, 0.955, 0.97, 1.0], 1.0) is None


def _resolvedor():
    from collections import defaultdict

    from relatorios.cobertura_cdb import assinatura_nome
    from relatorios.painel import resolvedor
    universo = {"02038232": "BANCO COOPERATIVO SICOOB S.A. - BANCO SICOOB",
                "33333333": "BANCO TESTEZ DE INVESTIMENTO S.A."}
    indice = defaultdict(list)
    for c, nome in universo.items():
        indice[assinatura_nome(nome)].append(c)
    cad = {"02038232": {"nome": universo["02038232"], "cong": "C0080879", "lider": "02038232", "situacao": "A"},
           "04891850": {"nome": "CONFEDERACAO NACIONAL DAS COOPERATIVAS DO SICOOB LTDA", "cong": None, "lider": None, "situacao": "A"},
           "22222222": {"nome": "BANCO TESTEZ S.A.", "cong": None, "lider": None, "situacao": "LE"}}
    return resolvedor(universo, indice, cad)


def test_grupo_e_o_conglomerado_do_proprio_emissor():
    # o Banco Sicoob tem conglomerado próprio no IF.data; antes o painel usava o da Confederação
    _, grupo, nome_grupo = _resolvedor()
    assert grupo("02038232") == "C0080879"
    assert nome_grupo("02038232") == "BANCO COOPERATIVO SICOOB S.A. - BANCO SICOOB"


def test_banco_liquidado_nao_vira_outro_banco_pelo_nome():
    resolve, _, _ = _resolvedor()
    # o nome "BANCO TESTEZ" é começo do nome de um banco ativo, mas o CNPJ declarado está em liquidação
    assert resolve("22222222000100", "BANCO TESTEZ S.A.") == ("22222222", "emissor em liquidação extrajudicial")
    # CNPJ fora do cadastro: aí sim o nome decide
    assert resolve("99999999000100", "BANCO TESTEZ DE INVESTIMENTO") == ("33333333", "")


def _linha(dist, grupo, taxa, emissor="BANCO TESTE S.A."):
    return {"dist": dist, "grupo": grupo, "grupoNome": emissor, "emissor": emissor, "cnpj": "11111111", "status": "",
            "publico": "PF", "indexador": "CDI", "fonteTip": "mediana das operações", "taxaTip": taxa, "alerta": None}


def _oferta(dist, grupo, taxa):
    return {"dist": dist, "grupo": grupo, "indexador": "CDI", "taxa": taxa}


def test_conferencia_das_taxas_altas():
    # casos de 18/12/2026: Stone (página confirma 160%), Rico (200% no Open Finance, página anuncia 120%),
    # Monte Bravo (mesmo grupo, sem página), Itaú vendendo CDB de outro banco, PagBank (CNPJ fora do IF.data)
    from relatorios.painel import conferencia
    linhas = [
        _linha("Stone e Ton", "G_STONE", 1.60), _linha("Rico", "G_XP", 2.00), _linha("Rico", "G_XP", 1.05),
        _linha("Monte Bravo", "G_XP", 1.50), _linha("Itaú", "G_RODOBENS", 1.37), _linha("Itaú", "G_ITAU", 1.00),
        _linha("PagBank", "G_PAG", 1.30), _linha("Neon", "G_NEON", 1.09),
    ]
    dist_grupo = {"Stone e Ton": "G_STONE", "Rico": "G_XP", "Monte Bravo": "G_XP", "Itaú": "G_ITAU", "PagBank": None,
                  "Neon": "G_NEON"}
    ofertas = [_oferta("Stone e Ton", "G_STONE", 1.60), _oferta("Rico", "G_XP", 1.20), _oferta("PagBank", "G_PAG", 1.30),
               _oferta("Itaú", "G_RODOBENS", 1.50)]  # oferta de terceiro não confere a linha de terceiro
    paginas = [{"dist": "Rico"}, {"dist": "Stone e Ton"}]
    pares, resumo = conferencia(linhas, dist_grupo, ofertas, paginas)
    st = {(p["dist"], p["grupo"]): p["status"] for p in pares}
    assert st == {("Stone e Ton", "G_STONE"): "confirmada", ("PagBank", "G_PAG"): "confirmada",
                  ("Rico", "G_XP"): "taxa menor na página", ("Monte Bravo", "G_XP"): "não conferida",
                  ("Itaú", "G_RODOBENS"): "terceiros"}
    rico = next(p for p in pares if p["dist"] == "Rico")
    assert rico["taxaTip"] == 2.00 and rico["registros"] == 1 and rico["paginas"] == [0] and rico["ofertas"] == [1]
    assert resumo == {"registros": 5, "pares": 5, "grupos": 4, "distribuidores": 5, "proprio": 4, "terceiros": 1,
                      "confirmadas": 2, "taxa_menor": 1, "nao_conferidas": 1}


def test_conferencia_tolera_arredondamento_e_aceita_site_do_emissor():
    from relatorios.painel import SITE_DO_EMISSOR, conferencia
    linhas = [_linha("Banco Safra", "G_SAFRA", 1.199)]
    pares, _ = conferencia(linhas, {"Banco Safra": "G_SAFRA"}, [_oferta(SITE_DO_EMISSOR, "G_SAFRA", 1.20)], [])
    assert pares[0]["status"] == "confirmada"
    pares, _ = conferencia(linhas, {"Banco Safra": "G_SAFRA"}, [_oferta(SITE_DO_EMISSOR, "G_SAFRA", 1.19)], [])
    assert pares[0]["status"] == "taxa menor na página"
