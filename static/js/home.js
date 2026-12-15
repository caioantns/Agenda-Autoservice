const { useState, useEffect } = React;
const h = React.createElement;

const CARDS_BASE = [
  {
    id: "cadastro", titulo: "Cadastro", desc: "Registrar um novo serviço",
    icone: "cadastro", href: "/cadastro",
  },
  {
    id: "os_novas", titulo: "OS novas", desc: "Conferir OS recebidas e mandar para a agenda",
    icone: "caixa", href: "/os-novas", somenteAdmin: true,
  },
  {
    id: "agenda", titulo: "Agenda", desc: "Ver o calendário e os clientes do dia",
    icone: "agenda", href: "/agenda",
  },
  {
    id: "estoque", titulo: "Estoque", desc: "Equipamentos disponíveis, utilizados e indisponíveis",
    icone: "estoque", href: "/estoque", somenteAdmin: true,
  },
  {
    id: "resumo", titulo: "Resumo", desc: "Faturamento e serviços feitos por técnico",
    icone: "resumo", href: "/resumo",
  },
  {
    id: "usuarios", titulo: "Usuários", desc: "Gerenciar contas de acesso da equipe",
    icone: "usuarios", href: "/usuarios", somenteAdmin: true,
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
    h("span", { className: "stat-chip-icone", dangerouslySetInnerHTML: { __html: iconeSvg(icone) } }),
    h("div", { className: "stat-chip-texto" },
      h("span", { className: "stat-chip-valor" }, carregando ? "…" : valor),
      h("span", { className: "stat-chip-label" }, label),
    ),
  );
}

function CardAcesso({ card, indice, contador }) {
  const estilo = { transitionDelay: `${indice * 70}ms` };
  return h("a", { href: card.href, className: "card-acesso", style: estilo },
    h("div", { className: "card-acesso-icone", dangerouslySetInnerHTML: { __html: iconeSvg(card.icone) } }),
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
    h("label", { htmlFor: "busca-rapida-campo" }, "Buscar por placa, cliente, OS ou equipamento"),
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

// Serviços de hoje em lista compacta, só para o perfil técnico: como os
// serviços são por período (sem horário fixo), não há um "próximo"certo
// para destacar — o técnico escolhe a ordem na rua. Para o admin (quem
// organiza no escritório), a lista não aparece no Início.
function ListaHoje({ lista }) {
  const servicos = lista || [];
  return h("div", { className: "cartao lista-hoje" },
    h("h3", null, `Serviços de hoje${servicos.length ? ` (${servicos.length})` : ""}`),
    servicos.length === 0
      ? h("p", { className: "linha-hoje-sub" }, "Nenhum serviço para hoje.")
      : servicos.map((s) => h("a", { key: s.id, className: "linha-hoje", href: linkAgenda(s) },
          h("span", { className: "linha-hoje-info" },
            h("span", { className: "linha-hoje-titulo" }, `${s.periodo || "—"} · ${s.tipo_servico}`),
            h("span", { className: "linha-hoje-sub" },
              [s.cliente_nome, s.veiculo].filter(Boolean).join(" · "),
              s.placa ? h("span", { className: "placa" }, s.placa) : null),
            h("span", { className: "linha-hoje-sub" },
              [s.empresa, resumoEndereco(s.endereco)].filter(Boolean).join(" · ")),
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
      h("span", { className: "home-saudacao" }, `${saudacao()}${window.APP_NOME ? ", " + window.APP_NOME : ""}!`),
      h("span", { className: "home-data" }, formatarDataExtenso()),
    ),
    h("div", { className: "home-stats" },
      h(StatChip, { icone: "agenda", valor: carregando ? "" : stats.servicos_hoje, label: "Serviços hoje", carregando }),
      h(StatChip, { icone: "relogio", valor: carregando ? "" : stats.proximos_7_dias, label: "Próximos 7 dias", carregando }),
      window.APP_ROLE === "admin" && h(StatChip, { icone: "empresa", valor: carregando ? "" : stats.total_empresas, label: "Empresas", carregando }),
      window.APP_ROLE === "admin" && h(StatChip, { icone: "estoque", valor: carregando ? "" : stats.equipamentos_fora_do_estoque, label: "Fora do estoque", carregando }),
    ),
    h(BuscaRapida),
    !carregando && window.APP_ROLE !== "admin" && h(ListaHoje, { lista: stats.lista_hoje }),
    h("div", { className: `home-cards ${montado ? "home-cards-visivel" : ""}` },
      CARDS.map((card, i) => h(CardAcesso, {
        key: card.id, card, indice: i,
        contador: card.id === "os_novas" && stats ? stats.os_novas : 0,
      })),
    ),
  );
}

ReactDOM.createRoot(document.getElementById("home-root")).render(h(HomeApp));
