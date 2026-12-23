"""Bot do WhatsApp: recebe a OS encaminhada (PDF, foto ou texto) pelo número
oficial (WhatsApp Cloud API) e lança o serviço na agenda.

Regras de segurança:
- só aceita mensagens assinadas pela Meta (WHATSAPP_APP_SECRET);
- só atende os números de WHATSAPP_NUMEROS_AUTORIZADOS; os demais são ignorados;
- nunca inventa: se faltar data, período, tipo ou empresa, pergunta;
- não lança a mesma OS duas vezes (mesmas regras da caixa "OS novas").
"""

import hashlib
import hmac
import json
import os
import re
import threading
import urllib.request
from datetime import date, timedelta

from flask import abort, request, session

import leitor_os
from models import db, OSPendente, WhatsAppMensagem

ORIGEM = "whatsapp"
OBRIGATORIOS = ("data", "periodo", "tipo_servico", "empresa")
ROTULOS = {"data": "a data", "periodo": "o período (manhã, tarde ou integral)",
           "tipo_servico": "o tipo de serviço", "empresa": "a empresa"}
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


def enviar_texto(para, texto, responder_a=None):
    corpo = {"messaging_product": "whatsapp", "to": para, "type": "text", "text": {"body": texto}}
    if responder_a:
        corpo["context"] = {"message_id": responder_a}
    retorno = json.loads(_graph(f"{_env('WHATSAPP_PHONE_NUMBER_ID')}/messages", corpo))
    return (retorno.get("messages") or [{}])[0].get("id", "")


def baixar_arquivo(media_id):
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


def registrar_rotas(app, ag):
    """`ag` é o próprio módulo da agenda (app.py), de onde vêm as regras."""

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
        novas = []
        for entrada in (request.get_json(silent=True) or {}).get("entry", []):
            for mudanca in entrada.get("changes", []):
                valor = mudanca.get("value", {})
                if valor.get("metadata", {}).get("phone_number_id") != _env("WHATSAPP_PHONE_NUMBER_ID"):
                    continue
                for msg in valor.get("messages", []):
                    if not msg.get("id") or not numero_autorizado(msg.get("from")):
                        continue
                    # A Meta reenvia a mesma mensagem quando acha que falhou.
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
            # Responde já à Meta; a leitura (IA) pode levar vários segundos.
            threading.Thread(target=_processar_varias, args=(novas,), daemon=True).start()
        return "", 200

    def _processar_varias(mensagens):
        for msg in mensagens:
            processar(msg)

    def processar(msg):
        # As regras da agenda consultam a sessão; aqui o bot age como admin.
        with _trava, app.test_request_context():
            session["role"] = "admin"
            try:
                texto, pendente_id = tratar(msg)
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

    def tratar(msg):
        numero, tipo = canonizar_numero(msg["from"]), msg.get("type")
        listas = ag.obter_listas()

        if tipo == "text":
            texto = msg["text"].get("body", "").strip()
            abertas = pendentes_do_numero(numero)
            citada = WhatsAppMensagem.query.filter_by(
                wa_id=(msg.get("context") or {}).get("id", ""), numero=numero).first()
            alvo = next((p for p in abertas if citada and p.id == citada.pendente_id), None)
            complemento = ler_complemento(texto, listas)
            parece_os = re.search(r"\b[A-Za-z]{3}-?\d[A-Za-z0-9]\d{2}\b", texto) or len(texto) > 120
            cancelar = ag.normalizar_texto(texto).strip(" .!") in ("cancelar", "descartar", "esquece")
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
            campos, origem = leitor_os.ler_os(conteudo, listas["empresa"], listas["tipo_servico"])
            legenda = msg[tipo].get("caption", "")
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
        nome = (msg.get("document") or {}).get("filename", "")
        pendente, motivo = ag.registrar_os_pendente(campos, avisos, ORIGEM, nome)
        if motivo:
            return f"↩️ Não lancei de novo: essa OS {motivo}.", None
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
                    + (f"A data da OS ({c['data']}) já passou.\n" if passou else "")
                    + f"Me diga {lista}."), pendente.id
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
