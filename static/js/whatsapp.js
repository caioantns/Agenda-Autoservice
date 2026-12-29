// --- Tela "WhatsApp": conecta o número do bot e define quem pode mandar serviço ---

const el = (id) => document.getElementById(id);
let pedindoCodigo = false;

async function atualizarEstado() {
  let dados = {};
  try {
    dados = await (await fetch("/api/whatsapp/estado")).json();
  } catch (e) { dados = { erro: "Sem conexão." }; }
  const conectado = dados.estado === "open";
  el("wa-estado").textContent = dados.erro || (conectado ? "✅ Conectado e recebendo serviços." : "🔴 Desconectado.");
  el("wa-conectar").classList.toggle("escondido", conectado || !!dados.erro);
  el("wa-desconectar").classList.toggle("escondido", !conectado);
  if (conectado) {
    el("wa-qr").classList.add("escondido");
    el("wa-codigo").textContent = "";
  }
}

async function gerarCodigo(numero) {
  if (pedindoCodigo) return;
  pedindoCodigo = true;
  mostrarToast("Gerando código…");
  const r = await apiEnviar("/api/whatsapp/conectar", "POST", { numero });
  pedindoCodigo = false;
  if (!r.ok) return mostrarToast(r.dados.erro || "Não consegui gerar o código.", "erro");
  if (numero) {
    el("wa-codigo").textContent = r.dados.codigo || "";
    if (!r.dados.codigo) mostrarToast("O código não veio. Use o QR code.", "erro");
    return;
  }
  if (!r.dados.qr) return mostrarToast("O QR ainda não ficou pronto. Toque de novo em alguns segundos.", "erro");
  el("wa-qr").src = r.dados.qr;
  el("wa-qr").classList.remove("escondido");
  el("wa-botao-qr").textContent = "Gerar outro QR code";
}

async function desconectar() {
  if (!confirm("Desconectar o número? O bot para de receber serviços.")) return;
  const r = await apiEnviar("/api/whatsapp/desconectar", "POST", {});
  if (!r.ok) mostrarToast(r.dados.erro || "Erro ao desconectar.", "erro");
  atualizarEstado();
}

function desenharAutorizados(itens) {
  const lista = el("wa-autorizados");
  lista.innerHTML = itens.length ? "" : `<p class="vazio-lista">Ninguém autorizado ainda.</p>`;
  itens.forEach((a) => {
    const div = document.createElement("div");
    div.className = "item-usuario";
    div.innerHTML = `<div class="item-usuario-info"><span class="item-usuario-nome">${escaparHtml(a.nome || "Sem nome")}</span>
      <span class="item-usuario-obs">${escaparHtml(a.numero)}</span></div>`;
    const escolha = document.createElement("select");
    escolha.setAttribute("aria-label", `Técnico de ${a.nome || a.numero}`);
    ["", ...TECNICOS].forEach((t) => escolha.add(new Option(t || "Sem técnico", t, false, t === a.tecnico)));
    escolha.onchange = async () => {
      const r = await apiEnviar(`/api/whatsapp/autorizados/${a.id}`, "PATCH", { tecnico: escolha.value });
      mostrarToast(r.ok ? "Técnico ligado ao contato." : r.dados.erro || "Erro ao salvar.", r.ok ? undefined : "erro");
      carregarAutorizados();
    };
    div.appendChild(escolha);
    const botao = document.createElement("button");
    botao.type = "button";
    botao.className = "botao";
    botao.textContent = "Remover";
    botao.onclick = async () => {
      await apiEnviar(`/api/whatsapp/autorizados/${a.id}`, "DELETE", {});
      carregarAutorizados();
    };
    div.appendChild(botao);
    lista.appendChild(div);
  });
}

async function carregarAutorizados() {
  desenharAutorizados(await apiGet("/api/whatsapp/autorizados"));
}

async function autorizar() {
  const r = await apiEnviar("/api/whatsapp/autorizados", "POST", { nome: el("wa-nome").value, numero: el("wa-novo").value });
  if (!r.ok) return mostrarToast(r.dados.erro || "Erro ao autorizar.", "erro");
  el("wa-nome").value = el("wa-novo").value = "";
  desenharAutorizados(r.dados);
}

atualizarEstado();
carregarAutorizados();
setInterval(atualizarEstado, 5000);
