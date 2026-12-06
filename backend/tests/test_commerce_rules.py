import sqlite3
import sys
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from commerce import tarifa,link_seguro,migrate

@pytest.mark.parametrize('km,valor',[(99,None),(100,10000),(150,10000),(150.1,None),(159.9,None),(160,20000),(250,20000),(255,None),(260,30000),(350,30000),(351,None)])
def test_faixas(km,valor): assert tarifa(km)==valor
@pytest.mark.parametrize('url,ok',[('https://checkout.infinitepay.io/x',True),('https://checkout.infinitepay.io.evil.com/x',False),('http://checkout.infinitepay.io/x',False),('https://evil.com@checkout.infinitepay.io/x',False)])
def test_links(url,ok): assert link_seguro(url)==ok

def test_migracao_preserva_dados():
    c=sqlite3.connect(':memory:');c.executescript('CREATE TABLE usuarios(id INTEGER PRIMARY KEY,nome TEXT); CREATE TABLE pedidos(id INTEGER PRIMARY KEY); CREATE TABLE produtos(id INTEGER PRIMARY KEY); CREATE TABLE schema_migrations(versao INTEGER PRIMARY KEY,aplicado_em INTEGER); INSERT INTO usuarios VALUES(1,"Ana");')
    migrate(c);migrate(c)
    assert c.execute('SELECT nome,email_verificado FROM usuarios').fetchone()==('Ana',0)
    assert c.execute('SELECT COUNT(*) FROM schema_migrations').fetchone()[0]==1
