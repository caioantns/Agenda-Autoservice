const { useState, useEffect } = React;
const h = React.createElement;

const EH_ADMIN = window.APP_ROLE === "admin";
const PERIODOS = ["Manhã", "Integral", "Tarde"];

// Atalhos do Início, no mesmo padrão da prévia aprovada.
const ATALHOS_TECNICO = [
  { id: "agenda", titulo: "Agenda", desc: "Calendário e serviços do dia", icone: "agenda", href: "/agenda" },
  { id: "cadastro", titulo: "Cadastro", desc: "Registrar um novo serviço", icone: "arquivo-mais", href: "/cadastro" },
  { id: "meu_estoque", titulo: "Meu estoque", desc: "Equipamentos que estão com você", icone: "estoque", href: "/meu-estoque" },
  { id: "resumo", titulo: "Resumo", desc: "Seus serviços finalizados e valores", icone: "resumo", href: "/resumo" },
];
const ATALHOS_ADMIN = [
  { id: "os_novas", titulo: "OS novas", desc: "Conferir OS recebidas e mandar para a agenda", icone: "caixa", href: "/os-novas" },
  { id: "cadastro", titulo: "Cadastro", desc: "Registrar um novo serviço", icone: "arquivo-mais", href: "/cadastro" },
  { id: "agenda", titulo: "Agenda", desc: "Calendário e serviços do dia", icone: "agenda", href: "/agenda" },
  { id: "estoque", titulo: "Estoque", desc: "Equipamentos disponíveis, utilizados e indisponíveis", icone: "estoque", href: "/estoque" },
  { id: "resumo", titulo: "Resumo", desc: "Faturamento e serviços finalizados por técnico", icone: "resumo", href: "/resumo" },
  { id: "usuarios", titulo: "Usuários", desc: "Gerenciar contas de acesso da equipe", icone: "usuarios", href: "/usuarios" },
];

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
  const texto = `${dias[hoje.getDay()]}, ${hoje.getDate()} de ${meses[hoje.getMonth()]}`;
  return texto.charAt(0).toUpperCase() + texto.slice(1);
}

function primeiroNome(nome) {
  return (nome || "").trim().split(/\s+/)[0] || "";
}

function linkAgenda(s) {
  return `/agenda?data=${encodeURIComponent((s.data || "").replaceAll("/", "-"))}&servico=${s.id}`;
}

function Placa({ placa }) {
  if (!placa) return null;
  return h("span", { className: "placa" },
    h("span", { className: "placa-faixa" }, "BR"),
    h("span", { className: "placa-numero" }, placa),
  );
}

// Linha de serviço padrão (Início, Agenda e Busca usam o mesmo desenho).
function LinhaServico({ s, href }) {
  const linha2 = [s.veiculo, s.empresa].filter(Boolean).join(" · ");
  const linha3 = resumoEndereco(s.endereco);
  return h("a", { className: "linha-servico", href },
    h("span", { className: "linha-servico-info" },
      h("span", { className: "linha-servico-titulo" },
        h("span", { className: "linha-servico-tipo" }, s.tipo_servico),
        s.cliente_nome ? ` · ${s.cliente_nome}` : ""),
      linha2 ? h("span", { className: "linha-servico-sub" }, linha2) : null,
      linha3 ? h("span", { className: "linha-servico-sub" }, linha3) : null,
    ),
    h("span", { className: "linha-servico-lado" },
      h(Placa, { placa: s.placa }),
      h("span", { className: `chip-status ${STATUS_CLASSES[s.status] || ""}` }, s.status),
    ),
  );
}

function CabecalhoPeriodo({ periodo, quantidade }) {
  return h("div", { className: "cabecalho-periodo" },
    h("span", null, periodo),
    h("span", { className: "cabecalho-periodo-contagem" },
      quantidade === 1 ? "1 serviço" : `${quantidade} serviços`),
    h("span", { className: "cabecalho-periodo-linha" }),
  );
}

// Serviços de hoje agrupados por período, só para o técnico: sem horário
// fixo não há um "próximo" para destacar. Admin não vê esta lista.
function ServicosHoje({ lista }) {
  const servicos = (lista || []).filter((s) => s.status !== "Cancelado");
  const grupos = PERIODOS
    .map((periodo) => ({ periodo, itens: servicos.filter((s) => s.periodo === periodo) }))
    .filter((g) => g.itens.length);
  const semPeriodo = servicos.filter((s) => !PERIODOS.includes(s.periodo));
  if (semPeriodo.length) grupos.push({ periodo: "Sem período", itens: semPeriodo });

  return h("section", null,
    h("div", { className: "secao-cabecalho" },
      h("h3", { className: "secao-titulo" }, "Serviços de hoje"),
      h("span", { className: "secao-nota" }, "toque para abrir na agenda"),
    ),
    servicos.length === 0
      ? h("div", { className: "painel vazio-painel" }, "Nenhum serviço para hoje.")
      : grupos.map((g) => h("div", { key: g.periodo },
          h(CabecalhoPeriodo, { periodo: g.periodo, quantidade: g.itens.length }),
          h("div", { className: "painel lista-painel" },
            g.itens.map((s) => h(LinhaServico, { key: s.id, s, href: linkAgenda(s) })),
          ),
        )),
  );
}

function BuscaRapida() {
  const [termo, setTermo] = useState("");
  return h("form", {
    className: "caixa-busca",
    onSubmit: (e) => {
      e.preventDefault();
      if (termo.trim()) window.location.href = `/busca?q=${encodeURIComponent(termo.trim())}`;
    },
  },
    h("span", { className: "caixa-busca-icone", dangerouslySetInnerHTML: { __html: iconeSvg("busca") } }),
    h("input", {
      type: "search", value: termo, autoComplete: "off", enterKeyHint: "search",
      placeholder: "Buscar placa, cliente, OS ou equipamento",
      "aria-label": "Buscar placa, cliente, OS ou equipamento",
      onChange: (e) => setTermo(e.target.value),
    }),
  );
}

function Atalhos({ titulo, itens, osNovas }) {
  return h("section", null,
    h("div", { className: "secao-cabecalho" }, h("h3", { className: "secao-titulo" }, titulo)),
    h("div", { className: "painel lista-atalhos" },
      itens.map((item) => h("a", { key: item.id, className: "atalho-linha", href: item.href },
        h("span", { className: "atalho-icone", dangerouslySetInnerHTML: { __html: iconeSvg(item.icone) } }),
        h("span", { className: "atalho-textos" },
          h("span", { className: "atalho-titulo" }, item.titulo,
            item.id === "os_novas" && osNovas
              ? h("span", { className: "badge-contagem" }, osNovas) : null),
          h("span", { className: "atalho-desc" }, item.desc),
        ),
        h("span", { className: "atalho-seta", dangerouslySetInnerHTML: { __html: iconeSvg("chevron") } }),
      )),
    ),
  );
}

function NumerosTecnico({ stats }) {
  const lista = (stats.lista_hoje || []).filter((s) => s.status !== "Cancelado");
  const manha = lista.filter((s) => s.periodo === "Manhã").length;
  const tarde = lista.filter((s) => s.periodo === "Tarde").length;
  const integral = lista.filter((s) => s.periodo === "Integral").length;
  const finalizados = lista.filter((s) => s.status === "Finalizada").length;
  const partes = [
    [stats.servicos_hoje ?? lista.length, (stats.servicos_hoje ?? lista.length) === 1 ? "serviço hoje" : "serviços hoje"],
    [manha, "de manhã"],
    ...(integral ? [[integral, "integral"]] : []),
    [tarde, "à tarde"],
    [finalizados, finalizados === 1 ? "finalizada" : "finalizadas"],
  ];
  return h("p", { className: "linha-numeros" },
    partes.map(([valor, rotulo], i) => h("span", { key: i },
      h("strong", null, valor), ` ${rotulo}`)),
  );
}

function PainelAdmin({ stats }) {
  const celulas = [
    [stats.servicos_hoje ?? "—", `serviços hoje${stats.tecnicos_hoje ? `, ${stats.tecnicos_hoje} ${stats.tecnicos_hoje === 1 ? "técnico" : "técnicos"}` : ""}`],
    [stats.proximos_7_dias ?? "—", "próximos 7 dias"],
    [stats.equipamentos_fora_do_estoque ?? "—", "equipamentos fora do estoque"],
  ];
  return h("div", { className: "painel painel-stats" },
    celulas.map(([valor, rotulo], i) => h("div", { key: i, className: "painel-stat" },
      h("span", { className: "painel-stat-valor" }, valor),
      h("span", { className: "painel-stat-rotulo" }, rotulo),
    )),
  );
}

function AlertaOsNovas({ quantidade }) {
  if (!quantidade) return null;
  return h("a", { className: "alerta-os", href: "/os-novas" },
    h("span", { className: "alerta-os-icone", dangerouslySetInnerHTML: { __html: iconeSvg("alerta") } }),
    h("span", { className: "alerta-os-textos" },
      h("span", { className: "alerta-os-titulo" },
        quantidade === 1 ? "1 OS nova aguardando conferência" : `${quantidade} OS novas aguardando conferência`),
      h("span", { className: "alerta-os-sub" }, "Toque para conferir e mandar para a agenda"),
    ),
    h("span", { className: "atalho-seta", dangerouslySetInnerHTML: { __html: iconeSvg("chevron") } }),
  );
}

function HomeApp() {
  const [stats, setStats] = useState(null);

  useEffect(() => {
    fetch("/api/home/stats")
      .then((r) => r.json())
      .then(setStats)
      .catch(() => setStats({}));
  }, []);

  const carregando = !stats;
  const nome = EH_ADMIN ? "" : primeiroNome(window.APP_NOME);

  return h("div", { className: "home-wrap" },
    h("div", null,
      h("h2", { className: "home-saudacao" }, `${saudacao()}${nome ? ", " + nome : ""}`),
      h("p", { className: "home-data" },
        formatarDataExtenso() + (EH_ADMIN ? " · escritório" : "")),
      !carregando && !EH_ADMIN ? h(NumerosTecnico, { stats }) : null,
    ),
    EH_ADMIN && !carregando ? h(AlertaOsNovas, { quantidade: stats.os_novas }) : null,
    EH_ADMIN && !carregando ? h(PainelAdmin, { stats }) : null,
    h(BuscaRapida),
    !EH_ADMIN && !carregando ? h(ServicosHoje, { lista: stats.lista_hoje }) : null,
    h(Atalhos, {
      titulo: EH_ADMIN ? "Organizar o dia" : "Atalhos",
      itens: EH_ADMIN ? ATALHOS_ADMIN : ATALHOS_TECNICO,
      osNovas: stats ? stats.os_novas : 0,
    }),
  );
}

ReactDOM.createRoot(document.getElementById("home-root")).render(h(HomeApp));
