/* Motor do simulador de migração entre CDBs. O mesmo arquivo roda no painel (navegador) e nos
   testes (Node, chamado pelo pytest). As regras (IR, IOF, FGC, base do CDI) chegam em P, gerado de
   motor/parametros.py: nenhuma alíquota ou limite está escrito aqui.

   Hipóteses (as mesmas que o painel mostra):
   - CDI constante no horizonte; dias úteis ≈ dias corridos × 252 / 365;
   - CDB a x% do CDI rende (1 + x × CDI diário) por dia útil;
   - IR pela tabela regressiva, contado da aplicação ao resgate. Migrar paga hoje o IR do que o CDB
     atual já rendeu e recomeça a contagem no CDB novo;
   - FGC: no máximo um CDB por conglomerado, e o valor aplicado é tal que principal + rendimento
     bruto não passa do limite no fim do horizonte;
   - o Open Finance dá o prazo em faixas e as taxas praticadas no mês anterior (M-1). */
(function (raiz) {
  "use strict";

  const FAIXA = { "1_360": [1, 360], "361_1080": [361, 1080], "1081+": [1081, Infinity] };
  const TAXA_VALIDA = [0.5, 3.0]; // % do CDI entre 50% e 300%; fora disso é erro de cadastro

  function aliquotaIR(dias, P) {
    for (const [ate, aliquota] of P.ir.faixas) if (ate === null || dias <= ate) return aliquota;
    throw new Error("tabela de IR sem a faixa final");
  }

  function diasUteis(diasCorridos, P) {
    return Math.round((diasCorridos * P.cdi.dias_uteis_ano) / 365);
  }

  function fatorCDI(pct, cdiAA, du, P) {
    const diario = Math.pow(1 + cdiAA, 1 / P.cdi.dias_uteis_ano) - 1;
    return Math.pow(1 + pct * diario, du);
  }

  // O CDB serve para quem vai deixar o dinheiro `horizonte` dias?
  function compativel(alt, horizonte, soLiquidez) {
    const prazo = FAIXA[alt.prazo];
    if (!prazo) return false;
    if (alt.resgate === "DIARIA") return prazo[1] >= horizonte; // não vence antes do horizonte
    if (soLiquidez) return false;
    if (alt.resgate === "DIARIA_PRAZO_CARENCIA") {
      const carencia = FAIXA[alt.carencia];
      return prazo[1] >= horizonte && !!carencia && carencia[1] <= horizonte;
    }
    // Sem liquidez: vale se o vencimento cai na mesma faixa do horizonte (a conta supõe que vence nele)
    if (alt.resgate === "DATA_VENCIMENTO") return prazo[0] <= horizonte && horizonte <= prazo[1];
    return false;
  }

  function taxaDe(alt, ref) {
    return ref === "min" ? alt.taxaMin : ref === "max" ? alt.taxaMax : alt.taxaTip;
  }

  function simula(e, alternativas, P) {
    const V = e.valorBruto, A = e.valorAplicado, dA = e.diasAplicado, H = e.horizonte;
    if (!(V > 0) || !(A > 0) || A > V || !(H >= 1) || !(dA >= 0) || !(e.pctAtual > 0) || !(e.cdiAA > 0))
      return { erro: "Confira os valores: o saldo de hoje precisa ser maior ou igual ao valor aplicado, e prazo, taxa e CDI maiores que zero." };
    const avisos = [];
    const du = diasUteis(H, P);
    const gf = (V - A) / V; // parte do saldo de hoje que é rendimento
    const irHoje = aliquotaIR(dA, P); // IR de resgatar o CDB atual hoje
    const irFicar = aliquotaIR(dA + H, P); // IR de resgatar o CDB atual no fim do horizonte
    const irNovo = aliquotaIR(H, P); // IR do CDB novo (a contagem recomeça)
    const k = 1 - irHoje * gf; // líquido que sobra hoje por real de saldo resgatado
    const G0 = fatorCDI(e.pctAtual, e.cdiAA, du, P);
    const s = G0 - irFicar * (G0 - 1 + gf); // líquido no fim, por real de saldo de hoje, ficando
    const ficar = V * s;

    const candidatas = [];
    for (const alt of alternativas) {
      if (!compativel(alt, H, e.soLiquidez)) continue;
      const r = taxaDe(alt, e.taxaRef);
      if (!(r >= TAXA_VALIDA[0] && r <= TAXA_VALIDA[1])) continue;
      const G = fatorCDI(r, e.cdiAA, du, P);
      const m = 1 + (1 - irNovo) * (G - 1); // líquido no fim por real aplicado no CDB novo
      if (k * m <= s) continue; // não ganha de ficar
      candidatas.push({ alt, r, G, m });
    }
    candidatas.sort((x, y) => y.m - x.m || x.alt.valorMin - y.alt.valorMin);

    const limite = P.fgc.limite_por_conglomerado;
    const usados = new Set();
    const pernas = [];
    let resto = V; // saldo bruto que ainda não foi migrado
    for (const c of candidatas) {
      if (resto <= 0.005) break;
      if (usados.has(c.alt.grupo)) continue;
      const aplica = Math.min(resto * k, limite / c.G);
      if (aplica < c.alt.valorMin) continue;
      usados.add(c.alt.grupo);
      resto -= aplica / k;
      pernas.push({
        alt: c.alt, r: c.r, aplica, resgata: aplica / k,
        brutoFim: aplica * c.G, liquidoFim: aplica * c.m,
        ganho: aplica * c.m - (aplica / k) * s,
      });
    }
    if (resto < 0.005) resto = 0;
    const migrar = pernas.reduce((t, p) => t + p.liquidoFim, 0) + resto * s;
    const ganho = migrar - ficar;
    const taxa = Math.max(ganho, 0) * e.taxaSucesso;
    const aplicado = pernas.reduce((t, p) => t + p.aplica, 0);

    if (dA < P.iof.zera_no_dia && gf > 0)
      avisos.push(`O CDB atual tem ${dA} dias: resgatar antes do ${P.iof.zera_no_dia}º dia paga IOF, que a conta não inclui. Espere completar ${P.iof.zera_no_dia} dias.`);
    if (H < P.iof.zera_no_dia)
      avisos.push(`Prazo menor que ${P.iof.zera_no_dia} dias: o resgate no fim pagaria IOF, que a conta não inclui.`);
    if (!e.liquidezAtual)
      avisos.push("O CDB atual não tem liquidez diária: só dá para resgatar no vencimento, ou vendendo antes com deságio. A conta supõe resgate hoje pelo saldo cheio.");
    if (aplicado > P.fgc.teto_4_anos)
      avisos.push(`Mais de ${brl(P.fgc.teto_4_anos)} espalhados: se mais de uma instituição quebrar em 4 anos, o FGC paga no máximo ${brl(P.fgc.teto_4_anos)} por CPF.`);
    if (resto > 0 && pernas.length)
      avisos.push(`${brl(resto)} ficam no CDB atual: acabaram os conglomerados com CDB melhor dentro do limite do FGC (ou o valor não chega à aplicação mínima).`);
    if (!pernas.length)
      avisos.push("Nenhum CDB do Open Finance que sirva para este prazo rende mais do que ficar, já contando o IR de sair agora e a contagem do IR recomeçando.");

    return {
      du, gf, irHoje, irFicar, irNovo, k, s, ficar, migrar, ganho, taxa, cliente: ganho - taxa,
      pernas, resto, aplicado, candidatas: candidatas.length, irPagoHoje: irHoje * gf * (V - resto),
      avisos,
    };
  }

  // Ganho extra da migração para cada prazo (passo em dias), para achar a partir de quando compensa.
  function curva(e, alternativas, P, passo, maxDias) {
    const pontos = [];
    for (let h = passo; h <= maxDias; h += passo) {
      const r = simula(Object.assign({}, e, { horizonte: h }), alternativas, P);
      pontos.push([h, r.erro ? null : r.ganho]);
    }
    return pontos;
  }

  function brl(x) {
    return "R$ " + x.toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  const Motor = { FAIXA, TAXA_VALIDA, aliquotaIR, diasUteis, fatorCDI, compativel, taxaDe, simula, curva, brl };
  if (typeof module !== "undefined" && module.exports) module.exports = Motor;
  else raiz.Motor = Motor;
})(typeof window !== "undefined" ? window : globalThis);
