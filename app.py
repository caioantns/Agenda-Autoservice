"""Agenda Autoservice - Versão Web

Roda com: python app.py (ambiente local)
Em produção (Railway/Render): gunicorn app:app
"""

import os
from zoneinfo import ZoneInfo
import io
import json
import re
import sys
from datetime import datetime, date, timedelta
from functools import wraps

from flask import Flask, render_template, request, jsonify, redirect, url_for, session, send_file
from werkzeug.security import generate_password_hash, check_password_hash
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from sqlalchemy.exc import IntegrityError

import leitor_os
import whatsapp_bot
from models import (
    db, Servico, ListaValor, Equipamento, Usuario, OSPendente, STATUS_OPCOES, HORARIOS_OPCOES,
    PERIODO_OPCOES, STATUS_ESTOQUE_OPCOES, STATUS_COM_TECNICO, STATUS_ANTIGO_FINALIZADA,
    normalizar_status, codigos_instalados_lista,
    codigos_instalados_texto,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__)
_url_banco = os.environ.get(
    "DATABASE_URL", f"sqlite:///{os.path.join(BASE_DIR, 'servicos.db')}"
)
# Alguns provedores entregam a URL como postgres://, que o SQLAlchemy atual
# não aceita; o formato esperado é postgresql://.
if _url_banco.startswith("postgres://"):
    _url_banco = "postgresql://" + _url_banco[len("postgres://"):]
app.config["SQLALCHEMY_DATABASE_URI"] = _url_banco
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
# Confere a conexão antes de usar: evita erro quando o banco (Railway) fecha
# uma conexão que ficou parada por muito tempo.
app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {"pool_pre_ping": True}


@app.url_defaults
def versionar_arquivos_estaticos(endpoint, valores):
    """Acrescenta ?v=<data do arquivo> aos CSS/JS: depois de um deploy, o
    celular baixa a versão nova em vez de continuar com a guardada no cache."""
    if endpoint == "static" and "filename" in valores and "v" not in valores:
        caminho = os.path.join(app.static_folder, valores["filename"])
        try:
            valores["v"] = int(os.path.getmtime(caminho))
        except OSError:
            pass
app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024  # uploads (OS em PDF/foto, backups) até 20 MB

# Detecta se está rodando numa hospedagem (Railway/Render/PythonAnywhere).
# Localmente (python app.py) nada disso existe e o app usa valores de teste.
EM_PRODUCAO = any(
    os.environ.get(var) for var in ("RAILWAY_ENVIRONMENT", "RENDER", "PYTHONANYWHERE_DOMAIN", "PRODUCAO")
)

_secret_key = os.environ.get("SECRET_KEY")
if not _secret_key:
    if EM_PRODUCAO:
        # Sem uma chave própria, qualquer pessoa que conheça a chave padrão
        # consegue forjar um cookie de sessão com perfil admin.
        raise RuntimeError(
            "Defina a variável de ambiente SECRET_KEY (um texto aleatório longo) "
            "antes de publicar o app."
        )
    _secret_key = "chave-apenas-para-teste-local"
app.secret_key = _secret_key

# O servidor do Railway roda em UTC (horário dos EUA/Europa). Sem isso, depois
# das 21h no Brasil o app já considera que "hoje" é o dia seguinte.
FUSO_BRASIL = ZoneInfo("America/Sao_Paulo")


def hoje_brasil():
    return datetime.now(FUSO_BRASIL).date()

# Usados apenas para criar a primeira conta admin automaticamente, na primeira
# vez que o app roda (quando ainda não existe nenhum usuário cadastrado).
# Depois disso, a gestão de contas é feita pela aba "Usuários" (perfil admin).
ADMIN_INICIAL_USUARIO = os.environ.get("ADMIN_USUARIO", "admin").strip().lower()
ADMIN_INICIAL_SENHA = os.environ.get("ADMIN_SENHA", "servico123")

MESES_PT = [
    "Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho",
    "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro",
]

db.init_app(app)


# ----------------------------------------------------------------------
# Autenticação: contas individuais com perfil admin ou técnico
# ----------------------------------------------------------------------

@app.before_request
def sincronizar_sessao_com_banco():
    """Confere a conta no banco a cada requisição. Assim, se um admin desativar,
    excluir ou mudar o perfil de alguém, isso vale na hora — e não só quando o
    cookie de sessão expirar."""
    user_id = session.get("user_id")
    if not user_id:
        return
    usuario = db.session.get(Usuario, user_id)
    if not usuario or not usuario.ativo:
        session.clear()
        return
    session["nome"] = usuario.nome
    session["role"] = usuario.role
    session["tecnico_nome"] = usuario.tecnico_nome or ""


def login_obrigatorio(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapper


def admin_obrigatorio(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("login"))
        if session.get("role") != "admin":
            return jsonify({"erro": "Apenas administradores podem fazer isso."}), 403
        return view(*args, **kwargs)
    return wrapper


def usuario_atual_e_admin():
    return session.get("role") == "admin"


@app.context_processor
def injetar_contagem_os_novas():
    """Contagem de OS novas para o selo da navegação (só admin)."""
    if session.get("role") == "admin" and session.get("user_id"):
        try:
            return {"os_novas_count": OSPendente.query.filter_by(status="nova").count()}
        except Exception:
            return {"os_novas_count": 0}
    return {"os_novas_count": 0}


def tecnico_da_sessao():
    """Nome do técnico logado, ou None se for admin (admin não tem filtro)."""
    if session.get("role") == "admin":
        return None
    return session.get("tecnico_nome") or ""


def pode_acessar_servico(servico):
    """Admin acessa tudo. Técnico só acessa serviços atribuídos a ele mesmo."""
    tecnico_sessao = tecnico_da_sessao()
    if tecnico_sessao is None:
        return True
    return servico.tecnico == tecnico_sessao


def resolver_filtro_tecnico():
    """Para admin, respeita o filtro escolhido na tela (querystring). Para
    técnico, ignora o que veio da tela e trava sempre no próprio nome."""
    tecnico_sessao = tecnico_da_sessao()
    if tecnico_sessao is not None:
        return tecnico_sessao
    return request.args.get("tecnico", "Todos")


@app.route("/login", methods=["GET", "POST"])
def login():
    erro = None
    if request.method == "POST":
        usuario_texto = (request.form.get("usuario") or "").strip().lower()
        senha_texto = request.form.get("senha") or ""
        usuario = Usuario.query.filter(
            db.func.lower(Usuario.usuario) == usuario_texto, Usuario.ativo.is_(True)
        ).first()
        if usuario and check_password_hash(usuario.senha_hash, senha_texto):
            session["user_id"] = usuario.id
            session["nome"] = usuario.nome
            session["role"] = usuario.role
            session["tecnico_nome"] = usuario.tecnico_nome or ""
            session.permanent = True
            return redirect(url_for("home"))
        erro = "Usuário ou senha incorretos."
    return render_template("login.html", erro=erro)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# ----------------------------------------------------------------------
# Utilitários
# ----------------------------------------------------------------------

def validar_data(texto):
    try:
        return datetime.strptime(texto, "%d/%m/%Y").strftime("%d/%m/%Y")
    except (ValueError, TypeError):
        return None


def validar_valor(texto):
    if texto is None or str(texto).strip() == "":
        return 0.0
    milhar = isinstance(texto, str) and re.fullmatch(r"(?:R\$)?\s*\d{1,3}(?:\.\d{3})+", texto.strip())
    texto = str(texto).strip().replace("R$", "").replace(" ", "")
    if milhar:   # "1.500" digitado é mil e quinhentos
        texto = texto.replace(".", "")
    if "," in texto and "." in texto:
        texto = texto.replace(".", "").replace(",", ".")
    elif "," in texto:
        texto = texto.replace(",", ".")
    try:
        valor = float(texto)
        return valor if valor >= 0 else None
    except ValueError:
        return None


def obter_listas():
    listas = {"empresa": [], "tipo_servico": [], "tecnico": []}
    for item in ListaValor.query.order_by(ListaValor.valor).all():
        if item.categoria in listas:
            listas[item.categoria].append(item.valor)
    return listas


def registrar_valor_se_novo(categoria, valor):
    valor = (valor or "").strip()
    if not valor:
        return
    existente = ListaValor.query.filter_by(categoria=categoria, valor=valor).first()
    if not existente:
        db.session.add(ListaValor(categoria=categoria, valor=valor))
        db.session.commit()


def valor_existe_na_lista(categoria, valor):
    """Confirma que um valor (empresa/tipo de serviço/técnico) já está entre os
    pré-definidos. Evita que digitações diferentes da mesma coisa (ex: 'Caio'
    vs 'CAIO') entrem no sistema e quebrem os filtros por técnico."""
    valor = (valor or "").strip()
    if not valor:
        return True  # campo vazio é tratado como "não informado", não é erro aqui
    return ListaValor.query.filter_by(categoria=categoria, valor=valor).first() is not None


def validar_campos_pre_definidos(tipo_servico, empresa, tecnico):
    if not valor_existe_na_lista("tipo_servico", tipo_servico):
        return f'"{tipo_servico}" não está na lista de tipos de serviço cadastrados.'
    if not valor_existe_na_lista("empresa", empresa):
        return f'"{empresa}" não está na lista de empresas cadastradas.'
    if not valor_existe_na_lista("tecnico", tecnico):
        return f'"{tecnico}" não está na lista de técnicos cadastrados.'
    return None


def normalizar_texto(texto):
    """Remove acentos e caixa alta/baixa para comparar tipo de serviço sem depender de digitação exata."""
    import unicodedata
    texto = (texto or "").strip().lower()
    return "".join(c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn")


ORDEM_PERIODO = {"Manhã": 0, "Integral": 1, "Tarde": 2}
ORDEM_STATUS_ABERTO = {"Em andamento": 0, "Agendado": 1}


def data_do_servico(servico):
    """Data do serviço como date, ou None se estiver ilegível no banco."""
    try:
        return datetime.strptime(servico.data, "%d/%m/%Y").date()
    except (ValueError, TypeError):
        return None


def ordenar_servicos(servicos):
    """Data, depois período (manhã antes da tarde) e, no mesmo período,
    quem já está em andamento na frente dos agendados."""
    return sorted(
        servicos,
        key=lambda s: (
            data_do_servico(s) or date.max,
            ORDEM_PERIODO.get(s.periodo, 9),
            ORDEM_STATUS_ABERTO.get(s.status, 2),
            s.id,
        ),
    )


def tipo_exige_retirado(tipo_servico):
    return normalizar_texto(tipo_servico) == "retirada"


def tipo_exige_instalado(tipo_servico):
    return normalizar_texto(tipo_servico) == "instalacao"


def tipo_e_manutencao(tipo_servico):
    return normalizar_texto(tipo_servico) == "manutencao"


def validar_equipamentos_instalados_existem(empresa, codigos_instalados):
    for codigo_instalado in codigos_instalados:
        existe = Equipamento.query.filter_by(empresa=empresa, codigo=codigo_instalado).first()
        if not existe:
            return (
                f'O equipamento "{codigo_instalado}" não está cadastrado no estoque dessa empresa. '
                f"Cadastre-o na aba Estoque antes de instalar."
            )
    return None


def validar_equipamento_obrigatorio(
    status, tipo_servico, empresa, equipamento_retirado_codigo,
    equipamento_instalado_codigo, houve_troca_equipamento,
):
    """Ao marcar como Finalizada, exige:
    - Equipamento Retirado, se o tipo for Retirada.
    - Ao menos 1 Equipamento Instalado, se o tipo for Instalação (pode ser mais de
      um) — e, nesse caso, cada código precisa já existir cadastrado no estoque
      da empresa.
    - Se o tipo for Manutenção, primeiro pergunta se houve troca de equipamento:
      se sim, exige os dois (retirado + ao menos 1 instalado, nas mesmas regras
      acima); se não, não exige nenhum código.
    `equipamento_instalado_codigo` chega aqui já como texto com os códigos
    separados por vírgula."""
    if status != "Finalizada":
        return None

    if tipo_exige_retirado(tipo_servico):
        if not (equipamento_retirado_codigo or "").strip():
            return "Para marcar como Finalizada, informe o ID do equipamento retirado."
        return None

    if tipo_exige_instalado(tipo_servico):
        codigos_instalados = codigos_instalados_lista(equipamento_instalado_codigo)
        if not codigos_instalados:
            return "Para marcar como Finalizada, informe o ID do equipamento instalado."
        return validar_equipamentos_instalados_existem(empresa, codigos_instalados)

    if tipo_e_manutencao(tipo_servico):
        if houve_troca_equipamento is None:
            return "Antes de concluir, informe se houve troca de equipamento nessa manutenção."
        if houve_troca_equipamento is True:
            if not (equipamento_retirado_codigo or "").strip():
                return "Para marcar como Finalizada, informe o ID do equipamento retirado."
            codigos_instalados = codigos_instalados_lista(equipamento_instalado_codigo)
            if not codigos_instalados:
                return "Para marcar como Finalizada, informe o ID do equipamento instalado."
            return validar_equipamentos_instalados_existem(empresa, codigos_instalados)

    return None


CAMPOS_DA_OS = {
    # campo: (tamanho máximo, transformar)
    "numero_os": (40, str.strip),
    "cliente_nome": (150, str.strip),
    "cliente_telefone": (30, str.strip),
    "veiculo": (150, str.strip),
    "placa": (10, lambda v: v.strip().upper().replace("-", "").replace(" ", "")),
}


def aplicar_campos_da_os(servico, dados):
    """Preenche Nº da OS, cliente, telefone, veículo e placa. Só mexe nos campos
    que vieram na requisição, para uma tela que não mostra esses campos não
    apagar o que já estava salvo."""
    for campo, (tamanho, transformar) in CAMPOS_DA_OS.items():
        if campo in dados:
            setattr(servico, campo, transformar(str(dados.get(campo) or ""))[:tamanho])


def montar_codigos_instalados(dados):
    """Lê os códigos de equipamento instalado enviados pelo front. Aceita a lista
    nova (`equipamento_instalado_codigos`, um item por campo adicionado na tela)
    e, por compatibilidade, também o campo antigo de um único código."""
    lista = dados.get("equipamento_instalado_codigos")
    if lista is None:
        unico = (dados.get("equipamento_instalado_codigo") or "").strip()
        lista = [unico] if unico else []
    return codigos_instalados_texto(lista)


def normalizar_houve_troca(valor):
    """Aceita True/False vindos do JSON; qualquer outra coisa (ausente, null,
    string) vira None, tratado como 'ainda não respondido'."""
    if isinstance(valor, bool):
        return valor
    return None


def registrar_equipamento_retirado_no_estoque(empresa, codigo):
    """Quando um equipamento é retirado de um cliente, ele volta para o estoque da
    empresa marcado como Indisponível (pendente de inspeção). Se ainda não estiver
    cadastrado no estoque dessa empresa, cria o registro automaticamente."""
    codigo = (codigo or "").strip()
    if not codigo or not empresa:
        return
    existente = Equipamento.query.filter_by(empresa=empresa, codigo=codigo).first()
    if existente:
        existente.voltar_para_estoque("Indisponível")
    else:
        db.session.add(Equipamento(empresa=empresa, modelo="", codigo=codigo, status="Indisponível"))
    db.session.commit()


def marcar_equipamento_instalado_utilizado(empresa, equipamento_instalado_codigo):
    """Quando equipamento(s) são instalados num cliente, cada um passa a Utilizado.
    `equipamento_instalado_codigo` chega aqui como texto com os códigos separados
    por vírgula (pode ser um só)."""
    if not empresa:
        return
    for codigo in codigos_instalados_lista(equipamento_instalado_codigo):
        existente = Equipamento.query.filter_by(empresa=empresa, codigo=codigo).first()
        if existente:
            # Sai do estoque do técnico (se estava com ele) e passa a Utilizado.
            existente.voltar_para_estoque("Utilizado")
    db.session.commit()


# ----------------------------------------------------------------------
# Páginas
# ----------------------------------------------------------------------

@app.route("/")
@login_obrigatorio
def index():
    return redirect(url_for("home"))


@app.route("/home")
@login_obrigatorio
def home():
    return render_template("home.html", aba_ativa="home", role=session.get("role"), nome=session.get("nome", ""))


@app.route("/api/home/stats")
@login_obrigatorio
def home_stats():
    tecnico_filtro = tecnico_da_sessao()

    hoje = hoje_brasil()
    hoje_str = hoje.strftime("%d/%m/%Y")
    query_hoje = Servico.query.filter_by(data=hoje_str)
    if tecnico_filtro is not None:
        query_hoje = query_hoje.filter_by(tecnico=tecnico_filtro)
    lista_hoje = ordenar_servicos(query_hoje.all())
    servicos_hoje = len([s for s in lista_hoje if s.status != "Cancelado"])

    limite = hoje + timedelta(days=6)
    proximos_7_dias = 0
    todos_servicos = Servico.query.filter(Servico.status != "Cancelado")
    if tecnico_filtro is not None:
        todos_servicos = todos_servicos.filter(Servico.tecnico == tecnico_filtro)
    abertos_futuros = []
    for s in todos_servicos.all():
        d = data_do_servico(s)
        if d is None:
            continue
        if hoje <= d <= limite:
            proximos_7_dias += 1
        if d >= hoje and s.status in ORDEM_STATUS_ABERTO:
            abertos_futuros.append(s)
    abertos_futuros = ordenar_servicos(abertos_futuros)
    proximo_servico = abertos_futuros[0].to_dict() if abertos_futuros else None

    total_empresas = ListaValor.query.filter_by(categoria="empresa").count()
    total_equipamentos_indisponiveis = 0
    if usuario_atual_e_admin():
        # O status do equipamento agora fica guardado no próprio registro.
        total_equipamentos_indisponiveis = Equipamento.query.filter(
            Equipamento.status != "Disponível"
        ).count()

    os_novas = OSPendente.query.filter_by(status="nova").count() if usuario_atual_e_admin() else 0

    return jsonify({
        "os_novas": os_novas,
        "tecnicos_hoje": len({s.tecnico for s in lista_hoje if s.tecnico}),
        "finalizados_hoje": len([s for s in lista_hoje if s.status == "Finalizada"]),
        "servicos_hoje": servicos_hoje,
        "lista_hoje": [s.to_dict() for s in lista_hoje],
        "proximo_servico": proximo_servico,
        "proximos_7_dias": proximos_7_dias,
        "total_empresas": total_empresas,
        "equipamentos_fora_do_estoque": total_equipamentos_indisponiveis,
    })


@app.route("/cadastro")
@login_obrigatorio
def cadastro():
    listas = obter_listas()
    hoje = hoje_brasil().strftime("%d/%m/%Y")
    return render_template(
        "cadastro.html", listas=listas, status_opcoes=STATUS_OPCOES,
        horarios_opcoes=HORARIOS_OPCOES, hoje=hoje, aba_ativa="cadastro",
        ia_configurada=leitor_os.ia_configurada(),
        os_novas=OSPendente.query.filter_by(status="nova").count() if usuario_atual_e_admin() else 0,
        role=session.get("role"), tecnico_nome=session.get("tecnico_nome", ""),
    )


@app.route("/agenda")
@login_obrigatorio
def agenda():
    listas = obter_listas()
    hoje = hoje_brasil().strftime("%d/%m/%Y")
    return render_template(
        "agenda.html", tecnicos=listas["tecnico"], listas=listas, status_opcoes=STATUS_OPCOES,
        horarios_opcoes=HORARIOS_OPCOES, hoje=hoje, aba_ativa="agenda",
        role=session.get("role"), tecnico_nome=session.get("tecnico_nome", ""),
    )


@app.route("/busca")
@login_obrigatorio
def busca():
    return render_template("busca.html", aba_ativa="busca", role=session.get("role"))


def _somente_letras_numeros(texto):
    return re.sub(r"[^a-z0-9]", "", normalizar_texto(texto))


@app.route("/api/buscar")
@login_obrigatorio
def buscar_servicos():
    """Busca geral: placa, cliente, telefone, nº da OS, equipamento, empresa,
    veículo ou endereço. Técnico só encontra os próprios serviços."""
    termo_bruto = (request.args.get("q") or "").strip()
    termos = [t for t in normalizar_texto(termo_bruto).split() if t]
    if not termos or len(_somente_letras_numeros(termo_bruto)) < 2:
        return jsonify({"servicos": [], "equipamentos": [], "termo": termo_bruto})

    tecnico_filtro = tecnico_da_sessao()
    query = Servico.query
    if tecnico_filtro is not None:
        query = query.filter_by(tecnico=tecnico_filtro)

    termo_compacto = _somente_letras_numeros(termo_bruto)
    hoje = hoje_brasil()
    encontrados = []
    for s in query.all():
        campos = [
            s.cliente_nome, s.placa, s.numero_os, s.cliente_telefone, s.empresa,
            s.veiculo, s.endereco, s.tecnico, s.tipo_servico, s.observacoes,
            s.equipamento_retirado_codigo, s.equipamento_instalado_codigo,
        ]
        texto = normalizar_texto(" ".join(c or "" for c in campos))
        compacto = _somente_letras_numeros(texto)
        if not all(t in texto or _somente_letras_numeros(t) in compacto for t in termos):
            continue
        # Placa, nº da OS, telefone e equipamento exatos vão para o topo.
        exatos = [
            _somente_letras_numeros(s.placa), _somente_letras_numeros(s.numero_os),
            _somente_letras_numeros(s.cliente_telefone),
            _somente_letras_numeros(s.equipamento_retirado_codigo),
        ] + [_somente_letras_numeros(c) for c in codigos_instalados_lista(s.equipamento_instalado_codigo)]
        pontos = 100 if termo_compacto in exatos else 50 if any(termo_compacto in e for e in exatos if e) else 0
        d = data_do_servico(s)
        futuro = bool(d and d >= hoje and s.status in ORDEM_STATUS_ABERTO)
        encontrados.append((pontos, futuro, d, s))

    def ordem_busca(item):
        pontos, futuro, d, s = item
        # Depois da relevância: próximos serviços abertos primeiro (do mais
        # perto para o mais longe); o restante, do mais recente para o antigo.
        data_ordem = d.toordinal() if (d and futuro) else -(d.toordinal() if d else 0)
        return (-pontos, 0 if futuro else 1, data_ordem, -s.id)

    encontrados.sort(key=ordem_busca)
    servicos = [item[3].to_dict() for item in encontrados[:50]]

    equipamentos = []
    for e in Equipamento.query.order_by(Equipamento.empresa, Equipamento.codigo).all():
        if tecnico_filtro is not None and not (
            e.status == STATUS_COM_TECNICO and e.tecnico == tecnico_filtro
        ):
            continue
        texto = normalizar_texto(" ".join([e.codigo or "", e.empresa or "", e.modelo or "", e.tecnico or "", e.status or ""]))
        if all(t in texto or _somente_letras_numeros(t) in _somente_letras_numeros(texto) for t in termos):
            equipamentos.append(e.to_dict())
        if len(equipamentos) >= 20:
            break

    return jsonify({"servicos": servicos, "equipamentos": equipamentos, "termo": termo_bruto})


@app.route("/api/saude")
@admin_obrigatorio
def saude_do_banco():
    """Mostra ao admin qual banco está em uso (sem expor senha/URL), para
    conferir se os dados estão num banco permanente ou num arquivo local."""
    dialeto = db.engine.dialect.name
    url = app.config["SQLALCHEMY_DATABASE_URI"]
    arquivo_dentro_do_app = False
    if dialeto == "sqlite" and url.startswith("sqlite:///"):
        caminho = url[len("sqlite:///"):]
        arquivo_dentro_do_app = os.path.abspath(caminho).startswith(BASE_DIR + os.sep)
    persistente_provavel = dialeto != "sqlite" or not arquivo_dentro_do_app
    if dialeto != "sqlite":
        aviso = "Banco externo configurado (ex.: Postgres do Railway): os dados não dependem do disco do app."
    elif arquivo_dentro_do_app and EM_PRODUCAO:
        aviso = ("ATENÇÃO: o banco é um arquivo SQLite dentro da pasta do app. "
                 "Num deploy novo esse arquivo pode ser apagado. Configure um Postgres "
                 "(DATABASE_URL) ou um volume permanente e faça backup.")
    elif arquivo_dentro_do_app:
        aviso = "Banco SQLite local (teste nesta máquina)."
    else:
        aviso = "Banco SQLite fora da pasta do app (provavelmente num volume permanente)."
    return jsonify({
        "banco": "PostgreSQL" if dialeto == "postgresql" else dialeto,
        "em_producao": EM_PRODUCAO,
        "database_url_configurada": bool(os.environ.get("DATABASE_URL")),
        "persistente_provavel": persistente_provavel,
        "aviso": aviso,
    })


@app.route("/resumo")
@login_obrigatorio
def resumo():
    listas = obter_listas()
    hoje = hoje_brasil()
    return render_template(
        "resumo.html", tecnicos=listas["tecnico"], empresas=listas["empresa"], meses=MESES_PT,
        mes_atual=hoje.month, ano_atual=hoje.year, aba_ativa="resumo",
        role=session.get("role"), tecnico_nome=session.get("tecnico_nome", ""),
    )


@app.route("/estoque")
@admin_obrigatorio
def estoque():
    listas = obter_listas()
    return render_template(
        "estoque.html", empresas=listas["empresa"], aba_ativa="estoque",
        role=session.get("role"),
    )


@app.route("/meu-estoque")
@login_obrigatorio
def meu_estoque_pagina():
    listas = obter_listas()
    return render_template(
        "meu_estoque.html", aba_ativa="meu_estoque", role=session.get("role"),
        tecnicos=listas["tecnico"], tecnico_nome=session.get("tecnico_nome", ""),
    )


@app.route("/usuarios")
@admin_obrigatorio
def usuarios_pagina():
    listas = obter_listas()
    return render_template("usuarios.html", aba_ativa="usuarios", tecnicos=listas["tecnico"])


# ----------------------------------------------------------------------
# API: Serviços (usada pelo JavaScript das páginas)
# ----------------------------------------------------------------------

@app.route("/api/servicos", methods=["POST"])
@login_obrigatorio
def criar_servico():
    return criar_servico_a_partir_de(request.get_json(force=True) or {})


def criar_servico_a_partir_de(dados):
    """Valida e cria um serviço. Usada pelo cadastro e pela caixa de "OS novas"
    (para as duas seguirem exatamente as mesmas regras)."""
    data_valida = validar_data(dados.get("data"))
    if not data_valida:
        return jsonify({"erro": "Data inválida. Use o formato dd/mm/aaaa."}), 400


    tipo_servico = (dados.get("tipo_servico") or "").strip()
    if not tipo_servico:
        return jsonify({"erro": "Tipo de Serviço é obrigatório."}), 400

    empresa = (dados.get("empresa") or "").strip()
    if not empresa:
        return jsonify({"erro": "Empresa é obrigatória."}), 400

    valor = validar_valor(dados.get("valor"))
    if valor is None:
        return jsonify({"erro": "Valor inválido."}), 400

    periodo = dados.get("periodo") if dados.get("periodo") in PERIODO_OPCOES else ""
    if not periodo:
        return jsonify({"erro": "Selecione o período (Manhã, Integral ou Tarde)."}), 400

    tecnico_sessao = tecnico_da_sessao()
    tecnico = tecnico_sessao if tecnico_sessao is not None else (dados.get("tecnico") or "").strip()
    status_recebido = normalizar_status(dados.get("status"))
    status = status_recebido if status_recebido in STATUS_OPCOES else STATUS_OPCOES[0]

    erro_pre_definido = validar_campos_pre_definidos(tipo_servico, empresa, tecnico)
    if erro_pre_definido:
        return jsonify({"erro": erro_pre_definido}), 400

    equipamento_retirado_codigo = (dados.get("equipamento_retirado_codigo") or "").strip()
    equipamento_instalado_codigo = montar_codigos_instalados(dados)
    houve_troca_equipamento = normalizar_houve_troca(dados.get("houve_troca_equipamento"))
    if not tipo_e_manutencao(tipo_servico):
        houve_troca_equipamento = None

    erro_equipamento = validar_equipamento_obrigatorio(
        status, tipo_servico, empresa, equipamento_retirado_codigo,
        equipamento_instalado_codigo, houve_troca_equipamento,
    )
    if erro_equipamento:
        return jsonify({"erro": erro_equipamento}), 400

    # Um técnico pode ter vários serviços no mesmo período (Manhã/Tarde/Integral),
    # então não há checagem de conflito de agenda aqui.

    servico = Servico(
        data=data_valida, periodo=periodo, tipo_servico=tipo_servico,
        empresa=empresa, endereco=(dados.get("endereco") or "").strip(),
        tecnico=tecnico, status=status, valor=valor,
        observacoes=(dados.get("observacoes") or "").strip(),
        equipamento_retirado_codigo=equipamento_retirado_codigo,
        equipamento_instalado_codigo=equipamento_instalado_codigo,
        houve_troca_equipamento=houve_troca_equipamento,
    )
    aplicar_campos_da_os(servico, dados)
    db.session.add(servico)
    db.session.commit()

    if equipamento_retirado_codigo:
        registrar_equipamento_retirado_no_estoque(empresa, equipamento_retirado_codigo)
    if equipamento_instalado_codigo:
        marcar_equipamento_instalado_utilizado(empresa, equipamento_instalado_codigo)

    registrar_valor_se_novo("empresa", empresa)
    registrar_valor_se_novo("tipo_servico", tipo_servico)
    registrar_valor_se_novo("tecnico", tecnico)

    # Veio da caixa de "OS novas": marca a OS como já levada para a agenda.
    pendente_id = dados.get("os_pendente_id")
    if pendente_id:
        pendente = db.session.get(OSPendente, int(pendente_id)) if str(pendente_id).isdigit() else None
        if pendente and pendente.status == "nova":
            pendente.status = "importada"
            pendente.servico_id = servico.id
            db.session.commit()

    return jsonify({"ok": True, "servico": servico.to_dict()})


def casar_com_lista(texto, opcoes):
    """Acha na lista cadastrada o item que corresponde ao texto lido da OS
    (ignora acento e maiúscula; aceita 'SAT' ~ 'SAT Company')."""
    alvo = normalizar_texto(texto)
    if not alvo:
        return ""
    normalizadas = [(normalizar_texto(o), o) for o in opcoes]
    for n, original in normalizadas:
        if n == alvo:
            return original
    palavras_alvo = set(re.findall(r"[a-z0-9]{3,}", alvo))
    for n, original in normalizadas:
        palavras = set(re.findall(r"[a-z0-9]{3,}", n))
        if palavras and (palavras <= palavras_alvo or palavras_alvo <= palavras):
            return original
    return ""


def casar_tecnico(texto, tecnicos):
    """'MARCUS VINICIUS DE OLIVEIRA' -> 'Marcus', se só houver um Marcus na lista."""
    exato = casar_com_lista(texto, tecnicos)
    if exato:
        return exato
    primeiro = normalizar_texto(texto).split(" ")[0] if texto else ""
    candidatos = [t for t in tecnicos if normalizar_texto(t).split(" ")[0] == primeiro]
    return candidatos[0] if primeiro and len(candidatos) == 1 else ""


def analisar_os(conteudo):
    """Lê o arquivo da OS e devolve (campos, origem, avisos), com empresa, tipo
    e técnico já casados com as listas cadastradas. Levanta ErroLeituraOS."""
    listas = obter_listas()
    campos, origem = leitor_os.ler_os(conteudo, listas["empresa"], listas["tipo_servico"])
    campos, avisos = conferir_campos(campos, origem)
    return campos, origem, avisos


def conferir_campos(campos, origem):
    """Casa empresa, tipo e técnico com as listas cadastradas e junta os avisos."""
    listas = obter_listas()
    avisos = []
    empresa_lida = campos["empresa"]
    campos["empresa_lida"] = empresa_lida
    campos["empresa"] = casar_com_lista(empresa_lida, listas["empresa"])
    if empresa_lida and not campos["empresa"]:
        avisos.append(f'A OS é da empresa "{empresa_lida}", que não está na sua lista. '
                      f"Cadastre-a ou escolha a certa.")

    tipo_lido = campos["tipo_servico"]
    campos["tipo_servico"] = casar_com_lista(tipo_lido, listas["tipo_servico"])
    if tipo_lido and not campos["tipo_servico"]:
        avisos.append(f'Tipo de serviço "{tipo_lido}" não está na sua lista.')

    tecnico_lido = campos["tecnico"]
    campos["tecnico"] = casar_tecnico(tecnico_lido, listas["tecnico"]) if usuario_atual_e_admin() else ""
    if (tecnico_lido and usuario_atual_e_admin() and not campos["tecnico"]
            and "autoservice" not in normalizar_texto(tecnico_lido)):
        avisos.append(f'A OS indica o técnico "{tecnico_lido}", que não foi encontrado na lista.')

    if not campos["data"] or not campos["periodo"]:
        avisos.append("A OS não traz data e/ou período (a combinar): preencha antes de salvar.")
    else:
        try:
            if datetime.strptime(campos["data"], "%d/%m/%Y").date() < hoje_brasil():
                avisos.append(f"A data da OS ({campos['data']}) já passou. Confira se é isso mesmo.")
        except ValueError:
            campos["data"] = ""

    if any("�" in str(v) for v in campos.values()):
        avisos.append("Alguns acentos vieram ilegíveis no PDF (�). Confira nome e endereço.")

    if campos["numero_os"]:
        existente = Servico.query.filter_by(numero_os=campos["numero_os"]).order_by(Servico.id.desc()).first()
        if existente:
            avisos.insert(0, f"⚠️ A OS nº {campos['numero_os']} já foi cadastrada "
                             f"(serviço de {existente.data}, {existente.status}). Cuidado para não duplicar.")
    if origem == "parcial":
        avisos.insert(0, "⚠️ Esse modelo de OS não foi reconhecido por completo (a empresa pode ter mudado "
                         "o formato). Preenchi só o que achei: confira e complete os campos vazios.")
    return campos, avisos


@app.route("/api/servicos/ler-os", methods=["POST"])
@login_obrigatorio
def ler_ordem_de_servico():
    """Recebe o PDF/foto da OS e devolve os campos para preencher o cadastro.
    Não salva nada: a pessoa confere na tela e salva normalmente."""
    arquivo = request.files.get("arquivo")
    if not arquivo:
        return jsonify({"erro": "Escolha o PDF ou a foto da OS."}), 400
    conteudo = arquivo.read()
    if not conteudo:
        return jsonify({"erro": "O arquivo está vazio."}), 400
    try:
        campos, origem, avisos = analisar_os(conteudo)
    except leitor_os.ErroLeituraOS as e:
        return jsonify({"erro": str(e)}), 422
    return jsonify({"ok": True, "origem": origem, "campos": campos, "avisos": avisos})


# ----------------------------------------------------------------------
# Caixa de entrada "OS novas"
# ----------------------------------------------------------------------

def chave_da_os(campos):
    """Identifica a mesma OS entre envios diferentes: nº da OS ou, quando a
    empresa não numera (ex.: Zen), a placa."""
    empresa = normalizar_texto(campos.get("empresa_lida") or campos.get("empresa"))
    if campos.get("numero_os"):
        return f"{empresa}|os:{normalizar_texto(campos['numero_os'])}"
    if campos.get("placa"):
        return f"{empresa}|placa:{campos['placa'].upper()}"
    return ""


def os_ja_existente(campos, chave):
    """Motivo para não adicionar de novo, ou None."""
    if chave:
        if OSPendente.query.filter_by(chave=chave, status="nova").first():
            return "já está na caixa de OS novas"
        # OS já agendada só bloqueia enquanto o serviço existir: se ele foi
        # excluído, dá para agendar de novo. Confere placa e nº porque o banco
        # pode reaproveitar o id de um serviço excluído. Sem nº da OS, a chave é
        # só a placa, e o mesmo carro pode voltar depois do serviço encerrado.
        for pendente in OSPendente.query.filter_by(chave=chave, status="importada"):
            servico = db.session.get(Servico, pendente.servico_id) if pendente.servico_id else None
            if not servico:
                continue
            if campos.get("numero_os"):
                if servico.numero_os == campos["numero_os"]:
                    return f"já está na agenda (serviço de {servico.data})"
            elif servico.placa == campos.get("placa") and servico.status in ("Agendado", "Em andamento"):
                return f"já está na agenda (serviço de {servico.data})"
    if campos.get("numero_os"):
        servico = Servico.query.filter_by(numero_os=campos["numero_os"]).first()
        if servico:
            return f"já está na agenda (serviço de {servico.data})"
    elif campos.get("placa") and campos.get("empresa"):
        servico = Servico.query.filter(
            Servico.placa == campos["placa"], Servico.empresa == campos["empresa"],
            Servico.status.in_(["Agendado", "Em andamento"]),
        ).first()
        if servico:
            return f"essa placa já tem serviço em aberto na agenda ({servico.data})"
    elif campos.get("cliente_nome") and campos.get("empresa") and campos.get("data"):
        # Sem nº da OS e sem placa (carro novo): mesmo cliente, empresa e dia.
        servico = Servico.query.filter(
            Servico.cliente_nome == campos["cliente_nome"], Servico.empresa == campos["empresa"],
            Servico.data == campos["data"], Servico.status.in_(["Agendado", "Em andamento"]),
        ).first()
        if servico:
            return f"esse cliente já tem serviço em aberto na agenda ({servico.data})"
    return None


def registrar_os_pendente(campos, avisos, origem, nome_arquivo=""):
    """Guarda a OS na caixa de entrada. Devolve (pendente, motivo_ignorada).
    Também será usada pelo robô dos portais."""
    chave = chave_da_os(campos)
    motivo = os_ja_existente(campos, chave)
    if motivo:
        return None, motivo
    pendente = OSPendente(
        criado_em=datetime.now(FUSO_BRASIL).replace(tzinfo=None),
        origem=origem, nome_arquivo=(nome_arquivo or "")[:200], chave=chave,
        campos_json=json.dumps(campos, ensure_ascii=False),
        avisos_json=json.dumps(avisos, ensure_ascii=False),
    )
    db.session.add(pendente)
    db.session.commit()
    return pendente, None


@app.route("/os-novas")
@admin_obrigatorio
def os_novas_pagina():
    listas = obter_listas()
    return render_template(
        "os_novas.html", aba_ativa="os_novas", listas=listas,
        ia_configurada=leitor_os.ia_configurada(),
    )


@app.route("/api/os-pendentes")
@admin_obrigatorio
def listar_os_pendentes():
    itens = OSPendente.query.filter_by(status="nova").order_by(OSPendente.id).all()

    def ordem(item):
        try:
            return (0, datetime.strptime(item.campos.get("data", ""), "%d/%m/%Y"), item.id)
        except ValueError:
            return (1, datetime.max, item.id)   # "a combinar" vai para o fim
    itens.sort(key=ordem)
    return jsonify([i.to_dict() for i in itens])


@app.route("/api/os-pendentes", methods=["POST"])
@admin_obrigatorio
def enviar_os_pendente():
    """Recebe UM arquivo (a tela manda vários, um de cada vez) e coloca na caixa."""
    arquivo = request.files.get("arquivo")
    if not arquivo:
        return jsonify({"erro": "Nenhum arquivo enviado."}), 400
    conteudo = arquivo.read()
    if not conteudo:
        return jsonify({"erro": "O arquivo está vazio."}), 400
    try:
        campos, origem, avisos = analisar_os(conteudo)
    except leitor_os.ErroLeituraOS as e:
        return jsonify({"erro": str(e)}), 422
    pendente, motivo = registrar_os_pendente(campos, avisos, origem, arquivo.filename)
    if motivo:
        return jsonify({"ok": True, "ignorada": True, "motivo": motivo, "campos": campos})
    return jsonify({"ok": True, "item": pendente.to_dict()})


@app.route("/api/os-pendentes/<int:item_id>")
@admin_obrigatorio
def obter_os_pendente(item_id):
    return jsonify(OSPendente.query.get_or_404(item_id).to_dict())


@app.route("/api/os-pendentes/<int:item_id>/confirmar", methods=["POST"])
@admin_obrigatorio
def confirmar_os_pendente(item_id):
    """Leva a OS para a agenda com o que veio dela + o que foi ajustado no cartão."""
    pendente = OSPendente.query.get_or_404(item_id)
    if pendente.status != "nova":
        return jsonify({"erro": "Essa OS já foi tratada."}), 400
    ajustes = request.get_json(force=True) or {}
    dados = dict(pendente.campos)
    for campo in ("data", "periodo", "tipo_servico", "empresa", "tecnico"):
        if campo in ajustes:
            dados[campo] = ajustes[campo]
    if dados.get("cep") and dados.get("endereco") and dados["cep"] not in dados["endereco"]:
        dados["endereco"] = f"{dados['endereco']}, {dados['cep']}"
    dados.update(status="Agendado", valor=0, os_pendente_id=pendente.id)
    return criar_servico_a_partir_de(dados)


@app.route("/api/os-pendentes/<int:item_id>/descartar", methods=["POST"])
@admin_obrigatorio
def descartar_os_pendente(item_id):
    pendente = OSPendente.query.get_or_404(item_id)
    if pendente.status == "nova":
        pendente.status = "descartada"
        db.session.commit()
    return jsonify({"ok": True})


@app.route("/api/servicos/<int:servico_id>", methods=["PUT"])
@login_obrigatorio
def atualizar_servico(servico_id):
    servico = Servico.query.get_or_404(servico_id)
    if not pode_acessar_servico(servico):
        return jsonify({"erro": "Você não tem permissão para editar este serviço."}), 403

    dados = request.get_json(force=True)

    data_valida = validar_data(dados.get("data"))
    if not data_valida:
        return jsonify({"erro": "Data inválida. Use o formato dd/mm/aaaa."}), 400


    tipo_servico = (dados.get("tipo_servico") or "").strip()
    empresa = (dados.get("empresa") or "").strip()
    if not tipo_servico or not empresa:
        return jsonify({"erro": "Tipo de Serviço e Empresa são obrigatórios."}), 400

    valor = validar_valor(dados.get("valor"))
    if valor is None:
        return jsonify({"erro": "Valor inválido."}), 400

    periodo = dados.get("periodo") if dados.get("periodo") in PERIODO_OPCOES else ""
    if not periodo:
        return jsonify({"erro": "Selecione o período (Manhã, Integral ou Tarde)."}), 400
    tecnico_sessao = tecnico_da_sessao()
    tecnico = tecnico_sessao if tecnico_sessao is not None else (dados.get("tecnico") or "").strip()
    status_recebido = normalizar_status(dados.get("status"))
    status = status_recebido if status_recebido in STATUS_OPCOES else normalizar_status(servico.status)


    erro_pre_definido = validar_campos_pre_definidos(tipo_servico, empresa, tecnico)
    if erro_pre_definido:
        return jsonify({"erro": erro_pre_definido}), 400

    equipamento_retirado_codigo = (dados.get("equipamento_retirado_codigo") or "").strip()
    equipamento_instalado_codigo = montar_codigos_instalados(dados)
    houve_troca_equipamento = normalizar_houve_troca(dados.get("houve_troca_equipamento"))
    if not tipo_e_manutencao(tipo_servico):
        houve_troca_equipamento = None

    erro_equipamento = validar_equipamento_obrigatorio(
        status, tipo_servico, empresa, equipamento_retirado_codigo,
        equipamento_instalado_codigo, houve_troca_equipamento,
    )
    if erro_equipamento:
        return jsonify({"erro": erro_equipamento}), 400

    servico.data = data_valida
    servico.periodo = periodo
    aplicar_campos_da_os(servico, dados)
    servico.tipo_servico = tipo_servico
    servico.empresa = empresa
    servico.endereco = (dados.get("endereco") or "").strip()
    servico.tecnico = tecnico
    servico.status = status
    servico.valor = valor
    servico.equipamento_retirado_codigo = equipamento_retirado_codigo
    servico.equipamento_instalado_codigo = equipamento_instalado_codigo
    servico.houve_troca_equipamento = houve_troca_equipamento
    if "observacoes" in dados:
        servico.observacoes = (dados.get("observacoes") or "").strip()
    db.session.commit()

    if equipamento_retirado_codigo:
        registrar_equipamento_retirado_no_estoque(empresa, equipamento_retirado_codigo)
    if equipamento_instalado_codigo:
        marcar_equipamento_instalado_utilizado(empresa, equipamento_instalado_codigo)

    registrar_valor_se_novo("empresa", empresa)
    registrar_valor_se_novo("tipo_servico", tipo_servico)
    registrar_valor_se_novo("tecnico", tecnico)

    return jsonify({"ok": True, "servico": servico.to_dict()})


@app.route("/api/servicos/<int:servico_id>/status", methods=["PATCH"])
@login_obrigatorio
def atualizar_status(servico_id):
    """Atalho rápido usado no celular: mudar só o status (Finalizada/Em andamento/Cancelado)."""
    servico = Servico.query.get_or_404(servico_id)
    if not pode_acessar_servico(servico):
        return jsonify({"erro": "Você não tem permissão para alterar este serviço."}), 403

    dados = request.get_json(force=True)
    novo_status = normalizar_status(dados.get("status"))
    if novo_status not in STATUS_OPCOES:
        return jsonify({"erro": "Status inválido."}), 400

    erro_equipamento = validar_equipamento_obrigatorio(
        novo_status, servico.tipo_servico, servico.empresa,
        servico.equipamento_retirado_codigo, servico.equipamento_instalado_codigo,
        servico.houve_troca_equipamento,
    )
    if erro_equipamento:
        return jsonify({"erro": erro_equipamento, "precisa_equipamento": True}), 400

    if novo_status == "Frustrado" and (servico.status != "Frustrado" or "valor" in dados):
        # A frustrada entra no Resumo com valor próprio: ele tem que ser informado.
        texto_valor = dados.get("valor")
        valor = validar_valor(texto_valor)
        if texto_valor is None or str(texto_valor).strip() == "" or valor is None:
            return jsonify({"erro": "Informe o valor da frustrada (0 se não houver).", "precisa_valor": True}), 400
        servico.valor = valor

    servico.status = novo_status
    db.session.commit()

    if novo_status == "Finalizada":
        if servico.equipamento_retirado_codigo:
            registrar_equipamento_retirado_no_estoque(servico.empresa, servico.equipamento_retirado_codigo)
        if servico.equipamento_instalado_codigo:
            marcar_equipamento_instalado_utilizado(servico.empresa, servico.equipamento_instalado_codigo)

    return jsonify({"ok": True, "servico": servico.to_dict()})


@app.route("/api/servicos/<int:servico_id>/observacoes", methods=["PATCH"])
@login_obrigatorio
def atualizar_observacoes(servico_id):
    servico = Servico.query.get_or_404(servico_id)
    if not pode_acessar_servico(servico):
        return jsonify({"erro": "Você não tem permissão para alterar este serviço."}), 403

    dados = request.get_json(force=True)
    servico.observacoes = (dados.get("observacoes") or "").strip()
    db.session.commit()
    return jsonify({"ok": True, "servico": servico.to_dict()})


@app.route("/api/servicos/<int:servico_id>", methods=["DELETE"])
@login_obrigatorio
def excluir_servico(servico_id):
    servico = Servico.query.get_or_404(servico_id)
    if not pode_acessar_servico(servico):
        return jsonify({"erro": "Você não tem permissão para excluir este serviço."}), 403

    db.session.delete(servico)
    db.session.commit()
    return jsonify({"ok": True})


@app.route("/api/servicos/<int:servico_id>/duplicar", methods=["POST"])
@login_obrigatorio
def duplicar_servico(servico_id):
    original = Servico.query.get_or_404(servico_id)
    if not pode_acessar_servico(original):
        return jsonify({"erro": "Você não tem permissão para duplicar este serviço."}), 403

    dados = request.get_json(force=True) or {}
    tecnico_sessao = tecnico_da_sessao()

    novo = Servico(
        data=validar_data(dados.get("data")) or original.data,
        horario=dados.get("horario", original.horario),
        periodo=dados.get("periodo") if dados.get("periodo") in PERIODO_OPCOES else original.periodo,
        placa=original.placa,
        cliente_nome=original.cliente_nome,
        cliente_telefone=original.cliente_telefone,
        veiculo=original.veiculo,
        tipo_servico=original.tipo_servico,
        empresa=original.empresa,
        endereco=original.endereco,
        tecnico=tecnico_sessao if tecnico_sessao is not None else original.tecnico,
        status="Agendado",
        valor=original.valor,
        observacoes="",
    )
    db.session.add(novo)
    db.session.commit()
    return jsonify({"ok": True, "servico": novo.to_dict()})


@app.route("/api/agenda/<data_str>")
@login_obrigatorio
def servicos_do_dia(data_str):
    """data_str no formato dd-mm-aaaa (compatível com URL)."""
    try:
        data_fmt = datetime.strptime(data_str, "%d-%m-%Y").strftime("%d/%m/%Y")
    except ValueError:
        return jsonify({"erro": "Data inválida."}), 400

    tecnico_filtro = resolver_filtro_tecnico()
    query = Servico.query.filter_by(data=data_fmt)
    if tecnico_filtro not in ("Todos", ""):
        query = query.filter_by(tecnico=tecnico_filtro)

    ORDEM_PERIODO = {"Manhã": 0, "Integral": 1, "Tarde": 2}
    servicos = query.all()
    servicos.sort(key=lambda s: ORDEM_PERIODO.get(s.periodo, 9))
    return jsonify([s.to_dict() for s in servicos])


@app.route("/api/agenda/mes/<int:ano>/<int:mes>")
@login_obrigatorio
def resumo_do_mes(ano, mes):
    """Retorna, por dia do mês, quantos serviços há e se estão todos finalizados/pendentes/cancelados."""
    tecnico_filtro = resolver_filtro_tecnico()
    # SQLite não indexa bem strings dd/mm/aaaa para extrair mês/ano, então filtramos em Python.
    todos = Servico.query.all()
    if tecnico_filtro not in ("Todos", ""):
        todos = [s for s in todos if s.tecnico == tecnico_filtro]

    por_dia = {}
    for s in todos:
        try:
            d = datetime.strptime(s.data, "%d/%m/%Y").date()
        except ValueError:
            continue
        if d.year != ano or d.month != mes:
            continue
        por_dia.setdefault(d.day, []).append(s.status)

    resultado = {}
    for dia, status_list in por_dia.items():
        if any(st in ("Agendado", "Em andamento") for st in status_list):
            situacao = "pendente"
        elif all(st == "Cancelado" for st in status_list):
            situacao = "cancelado"
        elif all(st in ("Frustrado", "Cancelado") for st in status_list):
            situacao = "frustrado"
        else:
            situacao = "finalizada"
        resultado[dia] = {"quantidade": len(status_list), "situacao": situacao, "status": sorted(set(status_list))}

    return jsonify(resultado)


@app.route("/api/proximos-7-dias")
@login_obrigatorio
def proximos_7_dias():
    """Serviços (não cancelados) de hoje até daqui a 7 dias. Técnico só vê os
    próprios, igual às outras rotas da agenda."""
    tecnico_filtro = resolver_filtro_tecnico()
    hoje = hoje_brasil()
    limite = hoje + timedelta(days=7)

    query = Servico.query.filter(Servico.status != "Cancelado")
    if tecnico_filtro not in ("Todos", ""):
        query = query.filter(Servico.tecnico == tecnico_filtro)

    ORDEM_PERIODO = {"Manhã": 0, "Integral": 1, "Tarde": 2}
    encontrados = []
    for s in query.all():
        try:
            d = datetime.strptime(s.data, "%d/%m/%Y").date()  # formato do banco: dd/mm/aaaa
        except (ValueError, TypeError):
            continue
        if hoje <= d <= limite:
            encontrados.append((d, ORDEM_PERIODO.get(s.periodo, 9), s))

    encontrados.sort(key=lambda item: (item[0], item[1]))
    servicos = [s.to_dict() for _, _, s in encontrados]
    return jsonify({"total": len(servicos), "servicos": servicos})


def servicos_do_resumo(ano, mes, empresa=""):
    """Serviços Finalizados e Frustrados (que também têm valor) do mês/ano, opcionalmente de uma
    empresa só. Técnico logado só enxerga os próprios. Ordenados por data."""
    query = Servico.query.filter(Servico.status.in_(["Finalizada", "Frustrado"]))
    tecnico_sessao = tecnico_da_sessao()
    if tecnico_sessao is not None:
        query = query.filter_by(tecnico=tecnico_sessao)
    if empresa:
        query = query.filter_by(empresa=empresa)

    ORDEM_PERIODO = {"Manhã": 0, "Integral": 1, "Tarde": 2}
    encontrados = []
    for s in query.all():
        try:
            d = datetime.strptime(s.data, "%d/%m/%Y").date()  # banco guarda dd/mm/aaaa
        except (ValueError, TypeError):
            continue
        if d.year == ano and d.month == mes:
            encontrados.append((d, ORDEM_PERIODO.get(s.periodo, 9), s.id, s))
    encontrados.sort(key=lambda item: item[:3])
    return [item[3] for item in encontrados]


COLUNAS_EXPORTACAO_ANTIGAS = [
    "ID", "Data", "Período", "Horário", "Placa", "Tipo de Serviço", "Empresa", "Endereço",
    "Técnico", "Status", "Valor", "Equipamento Retirado", "Equipamento Instalado",
    "Observações",
]
COLUNAS_EXPORTACAO = COLUNAS_EXPORTACAO_ANTIGAS + ["Nº da OS", "Cliente", "Telefone", "Veículo"]


def _limpar_para_excel(valor):
    """Remove caracteres de controle que o Excel não aceita (podem vir da
    leitura de PDF/foto de OS); sem isso, um campo sujo derruba a
    exportação inteira com erro 500 e nada é baixado."""
    if not isinstance(valor, str):
        return valor
    return "".join(c for c in valor if c in "\t\n\r" or ord(c) >= 0x20)


def _append_excel(ws, linha):
    ws.append([_limpar_para_excel(v) for v in linha])


def _estilizar_cabecalho(ws):
    for celula in ws[1]:
        celula.font = Font(bold=True, color="FFFFFF")
        celula.fill = PatternFill("solid", fgColor="2F5496")
    ws.freeze_panes = "A2"


@app.route("/api/servicos/exportar")
@login_obrigatorio
def exportar_servicos_excel():
    """Sem parâmetros: backup completo (todos os serviços visíveis para o
    usuário), no formato aceito pelo importador.
    Com ?ano=&mes= (e opcionalmente &empresa=): só os serviços finalizados e frustrados daquele
    mês — o mesmo recorte mostrado na tela de Resumo — com uma segunda aba
    contendo o total por técnico."""
    ano = request.args.get("ano", type=int)
    mes = request.args.get("mes", type=int)
    empresa = (request.args.get("empresa") or "").strip()
    relatorio_mensal = bool(ano and mes and 1 <= mes <= 12)

    if relatorio_mensal:
        servicos = servicos_do_resumo(ano, mes, empresa)
    else:
        tecnico_filtro = tecnico_da_sessao()
        query = Servico.query.order_by(Servico.id)
        if tecnico_filtro is not None:
            query = query.filter_by(tecnico=tecnico_filtro)
        servicos = query.all()

    wb = Workbook()
    ws = wb.active
    ws.title = "Serviços"
    _append_excel(ws, COLUNAS_EXPORTACAO)
    _estilizar_cabecalho(ws)

    for s in servicos:
        _append_excel(ws, [
            s.id, s.data, s.periodo or "", s.horario or "", s.placa or "", s.tipo_servico, s.empresa,
            s.endereco or "", s.tecnico or "", s.status, s.valor or 0.0,
            s.equipamento_retirado_codigo or "", s.equipamento_instalado_codigo or "",
            s.observacoes or "",
            s.numero_os or "", s.cliente_nome or "", s.cliente_telefone or "", s.veiculo or "",
        ])
    for linha in ws.iter_rows(min_row=2, min_col=11, max_col=11):
        linha[0].number_format = 'R$ #,##0.00'

    for i, coluna in enumerate(COLUNAS_EXPORTACAO, start=1):
        largura = max(len(coluna), 12) + 2
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = largura

    if relatorio_mensal:
        # Segunda aba com o resumo. Fica separada para a aba "Serviços"
        # continuar no formato que o importador aceita.
        resumo_ws = wb.create_sheet("Resumo")
        _append_excel(resumo_ws, [f"Resumo de {MESES_PT[mes - 1]}/{ano}" + (f" — {empresa}" if empresa else " — todas as empresas")])
        resumo_ws["A1"].font = Font(bold=True, size=13)
        _append_excel(resumo_ws, [])
        _append_excel(resumo_ws, ["Técnico", "Finalizados", "Frustrados", "Valor finalizados", "Valor frustrados", "Valor total"])
        for celula in resumo_ws[3]:
            celula.font = Font(bold=True, color="FFFFFF")
            celula.fill = PatternFill("solid", fgColor="2F5496")

        por_tecnico = {}
        for s in servicos:
            item = por_tecnico.setdefault(s.tecnico or "(sem técnico)", [0, 0, 0.0, 0.0])
            frustrado = int(s.status == "Frustrado")
            item[frustrado] += 1
            item[2 + frustrado] += s.valor or 0.0
        for tecnico, item in sorted(por_tecnico.items()):
            _append_excel(resumo_ws, [tecnico, *item, item[2] + item[3]])
        totais = [sum(item[i] for item in por_tecnico.values()) for i in range(4)]
        _append_excel(resumo_ws, ["Total", *totais, totais[2] + totais[3]])
        for celula in resumo_ws[resumo_ws.max_row]:
            celula.font = Font(bold=True)
        for linha in resumo_ws.iter_rows(min_row=4, min_col=4, max_col=6):
            for celula in linha:
                celula.number_format = 'R$ #,##0.00'
        resumo_ws.column_dimensions["A"].width = 28
        for coluna in "BCDEF":
            resumo_ws.column_dimensions[coluna].width = 18

        sufixo_empresa = "".join(c if c.isalnum() else "_" for c in empresa).strip("_")
        nome_arquivo = f"resumo_{ano}-{mes:02d}" + (f"_{sufixo_empresa}" if sufixo_empresa else "") + ".xlsx"
    else:
        nome_arquivo = f"backup_servicos_{datetime.now(FUSO_BRASIL).strftime('%Y-%m-%d_%Hh%M')}.xlsx"
        if usuario_atual_e_admin():
            # Backup do admin leva também estoque, listas, usuários (sem
            # senhas) e a caixa de OS novas — não só os serviços.
            ws_eq = wb.create_sheet("Equipamentos")
            _append_excel(ws_eq, ["ID", "Empresa", "Modelo", "Código", "Status", "Técnico", "Retirado em"])
            _estilizar_cabecalho(ws_eq)
            for e in Equipamento.query.order_by(Equipamento.empresa, Equipamento.codigo).all():
                d = e.to_dict()
                _append_excel(ws_eq, [e.id, d["empresa"], d["modelo"], d["codigo"], d["status"], d["tecnico"], d["retirado_em"]])

            ws_listas = wb.create_sheet("Listas")
            _append_excel(ws_listas, ["Categoria", "Valor"])
            _estilizar_cabecalho(ws_listas)
            for item in ListaValor.query.order_by(ListaValor.categoria, ListaValor.valor).all():
                _append_excel(ws_listas, [item.categoria, item.valor])

            ws_usuarios = wb.create_sheet("Usuários")
            _append_excel(ws_usuarios, ["ID", "Nome", "Usuário", "Perfil", "Técnico vinculado", "Ativo"])
            _estilizar_cabecalho(ws_usuarios)
            for u in Usuario.query.order_by(Usuario.nome).all():
                _append_excel(ws_usuarios, [u.id, u.nome, u.usuario, u.role, u.tecnico_nome or "", "Sim" if u.ativo else "Não"])

            ws_os = wb.create_sheet("OS novas")
            _append_excel(ws_os, ["ID", "Criada em", "Origem", "Arquivo", "Status", "Campos (JSON)", "Avisos (JSON)"])
            _estilizar_cabecalho(ws_os)
            for p in OSPendente.query.order_by(OSPendente.id).all():
                _append_excel(ws_os, [
                    p.id, p.criado_em.strftime("%d/%m/%Y %H:%M") if p.criado_em else "",
                    p.origem or "", p.nome_arquivo or "", p.status or "",
                    p.campos_json or "{}", p.avisos_json or "[]",
                ])

    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    return send_file(
        buffer, as_attachment=True, download_name=nome_arquivo,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@app.route("/api/servicos/importar", methods=["POST"])
@admin_obrigatorio
def importar_servicos_excel():
    """Restaura serviços a partir de um .xlsx gerado pelo próprio botão de
    exportar. ADICIONA os serviços do arquivo (não apaga nem substitui o que
    já existe) — pensado para restaurar dados após trocar de banco de dados."""
    arquivo = request.files.get("arquivo")
    if not arquivo:
        return jsonify({"erro": "Nenhum arquivo enviado."}), 400

    try:
        from openpyxl import load_workbook
        wb = load_workbook(arquivo, data_only=True)
        ws = wb.active
    except Exception:
        return jsonify({"erro": "Não consegui abrir esse arquivo. Confirme que é um .xlsx válido."}), 400

    linhas = list(ws.iter_rows(values_only=True))
    if not linhas:
        return jsonify({"erro": "Planilha vazia."}), 400

    cabecalho = [str(c or "").strip() for c in linhas[0]]
    cabecalho = cabecalho[:len(COLUNAS_EXPORTACAO)]
    while cabecalho and not cabecalho[-1]:
        cabecalho.pop()
    if cabecalho not in (COLUNAS_EXPORTACAO, COLUNAS_EXPORTACAO_ANTIGAS):
        return jsonify({
            "erro": "As colunas desse arquivo não batem com o formato esperado "
                    "(use um arquivo gerado pelo botão 'Exportar tudo para Excel')."
        }), 400

    importados = 0
    ignorados = 0
    for linha in linhas[1:]:
        if not linha or not any(linha):
            continue
        (_, data_str, periodo, horario, placa, tipo_servico, empresa, endereco,
         tecnico, status, valor, eq_retirado, eq_instalado, observacoes,
         numero_os, cliente_nome, cliente_telefone, veiculo) = (list(linha) + [None] * 18)[:18]

        data_valida = validar_data(str(data_str or "").strip())
        tipo_servico = str(tipo_servico or "").strip()
        empresa = str(empresa or "").strip()
        if not data_valida or not tipo_servico or not empresa:
            ignorados += 1
            continue

        valor_final = validar_valor(valor)
        if valor_final is None:
            valor_final = 0.0

        status_final = normalizar_status(str(status or "").strip())
        if status_final not in STATUS_OPCOES:
            status_final = "Agendado"

        servico = Servico(
            data=data_valida,
            periodo=str(periodo or "").strip() if str(periodo or "").strip() in PERIODO_OPCOES else "",
            horario=str(horario or "").strip(),
            placa=str(placa or "").strip().upper(),
            tipo_servico=tipo_servico,
            empresa=empresa,
            endereco=str(endereco or "").strip(),
            tecnico=str(tecnico or "").strip(),
            status=status_final,
            valor=valor_final,
            equipamento_retirado_codigo=str(eq_retirado or "").strip(),
            equipamento_instalado_codigo=str(eq_instalado or "").strip(),
            observacoes=str(observacoes or "").strip(),
        )
        aplicar_campos_da_os(servico, {
            "numero_os": numero_os, "cliente_nome": cliente_nome,
            "cliente_telefone": cliente_telefone, "veiculo": veiculo,
        })
        db.session.add(servico)
        importados += 1

        registrar_valor_se_novo("empresa", servico.empresa)
        registrar_valor_se_novo("tipo_servico", servico.tipo_servico)
        if servico.tecnico:
            registrar_valor_se_novo("tecnico", servico.tecnico)

    db.session.commit()

    return jsonify({"ok": True, "importados": importados, "ignorados": ignorados})


@app.route("/api/resumo/<int:ano>/<int:mes>")
@login_obrigatorio
def resumo_mensal(ano, mes):
    tecnico_sessao = tecnico_da_sessao()
    if tecnico_sessao is not None:
        tecnicos = [tecnico_sessao]
    else:
        tecnicos = [t for (t,) in db.session.query(ListaValor.valor).filter_by(categoria="tecnico").all()]

    empresa = (request.args.get("empresa") or "").strip()

    # Recorte da tela (respeita o filtro de empresa) e, para o gráfico por
    # empresa, o mês inteiro sem esse filtro — senão a pizza teria uma fatia só.
    servicos = servicos_do_resumo(ano, mes, empresa)
    servicos_todas_empresas = servicos if not empresa else servicos_do_resumo(ano, mes)

    def zerado():
        return {"finalizados": 0, "frustrados": 0, "valor": 0.0, "valor_frustrados": 0.0}

    contagem = {t: zerado() for t in tecnicos}
    for s in servicos:
        tecnico = s.tecnico or "(sem técnico)"
        item = contagem.setdefault(tecnico, zerado())
        if s.status == "Frustrado":
            item["frustrados"] += 1
            item["valor_frustrados"] += s.valor or 0.0
        else:
            item["finalizados"] += 1
        item["valor"] += s.valor or 0.0

    total_finalizados = sum(v["finalizados"] for v in contagem.values())
    total_valor = sum(v["valor"] for v in contagem.values())

    def agrupar(lista, campo, rotulo_vazio):
        grupos = {}
        for s in lista:
            nome = (getattr(s, campo) or "").strip() or rotulo_vazio
            item = grupos.setdefault(nome, {"nome": nome, "quantidade": 0, "valor": 0.0})
            item["quantidade"] += 1
            item["valor"] += s.valor or 0.0
        return sorted(grupos.values(), key=lambda i: (-i["valor"], -i["quantidade"], i["nome"]))

    return jsonify({
        "por_tecnico": [{"tecnico": t, **v} for t, v in sorted(contagem.items())],
        "total_finalizados": total_finalizados,
        "total_frustrados": sum(v["frustrados"] for v in contagem.values()),
        "total_valor": total_valor,
        "por_empresa": agrupar(servicos_todas_empresas, "empresa", "(sem empresa)"),
        "por_tipo": agrupar(servicos, "tipo_servico", "(sem tipo)"),
    })


# ----------------------------------------------------------------------
# API: Listas gerenciáveis (empresas, tipos de serviço, técnicos)
# ----------------------------------------------------------------------

@app.route("/api/listas/<categoria>", methods=["GET"])
@login_obrigatorio
def listar_valores(categoria):
    itens = ListaValor.query.filter_by(categoria=categoria).order_by(ListaValor.valor).all()
    return jsonify([i.valor for i in itens])


@app.route("/api/listas/<categoria>", methods=["POST"])
@login_obrigatorio
def adicionar_valor(categoria):
    if categoria == "tecnico" and not usuario_atual_e_admin():
        return jsonify({"erro": "Apenas administradores podem gerenciar a lista de técnicos."}), 403
    dados = request.get_json(force=True)
    valor = (dados.get("valor") or "").strip()
    if not valor:
        return jsonify({"erro": "Valor não pode ser vazio."}), 400
    registrar_valor_se_novo(categoria, valor)
    return jsonify({"ok": True})


@app.route("/api/listas/<categoria>/<valor>", methods=["DELETE"])
@login_obrigatorio
def remover_valor(categoria, valor):
    if categoria == "tecnico" and not usuario_atual_e_admin():
        return jsonify({"erro": "Apenas administradores podem gerenciar a lista de técnicos."}), 403
    item = ListaValor.query.filter_by(categoria=categoria, valor=valor).first()
    if item:
        db.session.delete(item)
        db.session.commit()
    return jsonify({"ok": True})


# ----------------------------------------------------------------------
# API: Estoque de equipamentos por empresa
# ----------------------------------------------------------------------

def buscar_ultima_os_do_equipamento(empresa, codigo):
    """Só para exibir informação (não decide mais o status) — retorna o serviço
    mais recente (não cancelado) que usou esse código, seja como retirado ou como
    um dos instalados (uma OS pode ter mais de um equipamento instalado)."""
    candidatos = (
        Servico.query.filter(Servico.empresa == empresa, Servico.status != "Cancelado")
        .order_by(Servico.id.desc()).all()
    )
    for servico in candidatos:
        if servico.equipamento_retirado_codigo == codigo:
            return servico
        if codigo in codigos_instalados_lista(servico.equipamento_instalado_codigo):
            return servico
    return None


@app.route("/api/estoque/<empresa>")
@login_obrigatorio
def listar_estoque(empresa):
    query = Equipamento.query.filter_by(empresa=empresa)
    tecnico_sessao = tecnico_da_sessao()
    if tecnico_sessao is not None:
        # Técnico só enxerga os equipamentos que estão com ele.
        query = query.filter_by(status=STATUS_COM_TECNICO, tecnico=tecnico_sessao)
    itens = query.order_by(Equipamento.codigo).all()
    resultado = []
    for item in itens:
        dados = item.to_dict()
        # Aparece como sugestão para instalar: em estoque ou já nas mãos do técnico.
        dados["disponivel"] = item.status in ("Disponível", STATUS_COM_TECNICO)
        servico_vinculado = buscar_ultima_os_do_equipamento(empresa, item.codigo)
        dados["os_vinculada"] = None
        if servico_vinculado:
            dados["os_vinculada"] = {
                "id": servico_vinculado.id,
                "data": servico_vinculado.data,
                "periodo": servico_vinculado.periodo,
                "tipo_servico": servico_vinculado.tipo_servico,
                "tecnico": servico_vinculado.tecnico,
                "status": servico_vinculado.status,
            }
        resultado.append(dados)
    return jsonify(resultado)


@app.route("/api/estoque/<int:item_id>/status", methods=["PATCH"])
@admin_obrigatorio
def mudar_status_equipamento(item_id):
    item = Equipamento.query.get_or_404(item_id)
    dados = request.get_json(force=True)
    novo_status = dados.get("status")
    if novo_status not in STATUS_ESTOQUE_OPCOES:
        return jsonify({"erro": "Status inválido."}), 400
    # Disponível/Utilizado/Indisponível tiram o equipamento das mãos do técnico.
    item.voltar_para_estoque(novo_status)
    db.session.commit()
    return jsonify({"ok": True, "item": item.to_dict()})


# --- Importação de equipamentos por XML (arquivo enviado pela empresa) ---

# Ordem de preferência quando um mesmo equipamento traz mais de um
# identificador (ex.: <id>1</id> junto com <codigo>EQ-100</codigo>):
# vale um código só por equipamento, o mais específico.
_PRIORIDADE_CODIGO_XML = [
    "codigo", "codigodoequipamento", "codigoequipamento", "idequipamento",
    "numerorastreador", "idrastreador", "patrimonio", "numeroserie",
    "numerodeserie", "serialnumber", "serie", "serial", "imei",
    "numeroequipamento", "rastreador", "identificador", "code", "cod",
    "numero", "id",
]
_CAMPOS_CODIGO_XML = set(_PRIORIDADE_CODIGO_XML)
_CAMPOS_FRACOS_XML = {"id", "numero", "cod", "code"}
_CAMPOS_MODELO_XML = {"modelo", "model", "modeloequipamento"}
_TAGS_EQUIPAMENTO_XML = {"equipamento", "item", "rastreador", "dispositivo", "device"}
_TAGS_CABECALHO_XML = {
    "empresa", "cliente", "fornecedor", "remetente", "destinatario",
    "cabecalho", "header",
}


def _nome_xml(nome):
    """Normaliza nome de tag/atributo: sem namespace, acento, caixa ou separador."""
    nome = (nome or "").rsplit("}", 1)[-1]
    return re.sub(r"[^a-z0-9]", "", normalizar_texto(nome))


def _modelo_do_elemento(elemento):
    for nome, valor in elemento.attrib.items():
        if _nome_xml(nome) in _CAMPOS_MODELO_XML and (valor or "").strip():
            return valor.strip()[:120]
    for filho in elemento:
        if _nome_xml(filho.tag) in _CAMPOS_MODELO_XML and (filho.text or "").strip():
            return filho.text.strip()[:120]
    return ""


def _candidatos_codigo_xml(elemento, pais, incluir_descendentes):
    """Códigos candidatos de um elemento: atributos dele e tags de código
    (filhas, ou descendentes quando é o bloco de um equipamento).
    Devolve [(prioridade, ordem, campo, codigo, modelo)]."""
    candidatos = []
    ordem = 0
    modelo = _modelo_do_elemento(elemento)
    for nome, valor in elemento.attrib.items():
        campo = _nome_xml(nome)
        if campo in _CAMPOS_CODIGO_XML and (valor or "").strip():
            candidatos.append((_PRIORIDADE_CODIGO_XML.index(campo), ordem,
                               campo, valor.strip()[:80], modelo))
            ordem += 1
    elementos = elemento.iter() if incluir_descendentes else list(elemento)
    for filho in elementos:
        if filho is elemento:
            continue
        campo = _nome_xml(filho.tag)
        valor = (filho.text or "").strip()
        if valor and len(filho) == 0 and campo in _CAMPOS_CODIGO_XML:
            candidatos.append((_PRIORIDADE_CODIGO_XML.index(campo), ordem,
                               campo, valor[:80],
                               modelo or _modelo_do_elemento(pais.get(filho, elemento))))
            ordem += 1
        for nome, valor_attr in filho.attrib.items():
            campo_attr = _nome_xml(nome)
            if campo_attr in _CAMPOS_CODIGO_XML and (valor_attr or "").strip():
                candidatos.append((_PRIORIDADE_CODIGO_XML.index(campo_attr), ordem,
                                   campo_attr, valor_attr.strip()[:80],
                                   _modelo_do_elemento(filho) or modelo))
                ordem += 1
    # <equipamento>EQ-100</equipamento>: o próprio texto é o código.
    valor_texto = (elemento.text or "").strip()
    if valor_texto and len(elemento) == 0 and _nome_xml(elemento.tag) in _TAGS_EQUIPAMENTO_XML:
        candidatos.append((0, ordem, "codigo", valor_texto[:80], modelo))
    return candidatos


def extrair_equipamentos_xml(conteudo):
    """Lê um XML de equipamentos em formatos variados e devolve
    (itens, repetidos): itens únicos [{codigo, modelo}] na ordem do arquivo.
    Aceita código como texto de tag ou atributo, com nomes comuns
    (codigo, id, numero_serie, patrimonio, imei etc.). Um equipamento com
    mais de um identificador conta uma vez só, pelo campo mais específico,
    e identificadores de cabeçalho (ex.: id da empresa) não viram equipamento."""
    import xml.etree.ElementTree as ET

    texto = conteudo.decode("utf-8-sig", errors="replace")
    if "<!DOCTYPE" in texto.upper() or "<!ENTITY" in texto.upper():
        raise ValueError("XML com DOCTYPE/ENTITY não é aceito por segurança.")
    raiz = ET.fromstring(conteudo)
    pais = {filho: pai for pai in raiz.iter() for filho in pai}

    def tem_ancestral(elemento, tags):
        atual = pais.get(elemento)
        while atual is not None:
            if _nome_xml(atual.tag) in tags:
                return True
            atual = pais.get(atual)
        return False

    brutos = []  # (campo, codigo, modelo)
    # 1) Blocos de equipamento (<equipamento>, <item>, <rastreador>...):
    #    um código por bloco, ignorando o resto do arquivo (cabeçalho etc.).
    blocos = [e for e in raiz.iter() if _nome_xml(e.tag) in _TAGS_EQUIPAMENTO_XML]
    blocos = [b for b in blocos if not any(
        outro is not b and tem_ancestral(outro, {_nome_xml(b.tag)}) and outro in list(b.iter())
        for outro in blocos)]
    for bloco in blocos:
        candidatos = _candidatos_codigo_xml(bloco, pais, incluir_descendentes=True)
        if candidatos:
            _, _, campo, codigo, modelo = min(candidatos)
            brutos.append((campo, codigo, modelo))

    if not brutos:
        # 2) Sem blocos reconhecidos: agrupa os códigos pelo elemento pai.
        #    Cada grupo é um equipamento (vale o campo mais específico),
        #    salvo lista plana (<codigos><codigo>a</codigo><codigo>b</codigo>),
        #    em que cada código repetido do mesmo campo é um equipamento.
        grupos = {}
        ordem_grupos = []

        def registrar(grupo, campo, codigo, modelo):
            if grupo not in grupos:
                grupos[grupo] = []
                ordem_grupos.append(grupo)
            grupos[grupo].append((_PRIORIDADE_CODIGO_XML.index(campo),
                                  len(grupos[grupo]), campo, codigo, modelo))

        for elemento in raiz.iter():
            modelo = _modelo_do_elemento(elemento)
            for nome, valor in elemento.attrib.items():
                campo = _nome_xml(nome)
                if campo in _CAMPOS_CODIGO_XML and (valor or "").strip():
                    registrar(elemento, campo, valor.strip()[:80], modelo)
            campo = _nome_xml(elemento.tag)
            valor = (elemento.text or "").strip()
            if valor and len(elemento) == 0 and campo in _CAMPOS_CODIGO_XML:
                pai = pais.get(elemento, elemento)
                registrar(pai, campo, valor[:80],
                          _modelo_do_elemento(pai))
        # Atributos da raiz e códigos soltos na raiz não são equipamentos
        # quando há códigos de verdade nos elementos de dentro.
        if len(ordem_grupos) > 1 and raiz in grupos and all(
                c[2] in _CAMPOS_FRACOS_XML for c in grupos[raiz]):
            del grupos[raiz]
            ordem_grupos.remove(raiz)
        for grupo in ordem_grupos:
            if tem_ancestral(grupo, _TAGS_CABECALHO_XML) or _nome_xml(grupo.tag) in _TAGS_CABECALHO_XML:
                continue
            candidatos = grupos[grupo]
            campos = [c[2] for c in candidatos]
            repetidos_campo = [campo for campo in set(campos) if campos.count(campo) > 1]
            if repetidos_campo:
                campo_lista = min(repetidos_campo, key=_PRIORIDADE_CODIGO_XML.index)
                for _, _, campo, codigo, modelo in candidatos:
                    if campo == campo_lista:
                        brutos.append((campo, codigo, modelo))
            else:
                _, _, campo, codigo, modelo = min(candidatos)
                brutos.append((campo, codigo, modelo))

    itens, vistos, repetidos = [], set(), 0
    for _campo, codigo, modelo in brutos:
        chave = codigo.casefold()
        if chave in vistos:
            repetidos += 1
            continue
        vistos.add(chave)
        itens.append({"codigo": codigo, "modelo": modelo})
    return itens, repetidos


@app.route("/api/estoque/importar-xml/analisar", methods=["POST"])
@admin_obrigatorio
def analisar_xml_equipamentos():
    """Lê o XML e devolve o resumo (novos x já existentes) sem gravar nada."""
    empresa = (request.form.get("empresa") or "").strip()
    arquivo = request.files.get("arquivo")
    if not empresa:
        return jsonify({"erro": "Selecione a empresa antes de importar."}), 400
    if not arquivo:
        return jsonify({"erro": "Nenhum arquivo enviado."}), 400
    conteudo = arquivo.read(5 * 1024 * 1024 + 1)
    if len(conteudo) > 5 * 1024 * 1024:
        return jsonify({"erro": "Arquivo muito grande (máximo 5 MB)."}), 400
    try:
        itens, repetidos = extrair_equipamentos_xml(conteudo)
    except Exception:
        return jsonify({"erro": "Não consegui ler esse arquivo. Confirme que é um XML válido."}), 400
    if not itens:
        return jsonify({
            "erro": "Não encontrei nenhum código de equipamento nesse XML. "
                    "Se o formato for diferente, mande um exemplo do arquivo para ajustarmos a leitura."
        }), 400
    if len(itens) > 5000:
        return jsonify({"erro": "Arquivo com equipamentos demais (máximo 5.000 por importação)."}), 400

    existentes = {
        e.codigo.casefold()
        for e in Equipamento.query.filter_by(empresa=empresa).all()
    }
    novos = [i for i in itens if i["codigo"].casefold() not in existentes]
    ja_existem = [i for i in itens if i["codigo"].casefold() in existentes]
    return jsonify({
        "empresa": empresa,
        "total": len(itens) + repetidos,
        "novos": novos,
        "ja_existem": ja_existem,
        "repetidos": repetidos,
    })


@app.route("/api/estoque/importar-xml", methods=["POST"])
@admin_obrigatorio
def importar_xml_equipamentos():
    """Importa os equipamentos confirmados na prévia, ignorando duplicados."""
    dados = request.get_json(force=True) or {}
    empresa = (dados.get("empresa") or "").strip()
    itens = dados.get("itens") or []
    if not empresa or not isinstance(itens, list) or not itens:
        return jsonify({"erro": "Empresa e equipamentos são obrigatórios."}), 400
    if len(itens) > 5000:
        return jsonify({"erro": "Equipamentos demais (máximo 5.000 por importação)."}), 400

    existentes = {
        e.codigo.casefold()
        for e in Equipamento.query.filter_by(empresa=empresa).all()
    }
    importados = ignorados = 0
    for item in itens:
        if not isinstance(item, dict):
            ignorados += 1
            continue
        codigo = str(item.get("codigo") or "").strip()[:80]
        if not codigo or codigo.casefold() in existentes:
            ignorados += 1
            continue
        existentes.add(codigo.casefold())
        db.session.add(Equipamento(
            empresa=empresa,
            modelo=str(item.get("modelo") or "").strip()[:120],
            codigo=codigo,
        ))
        importados += 1
    db.session.commit()
    return jsonify({"ok": True, "importados": importados, "ignorados": ignorados})


@app.route("/api/estoque", methods=["POST"])
@admin_obrigatorio
def criar_equipamento():
    dados = request.get_json(force=True)
    empresa = (dados.get("empresa") or "").strip()
    codigo = (dados.get("codigo") or "").strip()
    if not empresa or not codigo:
        return jsonify({"erro": "Empresa e ID do equipamento são obrigatórios."}), 400

    existente = Equipamento.query.filter_by(empresa=empresa, codigo=codigo).first()
    if existente:
        return jsonify({"erro": f'Já existe um equipamento com o ID "{codigo}" cadastrado nessa empresa.'}), 400

    item = Equipamento(empresa=empresa, modelo=(dados.get("modelo") or "").strip(), codigo=codigo)
    db.session.add(item)
    db.session.commit()
    return jsonify({"ok": True, "item": item.to_dict()})


@app.route("/api/estoque/<int:item_id>", methods=["PUT"])
@admin_obrigatorio
def atualizar_equipamento(item_id):
    item = Equipamento.query.get_or_404(item_id)
    dados = request.get_json(force=True)

    codigo = (dados.get("codigo") or "").strip()
    if not codigo:
        return jsonify({"erro": "ID do equipamento é obrigatório."}), 400

    existente = Equipamento.query.filter(
        Equipamento.empresa == item.empresa, Equipamento.codigo == codigo, Equipamento.id != item.id
    ).first()
    if existente:
        return jsonify({"erro": f'Já existe outro equipamento com o ID "{codigo}" cadastrado nessa empresa.'}), 400

    item.modelo = (dados.get("modelo") or "").strip()
    item.codigo = codigo
    db.session.commit()
    return jsonify({"ok": True, "item": item.to_dict()})


@app.route("/api/estoque/<int:item_id>", methods=["DELETE"])
@admin_obrigatorio
def excluir_equipamento(item_id):
    item = Equipamento.query.get_or_404(item_id)
    db.session.delete(item)
    db.session.commit()
    return jsonify({"ok": True})


# ----------------------------------------------------------------------
# API: Estoque do técnico (equipamentos que cada técnico retirou)
# ----------------------------------------------------------------------

def tecnico_alvo_do_estoque(nome_enviado):
    """Técnico logado: sempre ele mesmo (ignora o que veio da tela).
    Admin: o técnico escolhido na tela, que precisa estar na lista."""
    tecnico_sessao = tecnico_da_sessao()
    if tecnico_sessao is not None:
        return tecnico_sessao or None
    nome = (nome_enviado or "").strip()
    if nome and valor_existe_na_lista("tecnico", nome):
        return nome
    return None


@app.route("/api/meu-estoque")
@login_obrigatorio
def listar_meu_estoque():
    tecnico = tecnico_alvo_do_estoque(request.args.get("tecnico"))
    if not tecnico:
        return jsonify({"tecnico": "", "itens": []})
    itens = (
        Equipamento.query.filter_by(status=STATUS_COM_TECNICO, tecnico=tecnico)
        .order_by(Equipamento.empresa, Equipamento.codigo).all()
    )
    return jsonify({"tecnico": tecnico, "itens": [i.to_dict() for i in itens]})


@app.route("/api/meu-estoque/retirar", methods=["POST"])
@login_obrigatorio
def retirar_equipamento():
    """O técnico lê o código de barras (ou digita o ID) e o equipamento sai do
    estoque principal para o estoque dele. Se o mesmo código existir em mais
    de uma empresa, devolve a lista para a tela perguntar qual é."""
    dados = request.get_json(force=True) or {}
    tecnico = tecnico_alvo_do_estoque(dados.get("tecnico"))
    if not tecnico:
        return jsonify({"erro": "Escolha o técnico que está retirando o equipamento."}), 400

    codigo = (dados.get("codigo") or "").strip()
    if not codigo:
        return jsonify({"erro": "Leia ou digite o código do equipamento."}), 400

    query = Equipamento.query.filter_by(codigo=codigo)
    empresa = (dados.get("empresa") or "").strip()
    if empresa:
        query = query.filter_by(empresa=empresa)
    encontrados = query.order_by(Equipamento.empresa).all()

    if not encontrados:
        return jsonify({
            "erro": f'O código "{codigo}" não está cadastrado no estoque. '
                    f"Peça para o administrador cadastrar antes de retirar."
        }), 404
    if len(encontrados) > 1:
        return jsonify({
            "escolher_empresa": True,
            "codigo": codigo,
            "empresas": [e.empresa for e in encontrados],
        }), 409

    item = encontrados[0]
    if item.status == STATUS_COM_TECNICO:
        if item.tecnico == tecnico:
            return jsonify({"erro": f'O equipamento "{codigo}" já está no estoque de {tecnico}.'}), 400
        return jsonify({
            "erro": f'O equipamento "{codigo}" já está com {item.tecnico}. '
                    f"Ele precisa devolver antes (ou o administrador)."
        }), 400
    if item.status == "Utilizado":
        return jsonify({"erro": f'O equipamento "{codigo}" consta como já instalado em um cliente.'}), 400
    if item.status == "Indisponível":
        return jsonify({"erro": f'O equipamento "{codigo}" está Indisponível (aguardando inspeção).'}), 400

    item.status = STATUS_COM_TECNICO
    item.tecnico = tecnico
    item.retirado_em = datetime.now(FUSO_BRASIL).replace(tzinfo=None)
    db.session.commit()
    return jsonify({"ok": True, "item": item.to_dict()})


@app.route("/api/meu-estoque/<int:item_id>/devolver", methods=["POST"])
@login_obrigatorio
def devolver_equipamento(item_id):
    """Devolve ao estoque principal (Disponível) um equipamento que estava com o técnico."""
    item = Equipamento.query.get_or_404(item_id)
    tecnico_sessao = tecnico_da_sessao()
    if item.status != STATUS_COM_TECNICO:
        return jsonify({"erro": "Esse equipamento não está com nenhum técnico."}), 400
    if tecnico_sessao is not None and item.tecnico != tecnico_sessao:
        return jsonify({"erro": "Esse equipamento não está com você."}), 403
    item.voltar_para_estoque("Disponível")
    db.session.commit()
    return jsonify({"ok": True, "item": item.to_dict()})


# ----------------------------------------------------------------------
# API: Usuários (contas de acesso) - apenas administradores
# ----------------------------------------------------------------------

@app.route("/api/usuarios")
@admin_obrigatorio
def listar_usuarios():
    usuarios = Usuario.query.order_by(Usuario.nome).all()
    return jsonify([u.to_dict() for u in usuarios])


@app.route("/api/usuarios", methods=["POST"])
@admin_obrigatorio
def criar_usuario():
    dados = request.get_json(force=True)
    nome = (dados.get("nome") or "").strip()
    usuario_login = (dados.get("usuario") or "").strip().lower()
    senha = dados.get("senha") or ""
    role = dados.get("role") if dados.get("role") in ("admin", "tecnico") else "tecnico"
    tecnico_nome = (dados.get("tecnico_nome") or "").strip()

    if not nome or not usuario_login or not senha:
        return jsonify({"erro": "Nome, usuário e senha são obrigatórios."}), 400
    if len(senha) < 4:
        return jsonify({"erro": "A senha precisa ter pelo menos 4 caracteres."}), 400
    if role == "tecnico" and not tecnico_nome:
        return jsonify({"erro": "Informe qual Técnico (da lista) essa conta representa."}), 400

    if Usuario.query.filter_by(usuario=usuario_login).first():
        return jsonify({"erro": f'Já existe uma conta com o usuário "{usuario_login}".'}), 400

    novo = Usuario(
        nome=nome, usuario=usuario_login, senha_hash=generate_password_hash(senha),
        role=role, tecnico_nome=tecnico_nome if role == "tecnico" else "",
    )
    db.session.add(novo)
    db.session.commit()

    if role == "tecnico":
        registrar_valor_se_novo("tecnico", tecnico_nome)

    return jsonify({"ok": True, "usuario": novo.to_dict()})


@app.route("/api/usuarios/<int:usuario_id>", methods=["PUT"])
@admin_obrigatorio
def atualizar_usuario(usuario_id):
    usuario = Usuario.query.get_or_404(usuario_id)
    dados = request.get_json(force=True)

    nome = (dados.get("nome") or "").strip()
    role = dados.get("role") if dados.get("role") in ("admin", "tecnico") else usuario.role
    tecnico_nome = (dados.get("tecnico_nome") or "").strip()

    if not nome:
        return jsonify({"erro": "Nome é obrigatório."}), 400
    if role == "tecnico" and not tecnico_nome:
        return jsonify({"erro": "Informe qual Técnico (da lista) essa conta representa."}), 400

    usuario.nome = nome
    usuario.role = role
    usuario.tecnico_nome = tecnico_nome if role == "tecnico" else ""
    usuario.ativo = bool(dados.get("ativo", usuario.ativo))

    nova_senha = dados.get("senha") or ""
    if nova_senha:
        if len(nova_senha) < 4:
            return jsonify({"erro": "A senha precisa ter pelo menos 4 caracteres."}), 400
        usuario.senha_hash = generate_password_hash(nova_senha)

    db.session.commit()

    if role == "tecnico" and tecnico_nome:
        registrar_valor_se_novo("tecnico", tecnico_nome)

    return jsonify({"ok": True, "usuario": usuario.to_dict()})


@app.route("/api/usuarios/<int:usuario_id>", methods=["DELETE"])
@admin_obrigatorio
def excluir_usuario(usuario_id):
    if usuario_id == session.get("user_id"):
        return jsonify({"erro": "Você não pode excluir a própria conta enquanto está logado nela."}), 400
    usuario = Usuario.query.get_or_404(usuario_id)
    db.session.delete(usuario)
    db.session.commit()
    return jsonify({"ok": True})


whatsapp_bot.registrar_rotas(app, sys.modules[__name__])


# ----------------------------------------------------------------------
# Inicialização
# ----------------------------------------------------------------------

def adicionar_colunas_que_faltam():
    """db.create_all() cria tabelas novas, mas não adiciona colunas novas em
    tabelas que já existem. Aqui adicionamos as que faltarem, sem apagar dados
    (funciona tanto no SQLite quanto no Postgres)."""
    from sqlalchemy import inspect, text
    colunas_novas = {
        "servicos": [
            ("numero_os", "VARCHAR(40) DEFAULT ''"),
            ("cliente_nome", "VARCHAR(150) DEFAULT ''"),
            ("cliente_telefone", "VARCHAR(30) DEFAULT ''"),
            ("veiculo", "VARCHAR(150) DEFAULT ''"),
        ],
        "equipamentos": [
            ("tecnico", "VARCHAR(80) DEFAULT ''"),
            ("retirado_em", "TIMESTAMP"),
        ],
        "whatsapp_autorizados": [("tecnico", "VARCHAR(80) DEFAULT ''")],
    }
    inspetor = inspect(db.engine)
    for tabela, colunas in colunas_novas.items():
        existentes = {c["name"] for c in inspetor.get_columns(tabela)}
        for nome, tipo in colunas:
            if nome not in existentes:
                db.session.execute(text(f"ALTER TABLE {tabela} ADD COLUMN {nome} {tipo}"))
                db.session.commit()
                print(f"Coluna '{nome}' adicionada em '{tabela}'.")


def migrar_status_finalizada():
    """Converte registros antigos com status "Feito" para "Finalizada",
    sem apagar nem mover nenhum dado (SQLite e Postgres)."""
    from sqlalchemy import text
    resultado = db.session.execute(
        text("UPDATE servicos SET status = :novo WHERE status = :antigo"),
        {"novo": "Finalizada", "antigo": STATUS_ANTIGO_FINALIZADA},
    )
    db.session.commit()
    if resultado.rowcount:
        print(f"{resultado.rowcount} serviço(s) convertido(s) de 'Feito' para 'Finalizada'.")


with app.app_context():
    db.create_all()
    adicionar_colunas_que_faltam()
    migrar_status_finalizada()
    if Usuario.query.count() == 0:
        if EM_PRODUCAO and not os.environ.get("ADMIN_SENHA"):
            raise RuntimeError(
                "Defina a variável de ambiente ADMIN_SENHA para criar a primeira "
                "conta admin (a senha padrão só é aceita em teste local)."
            )
        admin_inicial = Usuario(
            nome="Administrador", usuario=ADMIN_INICIAL_USUARIO,
            senha_hash=generate_password_hash(ADMIN_INICIAL_SENHA), role="admin",
        )
        db.session.add(admin_inicial)
        db.session.commit()
        print(
            f"Conta admin inicial criada: usuário '{ADMIN_INICIAL_USUARIO}'. "
            f"Entre e crie as demais contas na aba Usuários."
        )


if __name__ == "__main__":
    porta = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=porta, debug=True)
