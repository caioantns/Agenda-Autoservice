"""Comandos do bot do WhatsApp: consultar a agenda, fechar serviço e registrar
o equipamento pela foto da etiqueta.

A conversa em andamento de cada número (ex.: "mande a foto do instalado") fica
em WhatsAppConversa e vale por 30 minutos. As regras de equipamento e estoque
são as mesmas do site (vêm de app.py, recebido aqui como `ag`)."""

import io
import json
import re
from datetime import timedelta

from models import db, Equipamento, Servico, WhatsAppConversa

VALIDADE = timedelta(minutes=30)
ABERTOS = ("Agendado", "Em andamento")
PLACA = r"\b([A-Za-z]{3})[- ]?(\d[A-Za-z0-9]\d{2})\b"
VERBOS = [
    ("Finalizada", r"feit[oa]|finaliz\w+|conclui\w*|fecha\w*|fechei|terminei|terminad[oa]|pronto"),
    ("Em andamento", r"em andamento|iniciei|iniciar|cheguei|comecei|comecar"),
    ("Frustrado", r"frustrad[oa]|frustrou"),
]
SIM = {"sim", "s", "isso", "pode", "ok", "claro", "confirmo", "pode sim", "fecha", "fechar", "pode fechar"}
NAO = {"nao", "n", "ainda nao", "nao pode", "nao houve", "sem troca"}
AJUDA = """🤖 *O que eu faço*

*Agendar:* mande a OS em PDF ou texto.
*Consultar:* "meus serviços", "serviços de amanhã", "o que o Marcus tem na sexta" ou só a placa.
*Fechar:* "ABC1D23 feito" (ou "em andamento").
*Frustrada:* "ABC1D23 frustrado 50". Sem o valor, eu pergunto.
*Equipamento:* foto da etiqueta com a placa na legenda. Se escrever "feito" junto, já fecho o serviço.

Para desistir de uma pergunta minha, responda "cancelar"."""


# ---------------------------------------------------------------- Código de barras

def imei_valido(codigo):
    if not re.fullmatch(r"\d{15}", codigo):
        return False
    soma = 0
    for i, d in enumerate(map(int, codigo)):
        d *= 1 + i % 2
        soma += d - 9 if d > 9 else d
    return soma % 10 == 0


def ler_valor(texto):
    """"50", "R$ 50,00", "1.500", "sem valor" -> número; None se não é um valor."""
    t = (texto or "").strip().lower().strip(" .!")
    if t in ("sem valor", "nada", "zero", "nao", "não"):
        return 0.0
    m = re.fullmatch(r"(?:r\$\s*)?(\d{1,3}(?:\.\d{3})+|\d{1,6})(?:[.,](\d{1,2}))?\s*(?:reais|real)?", t)
    return float(f"{m.group(1).replace('.', '')}.{m.group(2) or 0}") if m else None


def ler_codigo_de_barras(conteudo):
    """Código da etiqueta na foto, ou "". Tenta também a foto inclinada."""
    try:
        import zxingcpp
        from PIL import Image, ImageOps
        imagem = ImageOps.exif_transpose(Image.open(io.BytesIO(conteudo))).convert("L")
    except Exception as e:
        print(f"Foto não pôde ser lida ({type(e).__name__}: {e}).", flush=True)
        return ""
    imagem.thumbnail((2400, 2400))
    menor = imagem.copy()
    menor.thumbnail((1600, 1600))
    for angulo in (0, -8, 8, -16, 16, -24, 24, -32, 32, -40, 40):
        for base in (imagem, menor):
            girada = base.rotate(angulo, expand=True, resample=Image.BICUBIC) if angulo else base
            codigos = [c.text.strip() for c in zxingcpp.read_barcodes(girada) if c.text.strip()]
            if codigos:
                return next((c for c in codigos if imei_valido(c)), codigos[0])[:80]
    return ""


class Comandos:
    def __init__(self, ag, achar_data):
        self.ag, self.achar_data = ag, achar_data

    # ------------------------------------------------------------ Conversa

    def _agora(self):
        return self.ag.datetime.now(self.ag.FUSO_BRASIL).replace(tzinfo=None)

    def conversa(self, numero):
        c = db.session.get(WhatsAppConversa, numero)
        return json.loads(c.acao_json) if c and self._agora() - c.atualizado_em < VALIDADE else None

    def guardar(self, numero, acao):
        c = db.session.get(WhatsAppConversa, numero) or WhatsAppConversa(numero=numero)
        c.acao_json, c.atualizado_em = json.dumps(acao, ensure_ascii=False), self._agora()
        db.session.add(c)
        db.session.commit()

    def esquecer(self, numero):
        WhatsAppConversa.query.filter_by(numero=numero).delete()
        db.session.commit()

    def perguntar(self, numero, acao, falta, texto):
        acao["falta"] = falta
        self.guardar(numero, acao)
        return texto

    # ------------------------------------------------------------ Entrada

    def tratar_foto(self, numero, eu, codigo, legenda):
        acao = self.conversa(numero) or {}
        placa, status, _ = self.interpretar(legenda)
        if placa:
            acao = {"placa": placa}   # legenda com placa começa um assunto novo
        if acao.get("falta") in ("sim_cadastrar", "sim_usado"):
            acao.pop("cadastrar", None)
            acao.pop("usado_ok", None)   # mandou outra foto no lugar da anterior
        acao["codigo"] = codigo
        if status:
            acao["status"] = status
        if status == "Frustrado":
            acao["valor"] = self.valor_junto(legenda)
        return self.avancar(numero, eu, acao)

    def valor_junto(self, texto):
        """Valor escrito na mesma mensagem: "ABC1D23 frustrado 50"."""
        resto = re.sub(PLACA, " ", texto or "")
        m = re.search(r"frustr\w*\W*(?:valor|de|por|com)?\s*((?:r\$\s*)?\d[\d.,]*(?:\s*reais)?|sem valor)\s*$", resto, re.I)
        return ler_valor(m.group(1)) if m else None

    def interpretar(self, texto):
        t = self.ag.normalizar_texto(texto)
        m = re.search(PLACA, texto or "")
        status = next((s for s, padrao in VERBOS if re.search(rf"\b(?:{padrao})\b", t)), "")
        if re.search(r"\bnao\b", t):
            status = ""
        codigo = re.search(r"\b\d{14,20}\b", t)
        return "".join(m.groups()).upper() if m else "", status, codigo.group(0) if codigo else ""

    def tratar_texto(self, numero, eu, texto):
        """Resposta do comando, ou None se a mensagem não é um comando."""
        if len(texto) > 100 or ":" in texto or "\n" in texto.strip():
            return None
        t = self.ag.normalizar_texto(texto).strip(" .!?")
        if t in ("ajuda", "menu", "comandos", "o que voce faz"):
            return AJUDA
        acao = self.conversa(numero)
        if acao and t in ("cancelar", "deixa", "esquece", "deixa pra la"):
            self.esquecer(numero)
            return "Ok, deixei como estava."
        consulta = self.consultar(eu, t)
        if consulta:
            return consulta

        placa, status, codigo = self.interpretar(texto)
        # Fora de uma conversa, só vale frase curta: "ABC1D23 feito".
        sobra = re.sub(PLACA, "", texto).split()
        if acao:
            if status == "Frustrado":
                acao["valor"] = self.valor_junto(texto)
            if self.responder_pergunta(acao, t, placa, status, codigo):
                return self.avancar(numero, eu, acao)
            if not placa and len(t.split()) <= 3 and t not in ("obrigado", "obrigada", "valeu", "bom dia", "boa tarde", "boa noite"):
                return f"Não entendi. {acao.get('pergunta') or 'Responda a pergunta acima'} Ou diga *cancelar*."
        if placa and (status or codigo) and len(sobra) <= 8:
            return self.avancar(numero, eu, {"placa": placa, "status": status, "codigo": codigo,
                                             "valor": self.valor_junto(texto)})
        if placa and not sobra:
            return self.mostrar_placa(placa)
        if status and len(sobra) <= 3:
            return self.avancar(numero, eu, {"status": status, "codigo": codigo, "valor": self.valor_junto(texto)})
        return None

    def responder_pergunta(self, acao, t, placa, status, codigo):
        """Encaixa a resposta na conversa. False se não serve para a pergunta."""
        falta = acao.get("falta")
        if placa:
            if falta != "servico":
                return False
            acao["placa"] = placa
            acao["status"] = status or acao.get("status", "")
            acao["codigo"] = codigo or acao.get("codigo", "")
            acao.pop("opcoes", None)
            return True
        if falta == "servico":
            opcoes = acao.get("opcoes") or []
            if t.isdigit() and 0 < int(t) <= len(opcoes):
                acao["servico_id"] = opcoes[int(t) - 1]
                return True
            return False
        if falta == "valor":
            acao["valor"] = ler_valor(t)
            return acao["valor"] is not None
        if falta in ("instalado", "retirado"):
            m = re.fullmatch(r"(?=.*\d)[a-z0-9-]{4,40}", t)
            if m and t not in SIM | NAO:
                acao["codigo"] = codigo or t.upper()
                return True
            return False
        if falta == "qual":
            if t in ("1", "instalado", "novo", "o instalado", "instalei"):
                acao["destino"] = "instalado"
            elif t in ("2", "retirado", "antigo", "o retirado", "retirei"):
                acao["destino"] = "retirado"
            else:
                return False
            return True
        sim, nao = t in SIM or (falta == "fechar" and status == "Finalizada"), t in NAO
        if not (sim or nao):
            return False
        if falta == "troca":
            acao["troca"] = sim
        elif falta == "fechar":
            acao["status"] = "Finalizada" if sim else "manter"
        elif falta == "sim_cadastrar":
            acao["cadastrar"] = sim
        elif falta == "sim_usado":
            acao["usado_ok"] = sim
        return True

    # ------------------------------------------------------------ Fechar serviço

    def linha(self, s):
        return " · ".join(x for x in (s.placa, s.tipo_servico, s.cliente_nome, f"{s.data} {s.periodo}".strip()) if x)

    def escolher(self, numero, acao, servicos, titulo):
        servicos = self.ag.ordenar_servicos(servicos)[:10]
        acao["opcoes"] = [s.id for s in servicos]
        acao["pergunta"] = "Responda o número do serviço ou a placa."
        return self.perguntar(numero, acao, "servico", f"{titulo}\n\n" + "\n".join(
            f"{i}. {self.linha(s)}" for i, s in enumerate(servicos, 1))
            + "\n\nResponda o número ou a placa.")

    def achar_servico(self, numero, eu, acao):
        """(serviço, None) ou (None, mensagem)."""
        if acao.get("servico_id"):
            s = db.session.get(Servico, acao["servico_id"])
            if s:
                return s, None
            self.esquecer(numero)
            return None, "Esse serviço não existe mais na agenda."
        codigo = f"🔎 Li o código *{acao['codigo']}*.\n" if acao.get("codigo") else ""
        if acao.get("placa"):
            todos = Servico.query.filter_by(placa=acao["placa"]).order_by(Servico.id.desc()).all()
            abertos = [s for s in todos if s.status in ABERTOS]
            if len(abertos) == 1:
                acao["servico_id"] = abertos[0].id
                return abertos[0], None
            if abertos:
                return None, self.escolher(numero, acao, abertos, f"{codigo}Tem mais de um serviço aberto dessa placa. Qual?")
            if todos:
                self.esquecer(numero)
                return None, (f"{codigo}Não há serviço aberto com a placa *{acao['placa']}*. "
                              f"O último é de {todos[0].data} e está como {todos[0].status}.")
            placa = acao.pop("placa")
            acao["pergunta"] = "Me mande a placa certa."
            return None, self.perguntar(numero, acao, "servico",
                                        f"{codigo}Não achei a placa *{placa}* na agenda. Me mande a placa certa.")
        hoje = self.ag.hoje_brasil().strftime("%d/%m/%Y")
        consulta = Servico.query.filter(Servico.data == hoje, Servico.status.in_(ABERTOS))
        servicos = consulta.filter_by(tecnico=eu).all() if eu else []
        servicos = servicos or consulta.all()
        if servicos:
            return None, self.escolher(numero, acao, servicos, f"{codigo}De qual serviço de hoje?")
        acao["pergunta"] = "Me mande a placa do serviço."
        return None, self.perguntar(numero, acao, "servico", f"{codigo}De qual serviço? Me mande a placa.")

    def avancar(self, numero, eu, acao):
        ag = self.ag
        s, mensagem = self.achar_servico(numero, eu, acao)
        if mensagem:
            return mensagem
        if s.status not in ABERTOS:
            self.esquecer(numero)
            return f"Esse serviço já está como *{s.status}*. Para mudar, use o site."
        cabecalho = f"*{self.linha(s)}*\n"

        def pergunta(falta, texto):
            acao["pergunta"] = texto
            return self.perguntar(numero, acao, falta, cabecalho + texto)

        if acao.get("status") == "Frustrado" and acao.get("valor") is None:
            atual = f" (o valor atual do serviço é R$ {s.valor:.2f})".replace(".", ",") if s.valor else ""
            return pergunta("valor", f"Qual o valor da *frustrada*?{atual} Se não tiver, responda 0.")
        if acao.get("status") == "Frustrado" or (acao.get("status") == "Em andamento" and not acao.get("codigo")):
            s.status = acao["status"]
            if s.status == "Frustrado":
                s.valor = acao["valor"]
            db.session.commit()
            self.esquecer(numero)
            return f"{'🚧' if s.status == 'Em andamento' else '⚠️'} {cabecalho}Marcado como *{s.status}*." + (
                f"\n💰 Valor: R$ {s.valor:.2f}".replace(".", ",") if s.status == "Frustrado" else "")

        manutencao, retirada = ag.tipo_e_manutencao(s.tipo_servico), ag.tipo_exige_retirado(s.tipo_servico)
        instalados = acao.setdefault("instalados", ag.codigos_instalados_lista(s.equipamento_instalado_codigo))
        acao.setdefault("retirado", s.equipamento_retirado_codigo or "")

        # 1. O código recebido é do instalado ou do retirado?
        if acao.get("codigo"):
            destino = acao.get("destino") or ("retirado" if retirada else "" if manutencao else "instalado")
            if manutencao and not destino:
                if acao.get("falta") in ("instalado", "retirado"):
                    destino = acao["falta"]
                else:
                    return pergunta("qual", f"Li o código *{acao['codigo']}*. Ele é o:\n1. instalado (novo)\n2. retirado (antigo)")
            acao["destino"] = destino   # as perguntas de confirmação não podem esquecer isso
            if manutencao:
                acao["troca"] = True
            if destino == "instalado":
                codigo = acao["codigo"]
                item = Equipamento.query.filter_by(empresa=s.empresa, codigo=codigo).first()
                if codigo not in instalados:
                    if not item:
                        outro = Equipamento.query.filter_by(codigo=codigo).first()
                        if acao.get("cadastrar") is None:
                            onde = f" (está no estoque da {outro.empresa})" if outro else ""
                            return pergunta("sim_cadastrar", f"O código *{codigo}* não está no estoque da {s.empresa}{onde}. "
                                                             "Cadastro nela e uso nesse serviço? (sim/não)")
                    elif item.status == "Utilizado" and acao.get("usado_ok") is None:
                        return pergunta("sim_usado", f"O código *{codigo}* já consta como *Utilizado* no estoque. "
                                                     "Uso mesmo assim? (sim/não)")
                    recusou = acao.pop("cadastrar", None) is False or acao.pop("usado_ok", None) is False
                    if recusou:
                        acao.pop("codigo")
                        acao.pop("destino")
                        return pergunta("instalado", "Ok, não usei esse código. Mande a foto da etiqueta certa ou digite o código.")
                    if not item:
                        db.session.add(Equipamento(empresa=s.empresa, modelo="", codigo=codigo))
                        db.session.commit()
                    instalados.append(codigo)
            else:
                acao["retirado"] = acao["codigo"]
            acao.pop("codigo")
            acao.pop("destino")

        # 2. Falta algum equipamento para fechar?
        fechar = acao.get("status") == "Finalizada"
        if manutencao and fechar and acao.get("troca") is None:
            acao["troca"] = s.houve_troca_equipamento
            if acao["troca"] is None:
                return pergunta("troca", "Houve troca de equipamento? (sim/não)")
        trocou = manutencao and acao.get("troca")
        if (fechar or trocou) and acao.get("status") != "manter":
            if (retirada or trocou) and not acao["retirado"]:
                return pergunta("retirado", "Mande a foto da etiqueta do equipamento *retirado* (ou digite o código).")
            if (ag.tipo_exige_instalado(s.tipo_servico) or trocou) and not instalados:
                return pergunta("instalado", "Mande a foto da etiqueta do equipamento *instalado* (ou digite o código).")
        if not acao.get("status"):
            codigos = "\n".join(x for x in (
                f"📟 Instalado: {', '.join(instalados)}" if instalados else "",
                f"📤 Retirado: {acao['retirado']}" if acao["retirado"] else "") if x)
            return pergunta("fechar", f"{codigos}\n\nPosso fechar o serviço? (sim/não)")

        # 3. Grava, com as mesmas validações do site.
        status = "Finalizada" if fechar else acao["status"] if acao["status"] in ag.STATUS_OPCOES else s.status
        texto_instalados = ag.codigos_instalados_texto(instalados)
        troca = acao.get("troca") if manutencao else None
        erro = ag.validar_equipamento_obrigatorio(
            status, s.tipo_servico, s.empresa, acao["retirado"], texto_instalados, troca)
        if erro or len(texto_instalados) > 80:
            self.esquecer(numero)
            return f"❌ {cabecalho}{erro or 'São equipamentos demais para um serviço só. Ajuste pelo site.'}"
        s.equipamento_instalado_codigo, s.equipamento_retirado_codigo = texto_instalados, acao["retirado"]
        s.houve_troca_equipamento, s.status = troca, status
        db.session.commit()
        if acao["retirado"]:
            ag.registrar_equipamento_retirado_no_estoque(s.empresa, acao["retirado"])
        if instalados:
            ag.marcar_equipamento_instalado_utilizado(s.empresa, texto_instalados)
        self.esquecer(numero)
        return "\n".join(x for x in (
            f"✅ *Serviço fechado*\n{self.linha(s)}" if fechar else f"💾 *Equipamento registrado*, serviço {status.lower()}\n{self.linha(s)}",
            f"📟 Instalado: {', '.join(instalados)}" if instalados else "",
            f"📤 Retirado: {acao['retirado']}" if acao["retirado"] else "",
            f"🔧 {s.tecnico or 'Sem técnico definido'}") if x)

    # ------------------------------------------------------------ Consultas

    def bloco(self, s, com_tecnico=True):
        concluido = {"Finalizada": "✅ ", "Frustrado": "⚠️ ", "Em andamento": "🚧 "}.get(s.status, "")
        linhas = [f"{concluido}*{' · '.join(x for x in (s.placa, s.tipo_servico, s.empresa) if x)}*"]
        if s.status in ABERTOS:
            linhas += [f"👤 {s.cliente_nome}" if s.cliente_nome else "", f"📞 {s.cliente_telefone}" if s.cliente_telefone else "",
                       f"🚗 {s.veiculo}" if s.veiculo else "", f"📍 {s.endereco}" if s.endereco else ""]
        if com_tecnico:
            linhas.append(f"🔧 {s.tecnico or 'Sem técnico'}")
        return "\n".join(x for x in linhas if x)

    def mostrar_placa(self, placa):
        servicos = Servico.query.filter_by(placa=placa).order_by(Servico.id.desc()).limit(3).all()
        if not servicos:
            return f"Não achei a placa *{placa}* na agenda."
        blocos = []
        for s in servicos:
            equipamento = "\n".join(x for x in (
                f"📟 Instalado: {s.equipamento_instalado_codigo.replace(',', ', ')}" if s.equipamento_instalado_codigo else "",
                f"📤 Retirado: {s.equipamento_retirado_codigo}" if s.equipamento_retirado_codigo else "") if x)
            blocos.append(f"📅 {s.data}, {s.periodo} ({s.status})\n{self.bloco(s)}" + (f"\n{equipamento}" if equipamento else ""))
        return "\n\n".join(blocos)

    def consultar(self, eu, t):
        """Lista os serviços pedidos, ou None se não é uma consulta."""
        ag = self.ag
        quem_tem = re.search(r"\bo que (?:o |a )?(\w+) tem\b", t)
        eu_tenho = re.search(r"\bo que (?:eu )?tenho\b", t)
        _, status, _ = self.interpretar(t)
        if re.search(PLACA, t) or not (quem_tem or eu_tenho or re.search(r"\bservicos\b", t)
                                       or (not status and re.search(r"\b(servico|agenda)\b", t))):
            return None
        listas = ag.obter_listas()
        if any(re.search(rf"\b{re.escape(ag.normalizar_texto(x))}\b", t) for x in listas["tipo_servico"]):
            return None   # "agenda instalação amanhã" é pedido, não consulta
        tecnico = ""
        if eu_tenho or re.search(r"\b(meus?|minhas?)\b", t):
            if not eu:
                return "Seu número ainda não está ligado a um técnico. Ligue em *Mais > WhatsApp*, no site."
            tecnico = eu
        else:
            achados = [x for x in listas["tecnico"] if re.search(rf"\b{re.escape(ag.normalizar_texto(x).split(' ')[0])}\b", t)]
            if len(achados) == 1:
                tecnico = achados[0]
            elif quem_tem and quem_tem.group(1) not in ("gente", "se", "voce"):
                return f"Não achei esse técnico. Cadastrados: {', '.join(listas['tecnico']) or 'nenhum'}."
        hoje = ag.hoje_brasil()
        if "semana" in t:
            dias = [hoje + timedelta(days=i) for i in range(7)]
        else:
            data = self.achar_data(t, hoje, ag.normalizar_texto)
            dias = [ag.datetime.strptime(data, "%d/%m/%Y").date() if data else hoje]
        partes, total = [], 0
        for dia in dias:
            consulta = Servico.query.filter(Servico.data == dia.strftime("%d/%m/%Y"), Servico.status != "Cancelado")
            if tecnico:
                consulta = consulta.filter_by(tecnico=tecnico)
            servicos = ag.ordenar_servicos(consulta.all())
            if not servicos and len(dias) > 1:
                continue
            total += len(servicos)
            nome = {0: "Hoje, ", 1: "Amanhã, "}.get((dia - hoje).days, "")
            partes.append(f"📅 *{nome}{dia:%d/%m}*" + (f" ({len(servicos)})" if servicos else ""))
            periodo = None
            for s in servicos:
                if s.periodo != periodo:
                    periodo = s.periodo
                    partes.append(f"— {periodo or 'Sem período'} —")
                partes.append(self.bloco(s, com_tecnico=not tecnico))
        de_quem = f" de {tecnico}" if tecnico else ""
        if not total:
            quando = "nos próximos 7 dias" if len(dias) > 1 else f"em {dias[0]:%d/%m}"
            return f"Nenhum serviço{de_quem} {quando}."
        texto = (f"🔧 *{tecnico}*\n\n" if tecnico else "") + "\n\n".join(partes)
        return texto if len(texto) <= 3500 else texto[:3500].rsplit("\n\n", 1)[0] + "\n\n…tem mais. Veja o restante no site."
