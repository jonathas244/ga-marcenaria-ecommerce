import os, sys, sqlite3
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from customer_care import SCHEMA,cnpj_valido,link_ok,totp,totp_step,check_admin_totp,cipher,payment_config
from cryptography.fernet import Fernet

def make_db():
    c=sqlite3.connect(':memory:');c.row_factory=sqlite3.Row
    c.executescript('CREATE TABLE usuarios(id INTEGER PRIMARY KEY); CREATE TABLE pedidos(id INTEGER PRIMARY KEY); CREATE TABLE schema_migrations(versao INTEGER PRIMARY KEY,aplicado_em INTEGER); INSERT INTO usuarios VALUES(1); INSERT INTO pedidos VALUES(1);')
    c.executescript(SCHEMA);c.executescript(SCHEMA);return c

@pytest.mark.parametrize('cnpj,ok',[('11.222.333/0001-81',True),('11222333000182',False),('00000000000000',False),('abc',False)])
def test_cnpj(cnpj,ok): assert cnpj_valido(cnpj)==ok
@pytest.mark.parametrize('url,kind,ok',[
    ('https://g.page/r/abc/review','google',True),('https://search.google.com/local/writereview?placeid=abc','google',True),('https://maps.app.goo.gl/abc','google',True),('https://g.page.evil.test/r/x/review','google',False),('https://g.page@evil.test/r/x/review','google',False),('http://g.page/r/x/review','google',False),('https://www.reclameaqui.com.br/empresa/exemplo/','reclame_aqui',True),('https://www.reclameaqui.com.br/','reclame_aqui',False)])
def test_link(url,kind,ok): assert link_ok(url,kind)==ok

def test_migrate_and_reviews():
    c=make_db(); assert c.execute('SELECT COUNT(*) FROM usuarios').fetchone()[0]==1
    c.execute('INSERT INTO avaliacoes VALUES(1,1,1,2,3,"ok","agora")')
    with pytest.raises(sqlite3.IntegrityError): c.execute('INSERT INTO avaliacoes VALUES(1,1,5,5,5,"ok","agora")')
    assert c.execute('SELECT versao FROM schema_migrations').fetchone()[0]==3

def test_fernet_and_disabled(monkeypatch):
    monkeypatch.setenv('GA_CHAVE_INTEGRACOES',Fernet.generate_key().decode()); c=make_db(); enc=cipher().encrypt(b'inchk_exemplo').decode(); c.execute('INSERT INTO checkout_config(id,handle,chave_cifrada,ativo) VALUES(1,?,?,1)',('loja',enc)); assert 'inchk_exemplo' not in enc; assert payment_config(c)==('loja','inchk_exemplo'); c.execute('UPDATE checkout_config SET ativo=0'); assert payment_config(c) is None

def test_totp_vector_and_replay(monkeypatch):
    # RFC 6238: 94287082 at t=59, last six digits for 6-digit TOTP.
    secret='GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ'; assert totp(secret,1)=='287082'; assert totp_step(secret,'287082',timestamp=59)==1; assert totp_step(secret,'287082',last=1,timestamp=59) is None
    monkeypatch.setenv('GA_CHAVE_INTEGRACOES',Fernet.generate_key().decode()); c=make_db(); c.execute('INSERT INTO admin_totp VALUES(1,?,-1)',(cipher().encrypt(secret.encode()).decode(),)); c.commit(); monkeypatch.setattr('customer_care.time.time',lambda:59); assert check_admin_totp(c,1,'287082'); assert not check_admin_totp(c,1,'287082')

def test_prod_admin_without_totp(monkeypatch):
    monkeypatch.setenv('GA_AMBIENTE','producao'); assert not check_admin_totp(make_db(),1,'')
