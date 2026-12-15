const { useState, useEffect } = React;
const h = React.createElement;

const CARDS_BASE = [
  {
    id: "cadastro", titulo: "Cadastro", desc: "Registrar um novo serviço",
    icone: "📝", href: "/cadastro", cor: "#2F5496",
  },
  {
    id: "os_novas", titulo: "OS novas", desc: "Conferir OS recebidas e mandar para a agenda",
    icone: "📥", href: "/os-novas", cor: "#C0392B", somenteAdmin: true,
  },
  {
    id: "agenda", titulo: "Agenda", desc: "Ver o calendário e os clientes do dia",
    icone: "📅", href: "/agenda", cor: "#1F8A70",
  },
  {
    id: "estoque", titulo: "Estoque", desc: "Equipamentos disponíveis, utilizados e indisponíveis",
    icone: "📦", href: "/estoque", cor: "#B9770E", somenteAdmin: true,
  },
  {
    id: "resumo", titulo: "Resumo", desc: "Faturamento e serviços feitos por técnico",
    icone: "📊", href: "/resumo", cor: "#7D3C98",
  },
  {
    id: "usuarios", titulo: "Usuários", desc: "Gerenciar contas de acesso da equipe",
    icone: "👤", href: "/usuarios", cor: "#566573", somenteAdmin: true,
  },
];

const CARDS = CARDS_BASE.filter((c) => !c.somenteAdmin || window.APP_ROLE === "admin");

function saudacao() {
  const hora = new Date().getHours();
  if (hora < 12) return "Bom dia";
  if (hora < 18) return "Boa tarde";
  return "Boa noite";
}

function formatarDataExtenso() {
  const dias = ["domingo", "segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado"];
  const meses = [
    "janeiro", "fevereiro", "março", "abril", "maio", "junho",
    "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
  ];
  const hoje = new Date();
  return `${dias[hoje.getDay()]}, ${hoje.getDate()} de ${meses[hoje.getMonth()]}`;
}

function StatChip({ icone, valor, label, carregando }) {
  return h("div", { className: "stat-chip" },
    h("span", { className: "stat-chip-icone" }, icone),
    h("div", { className: "stat-chip-texto" },
      h("span", { className: "stat-chip-valor" }, carregando ? "…" : valor),
      h("span", { className: "stat-chip-label" }, label),
    ),
  );
}

function CardAcesso({ card, indice, contador }) {
  const estilo = { transitionDelay: `${indice * 70}ms`, "--cor-card": card.cor };
  return h("a", { href: card.href, className: "card-acesso", style: estilo },
    h("div", { className: "card-acesso-icone" }, card.icone),
    h("div", { className: "card-acesso-textos" },
      h("span", { className: "card-acesso-titulo" }, card.titulo,
        contador ? h("span", { className: "card-acesso-badge" }, contador) : null),
      h("span", { className: "card-acesso-desc" }, card.desc),
    ),
    h("span", { className: "card-acesso-seta" }, "→"),
  );
}

function linkAgenda(s) {
  return `/agenda?data=${encodeURIComponent((s.data || "").replaceAll("/", "-"))}&servico=${s.id}`;
}

function BuscaRapida() {
  const [termo, setTermo] = useState("");
  return h("form", {
    className: "cartao busca-rapida",
    onSubmit: (e) => {
      e.preventDefault();
      if (termo.trim()) window.location.href = `/busca?q=${encodeURIComponent(termo.trim())}`;
    },
  },
    h("label", { htmlFor: "busca-rapida-campo" }, "🔎 Buscar por placa, cliente, OS ou equipamento"),
    h("div", { className: "linha-busca" },
      h("input", {
        id: "busca-rapida-campo", type: "search", value: termo,
        placeholder: "Ex.: ABC1D23 ou nome do cliente", autoComplete: "off",
        onChange: (e) => setTermo(e.target.value),
      }),
      h("button", { type: "submit", className: "botao botao-primario" }, "Buscar"),
    ),
  );
}

function ProximoServico({ servico, recarregar }) {
  if (!servico) {
    return h("div", { className: "cartao proximo-servico vazio" },
      h("span", { className: "proximo-rotulo" }, "⏭ Próximo serviço"),
      h("p", null, "Nenhum serviço aberto na agenda. 🎉"),
    );
  }
  const hojeBR = new Date().toLocaleDateString("pt-BR");
  const quando = servico.data === hojeBR ? "hoje" : servico.data;
  const mudarStatus = async (novoStatus) => {
    const resultado = await apiEnviar(`/api/servicos/${servico.id}/status`, "PATCH", { status: novoStatus });
    if (!resultado.ok) {
      mostrarToast(resultado.dados.erro || "Não consegui mudar o status. Abra na agenda para conferir.", "erro");
      return;
    }
    mostrarToast(`Status: ${novoStatus} ✓`);
    recarregar();
  };
  return h("div", { className: "cartao proximo-servico" },
    h("div", { className: "resultado-busca-topo" },
      h("span", { className: "proximo-rotulo" }, `⏭ Próximo serviço · ${quando} · ${servico.periodo || "—"}`),
      h("span", { className: `chip-status ${STATUS_CLASSES[servico.status] || ""}` }, servico.status),
    ),
    h("p", { className: "proximo-titulo" }, servico.cliente_nome || servico.tipo_servico),
    h("p", { className: "resultado-busca-linha" },
      [servico.tipo_servico, servico.placa, servico.veiculo].filter(Boolean).join(" · ")),
    h("p", { className: "resultado-busca-linha" },
      [servico.empresa, servico.tecnico || "sem técnico"].filter(Boolean).join(" · ")),
    servico.endereco && h("p", { className: "resultado-busca-linha" }, `📍 ${servico.endereco}`),
    telefoneWhatsApp(servico.cliente_telefone) && h("div", { className: "whatsapp-mensagens" },
      h("span", { className: "whatsapp-titulo" }, "💬 WhatsApp com mensagem pronta:"),
      h("div", { className: "whatsapp-botoes" },
        mensagensWhatsApp(servico).map(({ rotulo, texto }) =>
          h("a", {
            key: rotulo, className: "botao botao-whatsapp", target: "_blank", rel: "noopener",
            href: linkWhatsApp(servico, texto),
          }, rotulo)),
      ),
    ),
    h("div", { className: "acoes-detalhe resultado-busca-acoes" },
      servico.endereco && h("a", {
        className: "botao", target: "_blank", rel: "noopener", href: linkMapa(servico.endereco),
      }, "🗺️ Maps"),
      servico.endereco && h("a", {
        className: "botao", target: "_blank", rel: "noopener", href: linkWaze(servico.endereco),
      }, "🚗 Waze"),
      servico.status === "Agendado" && h("button", {
        type: "button", className: "botao", onClick: () => mudarStatus("Em andamento"),
      }, "▶ Em andamento"),
      h("button", {
        type: "button", className: "botao botao-primario", onClick: () => mudarStatus("Feito"),
      }, "✓ Feito"),
      h("a", { className: "botao", href: linkAgenda(servico) }, "📅 Abrir"),
    ),
  );
}

function ListaHoje({ lista, proximoId }) {
  const demais = (lista || []).filter((s) => s.id !== proximoId);
  if (!demais.length) return null;
  return h("div", { className: "cartao lista-hoje" },
    h("h3", null, "🗓 Demais serviços de hoje"),
    demais.map((s) => h("a", { key: s.id, className: "linha-hoje", href: linkAgenda(s) },
      h("span", { className: "linha-hoje-info" },
        h("span", { className: "linha-hoje-titulo" }, `${s.periodo || "—"} · ${s.tipo_servico}`),
        h("span", { className: "linha-hoje-sub" },
          [s.cliente_nome, s.placa, s.veiculo].filter(Boolean).join(" · ") ||
          [s.empresa, resumoEndereco(s.endereco)].filter(Boolean).join(" · ")),
        h("span", { className: "linha-hoje-sub" },
          [s.empresa, resumoEndereco(s.endereco), s.tecnico || "sem técnico"].filter(Boolean).join(" · ")),
      ),
      h("span", { className: `chip-status ${STATUS_CLASSES[s.status] || ""}` }, s.status),
    )),
  );
}

function HomeApp() {
  const [stats, setStats] = useState(null);
  const [montado, setMontado] = useState(false);

  const recarregar = () => {
    fetch("/api/home/stats")
      .then((r) => r.json())
      .then(setStats)
      .catch(() => setStats({}));
  };

  useEffect(() => {
    recarregar();
    // Pequeno atraso para disparar a animação de entrada dos cards.
    const t = setTimeout(() => setMontado(true), 30);
    return () => clearTimeout(t);
  }, []);

  const carregando = !stats;

  return h("div", { className: "home-wrap" },
    h("div", { className: "home-hero" },
      h("span", { className: "home-saudacao" }, `${saudacao()}${window.APP_NOME ? ", " + window.APP_NOME : ""}! 👋`),
      h("span", { className: "home-data" }, formatarDataExtenso()),
    ),
    h("div", { className: "home-stats" },
      h(StatChip, { icone: "🗓", valor: carregando ? "" : stats.servicos_hoje, label: "Serviços hoje", carregando }),
      h(StatChip, { icone: "⏭", valor: carregando ? "" : stats.proximos_7_dias, label: "Próximos 7 dias", carregando }),
      window.APP_ROLE === "admin" && h(StatChip, { icone: "🏢", valor: carregando ? "" : stats.total_empresas, label: "Empresas", carregando }),
      window.APP_ROLE === "admin" && h(StatChip, { icone: "📦", valor: carregando ? "" : stats.equipamentos_fora_do_estoque, label: "Fora do estoque", carregando }),
    ),
    h(BuscaRapida),
    !carregando && h(ProximoServico, { servico: stats.proximo_servico, recarregar }),
    !carregando && h(ListaHoje, {
      lista: stats.lista_hoje,
      proximoId: stats.proximo_servico ? stats.proximo_servico.id : null,
    }),
    h("div", { className: `home-cards ${montado ? "home-cards-visivel" : ""}` },
      CARDS.map((card, i) => h(CardAcesso, {
        key: card.id, card, indice: i,
        contador: card.id === "os_novas" && stats ? stats.os_novas : 0,
      })),
    ),
  );
}

ReactDOM.createRoot(document.getElementById("home-root")).render(h(HomeApp));
