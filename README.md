# 🪚 GA Marcenaria — E-commerce & Gestão Sob Medida

**Tecnologias:** `Python 3.11+` • `Flask` • `JavaScript (ES6+)` • `SQLite` • `API InfinitePay` • `API Melhor Envio` • `LGPD`

Plataforma web **Full-Stack** desenvolvida do zero para a **GA Marcenaria** (Jaboatão dos Guararapes - PE), combinando uma vitrine interativa de móveis e balcões desmontáveis, simulador visual de projetos e um painel administrativo completo para gestão de vendas, fretes e pagamentos.

> 🌐 **Link do projeto no ar:** *(Em breve apos a finalizacao de informacoes)*

---

## ✨ Principais Funcionalidades

### 🛒 Experiência do Cliente (Vitrine & Checkout)
- **Catálogo Dinâmico:** Navegação por categorias com página dedicada por produto (`/produto.html`), galeria completa de fotos e vídeos (`.mp4`/`.webm`) e simulação de parcelamento no cartão.
- **Simulador *"Montar Minha Ideia"*:** Pré-visualização interativa com animação de montagem peça por peça, escolha de acabamentos de madeira, medidas e envio direto para orçamento.
- **Carrinho Híbrido:** Fluxo de **compra direta** com preço fechado ou **solicitação de orçamento** para projetos sob medida.
- **Cálculo Inteligente de 3 Fretes:**
  1. **Retirada na Marcenaria:** Grátis com exibição de endereço e horário.
  2. **Entrega Própria:** Cálculo automático por raio de distância (km) a partir da marcenaria.
  3. **Transportadora (Melhor Envio):** Cotação automática por CEP + taxa discriminada de embalagem reforçada.

### 🔐 Painel Administrativo (`/admin`)
- Gestão completa de produtos, categorias, múltiplas mídias e pedidos.
- Configuração dinâmica de faixas de raio (km) para o frete próprio do marceneiro.
- Painel de integração **InfinitePay** com criptografia de credenciais e configuração de parcelas/juros.
- Controle de clientes com redefinição segura de senhas.

### 🛡️ Segurança e Conformidade (LGPD)
- **Zero armazenamento de dados de cartão:** O processamento financeiro ocorre externamente via **InfinitePay** (Pix e Cartão), registrando apenas o status e o ID da transação.
- **Cadastro Blindado:** Validação matemática de CPF, verificação de domínio de e-mail, DDD/telefone válido e prevenção contra duplicidade.
- Páginas completas de **Política de Privacidade**, **Termos de Uso** e **Política de Reembolso**.

---

## 📂 Estrutura do Projeto

```text
ga-marcenaria-ecommerce/
├── backend/
│   ├── app.py               # Servidor principal Flask + Waitress e regras de segurança (CSP)
│   ├── commerce.py          # Regras de negócio, carrinho, fretes e checkout InfinitePay
│   ├── customer_care.py     # Suporte, orçamentos e gestão de clientes
│   ├── security_store.py    # Criptografia de credenciais e proteção de dados
│   ├── notifications.py     # Sistema de alertas e status de pedidos
│   ├── requirements.txt     # Dependências Python do projeto
│   ├── .env.example         # Modelo de variáveis de ambiente
│   └── tests/               # Suíte de testes automatizados
├── frontend/
│   ├── index.html           # Vitrine principal, simulador de ideias e carrinho
│   ├── produto.html         # Página de detalhes com galeria de fotos e vídeos
│   ├── admin.html           # Painel administrativo executivo
│   ├── css/                 # Estilização responsiva
│   └── js/                  # Lógica de interface e integração com a API
└── .gitignore               # Proteção contra vazamento de chaves (.env) e banco local
```

---

## 🚀 Como Executar Localmente

1. **Clone o repositório:**
   ```bash
   git clone https://github.com/jonathas244/ga-marcenaria-ecommerce.git
   cd ga-marcenaria-ecommerce
   ```

2. **Crie o ambiente virtual e instale as dependências:**
   ```bash
   python -m venv backend/.venv
   backend\.venv\Scripts\activate
   pip install -r backend/requirements.txt
   ```

3. **Configure as variáveis de ambiente:**
   - Copie o arquivo `backend/.env.example` para `.env` na raiz e preencha suas chaves (InfinitePay e Melhor Envio).

4. **Inicie o servidor:**
   ```bash
   python backend/app.py
   ```
   Acesse no navegador: `http://127.0.0.1:5000`

---

## 👨‍💻 Autor

Desenvolvido por **Jonathas Guilherme**  
🔗 **GitHub:** [https://github.com](https://github.com/jonathas244)
