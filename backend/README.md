# Backend — GA Marcenaria (Flask + SQLite)

Atende todas as rotas `/api/...` que o site usa e também entrega o próprio site (pasta `../frontend`).
Não precisa instalar banco de dados: tudo fica no arquivo `instance/ga.db`.

## 1. Instalar (uma vez)

Windows (PowerShell), dentro da pasta `backend`:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Linux / macOS:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

## 2. Criar a conta do administrador (uma vez)

```
flask --app app create-admin
```

Ele pergunta e-mail e senha (mínimo 12 caracteres). Rodar de novo com o mesmo e-mail administrativo troca a senha e revoga as sessões. E-mails de clientes não são promovidos automaticamente.
Dá para pular esse passo definindo `ADMIN_EMAIL` e `ADMIN_PASSWORD` antes de iniciar o servidor.

Se quiser produtos de exemplo para ver o site cheio: `flask --app app seed-demo`.

## 3. Rodar

```
python app.py
```

Abra **http://127.0.0.1:5000**. Não abra o `index.html` direto no navegador: o login e os pedidos precisam do servidor.

## Como funciona a categoria nova

1. Entre como administrador e abra **Administração**.
2. No cadastro de produto, o campo **Categoria** aceita escolher uma existente ou digitar uma nova (ex.: "Camas Box").
3. Ao salvar, a categoria é criada sozinha e aparece no carrossel da página inicial, na página Categorias, nos filtros da loja e nas próximas sugestões do cadastro.
4. Letras maiúsculas/minúsculas não duplicam: "camas box" usa a "Camas Box" que já existe.

Também existem `GET /api/categories` (público) e, para o administrador, `POST /api/admin/categories` (`{"nome": "...", "descricao": "..."}`) e `DELETE /api/admin/categories/<nome>` (só se não houver produtos nela).

## Fluxo do pedido

1. O cliente monta a lista (ou uma ideia em "Monte sua ideia") e envia. O preço **sempre vem do banco**, nunca do navegador.
2. O pedido nasce como `recebido` com o preço **aguardando conferência**.
3. No painel, o administrador envia o valor final → o cliente vê "Novo valor aguardando sua aprovação".
4. O cliente aceita → o status vai para `aguardando_pagamento`.
5. O administrador cola o link de pagamento (precisa ser `https://`) → aparece o botão "Pagar com InfinitePay".
6. O administrador avança o status (`pago`, `em_producao`, `pronto`, `em_entrega`, `entregue`). Só é possível avançar depois que o cliente aprovou o valor. `cancelado` é sempre possível.

## Rotas

| Rota | Quem | O que faz |
|---|---|---|
| `GET /api/csrf` | todos | token de segurança (o site já usa sozinho) |
| `POST /api/auth/register` `login` `logout`, `GET /api/auth/me` | todos | conta e sessão |
| `GET /api/products`, `GET /api/categories` | todos | catálogo e categorias |
| `POST /api/orders`, `POST /api/ideas` | cliente | novo pedido / nova ideia |
| `GET /api/orders`, `GET /api/orders/<código>` | cliente | só os próprios pedidos |
| `POST /api/orders/<id>/accept-price` | cliente | aprova o novo valor |
| `GET /api/admin/dashboard` | admin | números e pedidos |
| `POST /api/admin/products`, `DELETE /api/admin/products/<id>` | admin | cadastra / tira da loja |
| `PATCH /api/admin/orders/<id>` | admin | novo valor, status, previsão, mensagem |
| `POST /api/admin/orders/<id>/payment-link` | admin | link de pagamento |

Erros voltam como `{"erro": "mensagem"}`, que o site mostra no aviso na tela.

## Segurança já incluída

- Senhas guardadas com hash (scrypt); nunca em texto puro.
- Proteção CSRF em todo POST/PATCH/DELETE + checagem de origem.
- Cookie de sessão `HttpOnly` e `SameSite=Lax`; a sessão troca a cada login.
- Limite de tentativas de login (8 a cada 10 min por e-mail+IP), de cadastros e de pedidos.
- Cliente só enxerga os próprios pedidos; rotas de administração conferem o tipo da conta no banco a cada chamada.
- Todas as consultas ao banco usam parâmetros (sem injeção de SQL).
- Cabeçalhos de segurança, incluindo política de conteúdo (CSP) que só deixa rodar scripts do próprio site.
- Servidor só entrega arquivos da pasta `frontend` (nada de `.env`, banco ou código).

## Para publicar na internet (produção)

Defina antes de iniciar:

| Variável | Para quê |
|---|---|
| `COOKIE_SECURE=1` | **obrigatório com HTTPS**: cookie só trafega criptografado |
| `SECRET_KEY` | chave da sessão. Se não definir, é criada e guardada em `instance/secret.key` |
| `TRUST_PROXY=1` | só se estiver atrás de Nginx/Cloudflare, para enxergar o IP real |
| `PORT` | porta (padrão 5000) |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` | cria o administrador na primeira subida |

- Coloque atrás de HTTPS (Nginx, Caddy ou o próprio painel da hospedagem). Em Linux também funciona `gunicorn -w 2 app:app`.
- **Backup**: copie o arquivo `instance/ga.db` (e `instance/secret.key`) com frequência.
- O limite de tentativas é persistido no SQLite e compartilhado por processos que utilizam o mesmo banco. Para implantação distribuída, reavalie a arquitetura.

## Testes

```
pip install pytest
python -m pytest tests
```

Os testes incluídos cobrem cadastro, login, bloqueio de tentativas, permissões, preço vindo do banco, fluxo completo do pedido, categorias novas e tentativas de burlar a segurança.

## Revisão integrada
Veja `../LEIA-ME.md` para os atalhos Windows, limitações da verificação e configuração opcional de notificações em `.env`. A rota `/api/health` verifica a conexão SQLite. Ao renegociar o preço, o link anterior é apagado.
