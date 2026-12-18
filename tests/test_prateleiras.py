"""Leitor das páginas de oferta (coleta/prateleiras.py): as letras miúdas que ele tira do texto.
Os textos imitam as páginas lidas em 18/12/2026 (Rico, Stone, PagBank)."""
from coleta.prateleiras import faixa_valor, letras_miudas, linhas_vitrine

CAMPANHA = {"distribuidor": "Rico", "emissor_nome": "Banco XP", "emissor_cnpj8": "33264668", "url": "https://x",
            "margem": 260, "campanha": True}


def _le(texto, cfg=CAMPANHA):
    return linhas_vitrine("promo_teste", cfg, {"html": f"<html><body>{texto}</body></html>"}, "2026-12-18")


def test_blocos_repetidos_da_campanha_viram_uma_oferta():
    texto = ("EXCLUSIVO PARA NOVOS CLIENTES CDB Banco XP 120% do CDI. Abra sua conta. " + "x " * 200 +
             "CDB Banco XP 120% do CDI Aporte de R$ 1 mil a R$ 50 mil, prazo de 180 dias e garantia do FGC*.")
    ls = _le(texto)
    assert len(ls) == 1
    l = ls[0]
    assert (l["percentual_cdi"], l["vencimento_texto"], l["aplicacao_minima"], l["aplicacao_maxima"]) == (120, "180 dias", 1000, 50000)
    assert l["condicoes"] == "só para novos clientes"


def test_periodo_da_taxa_nao_e_prazo_do_cdb():
    ls = _le("Big Rendimento: o CDB Stone rende 160% do CDI por 3 meses, até R$ 10 mil. Depois, 100% do CDI.")
    l = next(x for x in ls if x["percentual_cdi"] == 160)
    assert l["vencimento_texto"] is None and l["aplicacao_maxima"] == 10000
    assert l["condicoes"] == "taxa só nos primeiros 3 meses"


def test_novos_investidores_e_quem_nao_investe_ha_meses():
    assert letras_miudas(" para novos investidores")[2] == "só para novos clientes"
    assert letras_miudas(", para clientes que não investem há mais de 6 meses")[2] == "só para novos clientes"


def test_faixa_de_valor_ignora_a_garantia_do_fgc():
    assert faixa_valor(" de R$ 1 mil a R$ 50 mil por CPF") == (1000, 50000)
    assert faixa_valor(" garantido pelo FGC de R$ 1 a R$ 250 mil") == (None, None)


def test_fora_da_campanha_a_mesma_taxa_com_prazos_diferentes_fica_separada():
    cfg = dict(CAMPANHA, campanha=False)
    ls = _le("CDB 110% do CDI 1 ano. Tabela de CDBs. CDB 110% do CDI 2 anos.", cfg)
    assert sorted(x["vencimento_texto"] for x in ls) == ["1 ano", "2 anos"]
