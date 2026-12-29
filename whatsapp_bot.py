"""Bot do WhatsApp: recebe a OS encaminhada (PDF, foto ou texto) e lança o
serviço na agenda.

Dois jeitos de ligar o número (só um por vez):
- Evolution API (EVOLUTION_URL): número comum, conectado por QR code na tela
  "WhatsApp" da agenda. Não é oficial: use um chip separado, pois pode ser banido;
- WhatsApp Cloud API, a oficial da Meta (variáveis WHATSAPP_*).

Regras de segurança:
- só aceita avisos com a senha/assinatura certa;
- só atende números autorizados (tela "WhatsApp"); os demais são ignorados;
- nunca inicia conversa: só responde a quem mandou;
- nunca inventa: se faltar data, período, tipo ou empresa, pergunta;
- sempre pergunta o técnico, a não ser que a pessoa já tenha dito na mensagem;
- não lança a mesma OS duas vezes (mesmas regras da caixa "OS novas").
"""

import base64
import hashlib
import hmac
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import date, timedelta

from flask import abort, jsonify, render_template, request, session

import leitor_os
import whatsapp_comandos
from models import db, OSPendente, WhatsAppAutorizado, WhatsAppMensagem

ORIGEM = "whatsapp"
OBRIGATORIOS = ("data", "periodo", "tipo_servico", "empresa", "tecnico")
ROTULOS = {"data": "a data", "periodo": "o período (manhã, tarde ou integral)",
           "tipo_servico": "o tipo de serviço", "empresa": "a empresa", "tecnico": "o técnico"}
CORTESIAS = {"ok", "okay", "blz", "beleza", "valeu", "vlw", "obrigado", "obrigada", "oi", "ola",
             "bom dia", "boa tarde", "boa noite", "certo", "show", "sim", "nao"}
LIMITE_ARQUIVO = 20 * 1024 * 1024
# Uma mensagem por vez: evita lançar duas vezes a mesma OS enviada em sequência.
_trava = threading.Lock()


def _env(nome):
    return os.environ.get(nome, "").strip()


# ---------------------------------------------------------------- Graph API

def _graph(caminho_ou_url, corpo=None):
    url = caminho_ou_url
    if not url.startswith("https://"):
        url = f"https://graph.facebook.com/{_env('WHATSAPP_API_VERSION') or 'v24.0'}/{url}"
    req = urllib.request.Request(
        url, data=json.dumps(corpo).encode() if corpo else None,
        headers={"Authorization": f"Bearer {_env('WHATSAPP_TOKEN')}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        dados = r.read(LIMITE_ARQUIVO + 1)
    if len(dados) > LIMITE_ARQUIVO:
        raise leitor_os.ErroLeituraOS("Arquivo grande demais (máximo 20 MB).")
    return dados


# ---------------------------------------------------------------- Evolution API

INSTANCIA = "agenda"


def usa_evolution():
    return bool(_env("EVOLUTION_URL") and _env("EVOLUTION_API_KEY"))


def senha_webhook():
    """Senha que a Evolution manda em cada aviso (derivada da chave, que não circula)."""
    return hmac.new(_env("EVOLUTION_API_KEY").encode(), b"webhook-agenda", hashlib.sha256).hexdigest()


def _evolution(metodo, caminho, corpo=None, espera=30):
    req = urllib.request.Request(
        f"{_env('EVOLUTION_URL').rstrip('/')}/{caminho}", method=metodo,
        data=json.dumps(corpo).encode() if corpo is not None else None,
        headers={"apikey": _env("EVOLUTION_API_KEY"), "Content-Type": "application/json"})
    # A mídia vem em base64 (um terço maior que o arquivo).
    limite = LIMITE_ARQUIVO * 4 // 3 + 100_000
    with urllib.request.urlopen(req, timeout=espera) as r:
        dados = r.read(limite + 1)
    if len(dados) > limite:
        raise leitor_os.ErroLeituraOS("Arquivo grande demais (máximo 20 MB).")
    return json.loads(dados or b"{}")


def estado_evolution():
    """'open' (conectado), 'connecting', 'close' ou 'inexistente'."""
    try:
        return _evolution("GET", f"instance/connectionState/{INSTANCIA}", espera=10)["instance"]["state"]
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return "inexistente"
        raise


def conectar_evolution(url_webhook, numero=""):
    """Cria a conexão se preciso e devolve o QR code (e o código de 8 letras)."""
    webhook = {"enabled": True, "url": url_webhook, "byEvents": False, "base64": False,
               "headers": {"x-agenda-token": senha_webhook()}, "events": ["MESSAGES_UPSERT"]}
    numero = re.sub(r"\D", "", numero or "")
    if len(numero) in (10, 11):
        numero = "55" + numero
    estado = estado_evolution()
    if estado == "connecting" and numero:
        # Um QR já em andamento não vira código de 8 letras: recomeça a conexão.
        _evolution("DELETE", f"instance/delete/{INSTANCIA}")
        time.sleep(2)
        estado = "inexistente"
    if estado == "inexistente":
        _evolution("POST", "instance/create", {
            "instanceName": INSTANCIA, "integration": "WHATSAPP-BAILEYS", "qrcode": False,
            "groupsIgnore": True, "rejectCall": False, "alwaysOnline": False,
            "readMessages": False, "readStatus": False, "syncFullHistory": False})
    _evolution("POST", f"webhook/set/{INSTANCIA}", {"webhook": webhook})
    r = _evolution("GET", f"instance/connect/{INSTANCIA}" + (f"?number={numero}" if numero else ""))
    return {"qr": r.get("base64") or "", "codigo": r.get("pairingCode") or ""}


def traduzir_evolution(dados):
    """Converte a mensagem da Evolution para o formato da Cloud API, que o resto
    do bot entende. Devolve None para grupo, status ou mensagem própria."""
    chave, m = dados.get("key") or {}, dados.get("message") or {}
    jid = chave.get("remoteJid") or ""
    if not chave.get("id") or chave.get("fromMe") or jid.endswith(("@g.us", "@broadcast", "@newsletter")):
        return None
    # O WhatsApp pode esconder o telefone atrás de um código (@lid).
    candidatos = [jid, chave.get("remoteJidAlt"), chave.get("senderPn"), chave.get("participantAlt")]
    numero = next((c.split("@")[0].split(":")[0] for c in candidatos
                   if c and c.endswith("@s.whatsapp.net")), "")
    if not numero:
        return None
    for capa in ("ephemeralMessage", "viewOnceMessage", "viewOnceMessageV2", "documentWithCaptionMessage"):
        if capa in m:
            m = m[capa].get("message") or {}
    msg = {"id": chave["id"], "from": numero}
    parte = {}
    if m.get("conversation"):
        msg.update(type="text", text={"body": m["conversation"]})
    elif m.get("extendedTextMessage"):
        parte = m["extendedTextMessage"]
        msg.update(type="text", text={"body": parte.get("text") or ""})
    elif m.get("documentMessage") or m.get("imageMessage"):
        tipo = "document" if m.get("documentMessage") else "image"
        parte = m[f"{tipo}Message"]
        msg.update({"type": tipo, tipo: {
            "id": {"key": chave, "message": dados["message"]},
            "caption": parte.get("caption") or "", "filename": parte.get("fileName") or ""}})
    elif any(k in m for k in ("audioMessage", "videoMessage", "stickerMessage", "locationMessage", "contactMessage")):
        msg["type"] = "outro"
    else:
        return None   # reação, aviso interno etc.
    citada = (parte.get("contextInfo") or dados.get("contextInfo") or {}).get("stanzaId")
    if citada:
        msg["context"] = {"id": citada}
    return msg


# ---------------------------------------------------------------- Envio e arquivos

def enviar_texto(para, texto, responder_a=None):
    if usa_evolution():
        r = _evolution("POST", f"message/sendText/{INSTANCIA}", {"number": para, "text": texto})
        return (r.get("key") or {}).get("id", "")
    corpo = {"messaging_product": "whatsapp", "to": para, "type": "text", "text": {"body": texto}}
    if responder_a:
        corpo["context"] = {"message_id": responder_a}
    retorno = json.loads(_graph(f"{_env('WHATSAPP_PHONE_NUMBER_ID')}/messages", corpo))
    return (retorno.get("messages") or [{}])[0].get("id", "")


def baixar_arquivo(media_id):
    if usa_evolution():
        r = _evolution("POST", f"chat/getBase64FromMediaMessage/{INSTANCIA}",
                       {"message": media_id, "convertToMp4": False}, espera=60)
        return base64.b64decode(r["base64"])
    return _graph(json.loads(_graph(media_id))["url"])


# ---------------------------------------------------------------- Números

def canonizar_numero(numero):
    """O WhatsApp às vezes entrega celular brasileiro sem o 9 depois do DDD."""
    d = re.sub(r"\D", "", numero or "")
    if len(d) in (10, 11):
        d = "55" + d
    if d.startswith("55") and len(d) == 13 and d[4] == "9":
        d = d[:4] + d[5:]
    return d


def numero_autorizado(numero):
    lista = {canonizar_numero(n) for n in _env("WHATSAPP_NUMEROS_AUTORIZADOS").split(",") if n.strip()}
    lista |= {a.numero for a in WhatsAppAutorizado.query.all()}
    return canonizar_numero(numero) in lista


# ---------------------------------------------------------------- Interpretação

DIAS = ["segunda", "terca", "quarta", "quinta", "sexta", "sabado", "domingo"]


def achar_data(texto, hoje, normalizar):
    t = normalizar(texto)
    m = re.search(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?:/(\d{4}|\d{2}))?(?![\d/])", t)
    if m:
        ano = int(m.group(3)) if m.group(3) else hoje.year
        ano += 2000 if ano < 100 else 0
        try:
            d = date(ano, int(m.group(2)), int(m.group(1)))
            # "05/01" escrito em dezembro é janeiro do ano que vem.
            if not m.group(3) and (hoje - d).days > 180:
                d = date(ano + 1, d.month, d.day)
            return d.strftime("%d/%m/%Y")
        except ValueError:
            return ""
    if "depois de amanha" in t:
        return (hoje + timedelta(days=2)).strftime("%d/%m/%Y")
    if re.search(r"\bamanha\b", t):
        return (hoje + timedelta(days=1)).strftime("%d/%m/%Y")
    if re.search(r"\bhoje\b", t):
        return hoje.strftime("%d/%m/%Y")
    for i, dia in enumerate(DIAS):
        if re.search(rf"\b{dia}\b", t):
            return (hoje + timedelta(days=(i - hoje.weekday() - 1) % 7 + 1)).strftime("%d/%m/%Y")
    return ""


def achar_periodo(texto, normalizar):
    t = normalizar(texto)
    if re.search(r"\b(integral|dia todo|comercial)\b", t):
        return "Integral"
    if re.search(r"\bmanha\b", t):
        return "Manhã"
    if re.search(r"\btarde\b", t):
        return "Tarde"
    m = re.search(r"\b([01]?\d|2[0-3])\s*(?:h|:\d{2}|horas)", t)
    if m:
        return "Manhã" if int(m.group(1)) < 12 else "Tarde"
    return ""


def _conferir_ao_iniciar():
    try:
        import zxingcpp  # noqa: F401
        from PIL import Image  # noqa: F401
        print("WhatsApp: leitor de código de barras pronto.", flush=True)
    except Exception as e:
        print(f"WhatsApp: leitor de código de barras indisponível ({e}).", flush=True)
    try:
        print(f"WhatsApp: Evolution respondeu, conexão '{estado_evolution()}'.", flush=True)
    except Exception as e:
        print(f"WhatsApp: Evolution não respondeu ({type(e).__name__}: {e}).", flush=True)


def registrar_rotas(app, ag):
    """`ag` é o próprio módulo da agenda (app.py), de onde vêm as regras."""

    if usa_evolution():
        threading.Thread(target=_conferir_ao_iniciar, daemon=True).start()

    @app.route("/webhook/whatsapp", methods=["GET"])
    def whatsapp_verificar():
        token = _env("WHATSAPP_VERIFY_TOKEN")
        if (request.args.get("hub.mode") == "subscribe" and token
                and hmac.compare_digest(request.args.get("hub.verify_token", "").encode(), token.encode())):
            return request.args.get("hub.challenge", ""), 200, {"Content-Type": "text/plain"}
        abort(403)

    @app.route("/webhook/whatsapp", methods=["POST"])
    def whatsapp_receber():
        segredo = _env("WHATSAPP_APP_SECRET")
        esperado = "sha256=" + hmac.new(segredo.encode(), request.get_data(), hashlib.sha256).hexdigest()
        if not segredo or not hmac.compare_digest(
                esperado.encode(), request.headers.get("X-Hub-Signature-256", "").encode()):
            abort(403)
        mensagens = []
        for entrada in (request.get_json(silent=True) or {}).get("entry", []):
            for mudanca in entrada.get("changes", []):
                valor = mudanca.get("value", {})
                if valor.get("metadata", {}).get("phone_number_id") != _env("WHATSAPP_PHONE_NUMBER_ID"):
                    continue
                mensagens += valor.get("messages", [])
        receber(mensagens)
        return "", 200

    @app.route("/webhook/evolution", methods=["POST"])
    def evolution_receber():
        if not usa_evolution() or not hmac.compare_digest(
                senha_webhook().encode(), request.headers.get("x-agenda-token", "").encode()):
            abort(403)
        corpo = request.get_json(silent=True) or {}
        if corpo.get("event") == "messages.upsert" and corpo.get("instance") == INSTANCIA:
            dados = corpo.get("data") or {}
            traduzidas = [traduzir_evolution(d) for d in (dados if isinstance(dados, list) else [dados])]
            receber([m for m in traduzidas if m])
        return "", 200

    def receber(mensagens):
        novas = []
        for msg in mensagens:
            if not msg.get("id") or not numero_autorizado(msg.get("from")):
                continue
            # O mesmo aviso pode chegar mais de uma vez.
            if WhatsAppMensagem.query.filter_by(wa_id=msg["id"]).first():
                continue
            db.session.add(WhatsAppMensagem(wa_id=msg["id"], numero=canonizar_numero(msg["from"])))
            try:
                db.session.commit()
            except ag.IntegrityError:
                db.session.rollback()
                continue
            novas.append(msg)
        if novas:
            # Responde já ao servidor; a leitura (IA) pode levar vários segundos.
            threading.Thread(target=_processar_varias, args=(novas,), daemon=True).start()

    # ------------------------------------------------------------ Tela "WhatsApp"

    @app.route("/whatsapp")
    @ag.admin_obrigatorio
    def whatsapp_pagina():
        return render_template("whatsapp.html", aba_ativa="whatsapp", ligado=usa_evolution(),
                               ia_configurada=leitor_os.ia_configurada(), tecnicos=ag.obter_listas()["tecnico"])

    @app.route("/api/whatsapp/estado")
    @ag.admin_obrigatorio
    def whatsapp_estado():
        try:
            return jsonify({"estado": estado_evolution()})
        except Exception:
            app.logger.exception("Evolution fora do ar")
            return jsonify({"erro": "O serviço do WhatsApp não respondeu. Tente de novo em instantes."}), 502

    @app.route("/api/whatsapp/conectar", methods=["POST"])
    @ag.admin_obrigatorio
    def whatsapp_conectar():
        base = _env("RAILWAY_PUBLIC_DOMAIN")
        base = f"https://{base}" if base else request.host_url.rstrip("/")
        numero = (request.get_json(silent=True) or {}).get("numero", "")
        try:
            return jsonify(conectar_evolution(f"{base}/webhook/evolution", numero))
        except Exception:
            app.logger.exception("Falha ao gerar o QR code")
            return jsonify({"erro": "Não consegui gerar o código agora. Tente de novo em instantes."}), 502

    @app.route("/api/whatsapp/desconectar", methods=["POST"])
    @ag.admin_obrigatorio
    def whatsapp_desconectar():
        try:
            _evolution("DELETE", f"instance/logout/{INSTANCIA}")
            return jsonify({"ok": True})
        except Exception:
            app.logger.exception("Falha ao desconectar")
            return jsonify({"erro": "Não consegui desconectar agora."}), 502

    @app.route("/api/whatsapp/autorizados", methods=["GET", "POST"])
    @ag.admin_obrigatorio
    def whatsapp_autorizados():
        if request.method == "POST":
            dados = request.get_json(silent=True) or {}
            numero = canonizar_numero(dados.get("numero"))
            if len(numero) != 12 or not numero.startswith("55"):
                return jsonify({"erro": "Informe o número com DDD. Ex.: 21 99999-9999."}), 400
            if not WhatsAppAutorizado.query.filter_by(numero=numero).first():
                db.session.add(WhatsAppAutorizado(numero=numero, nome=(dados.get("nome") or "").strip()[:80]))
                db.session.commit()
        return jsonify([dict(a.to_dict(), tecnico=tecnico_do_numero(a.numero))
                        for a in WhatsAppAutorizado.query.order_by(WhatsAppAutorizado.id)])

    @app.route("/api/whatsapp/autorizados/<int:item_id>", methods=["PATCH"])
    @ag.admin_obrigatorio
    def whatsapp_ligar_tecnico(item_id):
        contato = WhatsAppAutorizado.query.get_or_404(item_id)
        tecnico = ((request.get_json(silent=True) or {}).get("tecnico") or "").strip()
        if tecnico and tecnico not in ag.obter_listas()["tecnico"]:
            return jsonify({"erro": "Esse técnico não está na lista."}), 400
        contato.tecnico = tecnico
        db.session.commit()
        return jsonify({"ok": True})

    @app.route("/api/whatsapp/autorizados/<int:item_id>", methods=["DELETE"])
    @ag.admin_obrigatorio
    def whatsapp_desautorizar(item_id):
        db.session.delete(WhatsAppAutorizado.query.get_or_404(item_id))
        db.session.commit()
        return jsonify({"ok": True})

    def _processar_varias(mensagens):
        for msg in mensagens:
            processar(msg)

    def processar(msg):
        # As regras da agenda consultam a sessão; aqui o bot age como admin.
        with _trava, app.test_request_context():
            session["role"] = "admin"
            try:
                texto, pendente_id = tratar(msg)
                if pendente_id:
                    # Pergunta nova sobre uma OS: é ela que a próxima resposta curta responde.
                    comandos.esquecer(canonizar_numero(msg["from"]))
            except leitor_os.ErroLeituraOS as e:
                texto, pendente_id = f"❌ {e}", None
            except Exception:
                db.session.rollback()
                app.logger.exception("Falha ao tratar mensagem do WhatsApp")
                texto, pendente_id = "❌ Deu um erro aqui e não lancei esse serviço. Mande de novo ou cadastre pelo site.", None
            if not texto:
                return
            try:
                enviado = enviar_texto(msg["from"], texto, msg["id"])
                if enviado and pendente_id:
                    db.session.add(WhatsAppMensagem(
                        wa_id=enviado, numero=canonizar_numero(msg["from"]), pendente_id=pendente_id))
                    db.session.commit()
            except Exception:
                db.session.rollback()
                app.logger.exception("Falha ao responder no WhatsApp")

    app.extensions["whatsapp_processar"] = processar

    def faltando(campos):
        falta = [c for c in OBRIGATORIOS if not campos.get(c)]
        if "tecnico" in falta and (campos.get("sem_tecnico") or not ag.obter_listas()["tecnico"]):
            falta.remove("tecnico")
        if "data" not in falta:
            d = ag.datetime.strptime(campos["data"], "%d/%m/%Y").date()
            if d < ag.hoje_brasil():
                falta.insert(0, "data")
        return falta

    def pendentes_do_numero(numero):
        ids = [m.pendente_id for m in WhatsAppMensagem.query.filter(
            WhatsAppMensagem.numero == numero, WhatsAppMensagem.pendente_id.isnot(None))]
        return OSPendente.query.filter(OSPendente.id.in_(ids), OSPendente.status == "nova").all() if ids else []

    def ler_complemento(texto, listas):
        achados = {"data": achar_data(texto, ag.hoje_brasil(), ag.normalizar_texto),
                   "periodo": achar_periodo(texto, ag.normalizar_texto)}
        for campo in ("tipo_servico", "empresa", "tecnico"):
            opcoes = sorted(listas[campo], key=len, reverse=True)
            t = ag.normalizar_texto(texto)
            achados[campo] = next((o for o in opcoes if re.search(
                rf"\b{re.escape(ag.normalizar_texto(o))}\b", t)), "")
        return {k: v for k, v in achados.items() if v}

    comandos = whatsapp_comandos.Comandos(ag, achar_data)

    def tecnico_do_numero(numero):
        """Técnico ligado ao contato: o escolhido na tela ou, se vazio, o que tem o mesmo nome."""
        contato = WhatsAppAutorizado.query.filter_by(numero=numero).first()
        if not contato:
            return ""
        tecnicos = ag.obter_listas()["tecnico"]
        return contato.tecnico if contato.tecnico in tecnicos else ag.casar_tecnico(contato.nome, tecnicos)

    def ler_tecnico(texto, tecnicos, eu=""):
        """Técnico na resposta: número da lista, nome, primeiro nome ou "sem técnico"."""
        t = ag.normalizar_texto(texto).strip(" .!")
        if re.fullmatch(r"\d{1,2}", t):
            return {"tecnico": tecnicos[int(t) - 1]} if 0 < int(t) <= len(tecnicos) else {}
        if eu and re.search(r"\b(eu|comigo|mim)\b", t):
            return {"tecnico": eu}
        if re.search(r"\b(sem tecnico|ninguem|nenhum)\b", t):
            return {"tecnico": "", "sem_tecnico": True}
        achados = [x for x in tecnicos if re.search(
            rf"\b{re.escape(ag.normalizar_texto(x).split(' ')[0])}\b", t)]
        return {"tecnico": achados[0]} if len(achados) == 1 else {}

    def tratar(msg):
        numero, tipo = canonizar_numero(msg["from"]), msg.get("type")
        listas = ag.obter_listas()
        eu = tecnico_do_numero(numero)

        if tipo == "text":
            texto = msg["text"].get("body", "").strip()
            abertas = pendentes_do_numero(numero)
            citada = WhatsAppMensagem.query.filter_by(
                wa_id=(msg.get("context") or {}).get("id", ""), numero=numero).first()
            alvo = next((p for p in abertas if citada and p.id == citada.pendente_id), None)
            if not alvo:
                resposta = comandos.tratar_texto(numero, eu, texto)
                if resposta:
                    return resposta, None
            complemento = ler_complemento(texto, listas)
            if (alvo or abertas) and not complemento.get("tecnico"):
                complemento.update(ler_tecnico(texto, listas["tecnico"], eu))
            parece_os = re.search(r"\b[A-Za-z]{3}-?\d[A-Za-z0-9]\d{2}\b", texto) or len(texto) > 120
            cancelar = ag.normalizar_texto(texto).strip(" .!") in ("cancelar", "descartar", "esquece")
            limpo = ag.normalizar_texto(texto).strip(" .!")
            # Nome que não está na lista: avisa, em vez de ficar quieto.
            recente = len(abertas) == 1 and (
                ag.datetime.now(ag.FUSO_BRASIL).replace(tzinfo=None) - abertas[0].criado_em) < timedelta(hours=2)
            if (not complemento and not cancelar and not parece_os and (alvo or (
                    recente and len(limpo.split()) <= 3 and limpo not in CORTESIAS))):
                pergunta, pendente_id = concluir(alvo or abertas[0])
                return f"Não entendi essa resposta.\n\n{pergunta}", pendente_id
            if alvo or (abertas and not parece_os and (complemento or cancelar)):
                if not alvo and len(abertas) > 1:
                    return ("Tem mais de uma OS esperando resposta. Responda *em cima* da pergunta "
                            "da OS certa, para eu não trocar."), None
                alvo = alvo or abertas[0]
                if cancelar:
                    alvo.status = "descartada"
                    db.session.commit()
                    return "🗑️ Descartada. Não foi para a agenda.", None
                campos = alvo.campos
                campos.update(complemento)
                alvo.campos_json = json.dumps(campos, ensure_ascii=False)
                db.session.commit()
                return concluir(alvo)
            campos, origem = leitor_os.ler_texto(
                texto, listas["empresa"], listas["tipo_servico"], ag.hoje_brasil())
            if not campos:
                return "", None   # conversa comum: fica quieto
            legenda = texto
        elif tipo in ("document", "image"):
            conteudo = baixar_arquivo(msg[tipo]["id"])
            legenda = msg[tipo].get("caption", "")
            if not conteudo.lstrip()[:5].startswith(b"%PDF"):
                # Foto: etiqueta de equipamento (código de barras) ou foto de uma OS.
                codigo = whatsapp_comandos.ler_codigo_de_barras(conteudo)
                esperando = (comandos.conversa(numero) or {}).get("falta")
                da_etiqueta = esperando or comandos.interpretar(legenda)[0]
                if codigo and (da_etiqueta or whatsapp_comandos.imei_valido(codigo) or not leitor_os.ia_configurada()):
                    return comandos.tratar_foto(numero, eu, codigo, legenda), None
                if not codigo and (da_etiqueta or not leitor_os.ia_configurada()):
                    return ("📷 Não achei um código de barras nessa foto. Tente mais de perto, com boa luz e "
                            "a etiqueta reta, ou digite a placa e o número. Se for foto de uma OS, mande em PDF ou texto."), None
            campos, origem = leitor_os.ler_os(conteudo, listas["empresa"], listas["tipo_servico"])
        elif tipo == "reaction":
            return "", None
        else:
            return "Por enquanto só leio *texto, PDF e foto*. Pode mandar o serviço assim?", None

        campos, avisos = ag.conferir_campos(campos, origem)
        # O que a pessoa escreveu junto do arquivo vale mais que o arquivo.
        extra = ler_complemento(legenda, listas)
        if tipo == "text":
            extra = {k: v for k, v in extra.items() if not campos.get(k)}
        campos.update(extra)
        # Técnico só vale se a pessoa disse: o nome no texto pode ser do cliente.
        dito = re.search(r"\btecnico\b[^\w\n]*(?:e\s+)?(?:o\s+)?(.{1,60})", ag.normalizar_texto(legenda))
        campos["tecnico"] = (ler_tecnico(dito.group(1), listas["tecnico"]).get("tecnico", "") if dito
                             else "" if tipo == "text" else extra.get("tecnico") or (
                                 ler_tecnico(legenda, listas["tecnico"]).get("tecnico", "") if len(legenda) <= 40 else ""))
        nome = (msg.get("document") or {}).get("filename", "")
        chave = ag.chave_da_os(campos)
        parada = OSPendente.query.filter_by(chave=chave, status="nova").first() if chave else None
        if parada:
            # Reenviou uma OS que ainda esperava resposta: atualiza e segue dali.
            parada.campos_json = json.dumps(
                {**parada.campos, **{k: v for k, v in campos.items() if v}}, ensure_ascii=False)
            db.session.commit()
            return concluir(parada, origem == "parcial" and tipo != "text")
        pendente, motivo = ag.registrar_os_pendente(campos, avisos, ORIGEM, nome)
        if motivo:
            return f"↩️ Não lancei de novo: {'essa OS ' if motivo.startswith('já') else ''}{motivo}.", None
        return concluir(pendente, origem == "parcial" and tipo != "text")

    def resumo(c):
        linhas = [f"👤 {c['cliente_nome']}" if c.get("cliente_nome") else "",
                  f"🚗 {' · '.join(x for x in (c.get('veiculo'), c.get('placa')) if x)}"
                  if c.get("veiculo") or c.get("placa") else "",
                  f"📍 {c['endereco']}" if c.get("endereco") else ""]
        return "\n".join(x for x in linhas if x)

    def concluir(pendente, incompleta=False):
        c = pendente.campos
        falta = faltando(c)
        if falta:
            partes = [ROTULOS[f] for f in falta]
            lista = " e ".join([", ".join(partes[:-1]), partes[-1]] if len(partes) > 1 else partes)
            passou = "data" in falta and c.get("data")
            return (f"🟡 *Falta pouco para agendar*\n{resumo(c)}\n\n"
                    + (f"A empresa \"{c['empresa_lida']}\" não está na sua lista.\n"
                       if "empresa" in falta and c.get("empresa_lida") else "")
                    + (f"A data da OS ({c['data']}) já passou.\n" if passou else "")
                    + f"Me diga {lista}."
                    + (f"\n\n🏢 *Empresas:* {', '.join(ag.obter_listas()['empresa'])}" if "empresa" in falta else "")
                    + ("\n\n🔧 *Técnicos* (responda o nome, o número ou \"eu\")\n" + "\n".join(
                        f"{i}. {t}" for i, t in enumerate(ag.obter_listas()["tecnico"], 1))
                       if "tecnico" in falta else "")), pendente.id
        dados = dict(c, status="Agendado", valor=0, os_pendente_id=pendente.id)
        if c.get("cep") and c.get("endereco") and c["cep"] not in c["endereco"]:
            dados["endereco"] = f"{c['endereco']}, {c['cep']}"
        resultado = ag.criar_servico_a_partir_de(dados)
        if isinstance(resultado, tuple):
            return (f"🟡 Guardei em *OS novas*, mas não agendei: {resultado[0].get_json()['erro']}"), pendente.id
        texto = (f"✅ *Agendado: {c['data']}, {c['periodo']}*\n{c['tipo_servico']} · {c['empresa']}"
                 + (f" · OS {c['numero_os']}" if c.get("numero_os") else "")
                 + f"\n{resumo(c)}\n🔧 {c.get('tecnico') or 'Sem técnico definido'}")
        if incompleta:
            texto += "\n\n⚠️ Não reconheci esse modelo por completo. Confira na agenda."
        return texto, None
