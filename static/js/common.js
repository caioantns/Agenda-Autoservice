// --- Toast simples ---
function mostrarToast(mensagem, tipo = "ok") {
  const toast = document.getElementById("toast");
  toast.textContent = mensagem;
  toast.className = "toast mostrar" + (tipo === "erro" ? " erro" : "");
  clearTimeout(window._toastTimeout);
  window._toastTimeout = setTimeout(() => {
    toast.className = "toast";
  }, tipo === "erro" ? 4500 : 2600);
}

// --- Segurança: escapa texto antes de colocar dentro de innerHTML ---
// Sem isso, um endereço ou observação digitado com código HTML seria executado
// no navegador de quem abrisse a tela.
function escaparHtml(texto) {
  return String(texto ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

// --- Busca de endereço pelo CEP (ViaCEP, gratuito) ---
// Liga os campos <prefixo>-cep, <prefixo>-numero, <prefixo>-endereco e
// <prefixo>-cep-status. Ao completar os 8 dígitos, busca a rua, bairro e cidade
// e monta o endereço; o número digitado entra logo depois do nome da rua.
function configurarBuscaCep(prefixo) {
  const campoCep = document.getElementById(`${prefixo}-cep`);
  const campoNumero = document.getElementById(`${prefixo}-numero`);
  const campoEndereco = document.getElementById(`${prefixo}-endereco`);
  const status = document.getElementById(`${prefixo}-cep-status`);
  if (!campoCep || !campoNumero || !campoEndereco) return null;

  let dadosCep = null;        // resultado da última busca
  let enderecoGerado = "";    // o que o app escreveu no campo de endereço
  let ultimoCepBuscado = "";

  function mostrarStatus(texto, tipo) {
    status.textContent = texto;
    status.className = "cep-status" + (tipo ? " cep-" + tipo : "");
  }

  function montarEndereco() {
    if (!dadosCep) return;
    // Se a pessoa já mexeu no endereço na mão, não sobrescreve.
    if (campoEndereco.value.trim() && campoEndereco.value !== enderecoGerado) return;
    const numero = campoNumero.value.trim();
    const local = `${dadosCep.localidade} - ${dadosCep.uf}`;
    let texto;
    if (dadosCep.logradouro) {
      texto = dadosCep.logradouro + (numero ? `, ${numero}` : "");
      if (dadosCep.bairro) texto += ` - ${dadosCep.bairro}`;
      texto += `, ${local}`;
    } else {
      // CEP geral da cidade: não traz rua.
      texto = [dadosCep.bairro, local].filter(Boolean).join(", ");
    }
    campoEndereco.value = texto;
    enderecoGerado = texto;
  }

  async function buscar(cep) {
    if (cep === ultimoCepBuscado) return;
    ultimoCepBuscado = cep;
    mostrarStatus("Buscando CEP…");
    try {
      const resposta = await fetch(`https://viacep.com.br/ws/${cep}/json/`);
      if (!resposta.ok) throw new Error("resposta inválida");
      const dados = await resposta.json();
      if (dados.erro) {
        dadosCep = null;
        mostrarStatus("CEP não encontrado. Confira os números ou digite o endereço.", "erro");
        return;
      }
      dadosCep = dados;
      enderecoGerado = campoEndereco.value; // permite sobrescrever o que estava lá
      montarEndereco();
      if (dados.logradouro) {
        mostrarStatus("✓ Endereço encontrado. Agora preencha o número.", "ok");
        campoNumero.focus();
      } else {
        mostrarStatus("CEP geral da cidade: digite a rua e o número no endereço.", "aviso");
        campoEndereco.focus();
      }
    } catch (e) {
      ultimoCepBuscado = "";
      mostrarStatus("Não foi possível buscar o CEP agora (sem internet?). Digite o endereço.", "erro");
    }
  }

  campoCep.addEventListener("input", () => {
    const digitos = campoCep.value.replace(/\D/g, "").slice(0, 8);
    campoCep.value = digitos.length > 5 ? `${digitos.slice(0, 5)}-${digitos.slice(5)}` : digitos;
    if (digitos.length === 8) buscar(digitos);
    else { ultimoCepBuscado = ""; mostrarStatus(""); }
  });
  campoNumero.addEventListener("input", montarEndereco);

  // Para limpar o formulário (novo cadastro ou abrir outro serviço).
  return function limpar() {
    campoCep.value = "";
    campoNumero.value = "";
    dadosCep = null;
    enderecoGerado = "";
    ultimoCepBuscado = "";
    mostrarStatus("");
  };
}

// --- Helpers de chamada à API ---
async function apiGet(url) {
  const resp = await fetch(url);
  if (!resp.ok) throw new Error("Erro ao carregar dados.");
  return resp.json();
}

async function apiEnviar(url, metodo, corpo) {
  const resp = await fetch(url, {
    method: metodo,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(corpo || {}),
  });
  const dados = await resp.json().catch(() => ({}));
  return { status: resp.status, ok: resp.ok, dados };
}

// --- Formatação ---
function formatarValorReais(valor) {
  const v = Number(valor || 0);
  return "R$ " + v.toFixed(2).replace(".", ",");
}

function parseValorInput(texto) {
  if (!texto) return 0;
  texto = texto.trim().replace("R$", "").replace(/\s/g, "");
  if (texto.includes(",") && texto.includes(".")) {
    texto = texto.replace(/\./g, "").replace(",", ".");
  } else if (texto.includes(",")) {
    texto = texto.replace(",", ".");
  }
  const v = parseFloat(texto);
  return isNaN(v) ? null : v;
}

// Pergunta o valor da frustrada (ela entra no Resumo com valor próprio).
// Devolve o número informado, ou null se a pessoa cancelar.
function perguntarValorFrustrada(valorDoServico) {
  return new Promise((resolver) => {
    const modal = document.createElement("div");
    modal.className = "modal";
    modal.setAttribute("role", "dialog");
    modal.setAttribute("aria-label", "Valor da frustrada");
    modal.innerHTML = `<form class="modal-conteudo">
      <h3>Valor da frustrada</h3>
      <div class="campo">
        <label for="valor-frustrada">Quanto vocês recebem por essa visita? (0 se nada)</label>
        <input type="text" id="valor-frustrada" inputmode="decimal" placeholder="0,00" autocomplete="off">
      </div>
      ${Number(valorDoServico) > 0 ? `<p>Valor atual do serviço: ${formatarValorReais(valorDoServico)}. O novo valor fica no lugar dele.</p>` : ""}
      <button type="submit" class="botao botao-primario botao-bloco">Marcar como frustrada</button>
      <button type="button" class="botao botao-bloco" style="margin-top:8px">Voltar</button>
    </form>`;
    const campo = modal.querySelector("input");
    const fechar = (valor) => { modal.remove(); resolver(valor); };
    modal.querySelector("form").onsubmit = (ev) => {
      ev.preventDefault();
      const texto = campo.value.trim();
      const valor = /^(R\$)?\s*\d{1,3}(\.\d{3})+$/.test(texto) ? Number(texto.replace(/\D/g, "")) : parseValorInput(texto);
      if (!/\d/.test(texto) || valor === null || valor < 0) {
        mostrarToast("Informe o valor. Se não houver, digite 0.", "erro");
        campo.focus();
        return;
      }
      fechar(valor);
    };
    modal.querySelector("button[type=button]").onclick = () => fechar(null);
    document.body.appendChild(modal);
    campo.focus();
  });
}

const STATUS_CLASSES = {
  "Agendado": "agendado",
  "Em andamento": "em-andamento",
  "Finalizada": "finalizada",
  "Frustrado": "frustrado",
  "Cancelado": "cancelado",
};

// --- Conversão de data: <input type="date"> usa aaaa-mm-dd; o backend usa dd/mm/aaaa ---
function converterDataParaBR(dataISO) {
  if (!dataISO) return "";
  const [ano, mes, dia] = dataISO.split("-");
  return `${dia}/${mes}/${ano}`;
}

function converterDataParaISO(dataBR) {
  if (!dataBR) return "";
  const [dia, mes, ano] = dataBR.split("/");
  return `${ano}-${mes}-${dia}`;
}

// --- Tipo de serviço: decide quais campos de equipamento mostrar/exigir ---
function normalizarTexto(texto) {
  return (texto || "").trim().toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
}
function tipoEhRetirada(tipoServico) {
  return normalizarTexto(tipoServico) === "retirada";
}
function tipoEhInstalacao(tipoServico) {
  return normalizarTexto(tipoServico) === "instalacao";
}
function tipoEhManutencao(tipoServico) {
  return normalizarTexto(tipoServico) === "manutencao";
}

// --- Equipamento(s) instalado(s): permite adicionar mais de um campo na tela ---
// Cada linha tem seu próprio input + botão de scanner (câmera) + botão de remover
// (exceto a primeira, que sempre fica, pra sempre sobrar pelo menos 1 campo).

function criarLinhaEquipamentoInstalado(containerId, datalistId, valor = "") {
  const container = document.getElementById(containerId);
  const linha = document.createElement("div");
  linha.className = "linha-combo linha-equipamento-instalado";

  const input = document.createElement("input");
  input.type = "text";
  input.className = "input-equipamento-instalado";
  input.setAttribute("list", datalistId);
  input.placeholder = "ID do equipamento";
  input.value = valor;
  linha.appendChild(input);

  const botaoScanner = document.createElement("button");
  botaoScanner.type = "button";
  botaoScanner.className = "botao-icone";
  botaoScanner.title = "Ler QR Code / código de barras";
  botaoScanner.innerHTML = iconeSvg("camera");
  botaoScanner.onclick = () => abrirScanner(input);
  linha.appendChild(botaoScanner);

  if (container.children.length > 0) {
    const botaoRemover = document.createElement("button");
    botaoRemover.type = "button";
    botaoRemover.className = "botao-icone";
    botaoRemover.title = "Remover este equipamento";
    botaoRemover.textContent = "✕";
    botaoRemover.onclick = () => linha.remove();
    linha.appendChild(botaoRemover);
  }

  container.appendChild(linha);
}

// Volta o container para o estado inicial: uma única linha vazia.
function reiniciarEquipamentosInstalados(containerId, datalistId) {
  const container = document.getElementById(containerId);
  container.innerHTML = "";
  criarLinhaEquipamentoInstalado(containerId, datalistId);
}

// Preenche o container a partir de uma lista de códigos já salvos (usado na edição).
function preencherEquipamentosInstalados(containerId, datalistId, codigos) {
  const container = document.getElementById(containerId);
  container.innerHTML = "";
  if (!codigos || codigos.length === 0) {
    criarLinhaEquipamentoInstalado(containerId, datalistId);
    return;
  }
  codigos.forEach((codigo) => criarLinhaEquipamentoInstalado(containerId, datalistId, codigo));
}

// Lê os códigos preenchidos em todas as linhas do container (ignora vazios e repetidos).
function obterEquipamentosInstalados(containerId) {
  const inputs = document.querySelectorAll(`#${containerId} .input-equipamento-instalado`);
  const codigos = [];
  inputs.forEach((input) => {
    const valor = input.value.trim();
    if (valor && !codigos.includes(valor)) codigos.push(valor);
  });
  return codigos;
}

// --- Resumo do endereço para o cartão fechado: bairro e cidade ---
// Endereços costumam vir como "Rua X, 123 - Bairro, Cidade - UF, 00000-000".
function resumoEndereco(endereco) {
  const texto = (endereco || "").replace(/\b\d{5}-?\d{3}\b/g, "").replace(/\s+/g, " ").trim();
  if (!texto) return "";
  const partes = texto.split(",").map((p) => p.trim()).filter(Boolean);
  if (partes.length >= 2) {
    const cidade = partes[partes.length - 1];
    const antes = partes[partes.length - 2];
    const bairro = antes.includes(" - ") ? antes.split(" - ").pop().trim() : "";
    if (bairro && cidade) return `${bairro} · ${cidade}`;
    return cidade;
  }
  return texto;
}

function linkMapa(endereco) {
  return "https://www.google.com/maps/dir/?api=1&destination=" +
    encodeURIComponent((endereco || "").trim()) + "&travelmode=driving";
}
function linkWaze(endereco) {
  return "https://waze.com/ul?q=" + encodeURIComponent(endereco || "") + "&navigate=yes";
}

// --- WhatsApp com mensagem pronta ---
function telefoneWhatsApp(telefone) {
  let digitos = (telefone || "").replace(/\D/g, "");
  if (!digitos) return "";
  if (!digitos.startsWith("55")) digitos = "55" + digitos;
  return digitos;
}

function primeiroNome(nome) {
  return (nome || "").trim().split(/\s+/)[0] || "";
}

function apresentacaoTecnico(servico) {
  const tecnico = primeiroNome(servico.tecnico);
  return tecnico ? `Sou ${tecnico}, técnico da Autoservice` : "Sou técnico da Autoservice";
}

function quandoServico(servico) {
  if (!servico.data) return "";
  const hoje = new Date();
  const fmt = (d) => `${String(d.getDate()).padStart(2, "0")}/${String(d.getMonth() + 1).padStart(2, "0")}/${d.getFullYear()}`;
  const amanha = new Date(hoje); amanha.setDate(hoje.getDate() + 1);
  let dia = `no dia ${servico.data}`;
  if (servico.data === fmt(hoje)) dia = "hoje";
  else if (servico.data === fmt(amanha)) dia = "amanhã";
  const periodo = { "Manhã": "no período da manhã", "Tarde": "no período da tarde", "Integral": "em período integral" }[servico.periodo];
  return periodo ? `${dia}, ${periodo}` : dia;
}

function mensagensWhatsApp(servico) {
  const nome = primeiroNome(servico.cliente_nome);
  const saudacao = nome ? `Olá, ${nome}!` : "Olá!";
  const tipo = (servico.tipo_servico || "serviço").toLowerCase();
  const empresa = servico.empresa ? ` pela ${servico.empresa}` : "";
  const confirmar = `${saudacao} Tudo bem? ${apresentacaoTecnico(servico)}. ` +
    `Estou confirmando seu atendimento de ${tipo}${empresa} ${quandoServico(servico)}.` +
    (servico.endereco ? ` O endereço é ${servico.endereco}, correto?` : "");
  const aCaminho = "Obrigado pela confirmação! Já estou a caminho do endereço. Chego em breve.";
  const cheguei = "Oi, já estou aqui no local. Estou aqui na guarda para fazer o atendimento.";
  return [
    { rotulo: "Confirmar", texto: confirmar },
    { rotulo: "A caminho", texto: aCaminho },
    { rotulo: "Cheguei", texto: cheguei },
  ];
}

function linkWhatsApp(servico, mensagem) {
  const numero = telefoneWhatsApp(servico.cliente_telefone);
  if (!numero) return "";
  return `https://wa.me/${numero}` + (mensagem ? `?text=${encodeURIComponent(mensagem)}` : "");
}

// Botões de mensagem pronta dentro de um container (some se não houver telefone).
function montarBotoesWhatsApp(container, servico) {
  container.innerHTML = "";
  if (!telefoneWhatsApp(servico.cliente_telefone)) {
    container.classList.add("escondido");
    return;
  }
  container.classList.remove("escondido");
  const titulo = document.createElement("span");
  titulo.className = "whatsapp-titulo";
  titulo.textContent = "WhatsApp — mensagem pronta";
  container.appendChild(titulo);
  const linha = document.createElement("div");
  linha.className = "whatsapp-botoes";
  mensagensWhatsApp(servico).forEach(({ rotulo, texto }) => {
    const a = document.createElement("a");
    a.className = "botao botao-whatsapp";
    a.href = linkWhatsApp(servico, texto);
    a.target = "_blank";
    a.rel = "noopener";
    a.innerHTML = iconeSvg("mensagem", "icone icone-pequeno") + "<span>" + escaparHtml(rotulo) + "</span>";
    linha.appendChild(a);
  });
  container.appendChild(linha);
}

// --- Ícones de linha (SVG) no lugar de emojis ---
const ICONES_SVG = {
  inicio: '<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V21h14V9.5"/><path d="M9.5 21v-6h5v6"/>',
  cadastro: '<rect x="6"y="4"width="12"height="17"rx="2"/><path d="M9.5 4h5v3h-5z"/><path d="M9.5 12h5M9.5 16h3.5"/>',
  agenda: '<rect x="3"y="5"width="18"height="16"rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>',
  busca: '<circle cx="11"cy="11"r="7"/><path d="m20 20-3.8-3.8"/>',
  resumo: '<path d="M4 20h17"/><path d="M7 20v-6M12 20V6M17 20v-9"/>',
  estoque: '<path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z"/><path d="M4 7.5l8 4.5 8-4.5M12 12v9"/>',
  usuarios: '<circle cx="12"cy="8"r="4"/><path d="M4.5 21c1.4-3.8 4.2-5.7 7.5-5.7s6.1 1.9 7.5 5.7"/>',
  camera: '<path d="M4 8h3l2-3h6l2 3h3v11H4z"/><circle cx="12"cy="13"r="3.5"/>',
  caixa: '<path d="M3 13l3-8h12l3 8v6H3z"/><path d="M3 13h6l1.8 2.8h2.4L15 13h6"/>',
  pin: '<path d="M12 21s-7-6.1-7-11a7 7 0 1 1 14 0c0 4.9-7 11-7 11z"/><circle cx="12"cy="10"r="2.6"/>',
  navegacao: '<path d="M21 3 10.5 13.5"/><path d="M21 3l-6.8 18-3.7-7.5L3 9.8z"/>',
  relogio: '<circle cx="12"cy="12"r="9"/><path d="M12 7v5l3.5 2"/>',
  mais: '<circle cx="5" cy="12" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="19" cy="12" r="1.6"/>',
  sair: '<path d="M9 21H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h3"/><path d="m16 17 5-5-5-5M21 12H9"/>',
  alerta: '<path d="M12 3 2.5 20h19z"/><path d="M12 10v4M12 17.5h.01"/>',
  chevron: '<path d="m9 6 6 6-6 6"/>',
  mensagem: '<path d="M21 12a8 8 0 0 1-8 8H4l2.3-2.9A8 8 0 1 1 21 12z"/>',
  "arquivo-mais": '<path d="M7 3h7l4 4v14H7z"/><path d="M14 3v4h4M12 11v6M9 14h6"/>',
  upload: '<path d="M12 16V5M7 9l5-5 5 5"/><path d="M4 20h16"/>',
  empresa: '<path d="M5 21V5a1 1 0 0 1 1-1h8a1 1 0 0 1 1 1v16"/><path d="M15 10h3a1 1 0 0 1 1 1v10"/><path d="M3 21h18M8.5 8h3M8.5 12h3M8.5 16h3"/>',
};
function iconeSvg(nome, classe = "icone") {
  return `<svg class="${classe}"viewBox="0 0 24 24"fill="none"stroke="currentColor" ` +
    `stroke-width="1.8"stroke-linecap="round"stroke-linejoin="round"aria-hidden="true">` +
    `${ICONES_SVG[nome] || ""}</svg>`;
}

// Plaquinha estilo Mercosul (faixa azul "BR" + placa em mono), igual à prévia.
function placaHtml(placa, grande = false) {
  if (!placa) return "";
  return `<span class="placa${grande ? " placa-grande" : ""}"><span class="placa-faixa">BR</span>` +
    `<span class="placa-numero">${escaparHtml(placa)}</span></span>`;
}

// --- Folha "Mais" da navegação inferior ---
function abrirFolhaMais() {
  document.getElementById("folha-mais").classList.remove("escondido");
  document.getElementById("folha-mais-fundo").classList.remove("escondido");
}
function fecharFolhaMais() {
  document.getElementById("folha-mais").classList.add("escondido");
  document.getElementById("folha-mais-fundo").classList.add("escondido");
}

// --- Teclado do celular não pode cobrir o campo digitado ---
// A janela (modal) acompanha a área visível acima do teclado e o campo
// focado rola para dentro dela. Vale para todas as janelas do app.
(function ajustarJanelasAoTeclado() {
  function atualizarAreaVisivel() {
    const vv = window.visualViewport;
    if (!vv) return;
    document.documentElement.style.setProperty("--altura-visivel", `${vv.height}px`);
    document.documentElement.style.setProperty("--topo-visivel", `${vv.offsetTop}px`);
  }
  if (window.visualViewport) {
    window.visualViewport.addEventListener("resize", atualizarAreaVisivel);
    window.visualViewport.addEventListener("scroll", atualizarAreaVisivel);
    atualizarAreaVisivel();
  }
  document.addEventListener("focusin", (evento) => {
    const campo = evento.target;
    if (!campo.closest || !campo.closest(".modal")) return;
    // Espera o teclado abrir para rolar o campo para a parte visível.
    setTimeout(() => campo.scrollIntoView({ block: "center", behavior: "smooth" }), 350);
  });
})();
