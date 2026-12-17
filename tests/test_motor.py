"""Testes do motor do simulador (painel/motor.js), rodado no Node.

Os valores esperados saem de fórmulas escritas de novo aqui, em Python, a partir das mesmas regras
de motor/parametros.py: se o JavaScript e esta conta independente discordarem, o teste falha.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from motor.parametros import FGC, IR, para_o_painel

MOTOR = Path(__file__).resolve().parents[1] / "painel" / "motor.js"
P = para_o_painel()
CDI = 0.1365

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="precisa do Node para rodar o motor")


def js(chamadas):
    """Roda uma lista de [função, *argumentos] no motor e devolve os resultados."""
    programa = (f"const M = require({json.dumps(str(MOTOR))});"
                "const e = JSON.parse(require('fs').readFileSync(0, 'utf8'));"
                "process.stdout.write(JSON.stringify(e.map(([f, ...a]) => M[f](...a))));")
    r = subprocess.run(["node", "-e", programa], input=json.dumps(chamadas), capture_output=True,
                       text=True, encoding="utf-8", check=True)
    return json.loads(r.stdout)


# --- a mesma conta, escrita de novo -------------------------------------------------------
def ir(dias):
    for ate, aliquota in IR["faixas"]:
        if ate is None or dias <= ate:
            return aliquota


def du(dias):
    return round(dias * 252 / 365)


def fator(pct, n):
    return (1 + pct * ((1 + CDI) ** (1 / 252) - 1)) ** n


def alt(grupo, taxa, resgate="DIARIA", prazo="1081+", carencia="1_360", minimo=1.0):
    return {"grupo": grupo, "taxaTip": taxa, "taxaMin": taxa, "taxaMax": taxa, "resgate": resgate,
            "prazo": prazo, "carencia": carencia, "valorMin": minimo}


def entrada(**kw):
    e = {"valorBruto": 100_000, "valorAplicado": 90_000, "diasAplicado": 400, "pctAtual": 1.0,
         "liquidezAtual": True, "horizonte": 365, "soLiquidez": False, "cdiAA": CDI,
         "taxaRef": "tip", "taxaSucesso": 0.2}
    e.update(kw)
    return e


# --- testes -------------------------------------------------------------------------------
def test_aliquota_ir_nas_viradas_de_faixa():
    dias = [1, 180, 181, 360, 361, 720, 721, 5000]
    assert js([["aliquotaIR", d, P] for d in dias]) == [ir(d) for d in dias] == \
        [0.225, 0.225, 0.20, 0.20, 0.175, 0.175, 0.15, 0.15]


def test_um_ano_a_100_do_cdi_rende_o_cdi():
    (f,) = js([["fatorCDI", 1.0, CDI, 252, P]])
    assert f == pytest.approx(1 + CDI, rel=1e-12)


def test_migracao_simples_bate_com_a_conta_a_mao():
    (r,) = js([["simula", entrada(), [alt("G1", 1.30)], P]])
    n = du(365)
    gf = 10_000 / 100_000
    ficar = 100_000 * (fator(1.0, n) - ir(765) * (fator(1.0, n) - 1 + gf))
    liquido_hoje = 100_000 - ir(400) * 10_000            # paga o IR do que já rendeu
    migrar = liquido_hoje * (1 + (1 - ir(365)) * (fator(1.30, n) - 1))
    assert r["ficar"] == pytest.approx(ficar, abs=0.01)
    assert r["migrar"] == pytest.approx(migrar, abs=0.01)
    assert r["ganho"] == pytest.approx(migrar - ficar, abs=0.01)
    assert r["taxa"] == pytest.approx(0.2 * (migrar - ficar), abs=0.01)
    assert r["irPagoHoje"] == pytest.approx(ir(400) * 10_000, abs=0.01)
    assert len(r["pernas"]) == 1 and r["resto"] == 0


def test_limite_do_fgc_um_cdb_por_conglomerado():
    e = entrada(valorBruto=800_000, valorAplicado=700_000, diasAplicado=800, horizonte=400)
    alts = [alt("G1", 1.20), alt("G1", 1.15), alt("G2", 1.10), alt("G3", 1.00)]
    (r,) = js([["simula", e, alts, P]])
    n = du(400)
    assert [p["alt"]["grupo"] for p in r["pernas"]] == ["G1", "G2"]   # G1 só uma vez; G3 perde
    limite = FGC["limite_por_conglomerado"]
    for p, taxa in zip(r["pernas"], [1.20, 1.10]):
        assert p["aplica"] == pytest.approx(limite / fator(taxa, n), abs=0.01)
        assert p["brutoFim"] == pytest.approx(limite, abs=0.01)     # principal + rendimento no limite
    k = 1 - ir(800) * (100_000 / 800_000)
    assert r["resto"] == pytest.approx(800_000 - sum(p["aplica"] for p in r["pernas"]) / k, abs=0.01)


def test_nao_migra_quando_o_ir_recomecando_come_o_ganho():
    e = entrada(valorBruto=50_000, valorAplicado=45_000, diasAplicado=800, horizonte=200)
    (r,) = js([["simula", e, [alt("G1", 1.02)], P]])
    assert r["pernas"] == [] and r["ganho"] == pytest.approx(0, abs=1e-6)


def test_prazo_em_faixa_e_liquidez():
    casos = [
        (alt("G", 1.1, "DATA_VENCIMENTO", "361_1080"), 400, False, True),
        (alt("G", 1.1, "DATA_VENCIMENTO", "361_1080"), 300, False, False),
        (alt("G", 1.1, "DATA_VENCIMENTO", "361_1080"), 400, True, False),   # quer liquidez diária
        (alt("G", 1.1, "DIARIA", "1_360"), 400, True, False),                # vence antes do prazo
        (alt("G", 1.1, "DIARIA", "1_360"), 300, True, True),
        (alt("G", 1.1, "DIARIA_PRAZO_CARENCIA", "1081+", "1_360"), 400, False, True),
        (alt("G", 1.1, "DIARIA_PRAZO_CARENCIA", "1081+", "1_360"), 200, False, False),  # carência pode passar
    ]
    obtido = js([["compativel", a, h, liq] for a, h, liq, _ in casos])
    assert obtido == [esperado for *_, esperado in casos]


def test_avisa_iof_antes_do_30o_dia():
    (r,) = js([["simula", entrada(diasAplicado=10), [alt("G1", 1.30)], P]])
    assert any("IOF" in a for a in r["avisos"])
