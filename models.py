"""Modelos de dados do Agenda Autoservice (versão web)."""

import json
from datetime import datetime
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

STATUS_OPCOES = ["Agendado", "Em andamento", "Finalizada", "Frustrado", "Cancelado"]
# Nome antigo do status finalizado, ainda aceito na importação de backups
# antigos e convertido automaticamente nos registros já existentes.
STATUS_ANTIGO_FINALIZADA = "Feito"


def normalizar_status(status):
    """Converte o nome antigo do status finalizado para o nome atual."""
    return "Finalizada" if status == STATUS_ANTIGO_FINALIZADA else status
HORARIOS_OPCOES = ["08:00", "09:00", "10:00", "11:00", "12:00", "13:00", "14:00", "15:00", "16:00", "17:00"]
PERIODO_OPCOES = ["Manhã", "Integral", "Tarde"]


def codigos_instalados_lista(texto):
    """Converte o texto guardado no banco (códigos separados por vírgula) numa lista,
    sem vazios e sem repetições, preservando a ordem em que foram informados."""
    codigos = []
    for parte in (texto or "").split(","):
        parte = parte.strip()
        if parte and parte not in codigos:
            codigos.append(parte)
    return codigos


def codigos_instalados_texto(lista):
    """Converte uma lista de códigos no texto guardado no banco (separados por vírgula)."""
    codigos = []
    for item in lista or []:
        item = (item or "").strip()
        if item and item not in codigos:
            codigos.append(item)
    return ",".join(codigos)

class Usuario(db.Model):
    __tablename__ = "usuarios"

    id = db.Column(db.Integer, primary_key=True)
    nome = db.Column(db.String(80), nullable=False)
    usuario = db.Column(db.String(50), unique=True, nullable=False)
    senha_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="tecnico")  # "admin" ou "tecnico"
    tecnico_nome = db.Column(db.String(80), default="")  # só usado quando role == "tecnico"
    ativo = db.Column(db.Boolean, default=True)
    criado_em = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            "id": self.id,
            "nome": self.nome,
            "usuario": self.usuario,
            "role": self.role,
            "tecnico_nome": self.tecnico_nome or "",
            "ativo": bool(self.ativo),
        }


class Servico(db.Model):
    __tablename__ = "servicos"

    id = db.Column(db.Integer, primary_key=True)
    data = db.Column(db.String(10), nullable=False)  # dd/mm/aaaa
    horario = db.Column(db.String(5), default="")     # HH:MM (mantido por compatibilidade)
    periodo = db.Column(db.String(20), default="")     # Manhã / Integral / Tarde
    placa = db.Column(db.String(10), default="")
    tipo_servico = db.Column(db.String(80), nullable=False)
    empresa = db.Column(db.String(120), nullable=False)
    endereco = db.Column(db.String(200), default="")
    tecnico = db.Column(db.String(80), default="")
    status = db.Column(db.String(20), default="Agendado")
    valor = db.Column(db.Float, default=0.0)
    observacoes = db.Column(db.Text, default="")
    equipamento_retirado_codigo = db.Column(db.String(80), default="")
    equipamento_instalado_codigo = db.Column(db.String(80), default="")
    houve_troca_equipamento = db.Column(db.Boolean, default=None, nullable=True)
    # Dados que vêm da OS da empresa (preenchidos à mão ou pela importação do PDF).
    numero_os = db.Column(db.String(40), default="")
    cliente_nome = db.Column(db.String(150), default="")
    cliente_telefone = db.Column(db.String(30), default="")
    veiculo = db.Column(db.String(150), default="")
    criado_em = db.Column(db.DateTime, default=datetime.utcnow)
    atualizado_em = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self):
        return {
            "id": self.id,
            "data": self.data,
            "horario": self.horario or "",
            "periodo": self.periodo or "",
            "placa": self.placa,
            "tipo_servico": self.tipo_servico,
            "empresa": self.empresa,
            "endereco": self.endereco or "",
            "tecnico": self.tecnico or "",
            "status": self.status,
            "valor": self.valor or 0.0,
            "observacoes": self.observacoes or "",
            "equipamento_retirado_codigo": self.equipamento_retirado_codigo or "",
            # Mantido por compatibilidade (telas antigas liam um único código).
            "equipamento_instalado_codigo": self.equipamento_instalado_codigo or "",
            # Instalação/Manutenção podem ter mais de um equipamento instalado;
            # os códigos ficam guardados juntos no banco, separados por vírgula.
            "equipamento_instalado_codigos": codigos_instalados_lista(self.equipamento_instalado_codigo),
            "houve_troca_equipamento": self.houve_troca_equipamento,
            "numero_os": self.numero_os or "",
            "cliente_nome": self.cliente_nome or "",
            "cliente_telefone": self.cliente_telefone or "",
            "veiculo": self.veiculo or "",
        }


# Status que o admin escolhe direto na tela de Estoque.
STATUS_ESTOQUE_OPCOES = ["Disponível", "Utilizado", "Indisponível"]
# Status automático quando um técnico retira o equipamento lendo o código.
STATUS_COM_TECNICO = "Com técnico"


class Equipamento(db.Model):
    __tablename__ = "equipamentos"

    id = db.Column(db.Integer, primary_key=True)
    empresa = db.Column(db.String(120), nullable=False)
    modelo = db.Column(db.String(120), default="")
    codigo = db.Column(db.String(80), nullable=False)  # ID/número de série/patrimônio do equipamento
    status = db.Column(db.String(20), default="Disponível")
    # Técnico que está com o equipamento (só vale quando status == "Com técnico").
    tecnico = db.Column(db.String(80), default="")
    retirado_em = db.Column(db.DateTime, nullable=True)  # horário de Brasília
    atualizado_em = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self):
        com_tecnico = self.status == STATUS_COM_TECNICO
        return {
            "id": self.id,
            "empresa": self.empresa,
            "modelo": self.modelo or "",
            "codigo": self.codigo,
            "status": self.status or "Disponível",
            "tecnico": (self.tecnico or "") if com_tecnico else "",
            "retirado_em": self.retirado_em.strftime("%d/%m/%Y %H:%M")
            if (com_tecnico and self.retirado_em) else "",
        }

    def voltar_para_estoque(self, novo_status):
        """Muda o status e, se o equipamento saiu das mãos do técnico, limpa o vínculo."""
        self.status = novo_status
        if novo_status != STATUS_COM_TECNICO:
            self.tecnico = ""
            self.retirado_em = None


class ListaValor(db.Model):
    """Guarda as opções pré-definidas: empresas, tipos de serviço, técnicos."""
    __tablename__ = "listas_valores"

    id = db.Column(db.Integer, primary_key=True)
    categoria = db.Column(db.String(20), nullable=False)  # 'empresa', 'tipo_servico', 'tecnico'
    valor = db.Column(db.String(120), nullable=False)

    __table_args__ = (db.UniqueConstraint("categoria", "valor", name="uq_categoria_valor"),)


class OSPendente(db.Model):
    """Caixa de entrada "OS novas": OS lidas de PDF/foto (ou, no futuro, trazidas
    do portal da empresa) que ainda precisam ser conferidas antes de entrar na agenda."""
    __tablename__ = "os_pendentes"

    id = db.Column(db.Integer, primary_key=True)
    criado_em = db.Column(db.DateTime, default=datetime.utcnow)
    origem = db.Column(db.String(30), default="upload")       # upload / ia / robô de cada portal
    nome_arquivo = db.Column(db.String(200), default="")
    chave = db.Column(db.String(200), default="", index=True)  # evita trazer a mesma OS duas vezes
    campos_json = db.Column(db.Text, default="{}")
    avisos_json = db.Column(db.Text, default="[]")
    status = db.Column(db.String(20), default="nova")         # nova / importada / descartada
    servico_id = db.Column(db.Integer, nullable=True)

    @property
    def campos(self):
        try:
            return json.loads(self.campos_json or "{}")
        except ValueError:
            return {}

    @property
    def avisos(self):
        try:
            return json.loads(self.avisos_json or "[]")
        except ValueError:
            return []

    def to_dict(self):
        return {
            "id": self.id,
            "origem": self.origem,
            "nome_arquivo": self.nome_arquivo or "",
            "campos": self.campos,
            "avisos": self.avisos,
            "status": self.status,
            "servico_id": self.servico_id,
            "criado_em": self.criado_em.strftime("%d/%m/%Y %H:%M") if self.criado_em else "",
        }


class WhatsAppMensagem(db.Model):
    """Mensagens já vistas pelo bot (para não tratar a mesma duas vezes) e, nas
    perguntas que ele fez, qual OS pendente cada uma se refere."""
    __tablename__ = "whatsapp_mensagens"

    id = db.Column(db.Integer, primary_key=True)
    wa_id = db.Column(db.String(200), unique=True, nullable=False)
    numero = db.Column(db.String(20), default="", index=True)
    pendente_id = db.Column(db.Integer, nullable=True)
    criado_em = db.Column(db.DateTime, default=datetime.utcnow)


class WhatsAppAutorizado(db.Model):
    """Quem pode mandar serviço para o bot do WhatsApp."""
    __tablename__ = "whatsapp_autorizados"

    id = db.Column(db.Integer, primary_key=True)
    nome = db.Column(db.String(80), default="")
    numero = db.Column(db.String(20), unique=True, nullable=False)  # 55 + DDD + 8 dígitos (sem o 9)
    tecnico = db.Column(db.String(80), default="")  # quem é na lista de técnicos

    def to_dict(self):
        n = self.numero
        return {"id": self.id, "nome": self.nome or "", "tecnico": self.tecnico or "", "numero": f"({n[2:4]}) {'9' if n[4] in '6789' else ''}{n[4:8]}-{n[8:]}"}


class WhatsAppConversa(db.Model):
    """O que o bot perguntou por último a cada número e está esperando resposta."""
    __tablename__ = "whatsapp_conversas"

    numero = db.Column(db.String(20), primary_key=True)
    acao_json = db.Column(db.Text, default="{}")
    atualizado_em = db.Column(db.DateTime, nullable=False)  # horário de Brasília
