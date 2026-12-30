// Busca de endereço pelo CEP no formulário de edição (função em common.js).
const limparCepEdicao = configurarBuscaCep("e");

const hoje = new Date();
let mesAtual = hoje.getMonth() + 1;   // 1-12
let anoAtual = hoje.getFullYear();
let diaSelecionado = hoje.getDate();
let servicoSelecionadoId = null;
let servicosDoDiaCache = [];
// Abas por status dentro do dia: abre em Pendentes, para ver logo o que falta.
let abaStatusAtual = "pendentes";
let ajustarAbaParaServicoParam = false;
const ABAS_STATUS = [
  { id: "todas", rotulo: "Todas", status: null, vazio: "Nenhum serviço neste dia." },
  { id: "pendentes", rotulo: "Pendentes", status: ["Agendado", "Em andamento"], vazio: "Nenhuma OS pendente neste dia." },
  { id: "finalizadas", rotulo: "Finalizadas", status: ["Finalizada"], vazio: "Nenhuma OS finalizada neste dia." },
  { id: "canceladas", rotulo: "Canceladas", status: ["Cancelado"], vazio: "Nenhuma OS cancelada neste dia." },
  { id: "frustradas", rotulo: "Frustradas", status: ["Frustrado"], vazio: "Nenhuma OS frustrada neste dia." },
];

function servicosDaAba(servicos, abaId = abaStatusAtual) {
  const aba = ABAS_STATUS.find((a) => a.id === abaId);
  if (!aba || !aba.status) return servicos;
  return servicos.filter((s) => aba.status.includes(s.status));
}

function desenharAbasStatus() {
  const container = document.getElementById("abas-status-dia");
  if (!container) return;
  container.innerHTML = "";
  ABAS_STATUS.forEach((aba) => {
    const quantidade = servicosDaAba(servicosDoDiaCache, aba.id).length;
    const botao = document.createElement("button");
    botao.type = "button";
    botao.className = "aba-status" + (aba.id === abaStatusAtual ? " ativa" : "");
    botao.setAttribute("role", "tab");
    botao.setAttribute("aria-selected", aba.id === abaStatusAtual ? "true" : "false");
    botao.innerHTML = `${escaparHtml(aba.rotulo)} <strong>${quantidade}</strong>`;
    botao.onclick = () => {
      abaStatusAtual = aba.id;
      desenharAbasStatus();
      desenharListaServicosDoDia();
    };
    container.appendChild(botao);
  });
}

const NOMES_MES = [
  "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
  "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro",
];

function formatarDataBR(dia, mes, ano) {
  return `${String(dia).padStart(2, "0")}/${String(mes).padStart(2, "0")}/${ano}`;
}
function formatarDataURL(dia, mes, ano) {
  return `${String(dia).padStart(2, "0")}-${String(mes).padStart(2, "0")}-${ano}`;
}

function tecnicoFiltro() {
  return document.getElementById("filtro-tecnico").value;
}

async function mudarFiltroTecnico() {
  await carregarProximos7Dias();
  await desenharCalendario();
  await carregarServicosDoDia();
}

function mesAnterior() {
  mesAtual -= 1;
  if (mesAtual < 1) { mesAtual = 12; anoAtual -= 1; }
  desenharCalendario();
}
function proximoMes() {
  mesAtual += 1;
  if (mesAtual > 12) { mesAtual = 1; anoAtual += 1; }
  desenharCalendario();
}

function irParaHoje() {
  mesAtual = hoje.getMonth() + 1;
  anoAtual = hoje.getFullYear();
  diaSelecionado = hoje.getDate();
  desenharCalendario();
  carregarServicosDoDia();
}

async function desenharCalendario() {
  document.getElementById("calendario-mes-ano").textContent = `${NOMES_MES[mesAtual - 1]} de ${anoAtual}`;

  const resumoMes = await apiGet(`/api/agenda/mes/${anoAtual}/${mesAtual}?tecnico=${encodeURIComponent(tecnicoFiltro())}`);

  const primeiroDiaSemana = new Date(anoAtual, mesAtual - 1, 1).getDay();
  const totalDias = new Date(anoAtual, mesAtual, 0).getDate();

  const grade = document.getElementById("calendario-grade");
  grade.innerHTML = "";

  for (let i = 0; i < primeiroDiaSemana; i++) {
    const vazio = document.createElement("div");
    vazio.className = "dia-celula vazio";
    grade.appendChild(vazio);
  }

  for (let dia = 1; dia <= totalDias; dia++) {
    const celula = document.createElement("div");
    celula.className = "dia-celula";

    const ehHoje = dia === hoje.getDate() && mesAtual === hoje.getMonth() + 1 && anoAtual === hoje.getFullYear();
    if (ehHoje) celula.classList.add("hoje");
    if (dia === diaSelecionado) celula.classList.add("selecionado");

    const info = resumoMes[dia];
    const pontinhos = info && info.status
      ? info.status.slice(0, 3).map((st) =>
          `<span class="dia-ponto ponto-${STATUS_CLASSES[st] || "cancelado"}"></span>`).join("")
      : "";
    celula.innerHTML = `<span class="dia-numero">${dia}</span>` +
      (pontinhos ? `<span class="dia-pontos">${pontinhos}</span>` : "");
    celula.onclick = () => {
      diaSelecionado = dia;
      desenharCalendario();
      carregarServicosDoDia();
    };
    grade.appendChild(celula);
  }
}

async function carregarServicosDoDia() {
  const dataUrl = formatarDataURL(diaSelecionado, mesAtual, anoAtual);
  const dataBR = formatarDataBR(diaSelecionado, mesAtual, anoAtual);
  const ehHojeSel = diaSelecionado === hoje.getDate() && mesAtual === hoje.getMonth() + 1 && anoAtual === hoje.getFullYear();
  const diaSemana = ["Domingo", "Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado"][
    new Date(anoAtual, mesAtual - 1, diaSelecionado).getDay()];
  document.getElementById("titulo-dia-selecionado").textContent =
    `${diaSemana}, ${diaSelecionado} de ${NOMES_MES[mesAtual - 1].slice(0, 3).toLowerCase()}${ehHojeSel ? " · hoje" : ""}`;

  const servicos = await apiGet(`/api/agenda/${dataUrl}?tecnico=${encodeURIComponent(tecnicoFiltro())}`);
  servicosDoDiaCache = servicos;

  // Vindo da busca/Início para uma OS específica: abre na aba dela, para o
  // detalhe não ficar escondido atrás do filtro de status.
  if (ajustarAbaParaServicoParam && servicoSelecionadoId) {
    const alvo = servicos.find((s) => s.id === servicoSelecionadoId);
    if (alvo) {
      const abaAlvo = ABAS_STATUS.find((a) => a.status && a.status.includes(alvo.status));
      if (abaAlvo) abaStatusAtual = abaAlvo.id;
    }
    ajustarAbaParaServicoParam = false;
  }

  desenharAbasStatus();
  desenharListaServicosDoDia();
}

function desenharListaServicosDoDia() {
  const servicosTodos = servicosDoDiaCache;
  const servicos = servicosDaAba(servicosTodos);
  const lista = document.getElementById("lista-servicos-dia");
  // O painel de detalhes mora dentro do item aberto (acordeão); antes de
  // reconstruir a lista, ele volta para o lugar de origem para não ser apagado.
  recolherPainelDetalhe();
  lista.innerHTML = "";

  document.getElementById("contagem-dia").textContent =
    servicosTodos.length ? (servicosTodos.length === 1 ? "1 serviço" : `${servicosTodos.length} serviços`) : "";
  if (servicos.length === 0) {
    const aba = ABAS_STATUS.find((a) => a.id === abaStatusAtual);
    const mensagem = servicosTodos.length === 0
      ? "Nenhum serviço neste dia."
      : (aba ? aba.vazio : "Nenhum serviço nesta aba neste dia.");
    lista.innerHTML = `<div class="painel vazio-painel">${iconeSvg("agenda", "icone icone-grande")}<span>${escaparHtml(mensagem)}</span></div>`;
    fecharDetalhe();
    return;
  }

  // Agrupa por período (Manhã / Integral / Tarde), como na prévia: cada
  // período é um painel único com as linhas separadas por divisória.
  const ORDEM_PERIODOS = ["Manhã", "Integral", "Tarde"];
  const grupos = ORDEM_PERIODOS
    .map((periodo) => ({ periodo, itens: servicos.filter((s) => s.periodo === periodo) }))
    .filter((g) => g.itens.length);
  const semPeriodo = servicos.filter((s) => !ORDEM_PERIODOS.includes(s.periodo));
  if (semPeriodo.length) grupos.push({ periodo: "Sem período", itens: semPeriodo });
  const paineis = {};
  grupos.forEach((g) => {
    const cabecalho = document.createElement("div");
    cabecalho.className = "cabecalho-periodo";
    cabecalho.innerHTML = `<span>${escaparHtml(g.periodo)}</span>` +
      `<span class="cabecalho-periodo-contagem">${g.itens.length === 1 ? "1 serviço" : g.itens.length + " serviços"}</span>` +
      `<span class="cabecalho-periodo-linha"></span>`;
    lista.appendChild(cabecalho);
    const painel = document.createElement("div");
    painel.className = "painel lista-painel";
    lista.appendChild(painel);
    paineis[g.periodo] = painel;
  });

  servicos.forEach((s) => {
    // Cada serviço é um acordeão: o cabeçalho (item) e, quando aberto, o
    // painel de detalhes logo abaixo dele, empurrando os demais para baixo.
    const acordeao = document.createElement("div");
    acordeao.className = "servico-acordeao";
    acordeao.dataset.servicoId = s.id;

    const item = document.createElement("div");
    item.className = "item-servico";
    item.setAttribute("role", "button");
    item.setAttribute("tabindex", "0");
    item.setAttribute("aria-expanded", "false");
    const linha2 = [s.veiculo, s.empresa].filter(Boolean).join(" · ");
    const linha3 = [resumoEndereco(s.endereco), s.tecnico || ""].filter(Boolean).join(" · ");
    item.innerHTML = `
      <div class="item-servico-info">
        <span class="item-servico-titulo"><span class="linha-servico-tipo">${escaparHtml(s.tipo_servico)}</span>${s.cliente_nome ? " · " + escaparHtml(s.cliente_nome) : ""}</span>
        ${linha2 ? `<span class="item-servico-sub">${escaparHtml(linha2)}</span>` : ""}
        ${linha3 ? `<span class="item-servico-sub">${escaparHtml(linha3)}</span>` : ""}
      </div>
      <div class="item-servico-lado">
        ${placaHtml(s.placa)}
        <span class="chip-status ${STATUS_CLASSES[s.status]}">${escaparHtml(s.status)}</span>
      </div>
      <span class="item-servico-seta" aria-hidden="true">⌄</span>
    `;
    item.onclick = () => alternarDetalhe(s.id);
    item.onkeydown = (evento) => {
      if ((evento.key === "Enter" || evento.key === " ") && !evento.target.closest("a")) {
        evento.preventDefault();
        alternarDetalhe(s.id);
      }
    };

    acordeao.appendChild(item);
    (paineis[s.periodo] || paineis["Sem período"]).appendChild(acordeao);
  });

  // Mantém o detalhe aberto se o serviço selecionado ainda estiver na lista.
  if (servicoSelecionadoId && servicos.some((s) => s.id === servicoSelecionadoId)) {
    mostrarDetalhe(servicoSelecionadoId);
  } else {
    fecharDetalhe();
  }
}

async function carregarProximos7Dias() {
  const resultado = await apiGet(`/api/proximos-7-dias?tecnico=${encodeURIComponent(tecnicoFiltro())}`);
  document.getElementById("proximos-7-dias").textContent = `Próximos 7 dias: ${resultado.total}`;
}

// --- Painel de detalhes ---

const CAMPOS_DETALHE = [
  ["Data", "data"], ["Período", "periodo"], ["Tipo de Serviço", "tipo_servico"],
  ["Empresa", "empresa"], ["Nº da OS", "numero_os"], ["Cliente", "cliente_nome"],
  ["Telefone", "cliente_telefone"], ["Endereço", "endereco"], ["Placa", "placa"], ["Veículo", "veiculo"],
  ["Técnico", "tecnico"], ["Valor", "valor"],
  ["Troca de Equipamento", "houve_troca_equipamento"],
  ["Equipamento Retirado", "equipamento_retirado_codigo"], ["Equipamento(s) Instalado(s)", "equipamento_instalado_codigos"],
];

// O painel de detalhes é um só: ele se move para dentro do item clicado
// (acordeão) e volta para o lugar de origem quando fecha ou a lista recarrega.
const painelDetalhe = document.getElementById("painel-detalhe");
const painelDetalheCasa = painelDetalhe.parentNode;
const painelDetalheProximo = painelDetalhe.nextSibling;

function recolherPainelDetalhe() {
  painelDetalhe.classList.add("escondido");
  document.querySelectorAll(".servico-acordeao.aberto").forEach((acordeao) => {
    acordeao.classList.remove("aberto");
    acordeao.querySelector(".item-servico").setAttribute("aria-expanded", "false");
  });
  if (painelDetalhe.parentNode !== painelDetalheCasa) {
    painelDetalheCasa.insertBefore(painelDetalhe, painelDetalheProximo);
  }
}

function alternarDetalhe(id) {
  // Clicar de novo na OS aberta minimiza; clicar em outra abre aquela.
  if (servicoSelecionadoId === id && !painelDetalhe.classList.contains("escondido")) {
    fecharDetalhe();
  } else {
    mostrarDetalhe(id, { rolar: true });
  }
}

function mostrarDetalhe(id, opcoes = {}) {
  const servico = servicosDoDiaCache.find((s) => s.id === id);
  if (!servico) return;

  servicoSelecionadoId = id;

  document.getElementById("detalhe-status-chip").textContent = servico.status;
  document.getElementById("detalhe-status-chip").className = `chip-status ${STATUS_CLASSES[servico.status]}`;

  const dl = document.getElementById("detalhe-campos");
  dl.innerHTML = "";
  CAMPOS_DETALHE.forEach(([rotulo, chave]) => {
    // Só mostra a linha de "Troca de Equipamento"quando o tipo é Manutenção.
    if (chave === "houve_troca_equipamento" && !tipoEhManutencao(servico.tipo_servico)) return;
    // Dados da OS só aparecem quando preenchidos (serviços antigos não têm).
    if (["numero_os", "cliente_nome", "cliente_telefone", "placa", "veiculo"].includes(chave) && !servico[chave]) return;

    const dt = document.createElement("dt");
    dt.textContent = rotulo;
    const dd = document.createElement("dd");
    if (chave === "valor") {
      dd.textContent = formatarValorReais(servico.valor);
    } else if (chave === "houve_troca_equipamento") {
      dd.textContent = servico[chave] === true ? "Sim" : servico[chave] === false ? "Não" : "Não informado ainda";
    } else if (chave === "equipamento_instalado_codigos") {
      dd.textContent = servico.equipamento_instalado_codigos && servico.equipamento_instalado_codigos.length
        ? servico.equipamento_instalado_codigos.join(", ")
        : "—";
    } else {
      dd.textContent = servico[chave] || "—";
      if (chave === "cliente_telefone" && servico.cliente_telefone) {
        preencherContatoTelefone(dd, servico.cliente_telefone);
      }
    }
    if (chave === "placa" && servico.placa) dd.innerHTML = placaHtml(servico.placa, true);
    const bloco = document.createElement("div");
    bloco.className = "detalhe-campo" + (chave === "endereco" ? " detalhe-campo-largo" : "");
    bloco.appendChild(dt);
    bloco.appendChild(dd);
    dl.appendChild(bloco);
  });

  atualizarNavegacaoEndereco(servico.endereco);
  montarBotoesWhatsApp(document.getElementById("whatsapp-mensagens"), servico);

  document.getElementById("detalhe-observacoes").value = servico.observacoes || "";

  const botoesStatus = document.getElementById("botoes-status-rapido");
  botoesStatus.innerHTML = "";
  ["Agendado", "Em andamento", "Finalizada", "Frustrado", "Cancelado"].forEach((st) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "botao-status-opcao" + (st === servico.status ? " ativo" : "");
    btn.textContent = st;
    btn.onclick = () => mudarStatusRapido(id, st);
    botoesStatus.appendChild(btn);
  });

  // Abre dentro do próprio item (acordeão): as demais OS só descem.
  const acordeao = document.querySelector(`.servico-acordeao[data-servico-id="${id}"]`);
  document.querySelectorAll(".servico-acordeao.aberto").forEach((outro) => {
    if (outro !== acordeao) {
      outro.classList.remove("aberto");
      outro.querySelector(".item-servico").setAttribute("aria-expanded", "false");
    }
  });
  if (acordeao) {
    acordeao.appendChild(painelDetalhe);
    acordeao.classList.add("aberto");
    acordeao.querySelector(".item-servico").setAttribute("aria-expanded", "true");
  }
  painelDetalhe.classList.remove("escondido");

  // Se o detalhe abriu abaixo da parte visível da tela, rola só o suficiente
  // para o cabeçalho da OS ficar no topo (sem esconder atrás da barra fixa).
  if (opcoes.rolar && acordeao) {
    requestAnimationFrame(() => {
      const retangulo = acordeao.getBoundingClientRect();
      if (retangulo.bottom > window.innerHeight - 84 && retangulo.top > 76) {
        acordeao.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    });
  }
}

// --- Navegação até o endereço do serviço ---
// No celular, esses links abrem direto o app instalado (ou o site, se não tiver).
function linkGoogleMaps(endereco) {
  const destino = encodeURIComponent((endereco || "").trim());
  return `https://www.google.com/maps/dir/?api=1&destination=${destino}&travelmode=driving`;
}

function linkWaze(endereco) {
  const destino = encodeURIComponent((endereco || "").trim());
  return `https://waze.com/ul?q=${destino}&navigate=yes`;
}

// Botãozinho de mapa usado na lista do dia. O stopPropagation evita que o
// toque no ícone também abra o painel de detalhes do serviço.
function criarAtalhoMapa(icone, titulo, url) {
  const link = document.createElement("a");
  link.className = "atalho-mapa";
  link.href = url;
  link.target = "_blank";
  link.rel = "noopener";
  link.title = titulo;
  link.setAttribute("aria-label", titulo);
  link.innerHTML = iconeSvg(icone);
  link.addEventListener("click", (evento) => evento.stopPropagation());
  return link;
}

function atualizarNavegacaoEndereco(endereco) {
  const bloco = document.getElementById("navegacao-endereco");
  if (!(endereco || "").trim()) {
    bloco.classList.add("escondido");
    return;
  }
  document.getElementById("link-google-maps").href = linkGoogleMaps(endereco);
  document.getElementById("link-waze").href = linkWaze(endereco);
  bloco.classList.remove("escondido");
}

// Telefone do cliente no detalhe: número + botões de ligar e WhatsApp.
function preencherContatoTelefone(dd, telefone) {
  const digitos = telefone.replace(/\D/g, "");
  dd.textContent = telefone + " ";
  if (digitos.length < 10) return;
  const ligar = document.createElement("a");
  ligar.href = `tel:+55${digitos}`;
  ligar.className = "link-contato";
  ligar.textContent = "Ligar";
  const whats = document.createElement("a");
  whats.href = `https://wa.me/55${digitos}`;
  whats.target = "_blank";
  whats.rel = "noopener";
  whats.className = "link-contato";
  whats.textContent = "WhatsApp";
  dd.appendChild(ligar);
  dd.appendChild(whats);
}

function fecharDetalhe() {
  servicoSelecionadoId = null;
  recolherPainelDetalhe();
}

async function mudarStatusRapido(id, novoStatus) {
  const mudanca = { status: novoStatus };
  if (novoStatus === "Frustrado") {
    const atual = servicosDoDiaCache.find((s) => s.id === id);
    const valor = await perguntarValorFrustrada(atual && atual.valor);
    if (valor === null) return;
    mudanca.valor = valor;
  }
  const resultado = await apiEnviar(`/api/servicos/${id}/status`, "PATCH", mudanca);
  if (!resultado.ok) {
    if (resultado.dados.precisa_equipamento) {
      mostrarToast(resultado.dados.erro, "erro");
      // Abre a edição já com o status que a pessoa tentou colocar (Finalizada), em vez
      // do status antigo do serviço — assim ela só precisa preencher o
      // equipamento e salvar, sem ter que selecionar "Finalizada"de novo.
      abrirEdicao(novoStatus);
      return;
    }
    mostrarToast(resultado.dados.erro || "Erro ao mudar status.", "erro");
    return;
  }
  mostrarToast(`Status alterado para "${novoStatus}"`);
  await desenharCalendario();
  await carregarServicosDoDia();
}

async function salvarObservacao() {
  if (!servicoSelecionadoId) return;
  const texto = document.getElementById("detalhe-observacoes").value.trim();
  const resultado = await apiEnviar(`/api/servicos/${servicoSelecionadoId}/observacoes`, "PATCH", { observacoes: texto });
  if (!resultado.ok) {
    mostrarToast("Erro ao salvar observação.", "erro");
    return;
  }
  mostrarToast("Observação salva!");
  const idx = servicosDoDiaCache.findIndex((s) => s.id === servicoSelecionadoId);
  if (idx >= 0) servicosDoDiaCache[idx].observacoes = texto;
}

// --- Edição ---

function selecionarComFallback(idSelect, valor) {
  const select = document.getElementById(idSelect);
  if (!valor) {
    select.value = "";
    return;
  }
  const existe = Array.from(select.options).some((opt) => opt.value === valor);
  if (!existe) {
    // Valor antigo que não está mais na lista pré-definida (ex: dado legado
    // com digitação diferente). Preserva pra não sumir/mudar sem querer.
    const opt = document.createElement("option");
    opt.value = valor;
    opt.textContent = `${valor} (fora da lista — selecione outro valor)`;
    select.appendChild(opt);
  }
  select.value = valor;
}

function abrirEdicao(statusForcado) {
  const servico = servicosDoDiaCache.find((s) => s.id === servicoSelecionadoId);
  if (!servico) return;

  document.getElementById("e-data").value = converterDataParaISO(servico.data);
  document.getElementById("e-periodo").value = servico.periodo || "";
  selecionarComFallback("e-tipo_servico", servico.tipo_servico);
  selecionarComFallback("e-empresa", servico.empresa);
  document.getElementById("e-endereco").value = servico.endereco || "";
  if (limparCepEdicao) limparCepEdicao();
  ["numero_os", "cliente_nome", "cliente_telefone", "placa", "veiculo"].forEach((campo) => {
    document.getElementById(`e-${campo}`).value = servico[campo] || "";
  });
  selecionarComFallback("e-tecnico", servico.tecnico || "");
  // Se veio de uma tentativa de "Mudar status rápido"que foi barrada por falta
  // de equipamento, abre a edição já com o status desejado (ex: Finalizada), em vez
  // do status antigo do serviço.
  document.getElementById("e-status").value = statusForcado || servico.status;
  document.getElementById("e-valor").value = String(servico.valor || 0).replace(".", ",");
  document.getElementById("e-equipamento-retirado").value = servico.equipamento_retirado_codigo || "";

  // houve_troca_equipamento vem como true / false / null da API
  definirHouveTrocaEdicao(
    servico.houve_troca_equipamento === true ? true :
    servico.houve_troca_equipamento === false ? false : null
  );

  atualizarVisibilidadeEquipamentosEdicao();
  carregarEquipamentosDatalist(servico.empresa, "lista-equipamentos-empresa-edicao");
  preencherEquipamentosInstalados("e-equipamentos-instalados", "lista-equipamentos-empresa-edicao", servico.equipamento_instalado_codigos);

  document.getElementById("modal-edicao").classList.remove("escondido");

  // Foca direto no campo de equipamento que falta, pra agilizar quem só veio
  // aqui porque tentou marcar como Finalizada e faltou informar o equipamento.
  if (statusForcado === "Finalizada") {
    setTimeout(() => {
      if (tipoEhInstalacao(servico.tipo_servico) && (!servico.equipamento_instalado_codigos || servico.equipamento_instalado_codigos.length === 0)) {
        const primeiroInput = document.querySelector("#e-equipamentos-instalados .input-equipamento-instalado");
        if (primeiroInput) primeiroInput.focus();
      } else if (tipoEhRetirada(servico.tipo_servico) && !servico.equipamento_retirado_codigo) {
        document.getElementById("e-equipamento-retirado").focus();
      }
    }, 50);
  }
}

function definirHouveTrocaEdicao(valor) {
  document.getElementById("e-houve-troca-equipamento").value = valor === null ? "" : String(valor);

  document.querySelectorAll("#botoes-e-houve-troca .botao-status-opcao").forEach((btn) => {
    const ativo = (valor === true && btn.dataset.valor === "sim") || (valor === false && btn.dataset.valor === "nao");
    btn.classList.toggle("ativo", ativo);
  });

  atualizarVisibilidadeEquipamentosEdicao();
}

function atualizarVisibilidadeEquipamentosEdicao() {
  const tipoServico = document.getElementById("e-tipo_servico").value;
  const campoRetirado = document.getElementById("campo-e-equipamento-retirado");
  const campoInstalado = document.getElementById("campo-e-equipamento-instalado");
  const campoHouveTroca = document.getElementById("campo-e-houve-troca");

  if (tipoEhManutencao(tipoServico)) {
    campoHouveTroca.classList.remove("escondido");
    const houveTrocaTexto = document.getElementById("e-houve-troca-equipamento").value;
    const mostrarCampos = houveTrocaTexto === "true";
    campoRetirado.classList.toggle("escondido", !mostrarCampos);
    campoInstalado.classList.toggle("escondido", !mostrarCampos);
  } else {
    campoHouveTroca.classList.add("escondido");
    campoRetirado.classList.toggle("escondido", !tipoEhRetirada(tipoServico));
    campoInstalado.classList.toggle("escondido", !tipoEhInstalacao(tipoServico));
  }
}
document.getElementById("e-tipo_servico").addEventListener("input", atualizarVisibilidadeEquipamentosEdicao);
document.getElementById("e-tipo_servico").addEventListener("change", atualizarVisibilidadeEquipamentosEdicao);

async function carregarEquipamentosDatalist(empresa, idDatalist) {
  const datalist = document.getElementById(idDatalist);
  datalist.innerHTML = "";
  if (!empresa) return;
  try {
    const itens = await apiGet(`/api/estoque/${encodeURIComponent(empresa)}`);
    itens.filter((i) => i.disponivel).forEach((i) => {
      const opt = document.createElement("option");
      opt.value = i.codigo;
      opt.label = i.modelo ? `${i.codigo} — ${i.modelo}` : i.codigo;
      datalist.appendChild(opt);
    });
  } catch (e) {
    // sem equipamentos cadastrados ainda, tudo bem
  }
}

function fecharModalEdicao() {
  document.getElementById("modal-edicao").classList.add("escondido");
}

async function salvarEdicao() {
  const valorNumerico = parseValorInput(document.getElementById("e-valor").value);
  if (valorNumerico === null) {
    mostrarToast("Valor inválido.", "erro");
    return;
  }
  
  if (!document.getElementById("e-periodo").value) {
    mostrarToast("Selecione o período (Manhã, Integral ou Tarde).", "erro");
    return;
  }

  const status = document.getElementById("e-status").value;
  const tipoServico = document.getElementById("e-tipo_servico").value;
  const equipamentoRetirado = document.getElementById("e-equipamento-retirado").value.trim();
  const equipamentosInstalados = obterEquipamentosInstalados("e-equipamentos-instalados");
  const houveTrocaTexto = document.getElementById("e-houve-troca-equipamento").value;
  const houveTrocaEquipamento = houveTrocaTexto === "" ? null : houveTrocaTexto === "true";

  if (status === "Finalizada" && tipoEhRetirada(tipoServico) && !equipamentoRetirado) {
    mostrarToast("Para marcar como Finalizada, informe o ID do equipamento retirado.", "erro");
    return;
  }
  if (status === "Finalizada" && tipoEhInstalacao(tipoServico) && equipamentosInstalados.length === 0) {
    mostrarToast("Para marcar como Finalizada, informe o ID do equipamento instalado.", "erro");
    return;
  }
  if (status === "Finalizada" && tipoEhManutencao(tipoServico)) {
    if (houveTrocaEquipamento === null) {
      mostrarToast("Antes de concluir, informe se houve troca de equipamento.", "erro");
      return;
    }
    if (houveTrocaEquipamento === true && !equipamentoRetirado) {
      mostrarToast("Para marcar como Finalizada, informe o ID do equipamento retirado.", "erro");
      return;
    }
    if (houveTrocaEquipamento === true && equipamentosInstalados.length === 0) {
      mostrarToast("Para marcar como Finalizada, informe o ID do equipamento instalado.", "erro");
      return;
    }
  }

  // Acabou de virar Frustrado: confirma o valor da frustrada.
  let valorFinal = valorNumerico;
  const original = servicosDoDiaCache.find((s) => s.id === servicoSelecionadoId);
  if (status === "Frustrado" && (!original || original.status !== "Frustrado")) {
    valorFinal = await perguntarValorFrustrada(valorNumerico);
    if (valorFinal === null) return;
  }

  const corpo = {
    data: converterDataParaBR(document.getElementById("e-data").value),
    periodo: document.getElementById("e-periodo").value,
    tipo_servico: tipoServico.trim(),
    empresa: document.getElementById("e-empresa").value.trim(),
    endereco: document.getElementById("e-endereco").value.trim(),
    numero_os: document.getElementById("e-numero_os").value.trim(),
    cliente_nome: document.getElementById("e-cliente_nome").value.trim(),
    cliente_telefone: document.getElementById("e-cliente_telefone").value.trim(),
    placa: document.getElementById("e-placa").value.trim(),
    veiculo: document.getElementById("e-veiculo").value.trim(),
    tecnico: document.getElementById("e-tecnico").value.trim(),
    status: status,
    valor: valorFinal,
    equipamento_retirado_codigo: equipamentoRetirado,
    equipamento_instalado_codigos: equipamentosInstalados,
    houve_troca_equipamento: houveTrocaEquipamento,
  };

  const resultado = await apiEnviar(`/api/servicos/${servicoSelecionadoId}`, "PUT", corpo);

  if (!resultado.ok) {
    mostrarToast(resultado.dados.erro || "Erro ao salvar.", "erro");
    return;
  }

  mostrarToast("Serviço atualizado!");
  fecharModalEdicao();
  await desenharCalendario();
  await carregarServicosDoDia();
}

// --- Duplicar / Excluir ---

async function duplicarServico() {
  if (!servicoSelecionadoId) return;
  const resultado = await apiEnviar(`/api/servicos/${servicoSelecionadoId}/duplicar`, "POST", {});
  if (!resultado.ok) {
    mostrarToast("Erro ao duplicar.", "erro");
    return;
  }
  mostrarToast("Serviço duplicado! Ajuste data/horário se precisar.");
  await desenharCalendario();
  await carregarServicosDoDia();
}

async function excluirServico() {
  if (!servicoSelecionadoId) return;
  if (!confirm("Excluir este serviço? Essa ação não pode ser desfeita.")) return;

  const resultado = await apiEnviar(`/api/servicos/${servicoSelecionadoId}`, "DELETE", {});
  if (!resultado.ok) {
    mostrarToast("Erro ao excluir.", "erro");
    return;
  }
  mostrarToast("Serviço excluído.");
  fecharDetalhe();
  await desenharCalendario();
  await carregarServicosDoDia();
}

// --- Inicialização ---
(async function iniciar() {
  // Vindo da busca ou do Início: /agenda?data=dd-mm-aaaa&servico=ID abre
  // direto no dia e já expande o serviço.
  const parametros = new URLSearchParams(window.location.search);
  const dataParam = parametros.get("data") || "";
  const partes = dataParam.match(/^(\d{2})-(\d{2})-(\d{4})$/);
  if (partes) {
    diaSelecionado = Number(partes[1]);
    mesAtual = Number(partes[2]);
    anoAtual = Number(partes[3]);
  }
  const servicoParam = Number(parametros.get("servico"));
  if (servicoParam) {
    servicoSelecionadoId = servicoParam;
    ajustarAbaParaServicoParam = true;
  }
  await carregarProximos7Dias();
  await desenharCalendario();
  await carregarServicosDoDia();
})();