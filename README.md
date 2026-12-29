# Agenda Autoservice — Versão Web

Mesma ferramenta do app desktop, agora acessível de qualquer lugar, pelo
celular ou computador, com internet — sem depender de rede local.

## O que mudou em relação ao app desktop

- Roda num navegador (celular ou computador), não precisa instalar nada
- **Contas individuais com dois perfis**: Admin (vê e altera tudo) e Técnico
  (só vê e altera os serviços atribuídos ao próprio nome) — gerenciadas na
  aba "Usuários"
- Os dados ficam guardados num banco de dados no servidor (não mais num
  arquivo CSV na sua máquina)
- Abas: Início (busca rápida e, para o técnico, os serviços de hoje em lista
  compacta), Cadastro,
  Agenda (calendário + observações), Busca (placa, cliente, telefone, nº da
  OS ou equipamento), Resumo (faturamento por técnico/mês), Estoque e
  Usuários (essas duas últimas só aparecem para quem tem perfil Admin)
- WhatsApp do cliente com mensagem pronta (confirmar, a caminho, cheguei)
- Trocar o status de um serviço (Agendado → Em andamento → Finalizada →
  Frustrado → Cancelado) direto na rua, pelo celular, em tempo real

## 1. Testar localmente antes de publicar (opcional)

```
pip install -r requirements.txt
python app.py
```

Abra `http://localhost:5000` no navegador. Na primeira vez que o app roda,
ele cria automaticamente uma conta admin inicial:
- **Usuário:** `admin`
- **Senha:** `servico123`

Entre com essa conta e vá na aba **Usuários** para criar as contas de verdade
(pra você, seu pai, sua mãe) e desativar/trocar a senha da conta `admin`
inicial depois. Para trocar o usuário/senha padrão desde o início, defina as
variáveis de ambiente `ADMIN_USUARIO` e `ADMIN_SENHA` antes de rodar.

Se você já usava o app desktop e tem um `planilha_dados.csv`, copie ele para
esta pasta e rode `python migrar_csv.py` para trazer o histórico.

## 2. Publicar na internet (Railway — recomendado)

O Railway é simples e tem um plano de baixo custo suficiente para este app
(alguns dólares por mês, dependendo do uso).

1. Crie uma conta em https://railway.app (dá pra entrar com GitHub)
2. Clique em **New Project → Deploy from GitHub repo** (ou **Empty Project**
   e depois arraste esta pasta / conecte via CLI — o Railway mostra as duas
   opções na tela inicial)
3. Se for pelo GitHub: suba esta pasta (`servicos_web`) para um repositório
   novo no seu GitHub, e selecione ele no Railway
4. O Railway detecta o `Procfile` e o `requirements.txt` sozinho e já
   sobe o app
5. Vá em **Variables** (aba do projeto) e adicione:
   - `ADMIN_USUARIO` e `ADMIN_SENHA` → credenciais da primeira conta admin
     (você pode criar as demais contas depois, pela aba Usuários)
   - `SECRET_KEY` → qualquer texto aleatório longo (ex: gere um em
     https://randomkeygen.com)
6. O Railway te dá uma URL pública tipo `https://seu-app.up.railway.app`
   — essa é a URL que você acessa de qualquer lugar, inclusive do celular

**Banco de dados (importante):** sem configuração, o app usa SQLite (um
arquivo dentro da pasta do app). No Railway, esse arquivo pode ser apagado
num deploy novo. Para os dados ficarem permanentes, adicione o serviço
**Postgres** no mesmo projeto do Railway e ligue a variável `DATABASE_URL`
do app ao Postgres (em Variables → Add Reference). O app já aceita a URL do
Postgres automaticamente. Para conferir qual banco está em uso, entre como
admin e veja o cartão **Banco de dados** na aba Resumo.

**Backup:** na aba Resumo, o botão **Backup completo** baixa um Excel com
serviços, equipamentos, listas, usuários (sem senhas) e OS novas. Baixe de
vez em quando e guarde fora do Railway.

## 3. Alternativas ao Railway

- **Render** (https://render.com): processo parecido, tem plano gratuito
  (mas "dorme" depois de um tempo sem uso, demora uns segundos pra acordar)
- **PythonAnywhere** (https://pythonanywhere.com): bom para apps Flask
  simples, também tem plano gratuito

## 4. Usar no celular como se fosse um app

Depois de publicado, abra a URL no navegador do celular (Chrome ou Safari):

- **Android (Chrome):** menu (⋮) → "Adicionar à tela inicial"
- **iPhone (Safari):** botão de compartilhar (□↑) → "Adicionar à Tela de Início"

Isso cria um ícone na tela do celular que abre o app em tela cheia, sem a
barra de endereço do navegador — visualmente igual a um app nativo.

## Estrutura do projeto

```
servicos_web/
├── app.py              → backend (rotas, lógica)
├── models.py            → estrutura do banco de dados
├── migrar_csv.py         → importa dados do app desktop (opcional)
├── requirements.txt      → dependências Python
├── Procfile               → como o servidor de hospedagem inicia o app
├── templates/             → páginas HTML (Cadastro, Agenda, Resumo, Login)
└── static/
    ├── css/style.css      → visual do app
    ├── js/                → comportamento das páginas
    └── manifest.json      → permite "instalar" no celular
```

## Importar OS da empresa (PDF ou foto)

Na aba **Cadastro**, o botão **Importar OS da empresa** lê o PDF da ordem de
serviço e preenche o formulário (cliente, telefone, endereço, placa, veículo,
nº da OS, data, período, empresa e observações) para conferência antes de salvar.

- **SAT Company, CEABS, Zen Seguros e Suhai**: lidos direto do texto do PDF, sem custo
  (arquivo `leitor_os.py`).
- **Outros modelos de OS ou foto do papel**: usam a IA do Claude. Para ativar,
  crie uma chave em https://console.anthropic.com e adicione no Railway, em
  **Variables**, a variável `ANTHROPIC_API_KEY`. A cobrança é por uso.
  Opcional: `ANTHROPIC_MODEL` para escolher outro modelo (padrão `claude-sonnet-5-5`).

## Bot do WhatsApp (lança OS na agenda)

Mande a OS (PDF, foto ou texto) para o número do bot: ele lê, agenda e responde
confirmando. Se faltar data, período, tipo ou empresa, ele pergunta. O técnico
ele pergunta sempre, a não ser que venha escrito na mensagem. Arquivo
`whatsapp_bot.py`. Foto, PDF escaneado e texto solto precisam da `ANTHROPIC_API_KEY`.

**Comandos** (`whatsapp_comandos.py`; no WhatsApp, "ajuda" mostra a lista): consultar a
agenda, fechar serviço ("ABC1D23 feito") e registrar o equipamento pela foto do código de
barras. Cada contato é ligado a um técnico em **Mais > WhatsApp**.

**Em uso: Evolution API** (número comum, por QR code). Não é oficial, então o número
pode ser banido: use um chip separado. No Railway, os serviços `evolution` e
`Postgres` são só dele. Variáveis do app: `EVOLUTION_URL` e `EVOLUTION_API_KEY`.
Em **Mais > WhatsApp**, conecte o número e cadastre quem pode mandar serviço.

**Alternativa oficial (Meta Cloud API):** sem as variáveis `EVOLUTION_*`, defina
`WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_APP_SECRET` e
`WHATSAPP_VERIFY_TOKEN`; o webhook é `https://SEU-APP/webhook/whatsapp`, campo `messages`.
