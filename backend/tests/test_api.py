import os
import sys
import tempfile
from pathlib import Path

import pytest

TMP = tempfile.mkdtemp()
(Path(TMP) / "front").mkdir()
(Path(TMP) / "front" / "index.html").write_text("<h1>ok</h1>")
(Path(TMP) / "front" / ".segredo").write_text("x")
(Path(TMP) / "segredo.txt").write_text("fora da pasta")
os.environ["INSTANCE_DIR"] = TMP + "/inst"
os.environ["FRONTEND_DIR"] = TMP + "/front"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app as ga  # noqa: E402


@pytest.fixture()
def cliente():
    a = ga.create_app({"TESTING": True, "DATABASE": tempfile.mktemp(suffix=".db", dir=TMP), "SECRET_KEY": "t"})
    return a.test_client()


def token(c):
    return c.get("/api/csrf").get_json()["token"]


def post(c, url, dados=None, metodo="post"):
    return getattr(c, metodo)(url, json=dados if dados is not None else {}, headers={"X-CSRF-Token": token(c)})


def cadastrar(c, email="ana@exemplo.com", nome="Ana Souza", cpf="12345678909"):
    return post(c, "/api/auth/register", {"nome": nome, "email": email, "senha": "senhaforte12345", "telefone": "(81) 98736-5150", "cpf": cpf})


def admin(app_client):
    with app_client.application.app_context():
        ga.garantir_admin("dono@ga.com", "Dono", "senha-do-dono-123")
    r = post(app_client, "/api/auth/login", {"email": "dono@ga.com", "senha": "senha-do-dono-123"})
    assert r.status_code == 200 and r.get_json()["usuario"]["tipo"] == "admin"
    return app_client


def produto(c, **extra):
    base = {"nome": "Mesa", "categoria": "Mesas", "preco": "650.50", "imagem_url": "https://exemplo.com/a.jpg", "descricao": "Boa"}
    base.update(extra)
    return post(c, "/api/admin/products", base)


# ---------- segurança básica
def test_post_sem_csrf_e_negado(cliente):
    assert cliente.post("/api/auth/login", json={}).status_code == 403
    cliente.get("/api/csrf")
    assert cliente.post("/api/auth/login", json={}, headers={"X-CSRF-Token": "errado"}).status_code == 403


def test_origem_de_outro_site_e_negada(cliente):
    t = token(cliente)
    r = cliente.post("/api/auth/logout", json={}, headers={"X-CSRF-Token": t, "Origin": "https://mal.com"})
    assert r.status_code == 403


def test_cabecalhos_de_seguranca(cliente):
    r = cliente.get("/")
    assert r.status_code == 200 and "script-src 'self'" in r.headers["Content-Security-Policy"]
    assert r.headers["X-Frame-Options"] == "DENY"
    assert cliente.get("/api/products").headers["Cache-Control"] == "no-store"


def test_nao_serve_arquivos_fora_do_site(cliente):
    assert cliente.get("/.segredo").status_code == 404
    assert cliente.get("/../segredo.txt").status_code == 404
    assert cliente.get("/%2e%2e/segredo.txt").status_code == 404
    assert cliente.get("/api/nada").get_json()["erro"]


# ---------- contas
def test_cadastro_login_e_sessao(cliente):
    assert cliente.get("/api/auth/me").get_json()["usuario"] is None
    r = cadastrar(cliente)
    assert r.status_code == 201
    u = r.get_json()["usuario"]
    assert u["tipo"] == "cliente" and u["telefone"] == "81987365150" and "senha" not in str(u)
    assert cliente.get("/api/auth/me").get_json()["usuario"]["email"] == "ana@exemplo.com"
    post(cliente, "/api/auth/logout")
    assert cliente.get("/api/auth/me").get_json()["usuario"] is None
    assert post(cliente, "/api/auth/login", {"email": "ANA@exemplo.com", "senha": "senhaforte12345"}).status_code == 200
    assert post(cliente, "/api/auth/login", {"email": "ana@exemplo.com", "senha": "errada"}).status_code == 401


def test_validacoes_do_cadastro(cliente):
    base = {"nome": "Ana", "email": "a@b.co", "senha": "123456789012", "telefone": "81999999999"}
    for mudanca in ({"email": "x"}, {"senha": "curta"}, {"telefone": "123"}, {"nome": ""}):
        assert post(cliente, "/api/auth/register", {**base, **mudanca}).status_code == 400
    assert post(cliente, "/api/auth/register", base).status_code == 201
    assert post(cliente, "/api/auth/register", base).status_code == 409


def test_senha_nao_fica_em_texto_puro(cliente):
    cadastrar(cliente)
    import sqlite3
    h = sqlite3.connect(cliente.application.config["DATABASE"]).execute("SELECT senha_hash FROM usuarios").fetchone()[0]
    assert "senhaforte12345" not in h and h.startswith(("scrypt:", "pbkdf2:"))


def test_bloqueio_apos_muitas_tentativas(cliente):
    cadastrar(cliente)
    codigos = [post(cliente, "/api/auth/login", {"email": "ana@exemplo.com", "senha": "x" * 9}).status_code for _ in range(10)]
    assert 429 in codigos and codigos[0] == 401


def test_cliente_nao_acessa_area_admin(cliente):
    assert post(cliente, "/api/admin/products", {}).status_code == 401
    cadastrar(cliente)
    assert produto(cliente).status_code == 403
    assert cliente.get("/api/admin/dashboard").status_code == 403


# ---------- catálogo e categorias dinâmicas
def test_admin_cadastra_produto_e_categoria_nova_aparece(cliente):
    admin(cliente)
    assert cliente.get("/api/categories").get_json()["categorias"] == []
    r = produto(cliente, categoria="Camas Box", desmontavel="1", detalhe_desmontagem="Fecha em 5 min")
    assert r.status_code == 201
    p = r.get_json()["produto"]
    assert p["preco"] == 650.5 and p["desmontavel"] is True and p["categoria"] == "Camas Box"
    assert [c["nome"] for c in cliente.get("/api/categories").get_json()["categorias"]] == ["Camas Box"]
    # "camas box" não cria categoria duplicada
    assert produto(cliente, categoria="camas box").get_json()["produto"]["categoria"] == "Camas Box"
    assert len(cliente.get("/api/categories").get_json()["categorias"]) == 1
    # público vê o catálogo no formato que o site espera
    lista = cliente.get("/api/products").get_json()["produtos"]
    assert len(lista) == 2 and {"id", "nome", "categoria", "preco", "imagem", "descricao", "desmontavel", "detalhe_desmontagem"} <= set(lista[0])


@pytest.mark.parametrize("mudanca", [
    {"preco": "-1"}, {"preco": "abc"}, {"preco": "nan"}, {"preco": "1e99"}, {"nome": ""}, {"categoria": "<script>"},
    {"imagem_url": "javascript:alert(1)"}, {"categoria": "x"},
])
def test_produto_invalido_e_recusado(cliente, mudanca):
    admin(cliente)
    assert produto(cliente, **mudanca).status_code == 400


def test_remover_produto_e_categoria(cliente):
    admin(cliente)
    pid = produto(cliente, categoria="Bancos").get_json()["produto"]["id"]
    assert cliente.delete("/api/admin/categories/Bancos", headers={"X-CSRF-Token": token(cliente)}).status_code == 409
    assert cliente.delete(f"/api/admin/products/{pid}", headers={"X-CSRF-Token": token(cliente)}).status_code == 200
    assert cliente.get("/api/products").get_json()["produtos"] == []
    assert cliente.delete("/api/admin/categories/Bancos", headers={"X-CSRF-Token": token(cliente)}).status_code == 200


# ---------- pedidos
def preparar(app_client):
    admin(app_client)
    pid = produto(app_client).get_json()["produto"]["id"]
    post(app_client, "/api/auth/logout")
    return pid


def test_fluxo_completo_do_pedido(cliente):
    pid = preparar(cliente)
    cadastrar(cliente)
    assert post(cliente, "/api/orders", {"itens": []}).status_code == 400
    r = post(cliente, "/api/orders", {"itens": [{"id": pid, "quantidade": 2, "opcoes": {"madeira": "Pinus"}}]})
    assert r.status_code == 201
    cod = r.get_json()["codigo"]
    ped = r.get_json()["pedido"]
    assert cod.startswith("GA-") and ped["valor_total"] == 1301.0 and ped["preco_status"] == "aguardando_admin"
    assert ped["itens"][0]["personalizacao_json"] == {"madeira": "Pinus"}
    assert cliente.get(f"/api/orders/{cod}").get_json()["pedido"]["codigo"] == cod
    assert len(cliente.get("/api/orders").get_json()["pedidos"]) == 1
    assert post(cliente, f"/api/orders/{ped['id']}/delivery", {"modalidade":"retirada"}).status_code == 200
    # cliente não pode aceitar preço que ninguém propôs
    assert post(cliente, f"/api/orders/{ped['id']}/accept-price").status_code == 409

    post(cliente, "/api/auth/logout")
    post(cliente, "/api/auth/login", {"email": "dono@ga.com", "senha": "senha-do-dono-123"})
    dash = cliente.get("/api/admin/dashboard").get_json()
    assert dash["estatisticas"]["pedidos"] == 1 and dash["estatisticas"]["clientes"] == 1 and dash["pedidos"][0]["cliente"] == "Ana Souza"
    # não dá para pular para "pago" sem o cliente aprovar o valor
    assert post(cliente, f"/api/admin/orders/{ped['id']}", {"status": "pago"}, "patch").status_code == 409
    assert post(cliente, f"/api/admin/orders/{ped['id']}", {"novo_valor": 1200, "mensagem": "Fiz um desconto"}, "patch").status_code == 200
    assert post(cliente, f"/api/admin/orders/{ped['id']}/payment-link", {"link": "http://inseguro.com"}).status_code == 400
    assert post(cliente, f"/api/admin/orders/{ped['id']}/payment-link", {"link": "https://checkout.infinitepay.io/x"}).status_code == 409
    post(cliente, "/api/auth/logout")

    post(cliente, "/api/auth/login", {"email": "ana@exemplo.com", "senha": "senhaforte12345"})
    p = cliente.get(f"/api/orders/{cod}").get_json()["pedido"]
    assert p["preco_status"] == "aguardando_cliente" and p["valor_total"] == 1200.0
    assert post(cliente, f"/api/orders/{p['id']}/accept-price").status_code == 200
    p = cliente.get(f"/api/orders/{cod}").get_json()["pedido"]
    assert p["preco_status"] == "aprovado" and p["status"] == "aguardando_pagamento" and not p["link_pagamento"]
    assert [h["status"] for h in p["historico"]][0] == "recebido" and len(p["historico"]) >= 3


def test_preco_vem_do_banco_e_nao_do_navegador(cliente):
    pid = preparar(cliente)
    cadastrar(cliente)
    r = post(cliente, "/api/orders", {"itens": [{"id": pid, "quantidade": 1, "preco": 1, "valor_total": 1}]})
    assert r.get_json()["pedido"]["valor_total"] == 650.5


def test_cliente_nao_ve_pedido_de_outro(cliente):
    pid = preparar(cliente)
    cadastrar(cliente, "ana@exemplo.com", "Ana Souza", "12345678909")
    cod = post(cliente, "/api/orders", {"itens": [{"id": pid, "quantidade": 1}]}).get_json()["codigo"]
    oid = cliente.get(f"/api/orders/{cod}").get_json()["pedido"]["id"]
    post(cliente, "/api/auth/logout")
    cadastrar(cliente, "bia@exemplo.com", "Bia Silva", "98765432100")
    assert cliente.get(f"/api/orders/{cod}").status_code == 404
    assert post(cliente, f"/api/orders/{oid}/accept-price").status_code == 404
    assert cliente.get("/api/orders").get_json()["pedidos"] == []


@pytest.mark.parametrize("itens", [
    [{"id": 999, "quantidade": 1}], [{"id": "x", "quantidade": 1}], [{"id": 1, "quantidade": 0}],
    [{"id": 1, "quantidade": 100}], ["x"], [{"id": 1, "quantidade": 1, "opcoes": "texto"}],
])
def test_pedido_invalido(cliente, itens):
    preparar(cliente)
    cadastrar(cliente)
    assert post(cliente, "/api/orders", {"itens": itens}).status_code in (400, 409)


def test_ideia_personalizada(cliente):
    cadastrar(cliente)
    r = post(cliente, "/api/ideas", {"nome": "Balcão de feira", "resumo": "Móvel: balcão\nAltura: 90"})
    assert r.status_code == 201
    ped = r.get_json()["pedido"]
    assert ped["valor_total"] == 0 and ped["itens"][0]["personalizacao_json"]["resumo"].startswith("Móvel")
    assert post(cliente, "/api/ideas", {"nome": "a", "resumo": "x"}).status_code == 400


def test_pedidos_exigem_login(cliente):
    assert post(cliente, "/api/orders", {"itens": [{"id": 1, "quantidade": 1}]}).status_code == 401
    assert cliente.get("/api/orders").status_code == 401


def test_health(cliente):
    assert cliente.get('/api/health').get_json()['banco'] == 'conectado'

def test_cancelado_nao_aceita_preco(cliente):
    pid = preparar(cliente)
    cadastrar(cliente)
    oid = post(cliente, '/api/orders', {'itens': [{'id': pid}]}).get_json()['pedido']['id']
    assert post(cliente, f'/api/orders/{oid}/delivery', {'modalidade':'retirada'}).status_code == 200
    post(cliente, '/api/auth/logout')
    admin(cliente)
    url = f'/api/admin/orders/{oid}'
    assert post(cliente, url, {'novo_valor': 900}, 'patch').status_code == 200
    assert post(cliente, url, {'status': 'cancelado'}, 'patch').status_code == 200
    post(cliente, '/api/auth/logout')
    post(cliente, '/api/auth/login', {'email': 'ana@exemplo.com', 'senha': 'senhaforte12345'})
    assert post(cliente, f'/api/orders/{oid}/accept-price').status_code == 409

def test_novo_valor_bloqueado_apos_link(cliente):
    pid = preparar(cliente)
    cadastrar(cliente)
    oid = post(cliente, '/api/orders', {'itens': [{'id': pid}]}).get_json()['pedido']['id']
    assert post(cliente, f'/api/orders/{oid}/delivery', {'modalidade':'retirada'}).status_code == 200
    post(cliente, '/api/auth/logout')
    admin(cliente)
    url = f'/api/admin/orders/{oid}'
    assert post(cliente, url, {'novo_valor': 900}, 'patch').status_code == 200
    post(cliente, '/api/auth/logout')
    post(cliente, '/api/auth/login', {'email':'ana@exemplo.com','senha':'senhaforte12345'})
    assert post(cliente, f'/api/orders/{oid}/accept-price').status_code == 200
    post(cliente, '/api/auth/logout')
    admin(cliente)
    assert post(cliente, url+'/payment-link', {'link': 'https://checkout.infinitepay.io/teste'}).status_code == 200
    res = post(cliente, url, {'novo_valor': 950}, 'patch')
    assert res.status_code == 409


def test_cookie_antigo_nao_funciona_apos_logout(cliente):
    assert cadastrar(cliente).status_code == 201
    antigo = cliente.get_cookie("session").value
    assert post(cliente, "/api/auth/logout").status_code == 200
    outro = cliente.application.test_client()
    outro.set_cookie("session", antigo)
    assert outro.get("/api/auth/me").get_json()["usuario"] is None
    assert outro.get("/api/orders").status_code == 401


def test_admin_reset_revoga_sessao(cliente):
    admin(cliente)
    with cliente.application.app_context():
        ga.garantir_admin("dono@ga.com", "Dono", "nova-senha-admin-123")
    assert cliente.get("/api/admin/dashboard").status_code == 401


def test_auditoria_produto(cliente):
    admin(cliente)
    r = produto(cliente)
    assert r.status_code == 201
    with cliente.application.app_context():
        linha = ga.db().execute("SELECT acao,recurso,recurso_id FROM auditoria WHERE recurso='produto'").fetchone()
        assert tuple(linha) == ("criar", "produto", str(r.get_json()["produto"]["id"]))


def test_customer_care_permissions_and_private_support(cliente):
    assert cliente.get('/api/store-info').status_code == 200
    assert cliente.get('/api/admin/checkout-config').status_code == 401
    cadastrar(cliente)
    assert cliente.get('/api/admin/support').status_code == 403
    assert post(cliente,'/api/support',{'assunto':'Entrega','mensagem':'Gostaria de saber o andamento.'}).status_code == 201
    assert len(cliente.get('/api/support').get_json()['chamados']) == 1
    outro=cliente.application.test_client(); cadastrar(outro,'outra@exemplo.com', 'Outra Pessoa', '55544433322')
    assert outro.get('/api/support').get_json()['chamados'] == []
    adm=admin(cliente.application.test_client()); ticket=adm.get('/api/admin/support').get_json()['chamados'][0]
    assert post(adm,f'/api/admin/support/{ticket["id"]}',{'estado':'respondido','resposta':'Vamos verificar.'},metodo='patch').status_code==200
    assert cliente.get('/api/support').get_json()['chamados'][0]['resposta']=='Vamos verificar.'


def test_checkout_secret_not_returned(cliente,monkeypatch):
    from cryptography.fernet import Fernet
    monkeypatch.setenv('GA_CHAVE_INTEGRACOES',Fernet.generate_key().decode())
    adm=admin(cliente)
    d={'handle':'ga-marcenaria','api_key':'inchk_teste','ativo':True,'senha_atual':'senha-do-dono-123'}
    assert post(adm,'/api/admin/checkout-config',d,metodo='put').status_code==200
    assert 'inchk_teste' not in str(adm.get('/api/admin/checkout-config').get_json())
    assert 'inchk_teste' not in str(adm.get('/api/store-info').get_json())


def test_admin_reset_client_password(cliente):
    admin(cliente)
    cadastrar(cliente, "cliente@exemplo.com", "Cliente Teste", "12345678909")
    post(cliente, "/api/auth/logout")
    admin(cliente)
    with cliente.application.app_context():
        uid = ga.db().execute("SELECT id FROM usuarios WHERE email='cliente@exemplo.com'").fetchone()[0]
    r = post(cliente, f"/api/admin/clients/{uid}/password", {"nova_senha": "novasenhaforte123"})
    assert r.status_code == 200
    post(cliente, "/api/auth/logout")
    assert post(cliente, "/api/auth/login", {"email": "cliente@exemplo.com", "senha": "novasenhaforte123"}).status_code == 200
