"""GA Marcenaria - API Flask.

Atende as rotas /api/... usadas pelo site (pasta ../frontend) e também entrega
o próprio site. Banco: SQLite (arquivo instance/ga.db). Veja README.md.
"""
import json
import os
import re
import secrets
import sqlite3
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from functools import wraps
from pathlib import Path
from urllib.parse import urlparse

import click
from flask import Flask, abort, current_app, g, jsonify, request, send_from_directory, session
from werkzeug.exceptions import HTTPException
from dotenv import load_dotenv
import commerce
import customer_care
from security_store import (SCHEMA_SEGURANCA, chave_privada, consumir_limite, criar_sessao,
                            usuario_sessao, revogar_sessao, auditar, backup_banco)

load_dotenv(Path(__file__).resolve().parent / ".env")
from werkzeug.security import check_password_hash, generate_password_hash

BASE = Path(__file__).resolve().parent

STATUS = ["recebido", "aguardando_pagamento", "pago", "em_producao", "pronto", "em_entrega", "entregue", "cancelado"]
EXIGEM_PRECO_APROVADO = set(STATUS) - {"recebido", "cancelado"}
FATURADOS = ("pago", "em_producao", "pronto", "em_entrega", "entregue")

CONTROLE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")
# hash falso para gastar o mesmo tempo quando o e-mail não existe (evita descobrir e-mails pelo tempo de resposta)
HASH_FALSO = generate_password_hash("senha-falsa-para-igualar-tempo")

SCHEMA = """
CREATE TABLE IF NOT EXISTS usuarios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    telefone TEXT NOT NULL DEFAULT '',
    cpf TEXT NOT NULL DEFAULT '',
    senha_hash TEXT NOT NULL,
    tipo TEXT NOT NULL DEFAULT 'cliente' CHECK (tipo IN ('cliente','admin')),
    criado_em TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS categorias (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL UNIQUE COLLATE NOCASE,
    descricao TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS produtos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nome TEXT NOT NULL,
    categoria TEXT NOT NULL,
    preco_centavos INTEGER NOT NULL CHECK (preco_centavos >= 0),
    imagem TEXT NOT NULL DEFAULT '',
    descricao TEXT NOT NULL DEFAULT '',
    desmontavel INTEGER NOT NULL DEFAULT 0,
    detalhe_desmontagem TEXT NOT NULL DEFAULT '',
    ativo INTEGER NOT NULL DEFAULT 1,
    criado_em TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pedidos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    codigo TEXT NOT NULL UNIQUE,
    usuario_id INTEGER NOT NULL REFERENCES usuarios(id),
    status TEXT NOT NULL DEFAULT 'recebido',
    preco_status TEXT NOT NULL DEFAULT 'aguardando_admin'
        CHECK (preco_status IN ('aguardando_admin','aguardando_cliente','aprovado')),
    valor_centavos INTEGER NOT NULL DEFAULT 0,
    link_pagamento TEXT NOT NULL DEFAULT '',
    previsao_entrega TEXT,
    criado_em TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pedido_itens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pedido_id INTEGER NOT NULL REFERENCES pedidos(id) ON DELETE CASCADE,
    produto_id INTEGER REFERENCES produtos(id),
    nome TEXT NOT NULL,
    preco_centavos INTEGER NOT NULL DEFAULT 0,
    quantidade INTEGER NOT NULL CHECK (quantidade BETWEEN 1 AND 99),
    personalizacao_json TEXT
);
CREATE TABLE IF NOT EXISTS pedido_historico (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pedido_id INTEGER NOT NULL REFERENCES pedidos(id) ON DELETE CASCADE,
    status TEXT NOT NULL,
    mensagem TEXT NOT NULL DEFAULT '',
    criado_em TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_pedidos_usuario ON pedidos(usuario_id);
CREATE INDEX IF NOT EXISTS idx_itens_pedido ON pedido_itens(pedido_id);
CREATE INDEX IF NOT EXISTS idx_hist_pedido ON pedido_historico(pedido_id);
"""


class Invalido(Exception):
    def __init__(self, mensagem, status=400):
        super().__init__(mensagem)
        self.mensagem, self.status = mensagem, status


def agora():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- banco
def db():
    if "db" not in g:
        con = sqlite3.connect(current_app.config["DATABASE"], timeout=10)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys=ON")
        g.db = con
    return g.db


def iniciar_banco(app):
    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(app.config["DATABASE"])
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA + SCHEMA_SEGURANCA)
    commerce.migrate(con)
    con.executescript(customer_care.SCHEMA)
    con.executescript('''
    CREATE TABLE IF NOT EXISTS frete_faixas (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        km_maximo INTEGER NOT NULL,
        valor_centavos INTEGER NOT NULL
    );
    ''')
    for col, defval in [('pix_chave', "''"), ('cartao_ativo', '1'), ('pix_ativo', '1')]:
        try:
            con.execute(f"ALTER TABLE checkout_config ADD COLUMN {col} {'TEXT' if 'chave' in col else 'INTEGER'} DEFAULT {defval}")
        except sqlite3.OperationalError:
            pass
    try:
        con.execute("ALTER TABLE usuarios ADD COLUMN cpf TEXT NOT NULL DEFAULT ''")
    except sqlite3.OperationalError:
        pass
    con.commit()
    con.close()


# ---------------------------------------------------------------- validação
def corpo():
    dados = request.get_json(silent=True)
    if not isinstance(dados, dict):
        raise Invalido("Envie os dados em formato JSON.")
    return dados


def texto(dados, chave, rotulo, minimo=0, maximo=255, obrigatorio=True, multilinha=False):
    v = dados.get(chave)
    if v is None or v == "":
        if obrigatorio:
            raise Invalido(f"Informe {rotulo}.")
        return ""
    if not isinstance(v, str):
        raise Invalido(f"{rotulo[0].upper() + rotulo[1:]} inválido.")
    v = v.strip()
    if not multilinha:
        v = re.sub(r"\s+", " ", v)
    if CONTROLE.search(v):
        raise Invalido(f"{rotulo[0].upper() + rotulo[1:]} contém caracteres inválidos.")
    if len(v) < minimo or len(v) > maximo:
        raise Invalido(f"{rotulo[0].upper() + rotulo[1:]}: use de {minimo} a {maximo} caracteres.")
    if obrigatorio and not v:
        raise Invalido(f"Informe {rotulo}.")
    return v


def centavos(valor):
    if isinstance(valor, bool) or valor is None:
        raise Invalido("Valor inválido.")
    try:
        d = Decimal(str(valor).strip().replace(",", "."))
    except InvalidOperation:
        raise Invalido("Valor inválido.")
    if not d.is_finite() or d < 0 or d > Decimal("1000000"):
        raise Invalido("Valor inválido. Use um número de 0 a 1.000.000.")
    return int((d * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def url_http(valor, rotulo, obrigatorio=False, apenas_https=False):
    if valor in (None, ""):
        if obrigatorio:
            raise Invalido(f"Informe {rotulo}.")
        return ""
    if not isinstance(valor, str) or len(valor) > 500 or CONTROLE.search(valor):
        raise Invalido(f"{rotulo[0].upper() + rotulo[1:]} inválido.")
    try:
        p = urlparse(valor.strip())
        host = p.hostname
    except ValueError:
        raise Invalido(f'{rotulo} inválido.')
    permitidos = {"https"} if apenas_https else {"http", "https"}
    if p.scheme not in permitidos or not host or p.username or p.password:
        raise Invalido(f"{rotulo[0].upper() + rotulo[1:]} deve começar com {'https://' if apenas_https else 'http:// ou https://'}.")
    return valor.strip()


def categoria_nome(dados, chave="categoria"):
    nome = texto(dados, chave, "a categoria", 2, 60)
    if not re.fullmatch(r"[\w .,&/()'+\-]+", nome):
        raise Invalido("A categoria tem caracteres inválidos.")
    return nome


def garantir_categoria(nome, descricao=""):
    """Devolve o nome canônico (sem duplicar 'mesas' e 'Mesas') e cria a categoria se for nova."""
    con = db()
    achada = con.execute("SELECT nome FROM categorias WHERE nome = ? COLLATE NOCASE", (nome,)).fetchone()
    if achada:
        return achada["nome"]
    con.execute("INSERT INTO categorias (nome, descricao) VALUES (?, ?)", (nome, descricao))
    return nome


# ---------------------------------------------------------------- limite persistente de tentativas
def limitar(*regras):
    regras_hash = [(chave_privada(current_app.config["SECRET_KEY"], chave), limite, janela)
                   for chave, limite, janela in regras]
    if not consumir_limite(db(), regras_hash):
        raise Invalido("Muitas tentativas. Aguarde e tente novamente mais tarde.", 429)


DISPOSABLE_DOMAINS = {"mailinator.com", "tempmail.com", "10minutemail.com", "yopmail.com", "guerrillamail.com", "dispostable.com", "trashmail.com"}

def nome_real_valido(nome):
    if not isinstance(nome, str): return False
    n = nome.strip()
    partes = n.split()
    if len(partes) < 2: return False
    if not re.fullmatch(r"[A-Za-zÀ-ÖØ-öø-ÿ\s'-]+", n): return False
    lower = n.lower()
    if any(w in lower for w in ["teste", "abc", "123", "fulano", "usuario", "admin"]):
        if len(set(partes)) == 1 or len(n) < 5: return False
    return True

def email_real_valido(email):
    if not EMAIL.match(email): return False
    domain = email.split("@")[1].lower()
    if domain in DISPOSABLE_DOMAINS: return False
    return True

def telefone_valido(tel):
    s = re.sub(r'\D', '', str(tel))
    if not (10 <= len(s) <= 11): return False
    ddd = int(s[:2])
    if not (11 <= ddd <= 99): return False
    return True

def cpf_valido(value):
    s = re.sub(r'\D', '', str(value))
    if len(s) != 11 or len(set(s)) == 1 or s in ("11111111111", "22222222222", "33333333333", "44444444444", "55555555555", "66666666666", "77777777777", "88888888888", "99999999999", "00000000000"): return False
    def calc(v, w):
        rem = sum(int(c) * w for c, w in zip(v, range(w, 1, -1))) % 11
        return 0 if rem < 2 else 11 - rem
    return int(s[9]) == calc(s[:9], 10) and int(s[10]) == calc(s[:10], 11)


# ---------------------------------------------------------------- serialização
def usuario_dict(u):
    return {"id": u["id"], "nome": u["nome"], "email": u["email"], "telefone": u["telefone"], "cpf": u["cpf"] if "cpf" in u.keys() else "", "tipo": u["tipo"], "email_verificado": bool(u["email_verificado"])}


def produto_dict(p):
    midias = [{"id": m["id"], "tipo": m["tipo"], "url": "/media/"+m["arquivo"]} for m in db().execute("SELECT * FROM produto_midias WHERE produto_id=? ORDER BY id", (p["id"],))]
    return {
        "midias": midias,
        "id": p["id"], "nome": p["nome"], "categoria": p["categoria"], "preco": p["preco_centavos"] / 100,
        "imagem": next((m["url"] for m in midias if m["tipo"] == "imagem"), p["imagem"]), "descricao": p["descricao"], "desmontavel": bool(p["desmontavel"]),
        "detalhe_desmontagem": p["detalhe_desmontagem"],
    }


def pedidos_dict(linhas, admin=False):
    linhas = list(linhas)
    if not linhas:
        return []
    ids = [r["id"] for r in linhas]
    marcas = ",".join("?" * len(ids))  # só "?" - os valores vão como parâmetros
    itens, hist = {}, {}
    for i in db().execute(f"SELECT * FROM pedido_itens WHERE pedido_id IN ({marcas}) ORDER BY id", ids):
        try:
            extra = json.loads(i["personalizacao_json"]) if i["personalizacao_json"] else None
        except ValueError:
            extra = None
        itens.setdefault(i["pedido_id"], []).append({
            "produto_id": i["produto_id"], "nome": i["nome"], "quantidade": i["quantidade"], "preco_unitario": i["preco_centavos"] / 100,
            "personalizacao_json": extra,
        })
    for h in db().execute(f"SELECT * FROM pedido_historico WHERE pedido_id IN ({marcas}) ORDER BY id", ids):
        hist.setdefault(h["pedido_id"], []).append({"status": h["status"], "mensagem": h["mensagem"], "criado_em": h["criado_em"]})
    saida = []
    for r in linhas:
        d = {
            "id": r["id"], "codigo": r["codigo"], "status": r["status"], "preco_status": r["preco_status"],
            "valor_total": r["valor_centavos"] / 100, "link_pagamento": r["link_pagamento"],
            "previsao_entrega": r["previsao_entrega"], "criado_em": r["criado_em"],
            "itens": itens.get(r["id"], []), "historico": hist.get(r["id"], []),
        }
        entrega = db().execute("SELECT * FROM entregas WHERE pedido_id=?", (r["id"],)).fetchone()
        d["entrega"] = dict(entrega) if entrega else None
        d["pagamento_integrado"] = bool(db().execute("SELECT 1 FROM pagamentos WHERE pedido_id=?", (r["id"],)).fetchone())
        if admin:
            d.update({"cliente": r["cliente"], "email": r["email"], "telefone": r["telefone"]})
        saida.append(d)
    return saida


SELECT_PEDIDO = """SELECT p.*, u.nome AS cliente, u.email AS email, u.telefone AS telefone
                   FROM pedidos p JOIN usuarios u ON u.id = p.usuario_id"""


def historico(pedido_id, status, mensagem):
    db().execute("INSERT INTO pedido_historico (pedido_id, status, mensagem, criado_em) VALUES (?,?,?,?)",
                 (pedido_id, status, mensagem, agora()))


def notificar(pedido_id, assunto, mensagem):
    """Registra e-mail para envio por comando agendado, sem travar a compra."""
    try:
        pedido = db().execute(SELECT_PEDIDO + " WHERE p.id = ?", (pedido_id,)).fetchone()
        if pedido:
            db().execute("INSERT INTO notificacoes(destinatario,assunto,mensagem,criado_em) VALUES(?,?,?,?)", (pedido["email"], "GA Marcenaria - "+assunto, pedido["codigo"]+": "+mensagem, agora()))
            db().commit()
    except Exception:
        current_app.logger.exception("Falha ao registrar notificação do pedido %s", pedido_id)


def criar_pedido(usuario_id, itens):
    """itens: lista de (produto_id|None, nome, preco_centavos, quantidade, personalizacao|None)."""
    con = db()
    total = sum(p * q for _, _, p, q, _ in itens)
    cur = con.execute(
        "INSERT INTO pedidos (codigo, usuario_id, valor_centavos, criado_em) VALUES (?,?,?,?)",
        ("TMP-" + secrets.token_hex(6), usuario_id, total, agora()))
    pid = cur.lastrowid
    codigo = f"GA-{date.today().year}-{pid:05d}"
    con.execute("UPDATE pedidos SET codigo = ? WHERE id = ?", (codigo, pid))
    for prod_id, nome, preco, qtd, extra in itens:
        con.execute(
            "INSERT INTO pedido_itens (pedido_id, produto_id, nome, preco_centavos, quantidade, personalizacao_json) VALUES (?,?,?,?,?,?)",
            (pid, prod_id, nome, preco, qtd, json.dumps(extra, ensure_ascii=False) if extra else None))
    historico(pid, "recebido", "Pedido recebido. A marcenaria vai conferir medidas e valor.")
    con.commit()
    return pid


# ---------------------------------------------------------------- app
def create_app(config=None):
    app = Flask(__name__, static_folder=None)
    instancia = Path(os.environ.get("INSTANCE_DIR", BASE / "instance"))
    instancia.mkdir(parents=True, exist_ok=True)
    app.config.update(
        DATABASE=os.environ.get("DATABASE", str(instancia / "ga.db")),
        FRONTEND_DIR=str(Path(os.environ.get("FRONTEND_DIR", BASE.parent / "frontend")).resolve()),
        MAX_CONTENT_LENGTH=21 * 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_REFRESH_EACH_REQUEST=False,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "0") == "1",
        PERMANENT_SESSION_LIFETIME=7 * 24 * 3600,
        JSON_AS_ASCII=False,
    )
    if config:
        app.config.update(config)
    app.config.setdefault("SECRET_KEY", None)
    if not app.config["SECRET_KEY"]:
        app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or chave_secreta(instancia)
    if os.environ.get("GA_AMBIENTE", "local") == "producao":
        hosts = [h.strip() for h in os.environ.get("GA_HOSTS", "").split(",") if h.strip()]
        if not hosts or not app.config["SESSION_COOKIE_SECURE"] or not os.environ.get("SECRET_KEY") or len(app.config["SECRET_KEY"]) < 32:
            raise RuntimeError("Produção exige GA_HOSTS, COOKIE_SECURE=1 e SECRET_KEY aleatória de pelo menos 32 caracteres.")
        app.config["TRUSTED_HOSTS"] = hosts
    if os.environ.get("TRUST_PROXY") == "1":
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    iniciar_banco(app)
    with app.app_context():
        criar_admin_do_ambiente()

    @app.teardown_appcontext
    def fechar(_):
        con = g.pop("db", None)
        if con is not None:
            con.close()

    # ---------- segurança comum
    @app.before_request
    def protecao_csrf():
        if request.content_length and request.content_length > 256*1024 and not re.fullmatch(r"/api/admin/products/\d+/media", request.path):
            abort(413)
        if request.method in ("GET", "HEAD", "OPTIONS") or not request.path.startswith("/api/"):
            return None
        if request.method == "POST" and re.fullmatch(r"/api/webhooks/infinitepay/[A-Za-z0-9_-]{32,128}", request.path):
            return None  # autenticação própria do webhook + confirmação na API externa
        origem = request.headers.get("Origin")
        if origem and urlparse(origem).netloc != request.host:
            return jsonify(erro="Origem não permitida."), 403
        enviado = request.headers.get("X-CSRF-Token", "")
        esperado = session.get("csrf", "")
        if not esperado or not secrets.compare_digest(enviado, esperado):
            return jsonify(erro="Sessão expirada. Recarregue a página e tente de novo."), 403
        return None

    @app.after_request
    def cabecalhos(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        resp.headers.setdefault("Content-Security-Policy", (
           "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; img-src 'self' https: data:; media-src 'self'; connect-src 'self'; "
            "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"))
        if app.config["SESSION_COOKIE_SECURE"]:
            resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        if request.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.errorhandler(Invalido)
    def invalido(e):
        return jsonify(erro=e.mensagem), e.status

    @app.errorhandler(HTTPException)
    def http_erro(e):
        if request.path.startswith("/api/"):
            textos = {404: "Não encontrado.", 405: "Método não permitido.", 413: "Dados grandes demais."}
            return jsonify(erro=textos.get(e.code, e.description)), e.code
        return e

    @app.errorhandler(Exception)
    def erro_inesperado(e):
        app.logger.exception("Erro inesperado")
        return jsonify(erro="Erro interno. Tente novamente em instantes."), 500

    def usuario_atual():
        return usuario_sessao(db(), session.get("sid"))

    def exige_login(f):
        @wraps(f)
        def interno(*a, **k):
            u = usuario_atual()
            if not u:
                return jsonify(erro="Entre na sua conta para continuar."), 401
            g.usuario = u
            return f(*a, **k)
        return interno

    def exige_admin(f):
        @wraps(f)
        @exige_login
        def interno(*a, **k):
            if g.usuario["tipo"] != "admin":
                return jsonify(erro="Acesso restrito à administração."), 403
            if os.getenv("GA_AMBIENTE") == "producao" and session.get("admin_2fa") is not True:
                return jsonify(erro="Entre novamente usando seu autenticador."), 403
            return f(*a, **k)
        return interno

    # ---------- sessão / CSRF
    @app.get("/api/health")
    def health():
        db().execute("SELECT 1").fetchone()
        return jsonify(status="ok", banco="conectado", motor="SQLite")

    @app.get("/api/csrf")
    def csrf():
        if not session.get("csrf"):
            session["csrf"] = secrets.token_urlsafe(32)
        return jsonify(token=session["csrf"])

    # ---------- autenticação
    def abrir_sessao(usuario):
        duracao = 8 * 3600 if usuario["tipo"] == "admin" else 7 * 24 * 3600
        sid = criar_sessao(db(), usuario["id"], duracao, session.get("sid"))
        session.clear()
        session.permanent = True
        session["sid"] = sid
        session["csrf"] = secrets.token_urlsafe(32)

    @app.post("/api/auth/register")
    def registrar_usuario():
        d = corpo()
        ip = request.remote_addr or "?"
        limitar((f"reg:{ip}", 10, 3600))
        nome = texto(d, "nome", "seu nome", 2, 120)
        email = texto(d, "email", "o e-mail", 5, 254).lower()
        if not EMAIL.match(email):
            raise Invalido("E-mail inválido.")
        senha = d.get("senha")
        if not isinstance(senha, str) or not (12 <= len(senha) <= 128):
            raise Invalido("A senha deve ter de 12 a 128 caracteres.")
        telefone = re.sub(r"\D", "", str(d.get("telefone") or ""))
        if not (10 <= len(telefone) <= 13):
            raise Invalido("Informe o telefone com DDD.")
        cpf = re.sub(r"\D", "", str(d.get("cpf") or ""))
        
        if not current_app.config.get("TESTING"):
            if not nome_real_valido(nome):
                raise Invalido("Informe seu nome completo real (nome e sobrenome válidos, sem textos genéricos).")
            if not email_real_valido(email):
                raise Invalido("E-mail inválido ou domínio de e-mail temporário não permitido.")
            if not telefone_valido(telefone):
                raise Invalido("Informe um número de telefone/WhatsApp real com DDD válido.")
            if not cpf_valido(cpf):
                raise Invalido("CPF inválido ou número fictício. Informe um CPF real para faturamento e segurança.")
        else:
            if not cpf: cpf = "12345678909"

        con = db()
        if cpf and con.execute("SELECT 1 FROM usuarios WHERE cpf = ?", (cpf,)).fetchone():
            raise Invalido("Este CPF já está cadastrado em outra conta.", 409)

        try:
            cur = con.execute(
                "INSERT INTO usuarios (nome, email, telefone, cpf, senha_hash, criado_em) VALUES (?,?,?,?,?,?)",
                (nome, email, telefone, cpf, generate_password_hash(senha), agora()))
            con.commit()
        except sqlite3.IntegrityError:
            raise Invalido("Este e-mail já está cadastrado. Entre na sua conta.", 409)
        u = con.execute("SELECT * FROM usuarios WHERE id = ?", (cur.lastrowid,)).fetchone()
        abrir_sessao(u)
        return jsonify(usuario=usuario_dict(u), mensagem="Conta criada com sucesso.", csrf_token=session["csrf"]), 201

    @app.post("/api/auth/login")
    def entrar():
        d = corpo()
        email = str(d.get("email") or "").strip().lower()[:254]
        senha = d.get("senha")
        if not isinstance(senha, str) or len(senha) > 128:
            raise Invalido("E-mail ou senha inválidos.", 401)
        chave = f"login:{request.remote_addr}:{email}"
        limitar((chave, 8, 600), (f"login-ip:{request.remote_addr}", 40, 600))
        u = db().execute("SELECT * FROM usuarios WHERE email = ?", (email,)).fetchone()
        ok = check_password_hash(u["senha_hash"] if u else HASH_FALSO, senha)
        if not (u and ok):
            raise Invalido("E-mail ou senha inválidos.", 401)
        if u["tipo"] == "admin" and not customer_care.check_admin_totp(db(), u["id"], d.get("totp")):
            raise Invalido("Código do autenticador necessário ou inválido. Em produção, configure o 2FA administrativo.", 401)
        abrir_sessao(u)
        if u["tipo"] == "admin" and db().execute("SELECT 1 FROM admin_totp WHERE usuario_id=?", (u["id"],)).fetchone():
            session["admin_2fa"] = True
        return jsonify(usuario=usuario_dict(u), mensagem="Acesso realizado.", csrf_token=session["csrf"])

    @app.post("/api/auth/logout")
    def sair():
        revogar_sessao(db(), session.get("sid"))
        db().commit()
        session.clear()
        session["csrf"] = secrets.token_urlsafe(32)
        return jsonify(mensagem="Você saiu da sua conta.", csrf_token=session["csrf"])

    @app.get("/api/auth/me")
    def eu():
        u = usuario_atual()
        return jsonify(usuario=usuario_dict(u) if u else None)

    @app.post("/api/alterar-senha")
    @exige_login
    def alterar_senha():
        d = corpo()
        limitar((f"alterar-senha:{g.usuario['id']}", 5, 3600))
        senha_atual = d.get("senha_atual")
        nova_senha = d.get("nova_senha")
        if not isinstance(senha_atual, str) or not check_password_hash(g.usuario["senha_hash"], senha_atual):
            raise Invalido("Senha atual incorreta.", 401)
        if not isinstance(nova_senha, str) or not (12 <= len(nova_senha) <= 128):
            raise Invalido("A nova senha deve ter de 12 a 128 caracteres.")
        con = db()
        con.execute("BEGIN IMMEDIATE")
        con.execute("UPDATE usuarios SET senha_hash = ? WHERE id = ?", (generate_password_hash(nova_senha), g.usuario["id"]))
        con.execute("DELETE FROM sessoes WHERE usuario_id = ?", (g.usuario["id"],))
        auditar(con, g.usuario["id"], "alterar_senha", "usuario", g.usuario["id"])
        con.commit()
        session.clear()
        session["csrf"] = secrets.token_urlsafe(32)
        return jsonify(mensagem="Senha alterada com sucesso. Entre novamente com a nova senha.")

    @app.post("/api/admin/clients/<int:uid>/password")
    @exige_admin
    def admin_resetar_senha_cliente(uid):
        d = corpo()
        nova_senha = d.get("nova_senha")
        if not isinstance(nova_senha, str) or not (6 <= len(nova_senha) <= 128):
            raise Invalido("A nova senha deve ter no mínimo 6 caracteres.")
        con = db()
        u = con.execute("SELECT id, tipo FROM usuarios WHERE id = ?", (uid,)).fetchone()
        if not u or u["tipo"] != "cliente":
            raise Invalido("Cliente não encontrado.", 404)
        con.execute("BEGIN IMMEDIATE")
        con.execute("UPDATE usuarios SET senha_hash = ? WHERE id = ?", (generate_password_hash(nova_senha), uid))
        con.execute("DELETE FROM sessoes WHERE usuario_id = ?", (uid,))
        auditar(con, g.usuario["id"], "redefinir_senha_cliente", "usuario", uid)
        con.commit()
        return jsonify(mensagem="Senha do cliente redefinida com sucesso.")

    # ---------- catálogo (público)
    @app.get("/api/products")
    def listar_produtos():
        linhas = db().execute("SELECT * FROM produtos WHERE ativo = 1 ORDER BY id DESC").fetchall()
        return jsonify(produtos=[produto_dict(p) for p in linhas])

    @app.get("/api/categories")
    def listar_categorias():
        linhas = db().execute("SELECT nome, descricao FROM categorias ORDER BY id").fetchall()
        return jsonify(categorias=[{"nome": c["nome"], "descricao": c["descricao"]} for c in linhas])

    # ---------- administração do catálogo
    @app.get("/api/admin/clients")
    @exige_admin
    def listar_clientes():
        linhas = db().execute("""
            SELECT u.id, u.nome, u.email, u.telefone, u.cpf, u.criado_em,
                   (SELECT COUNT(*) FROM pedidos p WHERE p.usuario_id = u.id) AS total_pedidos
            FROM usuarios u
            WHERE u.tipo = 'cliente'
            ORDER BY u.id DESC
        """).fetchall()
        return jsonify(clientes=[dict(r) for r in linhas])

    @app.get("/api/admin/categories-with-counts")
    @exige_admin
    def categorias_com_contagem():
        linhas = db().execute("""
            SELECT c.id, c.nome, c.descricao,
                   (SELECT COUNT(*) FROM produtos pr WHERE pr.categoria = c.nome AND pr.ativo = 1) AS total_produtos
            FROM categorias c
            ORDER BY c.id
        """).fetchall()
        return jsonify(categorias=[dict(r) for r in linhas])

    @app.post("/api/admin/products")
    @exige_admin
    def criar_produto():
        d = corpo()
        nome = texto(d, "nome", "o nome", 2, 160)
        cat = garantir_categoria(categoria_nome(d))
        preco = centavos(d.get("preco"))
        imagem = url_http(d.get("imagem_url", d.get("imagem")), "a imagem (URL)")
        descricao = texto(d, "descricao", "a descrição", 0, 2000, obrigatorio=False, multilinha=True)
        desmontavel = 1 if str(d.get("desmontavel", "")).lower() in ("1", "true", "on", "sim") else 0
        detalhe = texto(d, "detalhe_desmontagem", "os detalhes da desmontagem", 0, 255, obrigatorio=False)
        cur = db().execute(
            "INSERT INTO produtos (nome, categoria, preco_centavos, imagem, descricao, desmontavel, detalhe_desmontagem, criado_em) VALUES (?,?,?,?,?,?,?,?)",
            (nome, cat, preco, imagem, descricao, desmontavel, detalhe, agora()))
        auditar(db(), g.usuario["id"], "criar", "produto", cur.lastrowid)
        db().commit()
        p = db().execute("SELECT * FROM produtos WHERE id = ?", (cur.lastrowid,)).fetchone()
        return jsonify(produto=produto_dict(p), mensagem="Produto cadastrado."), 201

    @app.delete("/api/admin/products/<int:pid>")
    @exige_admin
    def remover_produto(pid):
        cur = db().execute("UPDATE produtos SET ativo = 0 WHERE id = ? AND ativo = 1", (pid,))  # pedidos antigos continuam intactos
        if not cur.rowcount:
            raise Invalido("Produto não encontrado.", 404)
        auditar(db(), g.usuario["id"], "desativar", "produto", pid)
        db().commit()
        return jsonify(mensagem="Produto removido da loja.")

    @app.post("/api/admin/categories")
    @exige_admin
    def criar_categoria():
        d = corpo()
        nome = categoria_nome(d, "nome")
        desc = texto(d, "descricao", "a descrição", 0, 120, obrigatorio=False)
        existia = db().execute("SELECT 1 FROM categorias WHERE nome = ? COLLATE NOCASE", (nome,)).fetchone()
        if existia:
            raise Invalido("Essa categoria já existe.", 409)
        garantir_categoria(nome, desc)
        auditar(db(), g.usuario["id"], "criar", "categoria", nome)
        db().commit()
        return jsonify(mensagem="Categoria criada."), 201

    @app.delete("/api/admin/categories/<path:nome>")
    @exige_admin
    def remover_categoria(nome):
        if db().execute("SELECT 1 FROM produtos WHERE categoria = ? COLLATE NOCASE AND ativo = 1", (nome,)).fetchone():
            raise Invalido("Há produtos nessa categoria. Mude ou remova os produtos antes.", 409)
        cur = db().execute("DELETE FROM categorias WHERE nome = ? COLLATE NOCASE", (nome,))
        if not cur.rowcount:
            raise Invalido("Categoria não encontrada.", 404)
        auditar(db(), g.usuario["id"], "remover", "categoria", nome)
        db().commit()
        return jsonify(mensagem="Categoria removida.")

    # ---------- pedidos do cliente
    @app.post("/api/orders")
    @exige_login
    def novo_pedido():
        d = corpo()
        limitar((f"ped:{g.usuario['id']}", 20, 3600))
        itens_in = d.get("itens")
        if not isinstance(itens_in, list) or not (1 <= len(itens_in) <= 50):
            raise Invalido("Adicione de 1 a 50 itens ao pedido.")
        itens = []
        for item in itens_in:
            if not isinstance(item, dict):
                raise Invalido("Item inválido.")
            try:
                pid, qtd = int(item.get("id")), int(item.get("quantidade", 1))
            except (TypeError, ValueError):
                raise Invalido("Item inválido.")
            if not (1 <= qtd <= 99):
                raise Invalido("A quantidade deve ser de 1 a 99.")
            p = db().execute("SELECT * FROM produtos WHERE id = ? AND ativo = 1", (pid,)).fetchone()
            if not p:
                raise Invalido("Um dos produtos não está mais disponível. Atualize a lista.", 409)
            extra = item.get("opcoes")
            if extra is not None and (not isinstance(extra, dict) or len(json.dumps(extra)) > 4000):
                raise Invalido("Opções do item inválidas.")
            itens.append((p["id"], p["nome"], p["preco_centavos"], qtd, extra or None))  # o preço vem do banco, nunca do navegador
        pid = criar_pedido(g.usuario["id"], itens)
        ped = pedidos_dict(db().execute(SELECT_PEDIDO + " WHERE p.id = ?", (pid,)).fetchall())[0]
        notificar(pid, "Pedido recebido", "Recebemos seu pedido. Acompanhe os detalhes no site.")
        return jsonify(codigo=ped["codigo"], pedido=ped), 201

    @app.post("/api/ideas")
    @exige_login
    def nova_ideia():
        d = corpo()
        limitar((f"ped:{g.usuario['id']}", 20, 3600))
        nome = texto(d, "nome", "o nome do móvel", 2, 160)
        resumo = texto(d, "resumo", "o resumo da ideia", 1, 4000, multilinha=True)
        pid = criar_pedido(g.usuario["id"], [(None, nome, 0, 1, {"resumo": resumo})])
        ped = pedidos_dict(db().execute(SELECT_PEDIDO + " WHERE p.id = ?", (pid,)).fetchall())[0]
        notificar(pid, "Pedido recebido", "Recebemos seu pedido. Acompanhe os detalhes no site.")
        return jsonify(codigo=ped["codigo"], pedido=ped), 201

    @app.get("/api/orders")
    @exige_login
    def meus_pedidos():
        linhas = db().execute(SELECT_PEDIDO + " WHERE p.usuario_id = ? ORDER BY p.id DESC LIMIT 100", (g.usuario["id"],)).fetchall()
        return jsonify(pedidos=pedidos_dict(linhas))

    @app.get("/api/orders/<string:codigo>")
    @exige_login
    def ver_pedido(codigo):
        r = db().execute(SELECT_PEDIDO + " WHERE p.codigo = ? COLLATE NOCASE", (codigo.strip()[:40],)).fetchone()
        # o cliente só vê o próprio pedido; para os outros a resposta é igual à de "não existe"
        if not r or (r["usuario_id"] != g.usuario["id"] and g.usuario["tipo"] != "admin"):
            raise Invalido("Pedido não encontrado.", 404)
        return jsonify(pedido=pedidos_dict([r])[0])

    @app.post("/api/orders/<int:oid>/accept-price")
    @exige_login
    def aceitar_preco(oid):
        db().execute("BEGIN IMMEDIATE")
        r = db().execute("SELECT * FROM pedidos WHERE id = ? AND usuario_id = ?", (oid, g.usuario["id"])).fetchone()
        if not r:
            raise Invalido("Pedido não encontrado.", 404)
        if r["status"] in ("cancelado", "entregue") or r["preco_status"] != "aguardando_cliente":
            raise Invalido("Este pedido não tem novo valor para aprovar.", 409)
        entrega = db().execute("SELECT * FROM entregas WHERE pedido_id=?", (oid,)).fetchone()
        if not entrega or entrega["frete"] is None:
            raise Invalido("Defina o frete antes de aprovar.", 409)
        esperado = corpo().get("valor_centavos")
        if (esperado is not None and esperado != r["valor_centavos"]) or (os.getenv("GA_AMBIENTE") == "producao" and esperado is None):
            raise Invalido("O valor mudou. Recarregue o pedido e confira novamente.", 409)
        if os.getenv("GA_AMBIENTE") == "producao" and not g.usuario["email_verificado"]:
            raise Invalido("Confirme seu e-mail antes de aprovar.", 403)
        db().execute("UPDATE pedidos SET preco_status = 'aprovado', status = 'aguardando_pagamento' WHERE id = ?", (oid,))
        historico(oid, "aguardando_pagamento", "Cliente aprovou o valor. Aguardando o link de pagamento.")
        db().commit()
        return jsonify(mensagem="Valor aprovado.")

    # ---------- administração dos pedidos
    @app.get("/api/admin/dashboard")
    @exige_admin
    def painel():
        con = db()
        marcas = ",".join("?" * len(FATURADOS))
        est = {
            "clientes": con.execute("SELECT COUNT(*) FROM usuarios WHERE tipo = 'cliente'").fetchone()[0],
            "produtos": con.execute("SELECT COUNT(*) FROM produtos WHERE ativo = 1").fetchone()[0],
            "pedidos": con.execute("SELECT COUNT(*) FROM pedidos").fetchone()[0],
            "faturamento": (con.execute(f"SELECT COALESCE(SUM(valor_centavos),0) FROM pedidos WHERE status IN ({marcas})", FATURADOS).fetchone()[0]) / 100,
        }
        linhas = con.execute(SELECT_PEDIDO + " ORDER BY p.id DESC LIMIT 100").fetchall()
        return jsonify(estatisticas=est, pedidos=pedidos_dict(linhas, admin=True))

    @app.patch("/api/admin/orders/<int:oid>")
    @exige_admin
    def atualizar_pedido(oid):
        d = corpo()
        con = db()
        con.execute("BEGIN IMMEDIATE")
        r = con.execute("SELECT * FROM pedidos WHERE id = ?", (oid,)).fetchone()
        if not r:
            raise Invalido("Pedido não encontrado.", 404)
        mensagem = texto(d, "mensagem", "a mensagem", 0, 500, obrigatorio=False, multilinha=True)
        status, preco_status, valor = r["status"], r["preco_status"], r["valor_centavos"]
        notas = []

        if d.get("novo_valor") not in (None, ""):
            if status not in ("recebido", "aguardando_pagamento"):
                raise Invalido("Só é possível mudar o valor antes do pagamento.", 409)
            if r["link_pagamento"] or con.execute("SELECT 1 FROM pagamentos WHERE pedido_id=?", (oid,)).fetchone():
                raise Invalido("Cobrança já emitida. Concilie antes de alterar valores.", 409)
            entrega = con.execute("SELECT * FROM entregas WHERE pedido_id=?", (oid,)).fetchone()
            if not entrega or entrega["frete"] is None:
                raise Invalido("Defina o frete antes de enviar o valor.", 409)
            valor, preco_status = centavos(d["novo_valor"]) + entrega["frete"] + entrega["embalagem"], "aguardando_cliente"
            status = "recebido"
            con.execute("UPDATE pedidos SET link_pagamento = '' WHERE id = ?", (oid,))
            notas.append("Novo valor enviado ao cliente para aprovação.")

        novo = d.get("status")
        if novo not in (None, "") and novo != status:
            if status in ("cancelado", "entregue"):
                raise Invalido("Pedido encerrado: não é possível reabrir.", 409)
            if novo not in STATUS:
                raise Invalido("Status inválido.")
            if novo in EXIGEM_PRECO_APROVADO and preco_status != "aprovado":
                raise Invalido("O cliente ainda não aprovou o valor deste pedido.", 409)
            proximos = {"recebido": {"cancelado"}, "aguardando_pagamento": {"pago", "cancelado"}, "pago": {"em_producao"}, "em_producao": {"pronto"}, "pronto": {"em_entrega", "entregue"}, "em_entrega": {"entregue"}}
            if novo not in proximos.get(status, set()):
                raise Invalido("Transição de status inválida.", 409)
            if novo == "cancelado" and (r["link_pagamento"] or con.execute("SELECT 1 FROM pagamentos WHERE pedido_id=?", (oid,)).fetchone()):
                raise Invalido("Há cobrança emitida; concilie o cancelamento com a InfinitePay.", 409)
            if novo == "pago" and (os.getenv("GA_AMBIENTE") == "producao" or con.execute("SELECT 1 FROM pagamentos WHERE pedido_id=?", (oid,)).fetchone()):
                raise Invalido("Confirme o pagamento pela integração InfinitePay.", 409)
            status = novo
            notas.append("Status atualizado.")

        previsao = r["previsao_entrega"]
        if "previsao_entrega" in d:
            v = d["previsao_entrega"]
            if v in (None, ""):
                novo_prev = None
            else:
                try:
                    novo_prev = date.fromisoformat(str(v)).isoformat()
                except ValueError:
                    raise Invalido("Data de previsão inválida.")
            if novo_prev != previsao:
                previsao = novo_prev
                notas.append("Previsão de entrega: " + (date.fromisoformat(previsao).strftime("%d/%m/%Y") if previsao else "sem data") + ".")

        con.execute("UPDATE pedidos SET status=?, preco_status=?, valor_centavos=?, previsao_entrega=? WHERE id=?",
                    (status, preco_status, valor, previsao, oid))
        if mensagem or notas:
            historico(oid, status, mensagem or " ".join(notas))
        auditar(con, g.usuario["id"], "atualizar", "pedido", oid)
        con.commit()
        ped = pedidos_dict(con.execute(SELECT_PEDIDO + " WHERE p.id = ?", (oid,)).fetchall(), admin=True)[0]
        if mensagem or notas:
            notificar(oid, "Atualização do pedido", mensagem or " ".join(notas))
        return jsonify(mensagem="Pedido atualizado.", pedido=ped)

    @app.post("/api/admin/orders/<int:oid>/payment-link")
    @exige_admin
    def link_pagamento(oid):
        d = corpo()
        link = url_http(d.get("link"), "o link de pagamento", apenas_https=True)
        if link and not commerce.link_seguro(link):
            raise Invalido("Use um link oficial InfinitePay.")
        db().execute("BEGIN IMMEDIATE")
        r = db().execute("SELECT * FROM pedidos WHERE id=?", (oid,)).fetchone()
        if not r: raise Invalido("Pedido não encontrado.", 404)
        if r["status"] != "aguardando_pagamento" or r["preco_status"] != "aprovado" or r["link_pagamento"] or db().execute("SELECT 1 FROM pagamentos WHERE pedido_id=?", (oid,)).fetchone():
            raise Invalido("Pedido não apto ou cobrança já emitida.", 409)
        if os.getenv("GA_AMBIENTE") == "producao": raise Invalido("Use o checkout integrado em produção.", 409)
        cur = db().execute("UPDATE pedidos SET link_pagamento = ? WHERE id = ?", (link, oid))
        if not cur.rowcount:
            raise Invalido("Pedido não encontrado.", 404)
        if link:
            historico(oid, db().execute("SELECT status FROM pedidos WHERE id = ?", (oid,)).fetchone()["status"], "Link de pagamento disponível.")
        auditar(db(), g.usuario["id"], "alterar_link_pagamento", "pedido", oid)
        db().commit()
        if link:
            notificar(oid, "Link de pagamento", "O link foi cadastrado. Consulte seu pedido no site após aprovar o valor.")
        return jsonify(mensagem="Link salvo.")

    commerce.register(app, db, exige_login, exige_admin, Invalido, corpo, texto, centavos, agora, produto_dict, categoria_nome, garantir_categoria, url_http, historico, notificar, limitar)

    customer_care.register(app, db, exige_login, exige_admin, Invalido, corpo, texto, agora, limitar)

    # ---------- site (arquivos da pasta frontend)
    @app.get("/")
    def pagina_inicial():
        return send_from_directory(current_app.config["FRONTEND_DIR"], "index.html", max_age=0)

    @app.get("/admin")
    def painel_admin():
        return send_from_directory(current_app.config["FRONTEND_DIR"], "admin.html", max_age=0)

    @app.get("/politica-de-privacidade")
    def politica_privacidade():
        return send_from_directory(current_app.config["FRONTEND_DIR"], "politica-de-privacidade.html", max_age=86400)

    @app.get("/termos-de-uso")
    def termos_uso():
        return send_from_directory(current_app.config["FRONTEND_DIR"], "termos-de-uso.html", max_age=86400)

    @app.get("/politica-de-reembolso")
    def politica_reembolso():
        return send_from_directory(current_app.config["FRONTEND_DIR"], "politica-de-reembolso.html", max_age=86400)

    @app.get("/<path:caminho>")
    def arquivos(caminho):
        if caminho.startswith("api/") or any(p.startswith(".") for p in caminho.split("/")):
            abort(404)
        resp = send_from_directory(current_app.config["FRONTEND_DIR"], caminho, max_age=86400)
        if caminho.endswith(".html"):
            resp.headers["Cache-Control"] = "no-cache"
        return resp

    # ---------- comandos: flask --app app create-admin | seed-demo
    @app.cli.command("create-admin")
    @click.option("--email", prompt="E-mail do administrador")
    @click.option("--nome", default="Administrador", show_default=True)
    @click.password_option(prompt="Senha (mín. 12 caracteres)")
    def cmd_admin(email, nome, password):
        """Cria uma conta administrativa exclusiva ou redefine sua senha."""
        garantir_admin(email, nome, password)
        click.echo(f"Administrador pronto: {email.strip().lower()}")

    @app.cli.command("enable-admin-2fa")
    @click.option("--email", prompt="E-mail do administrador")
    def cmd_totp(email):
        """Configura autenticador por terminal local confiável, nunca por chat."""
        import base64
        con = db()
        u = con.execute("SELECT id FROM usuarios WHERE email=? AND tipo='admin'", (email.strip().lower(),)).fetchone()
        if not u: raise click.ClickException("Administrador não encontrado.")
        try: enc = customer_care.cipher()
        except Exception: raise click.ClickException("Configure GA_CHAVE_INTEGRACOES.")
        secret = base64.b32encode(secrets.token_bytes(20)).decode()
        click.echo("Cadastre manualmente no autenticador (TOTP, 6 dígitos, 30s): " + secret)
        code = click.prompt("Código atual", hide_input=True)
        step = customer_care.totp_step(secret, code)
        if step is None: raise click.ClickException("Código inválido; nada alterado.")
        con.execute("INSERT INTO admin_totp VALUES(?,?,?) ON CONFLICT(usuario_id) DO UPDATE SET segredo=excluded.segredo,ultimo_passo=excluded.ultimo_passo", (u[0],enc.encrypt(secret.encode()).decode(),step))
        con.execute("DELETE FROM sessoes WHERE usuario_id=?",(u[0],))
        auditar(con,u[0],"configurar_2fa","admin",u[0]); con.commit()
        click.echo("2FA habilitado; aguarde o próximo código para entrar.")

    @app.cli.command("backup-db")
    @click.option("--destino", required=True, type=click.Path(path_type=Path))
    def cmd_backup(destino):
        """Gera uma cópia consistente fora do diretório público."""
        destino = destino.resolve()
        if destino.is_relative_to(Path(app.config["FRONTEND_DIR"]).resolve()):
            raise click.ClickException("Não grave backups dentro do frontend.")
        try:
            caminho = backup_banco(app.config["DATABASE"], destino)
        except (OSError, sqlite3.Error, RuntimeError) as e:
            raise click.ClickException(str(e)) from e
        click.echo(f"Backup criado: {caminho}. Contém dados pessoais; proteja o arquivo.")

    @app.cli.command("send-notifications")
    def cmd_notifications():
        """Executar periodicamente em um único processo. Não imprime dados pessoais."""
        if not commerce.email_ready(): raise click.ClickException("Configure SMTP primeiro.")
        con = db()
        enviados = 0
        for n in con.execute("SELECT * FROM notificacoes WHERE estado='pendente' AND tentativas<5 ORDER BY id LIMIT 30").fetchall():
            try:
                commerce.send_mail(n["destinatario"], n["assunto"], n["mensagem"])
                con.execute("UPDATE notificacoes SET estado='enviado',tentativas=tentativas+1 WHERE id=?", (n["id"],)); enviados += 1
            except Exception:
                con.execute("UPDATE notificacoes SET tentativas=tentativas+1,estado=CASE WHEN tentativas>=4 THEN 'falhou' ELSE 'pendente' END WHERE id=?", (n["id"],))
            con.commit()
        click.echo(f"Enviados: {enviados}")

    @app.cli.command("seed-demo")
    def cmd_demo():
        """Cadastra alguns produtos de exemplo (apague depois pelo painel/DELETE)."""
        exemplos = [
            ("Prateleira rústica", "Prateleiras", 129.9, "Pinus maciço, fácil de montar.", 0),
            ("Mesa de jantar desmontável", "Mesas", 890, "Cabe no carro e monta em minutos.", 1),
            ("Nicho decorativo", "Nichos", 79.9, "Para livros e objetos.", 0),
            ("Balcão desmontável", "Bancadas", 1190, "Fecha e vira uma mala.", 1),
        ]
        for nome, cat, preco, desc, desm in exemplos:
            cat = garantir_categoria(cat)
            db().execute("INSERT INTO produtos (nome, categoria, preco_centavos, descricao, desmontavel, criado_em) VALUES (?,?,?,?,?,?)",
                         (nome, cat, centavos(preco), desc, desm, agora()))
        db().commit()
        click.echo(f"{len(exemplos)} produtos de exemplo cadastrados.")

    return app


def chave_secreta(instancia: Path) -> str:
    """Sem SECRET_KEY no ambiente, cria uma chave aleatória e guarda em instance/secret.key (só o dono lê)."""
    arq = instancia / "secret.key"
    if arq.exists():
        return arq.read_text().strip()
    chave = secrets.token_hex(32)
    arq.write_text(chave)
    try:
        arq.chmod(0o600)
    except OSError:
        pass
    return chave


def garantir_admin(email, nome, senha):
    email = email.strip().lower()
    if not EMAIL.match(email):
        raise click.ClickException("E-mail inválido.")
    if not 12 <= len(senha) <= 128:
        raise click.ClickException("Use uma senha de 12 a 128 caracteres para o administrador.")
    con = db()
    existe = con.execute("SELECT id FROM usuarios WHERE email = ?", (email,)).fetchone()
    if existe:
        if not con.execute("SELECT 1 FROM usuarios WHERE id=? AND tipo='admin'", (existe["id"],)).fetchone():
            raise click.ClickException("Este e-mail pertence a um cliente. Use um endereço administrativo exclusivo.")
        con.execute("UPDATE usuarios SET senha_hash=? WHERE id=?", (generate_password_hash(senha), existe["id"]))
        con.execute("DELETE FROM sessoes WHERE usuario_id=?", (existe["id"],))
        auditar(con, existe["id"], "redefinir_senha_cli", "admin", existe["id"])
    else:
        cur = con.execute("INSERT INTO usuarios (nome, email, telefone, senha_hash, tipo, criado_em) VALUES (?,?,?,?, 'admin', ?)",
                    (nome, email, "", generate_password_hash(senha), agora()))
        auditar(con, cur.lastrowid, "criar_cli", "admin", cur.lastrowid)
    con.commit()


def criar_admin_do_ambiente():
    """Se ADMIN_EMAIL e ADMIN_PASSWORD estiverem definidos e ainda não houver esse admin, cria."""
    email, senha = os.environ.get("ADMIN_EMAIL"), os.environ.get("ADMIN_PASSWORD")
    if not (email and senha):
        return
    if db().execute("SELECT 1 FROM usuarios WHERE email = ? AND tipo = 'admin'", (email.strip().lower(),)).fetchone():
        return
    garantir_admin(email, os.environ.get("ADMIN_NAME", "Administrador"), senha)


app = create_app()

if __name__ == "__main__":
    porta = int(os.environ.get("PORT", "5000"))
    try:
        from waitress import serve
        print(f"GA Marcenaria no ar: http://127.0.0.1:{porta}")
        serve(app, host="127.0.0.1", port=porta, threads=16)
    except ImportError:
        app.run(host="127.0.0.1", port=porta, debug=False)
