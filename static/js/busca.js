// Busca geral: placa, cliente, telefone, nº da OS, equipamento etc.

const campoBusca = document.getElementById("campo-busca");
const statusBusca = document.getElementById("busca-status");
const resultadosBusca = document.getElementById("resultados-busca");
let temporizadorBusca = null;

function linkAgendaDoServico(s) {
  const dataUrl = (s.data || "").replaceAll("/", "-");
  return `/agenda?data=${encodeURIComponent(dataUrl)}&servico=${s.id}`;
}

function cartaoResultadoServico(s) {
  const cartao = document.createElement("div");
  cartao.className = "cartao resultado-busca";

  const topo = document.createElement("div");
  topo.className = "resultado-busca-topo";
  topo.innerHTML = `
    <span class="resultado-busca-titulo">${escaparHtml(s.data)} · ${escaparHtml(s.periodo || "—")} · ${escaparHtml(s.tipo_servico)}</span>
    <span class="chip-status ${STATUS_CLASSES[s.status] || ""}">${escaparHtml(s.status)}</span>`;
  cartao.appendChild(topo);

  const linhas = [
    [s.cliente_nome, s.veiculo].filter(Boolean).join(" · "),
    [s.empresa, s.numero_os ? `OS ${s.numero_os}` : "", s.tecnico || "sem técnico"].filter(Boolean).join(" · "),
    s.endereco || "",
    s.cliente_telefone || "",
  ].filter(Boolean);
  linhas.forEach((linha, indice) => {
    const p = document.createElement("p");
    p.className = "resultado-busca-linha";
    p.textContent = linha;
    if (indice === 0 && s.placa) {
      const placa = document.createElement("span");
      placa.className = "placa";
      placa.textContent = s.placa;
      p.append(" ", placa);
    }
    cartao.appendChild(p);
  });

  const acoes = document.createElement("div");
  acoes.className = "acoes-detalhe resultado-busca-acoes";
  const abrir = document.createElement("a");
  abrir.className = "botao botao-primario";
  abrir.href = linkAgendaDoServico(s);
  abrir.textContent = "Abrir na agenda";
  acoes.appendChild(abrir);
  if ((s.endereco || "").trim()) {
    const maps = document.createElement("a");
    maps.className = "botao";
    maps.href = linkMapa(s.endereco);
    maps.target = "_blank";
    maps.rel = "noopener";
    maps.textContent = "Maps";
    acoes.appendChild(maps);
  }
  cartao.appendChild(acoes);

  const whatsapp = document.createElement("div");
  whatsapp.className = "whatsapp-mensagens";
  montarBotoesWhatsApp(whatsapp, s);
  cartao.appendChild(whatsapp);

  return cartao;
}

function cartaoResultadoEquipamento(e) {
  const cartao = document.createElement("div");
  cartao.className = "cartao resultado-busca";
  cartao.innerHTML = `
    <div class="resultado-busca-topo">
      <span class="resultado-busca-titulo">${escaparHtml(e.codigo)}</span>
      <span class="chip-status">${escaparHtml(e.status)}</span>
    </div>
    <p class="resultado-busca-linha">${escaparHtml([e.empresa, e.modelo, e.tecnico ? `com ${e.tecnico}` : ""].filter(Boolean).join(" · "))}</p>`;
  return cartao;
}

async function executarBusca() {
  const termo = campoBusca.value.trim();
  if (termo.replace(/[^a-zA-Z0-9]/g, "").length < 2) {
    statusBusca.textContent = termo ? "Digite pelo menos 2 letras ou números." : "";
    resultadosBusca.innerHTML = "";
    return;
  }
  statusBusca.textContent = "Buscando…";
  try {
    const dados = await apiGet(`/api/buscar?q=${encodeURIComponent(termo)}`);
    resultadosBusca.innerHTML = "";
    dados.servicos.forEach((s) => resultadosBusca.appendChild(cartaoResultadoServico(s)));
    dados.equipamentos.forEach((e) => resultadosBusca.appendChild(cartaoResultadoEquipamento(e)));
    const total = dados.servicos.length + dados.equipamentos.length;
    statusBusca.textContent = total
      ? `${dados.servicos.length} serviço(s)${dados.equipamentos.length ? `e ${dados.equipamentos.length} equipamento(s)` : ""} encontrado(s).`
      : `Nada encontrado para "${termo}".`;
  } catch (e) {
    statusBusca.textContent = "Erro ao buscar. Tente de novo.";
  }
}

campoBusca.addEventListener("input", () => {
  clearTimeout(temporizadorBusca);
  temporizadorBusca = setTimeout(executarBusca, 350);
});
campoBusca.addEventListener("keydown", (evento) => {
  if (evento.key === "Enter") {
    evento.preventDefault();
    executarBusca();
  }
});

// Vindo do Início: /busca?q=termo já busca sozinho.
const termoInicial = new URLSearchParams(window.location.search).get("q") || "";
if (termoInicial) {
  campoBusca.value = termoInicial;
  executarBusca();
} else {
  campoBusca.focus();
}
