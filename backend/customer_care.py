"""Atendimento privado, reputação, configuração administrativa e recuperação de conta."""
import os, re, time, secrets, json, base64, hashlib, hmac, struct
from urllib.parse import urlsplit
from security_store import auditar, digest

SCHEMA = '''
CREATE TABLE IF NOT EXISTS loja_config(id INTEGER PRIMARY KEY CHECK(id=1), dados TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS checkout_config(id INTEGER PRIMARY KEY CHECK(id=1), handle TEXT NOT NULL, chave_cifrada TEXT NOT NULL, ativo INTEGER NOT NULL CHECK(ativo IN (0,1)), pix_chave TEXT NOT NULL DEFAULT '', cartao_ativo INTEGER NOT NULL DEFAULT 1, pix_ativo INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS frete_faixas(id INTEGER PRIMARY KEY AUTOINCREMENT, km_maximo INTEGER NOT NULL, valor_centavos INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS atendimento(id INTEGER PRIMARY KEY, usuario_id INTEGER NOT NULL REFERENCES usuarios(id), assunto TEXT NOT NULL, mensagem TEXT NOT NULL, estado TEXT NOT NULL DEFAULT 'aberto', resposta TEXT NOT NULL DEFAULT '', criado_em TEXT NOT NULL, atualizado_em TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS avaliacoes(pedido_id INTEGER PRIMARY KEY REFERENCES pedidos(id), usuario_id INTEGER NOT NULL REFERENCES usuarios(id), produto INTEGER NOT NULL CHECK(produto BETWEEN 1 AND 5), atendimento INTEGER NOT NULL CHECK(atendimento BETWEEN 1 AND 5), site INTEGER NOT NULL CHECK(site BETWEEN 1 AND 5), comentario TEXT NOT NULL, criado_em TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS admin_totp(usuario_id INTEGER PRIMARY KEY REFERENCES usuarios(id), segredo TEXT NOT NULL, ultimo_passo INTEGER NOT NULL DEFAULT -1);
INSERT OR IGNORE INTO schema_migrations VALUES (3, CAST(strftime('%s','now') AS INTEGER));
'''
PUBLIC_FIELDS = ('razao_social','cnpj','endereco','cep','email','telefone','google','reclame_aqui')

def cnpj_valido(value):
    # Validação matemática de CNPJ numérico ou alfanumérico; não consulta titularidade.
    s = re.sub(r'[.\-/\s]', '', value).upper()
    if not re.fullmatch(r'[A-Z0-9]{12}[0-9]{2}', s) or len(set(s)) == 1: return False
    def dv(v, weights):
        rem=sum((ord(c)-48)*w for c,w in zip(v,weights))%11
        return str(0 if rem<2 else 11-rem)
    return s[-2]==dv(s[:12],[5,4,3,2,9,8,7,6,5,4,3,2]) and s[-1]==dv(s[:13],[6,5,4,3,2,9,8,7,6,5,4,3,2])

def link_ok(value, kind):
    try:
        u=urlsplit(value)
        if u.scheme!='https' or u.username or u.password or u.port not in (None,443) or any(c.isspace() or c=='\\' for c in value): return False
        if kind=='google':
            return (u.hostname=='g.page' and u.path.endswith('/review')) or (u.hostname=='search.google.com' and u.path=='/local/writereview' and 'placeid=' in u.query) or (u.hostname=='maps.app.goo.gl' and bool(u.path.strip('/')))
        return u.hostname in ('reclameaqui.com.br','www.reclameaqui.com.br') and u.path.startswith('/empresa/') and bool(u.path.split('/empresa/',1)[1].strip('/'))
    except (ValueError,TypeError): return False

def cipher():
    from cryptography.fernet import Fernet
    key=os.getenv('GA_CHAVE_INTEGRACOES','')
    if not key: raise ValueError('Configure GA_CHAVE_INTEGRACOES no servidor primeiro.')
    return Fernet(key.encode())

def payment_config(con):
    r=con.execute('SELECT * FROM checkout_config WHERE id=1').fetchone()
    if r:
        if not r['ativo']: return None
        try: return r['handle'], cipher().decrypt(r['chave_cifrada'].encode()).decode()
        except Exception: return None
    if os.getenv('INFINITEPAY_ATIVO')=='1' and os.getenv('INFINITEPAY_HANDLE') and os.getenv('INFINITEPAY_API_KEY'):
        return os.environ['INFINITEPAY_HANDLE'],os.environ['INFINITEPAY_API_KEY']
    return None

def totp(secret, step):
    raw=base64.b32decode(secret,casefold=True); h=hmac.new(raw,struct.pack('>Q',step),hashlib.sha1).digest(); off=h[-1]&15
    return f'{(int.from_bytes(h[off:off+4],"big")&0x7fffffff)%1000000:06d}'

def totp_step(secret, code, last=-1, timestamp=None):
    if not isinstance(code,str) or not re.fullmatch(r'\d{6}',code): return None
    step=int(time.time() if timestamp is None else timestamp)//30
    for n in (step,step-1,step+1):
        if n>last and hmac.compare_digest(totp(secret,n),code): return n
    return None

def check_admin_totp(con, uid, code):
    r=con.execute('SELECT * FROM admin_totp WHERE usuario_id=?',(uid,)).fetchone()
    if not r: return os.getenv('GA_AMBIENTE')!='producao'
    try: secret=cipher().decrypt(r['segredo'].encode()).decode(); step=totp_step(secret,code,r['ultimo_passo'])
    except Exception: return False
    if step is None: return False
    with con:
        return con.execute('UPDATE admin_totp SET ultimo_passo=? WHERE usuario_id=? AND ultimo_passo<?',(step,uid,step)).rowcount==1

def register(app, db, login, admin, invalid, body, text, now, limit):
    from flask import g, jsonify, request, session
    from werkzeug.security import check_password_hash, generate_password_hash
    import commerce
    def fail(msg,status=400): raise invalid(msg,status)
    def config():
        r=db().execute('SELECT dados FROM loja_config WHERE id=1').fetchone()
        return {k:json.loads(r[0]).get(k,'') if r else '' for k in PUBLIC_FIELDS}
    def reauth(d):
        limit((f'config:{g.usuario["id"]}',8,600))
        pw=d.get('senha_atual')
        if not isinstance(pw,str) or len(pw)>128 or not check_password_hash(g.usuario['senha_hash'],pw): fail('Confirme a senha administrativa.',403)
    @app.get('/api/store-info')
    def store_info(): return jsonify(loja=config())
    @app.put('/api/admin/store-info')
    @admin
    def edit_info():
        d=body(); reauth(d); values={k:text(d,k,k,0,500,obrigatorio=False) for k in PUBLIC_FIELDS}
        if values['cnpj'] and not cnpj_valido(values['cnpj']): fail('CNPJ inválido.')
        if values['cep'] and not re.fullmatch(r'\d{5}-?\d{3}',values['cep']): fail('CEP inválido.')
        if values['email'] and not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+',values['email']): fail('E-mail inválido.')
        for k in ('google','reclame_aqui'):
            if values[k] and not link_ok(values[k],k): fail('Use o link oficial de '+k+'.')
        db().execute('INSERT INTO loja_config VALUES(1,?) ON CONFLICT(id) DO UPDATE SET dados=excluded.dados',(json.dumps(values,ensure_ascii=False),)); auditar(db(),g.usuario['id'],'editar','loja'); db().commit(); return jsonify(mensagem='Dados da loja salvos.')
    @app.get('/api/admin/checkout-config')
    @admin
    def checkout_info():
        r=db().execute('SELECT handle,ativo,pix_chave,cartao_ativo,pix_ativo FROM checkout_config WHERE id=1').fetchone(); cfg=payment_config(db())
        return jsonify(handle=r['handle'] if r else os.getenv('INFINITEPAY_HANDLE',''),ativo=bool(r['ativo']) if r else bool(cfg),configurado=bool(cfg),chave_servidor=bool(os.getenv('GA_CHAVE_INTEGRACOES')),pix_chave=r['pix_chave'] if r else '',cartao_ativo=bool(r['cartao_ativo']) if r else True,pix_ativo=bool(r['pix_ativo']) if r else True)
    @app.put('/api/admin/checkout-config')
    @admin
    def checkout_update():
        d=body(); reauth(d)
        handle=str(d.get('handle','')).strip().lstrip('$'); key=d.get('api_key',''); active=d.get('ativo') is True
        pix_chave=text(d,'pix_chave','chave Pix',0,120,obrigatorio=False)
        cartao_ativo=1 if d.get('cartao_ativo') is True else 0
        pix_ativo=1 if d.get('pix_ativo') is True else 0
        if handle and not re.fullmatch(r'[A-Za-z0-9_.-]{1,100}',handle): fail('Identificador InfinitePay inválido.')
        try: enc=cipher()
        except Exception: fail('Configure a chave de criptografia no servidor.',503)
        con=db(); con.execute('BEGIN IMMEDIATE')
        old=con.execute('SELECT * FROM checkout_config WHERE id=1').fetchone()
        if not key:
            if old and old['handle']==handle: encrypted=old['chave_cifrada']
            elif not old and os.getenv('INFINITEPAY_HANDLE')==handle and os.getenv('INFINITEPAY_API_KEY'): encrypted=enc.encrypt(os.environ['INFINITEPAY_API_KEY'].encode()).decode()
            else: encrypted=old['chave_cifrada'] if old else ''
        else: encrypted=enc.encrypt(key.encode()).decode()
        con.execute('INSERT INTO checkout_config(id,handle,chave_cifrada,ativo,pix_chave,cartao_ativo,pix_ativo) VALUES(1,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET handle=excluded.handle,chave_cifrada=excluded.chave_cifrada,ativo=excluded.ativo,pix_chave=excluded.pix_chave,cartao_ativo=excluded.cartao_ativo,pix_ativo=excluded.pix_ativo',(handle,encrypted,int(active),pix_chave,cartao_ativo,pix_ativo)); auditar(con,g.usuario['id'],'editar','checkout_config'); con.commit(); return jsonify(mensagem='Configurações de pagamento salvas com sucesso.')

    @app.get('/api/admin/frete-faixas')
    @admin
    def listar_frete_faixas():
        return jsonify(faixas=[dict(r) for r in db().execute('SELECT * FROM frete_faixas ORDER BY km_maximo ASC')])

    @app.post('/api/admin/frete-faixas')
    @admin
    def criar_frete_faixa():
        d=body()
        try: km=int(d.get('km_maximo')); val=int(round(float(str(d.get('valor','')).replace(',','.'))*100))
        except (ValueError,TypeError): fail('Valores inválidos.')
        if km<=0 or val<0: fail('Informe km e valor positivos.')
        con=db(); con.execute('INSERT INTO frete_faixas(km_maximo,valor_centavos) VALUES(?,?)',(km,val)); con.commit()
        return jsonify(mensagem='Faixa cadastrada.'),201

    @app.delete('/api/admin/frete-faixas/<int:fid>')
    @admin
    def remover_frete_faixa(fid):
        con=db()
        if not con.execute('DELETE FROM frete_faixas WHERE id=?',(fid,)).rowcount: fail('Faixa não encontrada.',404)
        con.commit(); return jsonify(mensagem='Faixa removida.')

    @app.post('/api/frete/calcular-proprio')
    @login
    def calcular_frete_proprio_api():
        d=body()
        cep_dest=re.sub(r'\D','',str(d.get('cep','')))
        if len(cep_dest)!=8: fail('CEP inválido.')
        store=db().execute('SELECT dados FROM loja_config WHERE id=1').fetchone()
        cep_origem='54100000'
        if store:
            try: cep_origem=re.sub(r'\D','',json.loads(store[0]).get('cep','54100000'))
            except Exception: pass
        try:
            o=int(cep_origem[:5]); dest=int(cep_dest[:5])
            diff=abs(o-dest)
            km=5 if diff==0 else int(diff*0.15)
        except Exception: km=50
        faixa=db().execute('SELECT * FROM frete_faixas WHERE km_maximo>=? ORDER BY km_maximo ASC LIMIT 1',(km,)).fetchone()
        if not faixa: fail('Distância excede o raio máximo de Entrega Própria. Escolha Envio por Transportadora.',409)
        return jsonify(km=km,frete=faixa['valor_centavos']/100,valor_centavos=faixa['valor_centavos'])
    @app.get('/api/support')
    @login
    def my_support():
        return jsonify(chamados=[dict(r) for r in db().execute('SELECT id,assunto,mensagem,estado,resposta,criado_em,atualizado_em FROM atendimento WHERE usuario_id=? ORDER BY id DESC LIMIT 100',(g.usuario['id'],))])
    @app.post('/api/support')
    @login
    def create_support():
        limit((f'support:{g.usuario["id"]}',5,3600)); d=body(); assunto=text(d,'assunto','assunto',3,120); mensagem=text(d,'mensagem','mensagem',10,3000,multilinha=True)
        cur=db().execute('INSERT INTO atendimento(usuario_id,assunto,mensagem,criado_em,atualizado_em) VALUES(?,?,?,?,?)',(g.usuario['id'],assunto,mensagem,now(),now())); db().commit(); return jsonify(protocolo=cur.lastrowid,mensagem='Chamado registrado.'),201
    @app.get('/api/admin/support')
    @admin
    def admin_support(): return jsonify(chamados=[dict(r) for r in db().execute('SELECT a.*,u.nome FROM atendimento a JOIN usuarios u ON u.id=a.usuario_id ORDER BY a.estado="aberto" DESC,a.id DESC LIMIT 100')])
    @app.patch('/api/admin/support/<int:tid>')
    @admin
    def reply(tid):
        d=body(); resposta=text(d,'resposta','resposta',2,3000,multilinha=True); estado=d.get('estado')
        if estado not in ('aberto','respondido','resolvido'): fail('Estado inválido.')
        if not db().execute('UPDATE atendimento SET resposta=?,estado=?,atualizado_em=? WHERE id=?',(resposta,estado,now(),tid)).rowcount: fail('Chamado não encontrado.',404)
        auditar(db(),g.usuario['id'],'responder','atendimento',tid); db().commit(); return jsonify(mensagem='Resposta salva.')
    @app.get('/api/reviews')
    @login
    def reviews():
        return jsonify(pedidos=[dict(r) for r in db().execute('SELECT p.id,p.codigo,a.produto,a.atendimento,a.site,a.comentario FROM pedidos p LEFT JOIN avaliacoes a ON a.pedido_id=p.id WHERE p.usuario_id=? AND p.status="entregue" ORDER BY p.id DESC LIMIT 100',(g.usuario['id'],))])
    @app.post('/api/orders/<int:oid>/review')
    @login
    def review(oid):
        limit((f'review:{g.usuario["id"]}',15,3600)); d=body(); scores=[d.get(k) for k in ('produto','atendimento','site')]
        if any(type(x) is not int or not 1<=x<=5 for x in scores): fail('Selecione de 1 a 5 estrelas em cada item.')
        comment=text(d,'comentario','comentário',0,2000,obrigatorio=False,multilinha=True); con=db(); con.execute('BEGIN IMMEDIATE')
        if not con.execute('SELECT 1 FROM pedidos WHERE id=? AND usuario_id=? AND status="entregue"',(oid,g.usuario['id'])).fetchone(): fail('Pedido entregue não encontrado.',404)
        if con.execute('SELECT 1 FROM avaliacoes WHERE pedido_id=?',(oid,)).fetchone(): fail('Pedido já avaliado.',409)
        con.execute('INSERT INTO avaliacoes VALUES(?,?,?,?,?,?,?)',(oid,g.usuario['id'],*scores,comment,now())); con.commit(); return jsonify(mensagem='Avaliação registrada.'),201
    @app.get('/api/admin/reviews')
    @admin
    def admin_reviews(): return jsonify(avaliacoes=[dict(r) for r in db().execute('SELECT a.*,p.codigo FROM avaliacoes a JOIN pedidos p ON p.id=a.pedido_id ORDER BY a.criado_em DESC LIMIT 100')])
    @app.post('/api/auth/password-reset/request')
    def reset_request():
        d=body(); email=str(d.get('email','')).strip().lower()[:254]; limit((f'reset-ip:{request.remote_addr}',10,3600),(f'reset-email:{email}',3,3600))
        if not commerce.email_ready(): fail('Recuperação por e-mail ainda não configurada.',503)
        u=db().execute('SELECT id,email FROM usuarios WHERE email=? AND tipo="cliente" AND email_verificado=1',(email,)).fetchone()
        if u:
            token=secrets.token_urlsafe(32); con=db(); con.execute('DELETE FROM verificacoes WHERE usuario_id=? AND finalidade="reset"',(u['id'],)); con.execute('INSERT INTO verificacoes VALUES(?,?,?,?)',(digest(token),u['id'],'reset',int(time.time())+900)); con.commit()
            try: commerce.send_mail(u['email'],'Redefinição de senha GA Marcenaria','Se você solicitou a redefinição, use este código no site em até 15 minutos: '+token+'\nNunca compartilhe o código.')
            except Exception: pass
        return jsonify(mensagem='Se a conta possuir e-mail confirmado, enviaremos um código.')
    @app.post('/api/auth/password-reset/confirm')
    def reset_confirm():
        limit((f'reset-confirm:{request.remote_addr}',15,3600)); d=body(); token=d.get('codigo'); pw=d.get('senha')
        if not isinstance(token,str) or not 20<=len(token)<=128 or not isinstance(pw,str) or not 12<=len(pw)<=128: fail('Código ou senha inválidos.')
        con=db(); con.execute('BEGIN IMMEDIATE'); r=con.execute('SELECT v.usuario_id FROM verificacoes v JOIN usuarios u ON u.id=v.usuario_id WHERE v.token_hash=? AND v.finalidade="reset" AND v.expira>? AND u.tipo="cliente" AND u.email_verificado=1',(digest(token),int(time.time()))).fetchone()
        if not r: fail('Código inválido ou expirado.',409)
        con.execute('UPDATE usuarios SET senha_hash=? WHERE id=?',(generate_password_hash(pw),r[0])); con.execute('DELETE FROM verificacoes WHERE usuario_id=? AND finalidade="reset"',(r[0],)); con.execute('DELETE FROM sessoes WHERE usuario_id=?',(r[0],)); auditar(con,r[0],'redefinir_senha','usuario',r[0]); con.commit(); session.clear(); return jsonify(mensagem='Senha alterada. Entre novamente.')
