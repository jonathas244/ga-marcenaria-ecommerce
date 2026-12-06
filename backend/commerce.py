"""Complementos de catálogo, logística e pagamento. Nenhuma credencial no navegador."""
import io, json, os, re, secrets, time, smtplib, ssl
from decimal import Decimal, InvalidOperation
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen, HTTPRedirectHandler, build_opener
from security_store import auditar, digest
from customer_care import payment_config

SCHEMA = '''
CREATE TABLE IF NOT EXISTS produto_midias(id INTEGER PRIMARY KEY, produto_id INTEGER NOT NULL REFERENCES produtos(id), arquivo TEXT UNIQUE NOT NULL, tipo TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS propostas(id INTEGER PRIMARY KEY, pedido_id INTEGER NOT NULL REFERENCES pedidos(id), descricao TEXT NOT NULL, criado_em TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS entregas(pedido_id INTEGER PRIMARY KEY REFERENCES pedidos(id), modalidade TEXT NOT NULL, endereco TEXT NOT NULL DEFAULT '', cep TEXT NOT NULL DEFAULT '', distancia REAL, peso REAL, altura REAL, largura REAL, comprimento REAL, transportadora TEXT NOT NULL DEFAULT '', servico TEXT NOT NULL DEFAULT '', frete INTEGER, embalagem INTEGER NOT NULL DEFAULT 0, rastreio TEXT NOT NULL DEFAULT '', prazo INTEGER);
CREATE TABLE IF NOT EXISTS frete_cotacoes(token TEXT PRIMARY KEY, pedido_id INTEGER NOT NULL REFERENCES pedidos(id), transportadora TEXT NOT NULL, servico TEXT NOT NULL, frete INTEGER NOT NULL, prazo INTEGER, expira INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS pagamentos(pedido_id INTEGER PRIMARY KEY REFERENCES pedidos(id), referencia TEXT UNIQUE NOT NULL, valor INTEGER NOT NULL, link TEXT NOT NULL DEFAULT '', transacao TEXT UNIQUE, slug TEXT, confirmado_em TEXT);
CREATE TABLE IF NOT EXISTS verificacoes(token_hash TEXT PRIMARY KEY, usuario_id INTEGER NOT NULL REFERENCES usuarios(id), finalidade TEXT NOT NULL, expira INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS notificacoes(id INTEGER PRIMARY KEY, destinatario TEXT NOT NULL, assunto TEXT NOT NULL, mensagem TEXT NOT NULL, estado TEXT NOT NULL DEFAULT 'pendente', tentativas INTEGER NOT NULL DEFAULT 0, criado_em TEXT NOT NULL);
INSERT OR IGNORE INTO schema_migrations VALUES (2, CAST(strftime('%s','now') AS INTEGER));
'''

def migrate(con):
    con.executescript(SCHEMA)
    if 'email_verificado' not in {r[1] for r in con.execute('PRAGMA table_info(usuarios)')}:
        con.execute('ALTER TABLE usuarios ADD COLUMN email_verificado INTEGER NOT NULL DEFAULT 0')
    con.commit()

def tarifa(distancia):
    d = Decimal(str(distancia))
    if not d.is_finite(): return None
    for minimo,maximo,valor in [(100,150,10000),(160,250,20000),(260,350,30000)]:
        if minimo <= d <= maximo: return valor
    return None

def link_seguro(link):
    try:
        u=urlparse(link)
        return u.scheme=='https' and u.hostname in {'checkout.infinitepay.io','pay.infinitepay.io','buy.infinitepay.io','link.infinitepay.io','infinitepay.io'} and not u.username and not u.password and u.port in (None,443)
    except ValueError: return False

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

def post_json(url,payload,headers):
    req=Request(url, data=json.dumps(payload).encode(), headers={'Content-Type':'application/json','Accept':'application/json',**headers}, method='POST')
    with build_opener(NoRedirect()).open(req,timeout=12) as resp:
        return json.loads(resp.read(2_000_001))

def email_ready():
    return all(os.getenv(k) for k in ('MAIL_SERVER','MAIL_USERNAME','MAIL_PASSWORD'))

def send_mail(to,subject,body):
    m=EmailMessage(); m['From']=os.getenv('MAIL_FROM') or os.environ['MAIL_USERNAME']; m['To']=to; m['Subject']=subject; m.set_content(body)
    with smtplib.SMTP(os.environ['MAIL_SERVER'],int(os.getenv('MAIL_PORT','587')),timeout=12) as smtp:
        smtp.starttls(context=ssl.create_default_context()); smtp.login(os.environ['MAIL_USERNAME'],os.environ['MAIL_PASSWORD']); smtp.send_message(m)

def calcular_frete_proprio(con, cep_destino):
    store = con.execute('SELECT dados FROM loja_config WHERE id=1').fetchone()
    cep_origem = '54100000'
    if store:
        try: cep_origem = re.sub(r'\D', '', json.loads(store[0]).get('cep', '54100000'))
        except Exception: pass
    cep_dest = re.sub(r'\D', '', str(cep_destino))
    if len(cep_dest) != 8: return None
    try:
        o = int(cep_origem[:5]); d = int(cep_dest[:5])
        diff = abs(o - d)
        km = 5 if diff == 0 else int(diff * 0.15)
    except Exception: km = 50
    faixa = con.execute('SELECT valor_centavos FROM frete_faixas WHERE km_maximo >= ? ORDER BY km_maximo ASC LIMIT 1', (km,)).fetchone()
    if not faixa: return None
    return faixa[0]

def register(app, db, login, admin, invalid, body, text, cents, now, product_dict, category_name, ensure_category, http_url, history, notify, limit):
    from flask import g, jsonify, request, current_app, send_from_directory
    def fail(msg,status=400): raise invalid(msg,status)
    def product(pid):
        p=db().execute('SELECT * FROM produtos WHERE id=?',(pid,)).fetchone()
        if not p: fail('Produto não encontrado.',404)
        return p
    def order(oid, owner=True, editable=False):
        r=db().execute('SELECT * FROM pedidos WHERE id=?',(oid,)).fetchone()
        if not r or (owner and r['usuario_id']!=g.usuario['id']): fail('Pedido não encontrado.',404)
        if editable and (r['status']!='recebido' or r['preco_status']=='aprovado' or r['link_pagamento'] or db().execute('SELECT 1 FROM pagamentos WHERE pedido_id=?',(oid,)).fetchone()): fail('Entrega não pode ser alterada nesta etapa.',409)
        return r
    def delivery(oid):
        r=db().execute('SELECT * FROM entregas WHERE pedido_id=?',(oid,)).fetchone()
        if not r: fail('Defina a modalidade de entrega primeiro.',409)
        return r
    def changed(oid):
        db().execute('UPDATE pedidos SET preco_status="aguardando_admin" WHERE id=?',(oid,))
        db().execute('DELETE FROM frete_cotacoes WHERE pedido_id=?',(oid,))
    def saved(oid):
        r=delivery(oid); return jsonify(entrega=dict(r))
    def positive(d,key):
        try: n=float(d.get(key))
        except (ValueError,TypeError): fail('Medida inválida: '+key)
        if not 0<n<=10000: fail('Medida inválida: '+key)
        return n
    @app.delete('/api/admin/products/all')
    @admin
    def delete_all_products():
        con = db()
        mids = con.execute('SELECT arquivo FROM produto_midias').fetchall()
        for m in mids:
            (media_dir() / m['arquivo']).unlink(missing_ok=True)
        con.execute('DELETE FROM produto_midias')
        con.execute('DELETE FROM produtos')
        auditar(con, g.usuario['id'], 'apagar_todos', 'produtos')
        con.commit()
        return jsonify(mensagem='Todos os produtos foram apagados.')

    @app.delete('/api/admin/categories/all')
    @admin
    def delete_all_categories():
        con = db()
        con.execute('DELETE FROM categorias')
        auditar(con, g.usuario['id'], 'apagar_todas', 'categorias')
        con.commit()
        return jsonify(mensagem='Todas as categorias foram apagadas.')

    @app.get('/api/admin/database-info')
    @admin
    def database_info():
        db_file = Path(current_app.config['DATABASE'])
        size_bytes = db_file.stat().st_size if db_file.exists() else 0
        con = db()
        stats = {
            "banco_arquivo": str(db_file.resolve()),
            "tamanho_mb": round(size_bytes / (1024 * 1024), 2),
            "produtos": con.execute('SELECT COUNT(*) FROM produtos').fetchone()[0],
            "categorias": con.execute('SELECT COUNT(*) FROM categorias').fetchone()[0],
            "usuarios": con.execute('SELECT COUNT(*) FROM usuarios').fetchone()[0],
            "pedidos": con.execute('SELECT COUNT(*) FROM pedidos').fetchone()[0],
            "avaliacoes": con.execute('SELECT COUNT(*) FROM avaliacoes').fetchone()[0],
            "atendimento": con.execute('SELECT COUNT(*) FROM atendimento').fetchone()[0],
            "frete_faixas": con.execute('SELECT COUNT(*) FROM frete_faixas').fetchone()[0]
        }
        return jsonify(database=stats)

    @app.get('/api/admin/catalog')
    @admin
    def catalog():
        return jsonify(produtos=[{**product_dict(p),'ativo':bool(p['ativo'])} for p in db().execute('SELECT * FROM produtos ORDER BY id DESC')])
    @app.patch('/api/admin/products/<int:pid>')
    @admin
    def edit_product(pid):
        p=product(pid); d=body(); nome=text(d,'nome','nome',2,160); cat=ensure_category(category_name(d)); preco=cents(d.get('preco'))
        imagem=p['imagem'] if 'imagem_url' not in d else http_url(d['imagem_url'],'imagem')
        desc=text(d,'descricao','descrição',0,2000,obrigatorio=False,multilinha=True); detalhe=text(d,'detalhe_desmontagem','detalhes',0,255,obrigatorio=False)
        db().execute('UPDATE produtos SET nome=?,categoria=?,preco_centavos=?,imagem=?,descricao=?,desmontavel=?,detalhe_desmontagem=?,ativo=? WHERE id=?',(nome,cat,preco,imagem,desc,int(bool(d.get('desmontavel'))),detalhe,int(d.get('ativo',True) is True),pid)); auditar(db(),g.usuario['id'],'editar','produto',pid); db().commit(); return jsonify(mensagem='Produto atualizado.')
    @app.patch('/api/admin/categories/<path:nome>')
    @admin
    def edit_category(nome):
        d=body(); novo=category_name(d,'nome'); desc=text(d,'descricao','descrição',0,120,obrigatorio=False)
        if db().execute('SELECT 1 FROM categorias WHERE nome=? COLLATE NOCASE AND nome<>? COLLATE NOCASE',(novo,nome)).fetchone(): fail('Categoria já existe.',409)
        if not db().execute('UPDATE categorias SET nome=?,descricao=? WHERE nome=? COLLATE NOCASE',(novo,desc,nome)).rowcount: fail('Categoria não encontrada.',404)
        db().execute('UPDATE produtos SET categoria=? WHERE categoria=? COLLATE NOCASE',(novo,nome)); auditar(db(),g.usuario['id'],'editar','categoria',nome); db().commit(); return jsonify(mensagem='Categoria atualizada.')
    def media_dir():
        p=Path(current_app.config['DATABASE']).resolve().parent/'midias'; p.mkdir(exist_ok=True); return p
    @app.post('/api/admin/products/<int:pid>/media')
    @admin
    def upload(pid):
        product(pid); limit((f'media:{g.usuario["id"]}',30,3600))
        if db().execute('SELECT COUNT(*) FROM produto_midias WHERE produto_id=?',(pid,)).fetchone()[0]>=10: fail('Máximo de 10 mídias por produto.')
        f=request.files.get('arquivo')
        if not f: fail('Selecione um arquivo.')
        raw=f.read(20*1024*1024+1)
        if len(raw)>20*1024*1024: fail('Limite de 20 MB.',413)
        if f.mimetype=='video/mp4':
            # MP4 somente, sem interpretar arquivos. Servido com MIME fixo e nosniff.
            if len(raw)<32 or raw[4:8]!=b'ftyp': fail('MP4 inválido.')
            ext='mp4'; tipo='video'
        else:
            from PIL import Image, ImageOps
            try:
                with Image.open(io.BytesIO(raw)) as im:
                    if im.format not in ('JPEG','PNG','WEBP') or im.width*im.height>25_000_000: fail('Imagem não suportada.')
                    im=ImageOps.exif_transpose(im); im.thumbnail((2000,2000)); out=io.BytesIO(); im.convert('RGB').save(out,'WEBP',quality=85); raw=out.getvalue()
            except (OSError,ValueError,Image.DecompressionBombError): fail('Imagem inválida.')
            ext='webp'; tipo='imagem'
        nome=secrets.token_hex(20)+'.'+ext; caminho=media_dir()/nome; caminho.write_bytes(raw)
        try:
            cur=db().execute('INSERT INTO produto_midias(produto_id,arquivo,tipo) VALUES(?,?,?)',(pid,nome,tipo)); auditar(db(),g.usuario['id'],'upload','produto',pid); db().commit()
        except Exception:
            caminho.unlink(missing_ok=True); raise
        return jsonify(id=cur.lastrowid,url='/media/'+nome,tipo=tipo),201
    @app.get('/media/<string:arquivo>')
    def public_media(arquivo):
        if not re.fullmatch(r'[a-f0-9]{40}\.(webp|mp4)',arquivo): fail('Não encontrado.',404)
        if not db().execute('SELECT 1 FROM produto_midias m JOIN produtos p ON p.id=m.produto_id WHERE m.arquivo=? AND p.ativo=1',(arquivo,)).fetchone(): fail('Não encontrado.',404)
        return send_from_directory(media_dir(),arquivo,mimetype='video/mp4' if arquivo.endswith('.mp4') else 'image/webp',max_age=3600)
    @app.delete('/api/admin/media/<int:mid>')
    @admin
    def delete_media(mid):
        r=db().execute('SELECT * FROM produto_midias WHERE id=?',(mid,)).fetchone()
        if not r: fail('Mídia não encontrada.',404)
        db().execute('DELETE FROM produto_midias WHERE id=?',(mid,)); auditar(db(),g.usuario['id'],'remover','midia',mid); db().commit(); (media_dir()/r['arquivo']).unlink(missing_ok=True); return jsonify(mensagem='Mídia removida.')
    @app.post('/api/admin/orders/<int:oid>/proposal')
    @admin
    def proposal(oid):
        r=order(oid,False,True); d=body(); desc=text(d,'descricao','proposta',2,4000,multilinha=True)
        db().execute('INSERT INTO propostas(pedido_id,descricao,criado_em) VALUES(?,?,?)',(oid,desc,now())); history(oid,r['status'],'Proposta da marcenaria: '+desc); auditar(db(),g.usuario['id'],'criar','proposta',oid); db().commit(); notify(oid,'Nova proposta','Consulte sua proposta no site.'); return jsonify(mensagem='Proposta enviada.')
    @app.post('/api/admin/orders/<int:oid>/product-draft')
    @admin
    def idea_draft(oid):
        order(oid,False); d=body()
        if not db().execute('SELECT 1 FROM pedido_itens WHERE pedido_id=? AND produto_id IS NULL',(oid,)).fetchone(): fail('Este pedido não contém uma ideia personalizada.',409)
        if d.get('autorizado') is not True: fail('Confirme os direitos de uso do projeto antes de criar o rascunho.')
        nome=text(d,'nome','nome',2,160); cat=ensure_category(category_name(d)); preco=cents(d.get('preco')); desc=text(d,'descricao','descrição pública',0,2000,obrigatorio=False,multilinha=True)
        cur=db().execute('INSERT INTO produtos(nome,categoria,preco_centavos,descricao,ativo,criado_em) VALUES(?,?,?,?,0,?)',(nome,cat,preco,desc,now())); auditar(db(),g.usuario['id'],'rascunho_de_ideia','produto',cur.lastrowid); db().commit()
        return jsonify(mensagem='Rascunho privado criado. Revise antes de ativar.',id=cur.lastrowid),201
    @app.post('/api/orders/<int:oid>/delivery')
    @login
    def choose_delivery(oid):
        db().execute("BEGIN IMMEDIATE"); order(oid,True,True); d=body(); mode=d.get('modalidade')
        if mode not in ('retirada','proprio','transportadora'): fail('Modalidade inválida.')
        cep=''; endereco=''; frete=0; embalagem=0
        if mode!='retirada':
            cep=re.sub(r'\D','',str(d.get('cep',''))); endereco=text(d,'endereco','endereço completo',10,500)
            if len(cep)!=8: fail('CEP inválido.')
            if mode=='proprio':
                val = calcular_frete_proprio(db(), cep)
                if val is None: fail('Distância excede o raio máximo de Entrega Própria. Escolha Envio por Transportadora.', 409)
                frete = val; embalagem = 0
            elif mode=='transportadora':
                frete = 8000; embalagem = 10000
        db().execute('INSERT INTO entregas(pedido_id,modalidade,cep,endereco,frete,embalagem) VALUES(?,?,?,?,?,?) ON CONFLICT(pedido_id) DO UPDATE SET modalidade=excluded.modalidade,cep=excluded.cep,endereco=excluded.endereco,frete=excluded.frete,embalagem=excluded.embalagem,distancia=NULL,peso=NULL,altura=NULL,largura=NULL,comprimento=NULL,transportadora="",servico="",prazo=NULL',(oid,mode,cep,endereco,frete,embalagem))
        itens_total = db().execute('SELECT COALESCE(SUM(preco_centavos * quantidade), 0) FROM pedido_itens WHERE pedido_id=?',(oid,)).fetchone()[0]
        novo_total = itens_total + frete + embalagem
        db().execute('UPDATE pedidos SET valor_centavos=? WHERE id=?',(novo_total, oid))
        changed(oid); db().commit(); return saved(oid)
    @app.post('/api/admin/orders/<int:oid>/delivery')
    @admin
    def delivery_admin(oid):
        db().execute("BEGIN IMMEDIATE"); order(oid,False,True); r=delivery(oid); d=body()
        if r['modalidade']=='proprio':
            dist=positive(d,'distancia'); val=tarifa(dist)
            if val is None: fail('Faixa sem tarifa definida. Confirme com a marcenaria.')
            db().execute('UPDATE entregas SET distancia=?,frete=? WHERE pedido_id=?',(dist,val,oid))
        elif r['modalidade']=='transportadora':
            vals=[positive(d,k) for k in ('peso','altura','largura','comprimento')]; db().execute('UPDATE entregas SET peso=?,altura=?,largura=?,comprimento=?,frete=NULL,embalagem=0,transportadora="",servico="",prazo=NULL WHERE pedido_id=?',(*vals,oid))
        else: fail('Retirada já é gratuita.')
        changed(oid); auditar(db(),g.usuario['id'],'editar','entrega',oid); db().commit(); return saved(oid)
    @app.post('/api/orders/<int:oid>/quotes')
    @login
    def quotes(oid):
        p=order(oid,True,True); r=delivery(oid); limit((f'frete:{g.usuario["id"]}',15,3600))
        if r['modalidade']!='transportadora' or not r['peso']: fail('Aguarde a marcenaria informar as medidas embaladas.',409)
        token=os.getenv('MELHOR_ENVIO_TOKEN'); cep=os.getenv('GA_CEP_ORIGEM',''); agent=os.getenv('MELHOR_ENVIO_USER_AGENT','')
        if not cep:
            store=db().execute('SELECT dados FROM loja_config WHERE id=1').fetchone()
            if store: cep=re.sub(r'\D','',json.loads(store[0]).get('cep',''))
        if not token or not re.fullmatch(r'\d{8}',cep) or not agent: fail('Cotação externa ainda não configurada.',503)
        base='https://melhorenvio.com.br' if os.getenv('MELHOR_ENVIO_PRODUCAO')=='1' else 'https://sandbox.melhorenvio.com.br'
        payload={'from':{'postal_code':cep},'to':{'postal_code':r['cep']},'products':[{'id':str(oid),'width':r['largura'],'height':r['altura'],'length':r['comprimento'],'weight':r['peso'],'insurance_value':p['valor_centavos']/100,'quantity':1}], 'options':{'receipt':False,'own_hand':False}}
        try: result=post_json(base+'/api/v2/me/shipment/calculate',payload,{'Authorization':'Bearer '+token,'User-Agent':agent})
        except Exception: fail('Melhor Envio indisponível. Tente novamente.',502)
        if not isinstance(result,list): fail('Resposta de cotação inválida.',502)
        # Sandbox nunca pode gerar frete comercial aprovado.
        if os.getenv('MELHOR_ENVIO_PRODUCAO')!='1': fail('Sandbox respondeu; cotação de teste não pode ser contratada.',409)
        db().execute('BEGIN IMMEDIATE'); atual=delivery(oid); order(oid,True,True)
        if dict(atual)!=dict(r) or order(oid,True,True)["valor_centavos"]!=p["valor_centavos"]: fail('Entrega alterada. Solicite nova cotação.',409)
        db().execute('DELETE FROM frete_cotacoes WHERE pedido_id=?',(oid,)); op=[]
        for item in result:
            if not isinstance(item,dict) or item.get('error'): continue
            try: v=cents(item.get('custom_price') or item.get('price')); prazo=int(item.get('custom_delivery_time') or item.get('delivery_time')); empresa=str(item['company']['name'])[:100]; servico=str(item['name'])[:100]
            except (invalid,KeyError,ValueError,TypeError): continue
            if prazo<0 or v<=0: continue
            t=secrets.token_urlsafe(24); db().execute('INSERT INTO frete_cotacoes VALUES(?,?,?,?,?,?,?)',(t,oid,empresa,servico,v,prazo,int(time.time())+1800)); op.append(dict(token=t,transportadora=empresa,servico=servico,frete=v,embalagem=10000,total=v+10000,prazo=prazo))
        db().commit(); return jsonify(cotacoes=op)
    @app.post('/api/orders/<int:oid>/quote-select')
    @login
    def quote_select(oid):
        db().execute('BEGIN IMMEDIATE'); order(oid,True,True); r=delivery(oid)
        q=db().execute('SELECT * FROM frete_cotacoes WHERE token=? AND pedido_id=? AND expira>?',(str(body().get('token','')),oid,int(time.time()))).fetchone()
        if not q or r['modalidade']!='transportadora': fail('Cotação expirada. Calcule novamente.',409)
        db().execute('UPDATE entregas SET frete=?,embalagem=10000,transportadora=?,servico=?,prazo=? WHERE pedido_id=?',(q['frete'],q['transportadora'],q['servico'],q['prazo'],oid)); changed(oid); db().commit(); return saved(oid)
    @app.post('/api/admin/orders/<int:oid>/tracking')
    @admin
    def tracking(oid):
        r=order(oid,False); delivery(oid); code=text(body(),'rastreio','código de rastreio',2,120)
        if r['status'] not in ('pronto','em_entrega','entregue'): fail('Rastreio disponível após produção.',409)
        db().execute('UPDATE entregas SET rastreio=? WHERE pedido_id=?',(code,oid)); history(oid,r['status'],'Rastreio atualizado: '+code); auditar(db(),g.usuario['id'],'rastreio','pedido',oid); db().commit(); notify(oid,'Rastreamento','Consulte o código de rastreamento no site.'); return jsonify(mensagem='Rastreio salvo.')
    def payment_api(endpoint,payload):
        cfg=payment_config(db())
        if not cfg: fail('InfinitePay ainda não habilitada.',503)
        handle,key=cfg
        try: return post_json('https://api.checkout.infinitepay.io/'+endpoint,{'handle':handle,**payload},{'X-Api-Key':key})
        except Exception: fail('Não foi possível consultar a InfinitePay.',502)
    @app.post('/api/admin/orders/<int:oid>/checkout')
    @admin
    def checkout(oid):
        limit((f'checkout:{g.usuario["id"]}',15,3600)); db().execute('BEGIN IMMEDIATE'); r=order(oid,False)
        if r['status']!='aguardando_pagamento' or r['preco_status']!='aprovado' or r['valor_centavos']<100: fail('Pedido não está apto para pagamento.',409)
        p=db().execute('SELECT * FROM pagamentos WHERE pedido_id=?',(oid,)).fetchone()
        if p and p['link']: return jsonify(link=p['link'])
        if p: fail("Tentativa anterior sem resposta. Confira a conta InfinitePay antes de emitir outra cobrança.",409)
        if not p and r['link_pagamento']: fail('Já existe um link manual. Não gere cobrança duplicada.',409)
        ref=p['referencia'] if p else r['codigo']+'-'+secrets.token_hex(12); value=r['valor_centavos']; d=delivery(oid)
        if d['frete'] is None: fail('Frete pendente.',409)
        if not payment_config(db()): fail('InfinitePay ainda não habilitada.',503)
        if not p: db().execute('INSERT INTO pagamentos(pedido_id,referencia,valor) VALUES(?,?,?)',(oid,ref,value))
        db().commit()  # reserva persistente mesmo se a API perder a resposta
        # Não repete cobrança de resultado incerto.
        callback={}
        origin=os.getenv('GA_URL_PUBLICA','').rstrip('/')
        hook=os.getenv('GA_WEBHOOK_TOKEN','')
        if origin and hook and re.fullmatch(r'[A-Za-z0-9_-]{32,128}',hook) and re.fullmatch(r'https://[A-Za-z0-9.-]+(?::443)?',origin):
            callback={'webhook_url':origin+'/api/webhooks/infinitepay/'+hook}
        result=payment_api('links',{**callback,'order_nsu':ref,'items':[{'quantity':1,'price':value,'description':'Pedido '+r['codigo']}],'options':{'single_payment':True,'valid_until':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime(time.time()+86400)),'require_delivery_address':False}})
        link=result.get('url','') if isinstance(result,dict) else ''
        if not link_seguro(link): fail('Link retornado não reconhecido.',502)
        db().execute('BEGIN IMMEDIATE'); r=order(oid,False)
        if r['status']!='aguardando_pagamento' or r['valor_centavos']!=value: fail('Pedido alterado; concilie a cobrança na InfinitePay.',409)
        db().execute('UPDATE pagamentos SET link=? WHERE pedido_id=?',(link,oid)); db().execute('UPDATE pedidos SET link_pagamento=? WHERE id=?',(link,oid)); history(oid,r['status'],'Checkout InfinitePay disponível.'); auditar(db(),g.usuario['id'],'gerar','pagamento',oid); db().commit(); notify(oid,'Pagamento disponível','Acesse seu pedido para pagar.'); return jsonify(link=link)
    def confirm_payment(oid, transaction, slug, actor=None):
        r=order(oid,False); p=db().execute('SELECT * FROM pagamentos WHERE pedido_id=?',(oid,)).fetchone()
        if not p or not p['link']: fail('Não há checkout integrado.',409)
        if p['confirmado_em']: return jsonify(mensagem='Pagamento já confirmado.')
        result=payment_api('payment_check',{'order_nsu':p['referencia'],'transaction_nsu':transaction,'slug':slug})
        if not isinstance(result,dict) or result.get('success') is not True or result.get('paid') is not True or result.get('amount')!=p['valor']: fail('Pagamento não confirmado ou valor divergente.',409)
        db().execute('BEGIN IMMEDIATE'); r=order(oid,False)
        atual=db().execute('SELECT * FROM pagamentos WHERE pedido_id=?',(oid,)).fetchone()
        if atual['confirmado_em']: db().commit(); return jsonify(mensagem='Pagamento já confirmado.')
        if r['status']!='aguardando_pagamento' or r['valor_centavos']!=p['valor']: fail('Pedido mudou; concilie manualmente.',409)
        if db().execute('SELECT 1 FROM pagamentos WHERE transacao=? AND pedido_id<>?',(transaction,oid)).fetchone(): fail('Transação já utilizada.',409)
        db().execute('UPDATE pagamentos SET transacao=?,slug=?,confirmado_em=? WHERE pedido_id=?',(transaction,slug,now(),oid)); db().execute('UPDATE pedidos SET status="pago" WHERE id=?',(oid,)); history(oid,'pago','Pagamento confirmado pela InfinitePay.'); auditar(db(),actor,'confirmar','pagamento',oid); db().commit(); notify(oid,'Pagamento confirmado','Pagamento confirmado.'); return jsonify(mensagem='Pagamento confirmado.')
    @app.post('/api/admin/orders/<int:oid>/payment-check')
    @admin
    def payment_check(oid):
        d=body(); transaction=text(d,'transaction_nsu','transação',1,150); slug=text(d,'slug','slug',1,150); limit((f'paycheck:{g.usuario["id"]}',30,3600))
        return confirm_payment(oid,transaction,slug,g.usuario['id'])
    @app.post('/api/webhooks/infinitepay/<token>')
    def payment_webhook(token):
        expected=os.getenv('GA_WEBHOOK_TOKEN','')
        if not expected or len(expected)<32 or not secrets.compare_digest(token,expected): fail('Não encontrado.',404)
        limit(('webhook-infinitepay',180,3600))
        d=body(); ref=text(d,'order_nsu','referência',1,150); transaction=text(d,'transaction_nsu','transação',1,150); slug=text(d,'invoice_slug','fatura',1,150)
        p=db().execute('SELECT pedido_id FROM pagamentos WHERE referencia=?',(ref,)).fetchone()
        if not p: fail('Referência desconhecida.',404)
        return confirm_payment(p[0],transaction,slug)
    @app.post('/api/auth/verification/send')
    @login
    def verify_send():
        limit((f'verify:{g.usuario["id"]}',4,3600))
        if not email_ready(): fail('Serviço de e-mail ainda não configurado.',503)
        uid=g.usuario['id']; token=secrets.token_urlsafe(32)
        db().execute('DELETE FROM verificacoes WHERE usuario_id=? AND finalidade="email"',(uid,)); db().execute('INSERT INTO verificacoes VALUES(?,?,?,?)',(digest(token),uid,'email',int(time.time())+900)); db().commit()
        try: send_mail(g.usuario['email'],'Confirme seu e-mail GA Marcenaria','Copie este código no site em até 15 minutos:\n'+token)
        except Exception: fail('Falha ao enviar e-mail.',502)
        return jsonify(mensagem='Código enviado.')
    @app.post('/api/auth/verification/confirm')
    @login
    def verify_confirm():
        limit((f'verify-confirm:{g.usuario["id"]}',10,3600)); token=str(body().get('codigo',''))[:128]; uid=g.usuario['id']; db().execute('BEGIN IMMEDIATE')
        if not db().execute('DELETE FROM verificacoes WHERE token_hash=? AND usuario_id=? AND finalidade="email" AND expira>?',(digest(token),uid,int(time.time()))).rowcount: fail('Código inválido ou expirado.',409)
        db().execute('UPDATE usuarios SET email_verificado=1 WHERE id=?',(uid,)); db().commit(); return jsonify(mensagem='E-mail confirmado.')
