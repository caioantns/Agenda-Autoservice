// Gráficos de pizza (rosca) do Resumo: por empresa e por tipo de serviço,
// alternando entre valor recebido e quantidade de serviços finalizados e frustrados.
const CORES_GRAFICO = ["#2456A6", "#2E9E6B", "#E8A13A", "#8E6CC8", "#D95F5F", "#4FA3A5", "#98A2B3"];
const modosGrafico = { empresa: "valor", tipo: "valor" };
const dadosGraficos = { empresa: [], tipo: [] };

function prepararFatias(itens) {
  // Categorias demais viram "Outras", para a pizza não virar bagunça.
  const ordenados = [...(itens || [])].sort((a, b) => b.valor - a.valor || b.quantidade - a.quantidade);
  let fatias = ordenados;
  if (ordenados.length > 6) {
    const resto = ordenados.slice(5);
    fatias = ordenados.slice(0, 5).concat([{
      nome: "Outras",
      quantidade: resto.reduce((s, i) => s + i.quantidade, 0),
      valor: resto.reduce((s, i) => s + i.valor, 0),
    }]);
  }
  return fatias.map((item, i) => ({ ...item, cor: CORES_GRAFICO[i % CORES_GRAFICO.length] }));
}

function desenharGrafico(chave) {
  const container = document.getElementById(`grafico-${chave}`);
  if (!container) return;
  const modo = modosGrafico[chave];
  const fatias = prepararFatias(dadosGraficos[chave]);
  const total = fatias.reduce((s, i) => s + i[modo], 0);

  if (!fatias.length || total <= 0) {
    container.innerHTML = `<p class="grafico-vazio">Nenhum serviço finalizado ou frustrado neste mês.</p>`;
    return;
  }

  const raio = 54, centro = 69, circunferencia = 2 * Math.PI * raio;
  let acumulado = 0;
  const circulos = fatias.map((item) => {
    const fracao = item[modo] / total;
    const comprimento = fracao * circunferencia;
    const circulo = `<circle cx="${centro}" cy="${centro}" r="${raio}" fill="none" ` +
      `stroke="${item.cor}" stroke-width="21" ` +
      `stroke-dasharray="${Math.max(comprimento - 2, 0)} ${circunferencia - comprimento + 2}" ` +
      `stroke-dashoffset="${-acumulado * circunferencia}" transform="rotate(-90 ${centro} ${centro})"/>`;
    acumulado += fracao;
    return circulo;
  }).join("");

  const centroTexto = modo === "valor"
    ? formatarValorReais(total)
    : `${total} ${total === 1 ? "serviço" : "serviços"}`;

  const legenda = [...fatias]
    .sort((a, b) => b[modo] - a[modo])
    .map((item) => {
      const pct = Math.round((item[modo] / total) * 100);
      return `<div class="grafico-linha">` +
        `<span class="grafico-ponto" style="background:${item.cor}"></span>` +
        `<span class="grafico-nome">${escaparHtml(item.nome)}</span>` +
        `<span class="grafico-detalhe">${item.quantidade} ${item.quantidade === 1 ? "serviço" : "serviços"}<br>${formatarValorReais(item.valor)}</span>` +
        `<span class="grafico-pct">${pct}%</span></div>`;
    }).join("");

  container.innerHTML =
    `<div class="grafico-alternar" role="group" aria-label="Alternar entre valor e quantidade">` +
    `<button type="button" data-modo="valor" class="${modo === "valor" ? "ativo" : ""}">Valor</button>` +
    `<button type="button" data-modo="quantidade" class="${modo === "quantidade" ? "ativo" : ""}">Quantidade</button></div>` +
    `<div class="grafico-corpo"><div class="grafico-rosca">` +
    `<svg width="138" height="138" viewBox="0 0 138 138" role="img" aria-label="Gráfico de pizza">${circulos}</svg>` +
    `<div class="grafico-centro"><strong>${escaparHtml(centroTexto)}</strong><span>no mês</span></div></div>` +
    `<div class="grafico-legenda">${legenda}</div></div>`;

  container.querySelectorAll(".grafico-alternar button").forEach((botao) => {
    botao.onclick = () => {
      modosGrafico[chave] = botao.dataset.modo;
      desenharGrafico(chave);
    };
  });
}

async function carregarResumo() {
  const mes = document.getElementById("filtro-mes").value;
  const ano = document.getElementById("filtro-ano").value;

  const empresa = document.getElementById("filtro-empresa").value;
  const filtroEmpresa = empresa ? `&empresa=${encodeURIComponent(empresa)}` : "";

  // O botão de exportar acompanha os filtros da tela.
  document.getElementById("link-exportar-mes").href =
    `/api/servicos/exportar?ano=${ano}&mes=${mes}${filtroEmpresa}`;

  const dados = await apiGet(`/api/resumo/${ano}/${mes}${empresa ? `?empresa=${encodeURIComponent(empresa)}` : ""}`);

  const container = document.getElementById("cartoes-tecnicos");
  container.innerHTML = "";

  if (dados.por_tecnico.length === 0) {
    container.innerHTML = `<p class="vazio-lista">Nenhum técnico cadastrado ainda.</p>`;
  }

  dados.por_tecnico.forEach((item) => {
    const cartao = document.createElement("div");
    cartao.className = "cartao-tecnico";
    cartao.innerHTML = `
      <div>
        <div class="cartao-tecnico-nome"> ${escaparHtml(item.tecnico)}</div>
        <div class="cartao-tecnico-sub">${item.finalizados} finalizado(s)${item.frustrados
          ? ` · ${item.frustrados} frustrado(s): ${formatarValorReais(item.valor_frustrados)}` : ""}</div>
      </div>
      <div class="cartao-tecnico-valor">${formatarValorReais(item.valor)}</div>
    `;
    container.appendChild(cartao);
  });

  document.getElementById("total-mes-valor").textContent = formatarValorReais(dados.total_valor);
  document.getElementById("rotulo-total").textContent = empresa ? `Total do mês · ${empresa}` : "Total do mês";

  dadosGraficos.empresa = dados.por_empresa || [];
  dadosGraficos.tipo = dados.por_tipo || [];
  desenharGrafico("empresa");
  desenharGrafico("tipo");
}

async function importarBackup() {
  const input = document.getElementById("arquivo-importar");
  const arquivo = input.files[0];
  if (!arquivo) {
    mostrarToast("Selecione um arquivo .xlsx primeiro.", "erro");
    return;
  }

  const formData = new FormData();
  formData.append("arquivo", arquivo);

  try {
    const resp = await fetch("/api/servicos/importar", { method: "POST", body: formData });
    const dados = await resp.json();

    if (!resp.ok) {
      mostrarToast(dados.erro || "Erro ao importar.", "erro");
      return;
    }

    mostrarToast(` ${dados.importados} serviço(s) importado(s)${dados.ignorados ? `, ${dados.ignorados} ignorado(s)` : ""}.`);
    input.value = "";
    carregarResumo();
  } catch (e) {
    mostrarToast("Erro ao enviar o arquivo.", "erro");
  }
}

carregarResumo();

// Cartão do admin: qual banco está em uso e se ele é permanente.
(async function conferirBanco() {
  const elemento = document.getElementById("saude-banco-texto");
  if (!elemento) return;
  try {
    const dados = await apiGet("/api/saude");
    elemento.innerHTML =
      `<strong>${escaparHtml(dados.banco)}</strong> · ` +
      `<span class="${dados.persistente_provavel ? "" : "aviso-banco"}">${escaparHtml(dados.aviso)}</span>`;
  } catch (e) {
    elemento.textContent = "Não consegui conferir o banco agora.";
  }
})();
