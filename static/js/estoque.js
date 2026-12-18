let equipamentosCache = [];
let equipamentoEditandoId = null;
let adicionadosNaSequencia = 0;
let filtroEstoqueAtual = "Todos";

function empresaSelecionada() {
  return document.getElementById("filtro-empresa-estoque").value;
}

async function carregarEstoque() {
  const empresa = empresaSelecionada();
  const semEmpresa = document.getElementById("sem-empresa");
  const area = document.getElementById("area-estoque");

  if (!empresa) {
    semEmpresa.classList.remove("escondido");
    area.classList.add("escondido");
    return;
  }
  semEmpresa.classList.add("escondido");
  area.classList.remove("escondido");

  filtroEstoqueAtual = "Todos";
  document.querySelectorAll(".subaba-item").forEach((btn) => {
    btn.classList.toggle("ativo", btn.dataset.filtro === "Todos");
  });

  equipamentosCache = await apiGet(`/api/estoque/${encodeURIComponent(empresa)}`);
  atualizarContadoresEstoque();
  desenharListaEquipamentos();
}

function mudarFiltroEstoque(filtro) {
  filtroEstoqueAtual = filtro;
  document.querySelectorAll(".subaba-item").forEach((btn) => {
    btn.classList.toggle("ativo", btn.dataset.filtro === filtro);
  });
  desenharListaEquipamentos();
}

function atualizarContadoresEstoque() {
  const contagem = { "Disponível": 0, "Com técnico": 0, "Utilizado": 0, "Indisponível": 0 };
  equipamentosCache.forEach((item) => {
    const status = item.status || "Disponível";
    if (contagem[status] !== undefined) contagem[status]++;
  });
  document.getElementById("contador-todos").textContent = equipamentosCache.length;
  document.getElementById("contador-disponivel").textContent = contagem["Disponível"];
  document.getElementById("contador-com-tecnico").textContent = contagem["Com técnico"];
  document.getElementById("contador-utilizado").textContent = contagem["Utilizado"];
  document.getElementById("contador-indisponivel").textContent = contagem["Indisponível"];
}

const CLASSE_CHIP_POR_STATUS = {
  "Disponível": "finalizada", "Com técnico": "agendado", "Utilizado": "em-andamento", "Indisponível": "cancelado",
};

function desenharListaEquipamentos() {
  const lista = document.getElementById("lista-equipamentos");
  lista.innerHTML = "";

  const itensFiltrados = filtroEstoqueAtual === "Todos"
    ? equipamentosCache
    : equipamentosCache.filter((item) => (item.status || "Disponível") === filtroEstoqueAtual);

  if (itensFiltrados.length === 0) {
    const mensagem = equipamentosCache.length === 0
      ? "Nenhum equipamento cadastrado para essa empresa ainda."
      : `Nenhum equipamento "${filtroEstoqueAtual}"no momento.`;
    lista.innerHTML = `<p class="vazio-lista">${mensagem}</p>`;
    return;
  }

  itensFiltrados.forEach((item) => {
    const status = item.status || "Disponível";

    let infoOS = "";
    if (item.os_vinculada) {
      const os = item.os_vinculada;
      infoOS = `<span class="item-equipamento-obs">
        Última OS: ${escaparHtml(os.data)}${os.periodo ? " · " + escaparHtml(os.periodo) : ""} · ${escaparHtml(os.tipo_servico)}
        ${os.tecnico ? " · " + escaparHtml(os.tecnico) : ""} · ${escaparHtml(os.status)}
      </span>`;
    }

    const div = document.createElement("div");
    div.className = "item-equipamento";
    div.style.flexDirection = "column";
    div.style.alignItems = "stretch";
    div.style.gap = "8px";

    const linhaTopo = document.createElement("div");
    linhaTopo.style.display = "flex";
    linhaTopo.style.justifyContent = "space-between";
    linhaTopo.style.alignItems = "center";
    linhaTopo.style.cursor = "pointer";
    linhaTopo.onclick = () => abrirEditarEquipamento(item.id);
    linhaTopo.innerHTML = `
      <div class="item-equipamento-info">
        <span class="item-equipamento-nome">${escaparHtml(item.codigo)}</span>
        <span class="item-equipamento-obs">${item.modelo ? `Modelo: ${escaparHtml(item.modelo)}` : "Modelo não informado"}</span>
        ${item.tecnico ? `<span class="item-equipamento-tecnico"> Com ${escaparHtml(item.tecnico)}${item.retirado_em ? `desde ${escaparHtml(item.retirado_em)}` : ""}</span>` : ""}
        ${infoOS}
      </div>
      <span class="chip-status ${CLASSE_CHIP_POR_STATUS[status] || "agendado"}">${status}</span>
    `;
    div.appendChild(linhaTopo);

    const botoesStatus = document.createElement("div");
    botoesStatus.className = "botoes-status";
    ["Disponível", "Utilizado", "Indisponível"].forEach((opcao) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "botao-status-opcao" + (opcao === status ? " ativo" : "");
      btn.textContent = opcao;
      btn.onclick = () => mudarStatusEquipamento(item.id, opcao);
      botoesStatus.appendChild(btn);
    });
    div.appendChild(botoesStatus);

    lista.appendChild(div);
  });
}

async function mudarStatusEquipamento(id, novoStatus) {
  const resultado = await apiEnviar(`/api/estoque/${id}/status`, "PATCH", { status: novoStatus });
  if (!resultado.ok) {
    mostrarToast(resultado.dados.erro || "Erro ao mudar status.", "erro");
    return;
  }
  mostrarToast(`Status alterado para "${novoStatus}"`);
  const idx = equipamentosCache.findIndex((e) => e.id === id);
  // O servidor limpa o técnico quando o equipamento volta ao estoque.
  if (idx >= 0) Object.assign(equipamentosCache[idx], resultado.dados.item);
  atualizarContadoresEstoque();
  desenharListaEquipamentos();
}

function atualizarSequenciaEquipamentos() {
  const aviso = document.getElementById("sequencia-equipamentos");
  if (adicionadosNaSequencia > 0) {
    aviso.textContent = adicionadosNaSequencia === 1
      ? "1 equipamento adicionado nesta sequência"
      : `${adicionadosNaSequencia} equipamentos adicionados nesta sequência`;
    aviso.classList.remove("escondido");
  } else {
    aviso.textContent = "";
    aviso.classList.add("escondido");
  }
}

function abrirNovoEquipamento() {
  equipamentoEditandoId = null;
  adicionadosNaSequencia = 0;
  atualizarSequenciaEquipamentos();
  document.getElementById("modal-equipamento-titulo").textContent = "Novo equipamento";
  document.getElementById("eq-modelo").value = "";
  document.getElementById("eq-codigo").value = "";
  document.getElementById("btn-salvar-equipamento").textContent = "Salvar e adicionar outro";
  document.getElementById("btn-fechar-equipamento").textContent = "Concluir";
  document.getElementById("btn-excluir-equipamento").classList.add("escondido");
  document.getElementById("modal-equipamento").classList.remove("escondido");
  document.getElementById("eq-modelo").focus();
}

function abrirEditarEquipamento(id) {
  const item = equipamentosCache.find((e) => e.id === id);
  if (!item) return;
  equipamentoEditandoId = id;
  adicionadosNaSequencia = 0;
  atualizarSequenciaEquipamentos();
  document.getElementById("modal-equipamento-titulo").textContent = "Editar equipamento";
  document.getElementById("btn-salvar-equipamento").textContent = "Salvar";
  document.getElementById("btn-fechar-equipamento").textContent = "Cancelar";
  document.getElementById("eq-modelo").value = item.modelo || "";
  document.getElementById("eq-codigo").value = item.codigo || "";
  document.getElementById("btn-excluir-equipamento").classList.remove("escondido");
  document.getElementById("modal-equipamento").classList.remove("escondido");
}

function fecharModalEquipamento() {
  document.getElementById("modal-equipamento").classList.add("escondido");
}

async function salvarEquipamento() {
  const modelo = document.getElementById("eq-modelo").value.trim();
  const codigo = document.getElementById("eq-codigo").value.trim();

  if (!codigo) {
    mostrarToast("Informe o ID do equipamento.", "erro");
    return;
  }

  let resultado;
  if (equipamentoEditandoId) {
    resultado = await apiEnviar(`/api/estoque/${equipamentoEditandoId}`, "PUT", { modelo, codigo });
  } else {
    resultado = await apiEnviar("/api/estoque", "POST", { empresa: empresaSelecionada(), modelo, codigo });
  }

  if (!resultado.ok) {
    mostrarToast(resultado.dados.erro || "Erro ao salvar.", "erro");
    return;
  }

  if (equipamentoEditandoId) {
    mostrarToast("Equipamento atualizado!");
    fecharModalEquipamento();
    await carregarEstoque();
    return;
  }

  // Cadastro em sequência: mantém a janela aberta, o modelo preenchido e o
  // cursor no ID, para adicionar vários equipamentos sem rolar a página.
  if (resultado.dados.item) equipamentosCache.push(resultado.dados.item);
  atualizarContadoresEstoque();
  desenharListaEquipamentos();
  adicionadosNaSequencia += 1;
  atualizarSequenciaEquipamentos();
  const campoCodigo = document.getElementById("eq-codigo");
  campoCodigo.value = "";
  mostrarToast("Equipamento adicionado! Pode digitar o próximo.");
  campoCodigo.focus();
}

async function excluirEquipamentoAtual() {
  if (!equipamentoEditandoId) return;
  if (!confirm("Excluir este equipamento do estoque?")) return;

  const resultado = await apiEnviar(`/api/estoque/${equipamentoEditandoId}`, "DELETE", {});
  if (!resultado.ok) {
    mostrarToast("Erro ao excluir.", "erro");
    return;
  }
  mostrarToast("Equipamento excluído.");
  fecharModalEquipamento();
  equipamentosCache = equipamentosCache.filter((e) => e.id !== equipamentoEditandoId);
  atualizarContadoresEstoque();
  desenharListaEquipamentos();
}

document.getElementById("eq-codigo").addEventListener("keydown", (evento) => {
  if (evento.key === "Enter") {
    evento.preventDefault();
    salvarEquipamento();
  }
});

// --- Importação de equipamentos por XML ---
let importacaoXmlPendente = null;

function escolherXmlEquipamentos() {
  if (!empresaSelecionada()) {
    mostrarToast("Selecione a empresa antes de importar.", "erro");
    return;
  }
  document.getElementById("arquivo-xml-equipamentos").click();
}

document.getElementById("arquivo-xml-equipamentos").addEventListener("change", async (evento) => {
  const arquivo = evento.target.files[0];
  evento.target.value = "";
  if (!arquivo) return;

  const formData = new FormData();
  formData.append("empresa", empresaSelecionada());
  formData.append("arquivo", arquivo);
  try {
    const resp = await fetch("/api/estoque/importar-xml/analisar", { method: "POST", body: formData });
    const dados = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      mostrarToast(dados.erro || "Não consegui ler esse XML.", "erro");
      return;
    }
    importacaoXmlPendente = dados;
    document.getElementById("importar-xml-arquivo").textContent = `${arquivo.name} · ${dados.empresa}`;
    document.getElementById("importar-xml-total").textContent = dados.total;
    document.getElementById("importar-xml-novos").textContent = dados.novos.length;
    document.getElementById("importar-xml-existentes").textContent = dados.ja_existem.length + dados.repetidos;
    const primeiros = dados.novos.slice(0, 5).map((item) =>
      `<div><strong>${escaparHtml(item.codigo)}</strong>${item.modelo ? " · " + escaparHtml(item.modelo) : ""}</div>`).join("");
    const ignorados = dados.ja_existem.length + dados.repetidos;
    document.getElementById("importar-xml-lista").innerHTML =
      (primeiros ? `Primeiros códigos novos:${primeiros}` : "Nenhum equipamento novo nesse arquivo.") +
      (ignorados ? `<div>${ignorados === 1 ? "1 código que já existe ou está repetido será ignorado." : `${ignorados} códigos que já existem ou estão repetidos serão ignorados.`}</div>` : "");
    const botao = document.getElementById("btn-confirmar-importacao-xml");
    botao.textContent = dados.novos.length === 1
      ? "Importar 1 equipamento"
      : `Importar ${dados.novos.length} equipamentos`;
    botao.disabled = dados.novos.length === 0;
    document.getElementById("modal-importar-xml").classList.remove("escondido");
  } catch (e) {
    mostrarToast("Erro ao enviar o arquivo. Confira sua internet.", "erro");
  }
});

function fecharModalImportarXml() {
  importacaoXmlPendente = null;
  document.getElementById("modal-importar-xml").classList.add("escondido");
}

async function confirmarImportacaoXml() {
  if (!importacaoXmlPendente || !importacaoXmlPendente.novos.length) return;
  const resultado = await apiEnviar("/api/estoque/importar-xml", "POST", {
    empresa: importacaoXmlPendente.empresa,
    itens: importacaoXmlPendente.novos,
  });
  if (!resultado.ok) {
    mostrarToast(resultado.dados.erro || "Erro ao importar.", "erro");
    return;
  }
  const importados = resultado.dados.importados;
  fecharModalImportarXml();
  mostrarToast(importados === 1 ? "1 equipamento importado!" : `${importados} equipamentos importados!`);
  await carregarEstoque();
}
