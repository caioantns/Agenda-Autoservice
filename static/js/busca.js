// Busca geral: placa, cliente, telefone, nº da OS, equipamento etc.

const campoBusca = document.getElementById("campo-busca");
const statusBusca = document.getElementById("busca-status");
const resultadosBusca = document.getElementById("resultados-busca");
let temporizadorBusca = null;

function linkAgendaDoServico(s) {
  const dataUrl = (s.data || "").replaceAll("/", "-");
  return `/agenda?data=${encodeURIComponent(dataUrl)}&servico=${s.id}`;
}

function dataExtensoCurta(dataBR) {
  const [d, m, a] = (dataBR || "").split("/").map(Number);
  if (!d || !m || !a) return dataBR || "";
  const dias = ["Domingo", "Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado"];
  const meses = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"];
  return `${dias[new Date(a, m - 1, d).getDay()]}, ${d} de ${meses[m - 1]}`;
}

function cartaoResultadoServico(s) {
  const item = document.createElement("div");
  item.className = "resultado-item";
  const linha2 = [s.veiculo, s.empresa, s.numero_os ? `OS ${s.numero_os}` : ""].filter(Boolean).join(" · ");
  const linha3 = [resumoEndereco(s.endereco), s.tecnico || ""].filter(Boolean).join(" · ");
  item.innerHTML = `
    <a class="linha-servico" href="${linkAgendaDoServico(s)}">
      <span class="linha-servico-info">
        <span class="resultado-data">${escaparHtml(dataExtensoCurta(s.data))}${s.periodo ? " · " + escaparHtml(s.periodo) : ""}</span>
        <span class="linha-servico-titulo"><span class="linha-servico-tipo">${escaparHtml(s.tipo_servico)}</span>${s.cliente_nome ? " · " + escaparHtml(s.cliente_nome) : ""}</span>
        ${linha2 ? `<span class="linha-servico-sub">${escaparHtml(linha2)}</span>` : ""}
        ${linha3 ? `<span class="linha-servico-sub">${escaparHtml(linha3)}</span>` : ""}
      </span>
      <span class="linha-servico-lado">
        ${placaHtml(s.placa)}
        <span class="chip-status ${STATUS_CLASSES[s.status] || ""}">${escaparHtml(s.status)}</span>
      </span>
    </a>`;
  const whatsapp = document.createElement("div");
  whatsapp.className = "whatsapp-mensagens resultado-whatsapp";
  montarBotoesWhatsApp(whatsapp, s);
  if (!whatsapp.classList.contains("escondido")) item.appendChild(whatsapp);
  return item;
}

function cartaoResultadoEquipamento(e) {
  const item = document.createElement("div");
  item.className = "resultado-item";
  item.innerHTML = `
    <div class="linha-servico">
      <span class="linha-servico-info">
        <span class="resultado-data">Equipamento</span>
        <span class="linha-servico-titulo"><span class="linha-servico-tipo">${escaparHtml(e.codigo)}</span></span>
        <span class="linha-servico-sub">${escaparHtml([e.empresa, e.modelo, e.tecnico ? `com ${e.tecnico}` : ""].filter(Boolean).join(" · "))}</span>
      </span>
      <span class="linha-servico-lado"><span class="chip-status">${escaparHtml(e.status)}</span></span>
    </div>`;
  return item;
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
    const painel = document.createElement("div");
    painel.className = "painel lista-painel";
    dados.servicos.forEach((s) => painel.appendChild(cartaoResultadoServico(s)));
    dados.equipamentos.forEach((e) => painel.appendChild(cartaoResultadoEquipamento(e)));
    if (painel.children.length) resultadosBusca.appendChild(painel);
    const total = dados.servicos.length + dados.equipamentos.length;
    statusBusca.textContent = total
      ? `${total} ${total === 1 ? "resultado" : "resultados"} para “${termo}”`
      : `Nada encontrado para “${termo}”.`;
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
