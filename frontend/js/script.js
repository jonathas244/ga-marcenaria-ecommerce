
let products = [];


/* =========================================================
   2. VARIÁVEIS E FUNÇÕES AUXILIARES
   ========================================================= */

// Atalho para buscar elementos pelo ID.
const $ = id => document.getElementById(id);

// Formata valores no padrão monetário brasileiro.
const money = value =>
    new Intl.NumberFormat("pt-BR", {
        style: "currency",
        currency: "BRL"
    }).format(Number(value) || 0);

// Estado atual da loja.
let currentFilter = "Todos";
let currentQuery = "";

// Recupera o carrinho salvo no navegador.
function loadCart() {
    try {
        const savedCart = JSON.parse(
            localStorage.getItem("raizCart") || "[]"
        );

        if (!Array.isArray(savedCart)) {
            return [];
        }

        // Mantém somente itens válidos do catálogo.
        return savedCart
            .filter(item =>
                item &&
                Number.isInteger(Number(item.id)) && Number(item.id) > 0 &&
                Number.isInteger(Number(item.qty)) &&
                Number(item.qty) > 0
            )
            .map(item => ({
                id: Number(item.id),
                qty: Number(item.qty),
                opcoes: item.opcoes && typeof item.opcoes === "object" ? item.opcoes : null
            }));
    } catch (error) {
        console.error("Erro ao recuperar o carrinho:", error);
        return [];
    }
}

let cart = loadCart();

// Exibe uma mensagem temporária na tela.
function toast(message) {
    const element = $("toast");

    if (!element) {
        console.log(message);
        return;
    }

    element.textContent = message;
    element.classList.add("show");

    clearTimeout(toast.timer);

    toast.timer = setTimeout(() => {
        element.classList.remove("show");
    }, 2600);
}

// Escapa texto antes de inseri-lo em HTML.
function escapeHTML(value) {
    return String(value).replace(/[&<>"']/g, character => {
        const entities = {
            "&": "&amp;",
            "<": "&lt;",
            ">": "&gt;",
            '"': "&quot;",
            "'": "&#39;"
        };

        return entities[character];
    });
}

// Encontra um produto pelo identificador.
function getProduct(id) {
    return products.find(product => product.id === Number(id));
}


/* =========================================================
   3. CRIAÇÃO E EXIBIÇÃO DOS PRODUTOS
   ========================================================= */

function productCard(product) {
    const name = escapeHTML(product.name);
    const category = escapeHTML(product.category);
    const tag = escapeHTML(product.tag);
    const rating = escapeHTML(product.rating);
    const description = escapeHTML(product.desc);
    const image = escapeHTML(product.image);

    return `
        <article class="product">

            <div class="product-img">

                <a href="produto.html?id=${product.id}" target="_blank" rel="noopener noreferrer">
                    ${image ? `<img src="${image}" alt="${name}" loading="lazy">` : '<div class="preview-placeholder">Sem foto</div>'}
                </a>

                ${tag ? `<span class="tag">${tag}</span>` : ""}
                ${product.dismantlable ? '<span class="tag dismantle-tag">Desmontável</span>' : ""}

                <button
                    type="button"
                    class="heart"
                    data-fav="${product.id}"
                    aria-label="Favoritar ${name}"
                    aria-pressed="false"
                >♡</button>

            </div>

            <div class="product-body">

                <div class="product-title"><a href="produto.html?id=${product.id}" target="_blank" rel="noopener noreferrer" style="color:inherit;text-decoration:none;">${name}</a></div>
                ${product.midias?.length ? `<a class="btn outline" href="produto.html?id=${product.id}" target="_blank" rel="noopener noreferrer" style="display:inline-block;text-align:center;margin-top:6px;">Fotos e vídeos</a>` : ""}

                <div class="rating">
                    <span>${category}</span>
                </div>

                <div class="price">
                    ${money(product.price)}
                    <small>valor cadastrado</small>
                </div>

                <div class="installment">
                    Preço sujeito a confirmação de medidas
                </div>

                <div class="product-foot">

                    <button
                        type="button"
                        class="btn add"
                        data-add="${product.id}"
                    >＋ Lista</button>

                    <button
                        type="button"
                        class="btn"
                        data-quote="${product.id}"
                        aria-label="Solicitar orçamento de ${name}"
                    >Orçar</button>

                </div>

            </div>
        </article>
    `;
}

// Exibe os produtos na página inicial.
function renderHomeProducts() {
    const container = $("homeProducts");

    if (!container) return;

    container.innerHTML = products
        .slice(0, 4)
        .map(productCard)
        .join("");
}

// Exibe os produtos da loja conforme busca e categoria.
function renderProducts() {
    const container = $("allProducts");

    if (!container) return;

    const query = currentQuery.toLocaleLowerCase("pt-BR");

    const filteredProducts = products.filter(product => {
        const matchesCategory =
            currentFilter === "Todos" ||
            (currentFilter === "Desmontáveis" && product.dismantlable) ||
            String(product.category).trim().toLocaleLowerCase("pt-BR") === currentFilter.trim().toLocaleLowerCase("pt-BR");

        const searchableText = `
            ${product.name}
            ${product.category}
            ${product.desc}
            ${product.dismantlable ? "desmontável desmontavel" : ""}
        `.toLocaleLowerCase("pt-BR");

        const matchesQuery = searchableText.includes(query);

        return matchesCategory && matchesQuery;
    });

    if (filteredProducts.length > 0) {
        container.innerHTML = filteredProducts
            .map(productCard)
            .join("");
    } else {
        container.innerHTML = `
            <div class="empty" style="grid-column: 1 / -1">
                <div class="big">⌕</div>
                <strong>Nenhum produto encontrado</strong>
                <p>Tente outro termo de busca ou categoria.</p>
            </div>
        `;
    }

    // Atualiza o botão de categoria selecionada.
    document.querySelectorAll("#filters [data-filter]")
        .forEach(button => {
            button.classList.toggle(
                "selected",
                button.dataset.filter === currentFilter
            );
        });
}


/* =========================================================
   4. CARRINHO DE ORÇAMENTO
   ========================================================= */

// Salva o carrinho e atualiza a interface.
function saveCart() {
    try {
        localStorage.setItem("raizCart", JSON.stringify(cart));
    } catch (error) {
        console.error("Não foi possível salvar o carrinho:", error);
        toast("Não foi possível salvar a lista neste navegador.");
    }

    const count = $("cartCount");

    if (count) {
        count.textContent = cart.reduce(
            (total, item) => total + item.qty,
            0
        );
    }

    renderCart();
}

// Adiciona um produto à lista.
function addToCart(id) {
    const product = getProduct(id);

    if (!product) {
        toast("Produto não encontrado.");
        return;
    }

    const existingItem = cart.find(item => item.id === product.id);

    if (existingItem) {
        existingItem.qty++;
    } else {
        cart.push({
            id: product.id,
            qty: 1
        });
    }

    saveCart();
    toast("Produto adicionado à sua lista!");
}

// Remove um produto por completo.
function removeFromCart(id) {
    cart = cart.filter(item => item.id !== Number(id));

    saveCart();
    toast("Produto removido da lista.");
}

// Calcula o subtotal estimado.
function getCartSubtotal() {
    return cart.reduce((total, item) => {
        const product = getProduct(item.id);

        if (!product) return total;

        const customLength = Number(item.opcoes?.comprimento_cm) || 0;
        const customExtras = Number(item.opcoes?.adicionais_estimados) || 0;
        const itemTotal = customLength > 0
            ? (product.price * customLength + customExtras) * item.qty
            : product.price * item.qty;
        return total + itemTotal;
    }, 0);
}

// Renderiza os produtos do carrinho.
function renderCart() {
    const target = $("cartItems");
    const subtotal = $("cartSubtotal");

    if (!target) return;

    if (cart.length === 0) {
        target.innerHTML = `
            <div class="empty">
                <div class="big">🛒</div>
                <strong>Sua lista está vazia</strong>
                <p>
                    Adicione produtos para montar seu pedido
                    de orçamento.
                </p>
                <button
                    type="button"
                    class="btn"
                    data-page="loja"
                >Explorar a loja</button>
            </div>
        `;

        if (subtotal) {
            subtotal.textContent = money(0);
        }

        return;
    }

    target.innerHTML = cart.map(item => {
        const product = getProduct(item.id);

        if (!product) return "";

        return `
            <div class="cart-item">

                ${product.image ? `<img src="${escapeHTML(product.image)}" alt="${escapeHTML(product.name)}">` : '<div class="cart-noimg">Sem foto</div>'}

                <div>
                    <h4>${escapeHTML(product.name)}</h4>

                    <p>
                        ${money(item.opcoes?.comprimento_cm ? (product.price * Number(item.opcoes.comprimento_cm) + Number(item.opcoes.adicionais_estimados || 0)) : product.price)} estimado
                        · Quantidade: ${item.qty}
                    </p>
                    ${item.opcoes ? `<p class="cart-options">${escapeHTML(item.opcoes.madeira || "")} · ${escapeHTML(item.opcoes.tonalidade || "")} · ${escapeHTML(item.opcoes.acabamento || "")} · ${escapeHTML(item.opcoes.cor || "cor a combinar")} · ${escapeHTML(item.opcoes.montagem || "")} · ${Number(item.opcoes.comprimento_cm || 0)} × ${Number(item.opcoes.largura_cm || 0)} × ${Number(item.opcoes.altura_cm || 0)} cm${item.opcoes.desmontagem ? ` · ${escapeHTML(item.opcoes.desmontagem)}` : ""}</p>` : ""}

                    <button
                        type="button"
                        class="remove"
                        data-remove="${product.id}"
                    >Remover</button>
                </div>

                <strong>
                    ${money((item.opcoes?.comprimento_cm ? product.price * Number(item.opcoes.comprimento_cm) + Number(item.opcoes.adicionais_estimados || 0) : product.price) * item.qty)}
                </strong>

            </div>
        `;
    }).join("");

    if (subtotal) {
        subtotal.textContent = money(getCartSubtotal());
    }
}


/* =========================================================
   5. NAVEGAÇÃO ENTRE PÁGINAS
   ========================================================= */

const pageMap = {
    inicio: "homePage",
    loja: "lojaPage",
    categorias: "categoriasPage",
    calculadora: "calculadoraPage",
    pedidos: "pedidosPage",
    carrinho: "carrinhoPage",
    sobre: "sobrePage",
    contato: "contatoPage",
    admin: "adminPage"
};

function showPage(page) {
    if (page === "admin" && currentUser?.tipo !== "admin") page = "inicio";
    document.body.classList.toggle("admin-active", page === "admin");
    const targetId = pageMap[page] || "homePage";
    const targetPage = $(targetId);

    if (!targetPage) return;
    document.querySelectorAll(".page-panel").forEach(panel => {
        panel.classList.remove("active");
    });

    if (targetPage) {
        targetPage.classList.add("active");
    } else {
        console.warn(`Página não encontrada: ${targetId}`);
        return;
    }

    document.querySelectorAll(".navtabs a").forEach(link => {
        link.classList.toggle(
            "active",
            link.dataset.page === page
        );
    });

    if (page === "carrinho") {
        renderCart();
    }

    if (page === "loja") {
        renderProducts();
    }

    if (page === "pedidos") {
        loadMyOrders();
    }

    if (page === "admin" && currentUser?.tipo === "admin") {
        loadAdminDashboard();
    }

    window.scrollTo({
        top: 0,
        behavior: "smooth"
    });
}


/* =========================================================
   6. EVENTOS DE CLIQUE
   ========================================================= */

document.addEventListener("click", event => {

    // Navegação entre páginas.
    const pageElement = event.target.closest("[data-page]");

    if (pageElement) {
        event.preventDefault();
        showPage(pageElement.dataset.page);
        return;
    }

    // Adicionar produto ao carrinho.
    const addButton = event.target.closest("[data-add]");

    if (addButton) {
        addToCart(addButton.dataset.add);
        return;
    }

    // Solicitar orçamento de um produto.
    const quoteButton = event.target.closest("[data-quote]");

    if (quoteButton) {
        const product = getProduct(quoteButton.dataset.quote);

        if (!product) {
            toast("Produto não encontrado.");
            return;
        }

        openWhatsApp(
            `Olá! Gostaria de um orçamento para: ${product.name}.\n` +
            `Valor de referência: ${money(product.price)}.\n` +
            "Gostaria de confirmar medidas, acabamento e prazo."
        );

        return;
    }

    // Favoritar produto nesta visualização.
    const favoriteButton = event.target.closest("[data-fav]");

    if (favoriteButton) {
        const isSaved = favoriteButton.classList.toggle("saved");

        favoriteButton.textContent = isSaved ? "♥" : "♡";
        favoriteButton.setAttribute("aria-pressed", String(isSaved));

        toast(
            isSaved
                ? "Produto favoritado nesta visualização."
                : "Produto removido dos favoritos."
        );

        return;
    }

    // Filtrar pela categoria.
    const categoryButton = event.target.closest("[data-category]");

    if (categoryButton) {
        currentFilter = categoryButton.dataset.category;
        currentQuery = "";

        showPage("loja");
        renderProducts();

        return;
    }

    // Remover produto do carrinho.
    const removeButton = event.target.closest("[data-remove]");

    if (removeButton) {
        removeFromCart(removeButton.dataset.remove);
        return;
    }

    // Aplicar filtro da loja.
    const filterButton = event.target.closest("#filters [data-filter]");

    if (filterButton) {
        currentFilter = filterButton.dataset.filter;
        renderProducts();
    }
});


// Botão que alterna o desenho entre montado e desmontado.
document.querySelectorAll("[data-stage]").forEach(button => {
    button.addEventListener("click", () => {
        $("stage")?.classList.toggle("apart", button.dataset.stage === "desmontado");
        document.querySelectorAll("[data-stage]").forEach(other =>
            other.setAttribute("aria-pressed", String(other === button))
        );
    });
});

// Abre a loja mostrando somente os móveis desmontáveis.
document.querySelector("[data-go-dismantle]")?.addEventListener("click", () => {
    currentFilter = "Desmontáveis";
    currentQuery = "";
    showPage("loja");
});


/* =========================================================
   7. BUSCA E FILTROS
   ========================================================= */

// Pesquisa produtos pelo nome, categoria ou descrição.
const searchForm = $("searchForm");

if (searchForm) {
    searchForm.addEventListener("submit", event => {
        event.preventDefault();

        currentQuery = $("searchInput")?.value.trim() || "";
        currentFilter = "Todos";

        showPage("loja");
        renderProducts();
    });
}


/* =========================================================
   8. LOGIN E CADASTRO DEMONSTRATIVOS
   ========================================================= */

const loginModal = $("loginModal");

function openLoginModal() {
    if (loginModal) {
        loginModal.classList.add("show");
    }
}

function closeLoginModal() {
    if (loginModal) {
        loginModal.classList.remove("show");
    }
}


$("footerLogin")?.addEventListener("click", event => {
    event.preventDefault();
    openLoginModal();
});

$("closeModal")?.addEventListener("click", closeLoginModal);

loginModal?.addEventListener("click", event => {
    if (event.target === loginModal) {
        closeLoginModal();
    }
});

// Autenticação real pela API Flask.
let authMode = "login";
let currentUser = null;
let csrfToken = "";

async function api(path, options = {}) {
    if (location.protocol === "file:") throw new Error("Modo demonstração: inicie o servidor Flask para acessar a API.");
    const headers = { "Content-Type": "application/json", ...(options.headers || {}) };
    if (options.body instanceof FormData) delete headers["Content-Type"];
    const method = (options.method || "GET").toUpperCase();
    if (method !== "GET" && method !== "HEAD" && method !== "OPTIONS") {
        const csrfResponse = await fetch("/api/csrf", { credentials: "same-origin" });
        if (!csrfResponse.ok) throw new Error("Não foi possível iniciar a sessão segura.");
        csrfToken = (await csrfResponse.json()).token;
        headers["X-CSRF-Token"] = csrfToken;
    }

    const response = await fetch(path, { ...options, method, headers, credentials: "same-origin" });
    const payload = await response.json().catch(() => ({}));
    if (payload.csrf_token) csrfToken = payload.csrf_token;
    if (!response.ok) throw new Error(payload.erro || "Não foi possível concluir a operação.");
    return payload;
}

function setAuthMode(mode) {
    authMode = mode;
    const registering = mode === "register";
    $("authTitle").textContent = registering ? "Crie sua conta" : "Entre na sua conta";
    $("authSubmit").textContent = registering ? "Criar conta" : "Entrar";
    $("registerBtn").textContent = registering ? "Já tenho uma conta" : "Criar conta";
    $("nameField").hidden = !registering;
    if ($("totpField")) { $("totpField").hidden = registering; $("totpCode").value = ""; }
    $("phoneField").hidden = !registering;
    if ($("cpfField")) $("cpfField").hidden = !registering;
    if ($("termsField")) $("termsField").hidden = !registering;
    $("registerName").required = registering;
    $("registerPhone").required = registering;
    if ($("registerCpf")) $("registerCpf").required = registering;
    if ($("registerTerms")) $("registerTerms").required = registering;
    $("password").minLength = registering ? 12 : 1;
    $("password").maxLength = 128;
    $("authNotice").textContent = registering
        ? "Informe seu nome real, telefone e CPF válido para segurança e faturamento. A senha deve ter pelo menos 12 caracteres."
        : "Acesse para acompanhar seus pedidos.";
}

function updateAccountUI() {
    const button = $("accountBtn");
    if (button) button.textContent = currentUser ? `${currentUser.nome.split(" ")[0]} · Sair` : "Entrar";
    if (currentUser?.tipo !== "admin") {
        $("adminNav")?.remove();
    }
    if (!currentUser) {
        if ($("trackResult")) $("trackResult").textContent = "Entre na sua conta para acompanhar seus pedidos.";
        if ($("orderCode")) $("orderCode").value = "";
    }
    if (currentUser?.tipo === "admin" && !$("adminNav")) {
        const nav = document.querySelector(".navtabs");
        const link = document.createElement("a");
        link.id = "adminNav"; link.href = "/admin"; link.textContent = "⚙️ Painel Executivo (/admin)";
        link.style.color = "var(--honey)";
        nav.append(link);
    }
    if (typeof gaAccount === "function") gaAccount();
}

async function refreshSession() {
    try { const result = await api("/api/auth/me"); currentUser = result.usuario; }
    catch (_) { currentUser = null; }
    updateAccountUI();
}

$("loginForm")?.addEventListener("submit", async event => {
    event.preventDefault();
    const payload = { email: $("email").value.trim(), senha: $("password").value, totp: $("totpCode")?.value || "" };
    if (authMode === "register") {
        if ($("registerTerms") && !$("registerTerms").checked) {
            toast("Você precisa aceitar os Termos de Uso e Política de Privacidade.");
            return;
        }
        payload.nome = $("registerName").value.trim();
        payload.telefone = $("registerPhone").value.trim();
        payload.cpf = $("registerCpf")?.value.trim() || "";
    }
    try {
        const result = await api(authMode === "register" ? "/api/auth/register" : "/api/auth/login", {
            method: "POST", body: JSON.stringify(payload)
        });
        currentUser = result.usuario;
        closeLoginModal();
        $("loginForm").reset();
        setAuthMode("login");
        updateAccountUI();
        toast(result.mensagem || "Acesso realizado.");
        if (currentUser.tipo === "admin") {
            window.location.href = "/admin";
            return;
        }
        else loadMyOrders();
    } catch (error) { toast(error.message); }
});

$("registerBtn")?.addEventListener("click", () => setAuthMode(authMode === "login" ? "register" : "login"));
$("accountBtn")?.addEventListener("click", async () => {
    if (currentUser) {
        try { await api("/api/auth/logout", { method: "POST", body: "{}" }); currentUser = null; updateAccountUI(); toast("Você saiu da sua conta."); }
        catch (error) { toast(error.message); }
    } else { setAuthMode("login"); openLoginModal(); }
});


/* =========================================================
   9. INTEGRAÇÃO COM WHATSAPP
   ========================================================= */

// IMPORTANTE:
// Substitua pelo número comercial real da marcenaria.
// Formato: código do país + DDD + número, somente dígitos.
// Exemplo fictício: 5581999999999.

const WHATSAPP_NUMBER = "5581987365150";

function openWhatsApp(message) {
    if (
        !/^\d{12,13}$/.test(WHATSAPP_NUMBER) ||
        WHATSAPP_NUMBER === "5500000000000"
    ) {
        toast(
            "Configure o número de WhatsApp da marcenaria no script.js."
        );

        return;
    }

    const url =
        "https://wa.me/" +
        WHATSAPP_NUMBER +
        "?text=" +
        encodeURIComponent(message);

    window.open(url, "_blank", "noopener,noreferrer");
}


/* =========================================================
   10. MONTAGEM DE IDEIA
   ========================================================= */

function populateCalculatorProducts() {
 const select = $("piece"); if (!select) return;
 const previous = select.value;
 select.innerHTML = '<option value="">Sem modelo de referência</option>' + products.map(p => `<option value="${p.id}">${escapeHTML(p.name)}</option>`).join("");
 if (products.some(p => String(p.id) === previous)) select.value = previous;
 updateCalculatorProduct();
}
function updateCalculatorProduct() {
 const p = getProduct($("piece")?.value), preview = $("calcProductPreview");
 if (preview) preview.innerHTML = p ? `${p.image ? `<img src="${escapeHTML(p.image)}" alt="${escapeHTML(p.name)}">` : ''}<div><strong>${escapeHTML(p.name)}</strong><p>${escapeHTML(p.desc || '')}</p></div>` : '<div><strong>Projeto livre</strong><p>Descreva o móvel que você imagina.</p></div>';
 updateIdea();
}
function updateIdea() {
 const val = id => $(id)?.value.trim() || 'A combinar';
 const p = getProduct($("piece")?.value);
 const message = ['Minha ideia de móvel — GA Marcenaria', `Móvel: ${val('ideaName')}`, `Referência: ${p?.name || 'Projeto livre'}`, `Comprimento (cm): ${val('length')}`, `Largura (cm): ${val('width')}`, `Altura (cm): ${val('height')}`, `Madeira: ${val('woodType')}`, `Tonalidade: ${val('woodTone')}`, `Acabamento: ${val('finishType')}`, `Cor: ${val('finishColor')}`, `Montagem: ${val('assemblyType')}`, `Desmontagem: ${val('disassemblyDetails')}`, `Descrição: ${val('ideaDescription')}`].join('\n');
 if ($('ideaSummary')) $('ideaSummary').textContent = message;
 return message;
}
$('piece')?.addEventListener('change', updateCalculatorProduct);
['ideaName','ideaDescription','length','width','height','woodType','woodTone','finishType','finishColor','assemblyType','disassemblyDetails'].forEach(id => { $(id)?.addEventListener('input', updateIdea); $(id)?.addEventListener('change', updateIdea); });
$('quoteWhatsapp')?.addEventListener('click', async () => {
 const nome=$('ideaName').value.trim(); if(nome.length<2||nome.length>160){toast('Informe o nome do móvel (2 a 160 caracteres).');return;}
 if(!currentUser){toast('Entre na conta para salvar sua ideia.');openLoginModal();return;}
 const button=$('quoteWhatsapp');button.disabled=true;
 try{const resumo=updateIdea();const result=await api('/api/ideas',{method:'POST',body:JSON.stringify({nome,resumo})});showPage('pedidos');await loadMyOrders();const url='https://wa.me/'+WHATSAPP_NUMBER+'?text='+encodeURIComponent('Projeto '+result.codigo+'\n'+resumo);const a=document.createElement('a');a.href=url;a.target='_blank';a.rel='noopener noreferrer';a.className='btn';a.textContent='Abrir WhatsApp para negociar '+result.codigo;$('trackResult').prepend(a);toast('Ideia salva. Clique para negociar pelo WhatsApp.');}catch(e){toast(e.message)}finally{button.disabled=false}
});
$('copyIdea')?.addEventListener('click', async () => { const message = updateIdea(); try { await navigator.clipboard.writeText(message); toast('Ideia copiada!'); } catch { const range = document.createRange(); range.selectNodeContents($('ideaSummary')); const selection = window.getSelection(); selection.removeAllRanges(); selection.addRange(range); toast('Resumo selecionado. Pressione Ctrl+C para copiar.'); } });

/* =========================================================
   11. ACOMPANHAMENTO DE PEDIDOS
   ========================================================= */

// Consulta pedidos reais vinculados à conta autenticada.
async function trackOrder() {
    const code = $("orderCode")?.value.trim();
    const result = $("trackResult");
    if (!result) return;
    if (!currentUser) { toast("Entre na sua conta para consultar pedidos."); openLoginModal(); return; }
    if (!code) { result.textContent = "Informe o código do pedido."; return; }
    result.innerHTML = "<p class='muted'>Consultando pedido...</p>";
    try {
        const data = await api(`/api/orders/${encodeURIComponent(code)}`);
        result.innerHTML = renderOrder(data.pedido);
    } catch (error) { result.textContent = error.message; }
}
$("trackBtn")?.addEventListener("click", trackOrder);

function renderOrder(order) {
    const status = escapeHTML(order.status.replaceAll("_", " "));
    const priceStatus = order.preco_status || "aprovado";
    const approval = order.status === "cancelado" ? "<p>Pedido cancelado.</p>" : priceStatus === "aguardando_cliente" ? `<div class="notice"><strong>Novo valor aguardando sua aprovação:</strong> ${money(order.valor_total)}<p>Confira o valor atualizado pela marcenaria. Somente após sua aprovação o pedido será confirmado.</p><button class="btn" data-accept-price="${Number(order.id)}" data-approved-cents="${Math.round(Number(order.valor_total)*100)}">Aceitar novo valor e confirmar pedido</button></div>` : `<p><strong>Preço:</strong> ${priceStatus === "aguardando_admin" ? "Aguardando conferência da marcenaria" : "Aprovado"}</p>`;
    const items = (order.itens || []).map(item => {
        let options = item.personalizacao_json;
        if (typeof options === "string") {
            try { options = JSON.parse(options); } catch (_) { options = null; }
        }
        const details = options?.resumo ? `<pre style="white-space:pre-wrap">${escapeHTML(options.resumo)}</pre>` : options ? `<small class="order-item-options">${escapeHTML(options.madeira || "")} · ${escapeHTML(options.tonalidade || "")} · ${escapeHTML(options.acabamento || "")} · ${escapeHTML(options.montagem || "")}</small>` : "";
        return `<li><strong>${escapeHTML(item.nome)} × ${item.quantidade}</strong>${details}</li>`;
    }).join("");
    const history = (order.historico || []).map(item => `<li><strong>${escapeHTML(item.status.replaceAll("_", " "))}</strong> — ${escapeHTML(item.mensagem || "Atualização do pedido")}</li>`).join("");
    return `<article class="order-card" data-ga-order="${Number(order.id)}"><h3>Pedido ${escapeHTML(order.codigo)}</h3><p><strong>Status:</strong> ${status}</p><p><strong>Total:</strong> ${money(order.valor_total)}</p>${approval}${order.status==='aguardando_pagamento' && priceStatus==='aprovado' ? (order.link_pagamento ? `<a class="btn" href="${escapeHTML(order.link_pagamento)}" target="_blank" rel="noopener noreferrer">Pagar com InfinitePay</a>` : '<p>Aguardando link de pagamento da marcenaria.</p>') : ''}${typeof gaDeliveryUI === "function" ? gaDeliveryUI(order) : ""}<ul>${items}</ul><h4>Histórico</h4><ul>${history}</ul></article>`;
}

async function loadMyOrders() {
    if (!currentUser) return;
    const userId = currentUser.id;
    try {
        const data = await api("/api/orders");
        if (currentUser?.id !== userId) return;
        const target = $("trackResult");
        if (target) target.innerHTML = data.pedidos.length ? data.pedidos.map(renderOrder).join("") : "<p class='empty'>Você ainda não possui pedidos.</p>";
    } catch (error) { toast(error.message); }
}


/* =========================================================
   12. FINALIZAÇÃO DO PEDIDO PELO WHATSAPP
   ========================================================= */

$("checkoutWhatsapp")?.addEventListener("click", async () => {
    if (!cart.length) { toast("Adicione pelo menos um produto à lista."); return; }
    if (!currentUser) { toast("Entre ou crie uma conta para registrar seu pedido."); openLoginModal(); return; }
    try {
        const result = await api("/api/orders", {
            method: "POST",
            body: JSON.stringify({ itens: cart.map(item => ({ id: item.id, quantidade: item.qty, opcoes: item.opcoes || null })) })
        });
        cart = []; saveCart();
        toast(`Pedido ${result.codigo} registrado com sucesso!`);
        $("orderCode").value = result.codigo;
        showPage("pedidos");
        trackOrder();
    } catch (error) { toast(error.message); }
});

$("clearCart")?.addEventListener("click", () => { cart = []; saveCart(); toast("Lista limpa."); });

async function loadAdminDashboard() {
    try {
        const userId = currentUser?.id;
        const data = await api("/api/admin/dashboard");
        if (currentUser?.id !== userId || currentUser?.tipo !== "admin" || !$("adminStats")) return;
        const stats = data.estatisticas;
        $("adminStats").innerHTML = Object.entries({Clientes: stats.clientes, Produtos: stats.produtos, Pedidos: stats.pedidos, Faturamento: money(stats.faturamento)}).map(([label,value]) => `<div class="panel"><strong>${escapeHTML(value)}</strong><p>${label}</p></div>`).join("");
        $("adminOrders").innerHTML = data.pedidos.map(order => `<div class="admin-order" data-ga-admin-order="${Number(order.id)}"><strong>${escapeHTML(order.codigo)}</strong> · ${escapeHTML(order.cliente)}<p class="muted">${escapeHTML(order.email || "")} · ${escapeHTML(order.telefone || "Sem telefone cadastrado")}</p><p class="muted">Total atual: ${money(order.valor_total)} · ${escapeHTML(order.preco_status || "aguardando_admin")}</p>${(order.itens || []).map(item => { let opts=item.personalizacao_json; if(typeof opts==="string"){try{opts=JSON.parse(opts)}catch(_){opts=null}} return `<p class="admin-spec"><strong>${escapeHTML(item.nome)} × ${item.quantidade}</strong>${opts?.resumo ? `<pre style="white-space:pre-wrap">${escapeHTML(opts.resumo)}</pre>` : opts ? ` — ${escapeHTML(opts.madeira || "")}, ${escapeHTML(opts.tonalidade || "")}, ${escapeHTML(opts.acabamento || "")}, ${escapeHTML(opts.montagem || "")}; medidas: ${Number(opts.comprimento_cm || 0)} × ${Number(opts.largura_cm || 0)} × ${Number(opts.altura_cm || 0)} cm${opts.desmontagem ? `; desmontagem: ${escapeHTML(opts.desmontagem)}` : ""}` : ""}</p>` }).join("")}${order.telefone ? `<a class="btn outline admin-whatsapp" target="_blank" rel="noopener" href="https://wa.me/${String(order.telefone).replace(/\D/g,"").length <= 11 ? "55" : ""}${String(order.telefone).replace(/\D/g,"")}?text=${encodeURIComponent(`Olá, ${order.cliente}! Temos uma atualização sobre seu pedido ${order.codigo}. Acesse sua conta no site da GA Marcenaria para acompanhar os detalhes.`)}">Avisar pelo WhatsApp</a>` : ""}<div><input type="url" placeholder="Link oficial InfinitePay" data-payment-link="${order.id}" value="${escapeHTML(order.link_pagamento || "")}"><button class="btn outline" data-save-payment="${order.id}">Salvar link de pagamento</button></div><div class="admin-order-controls"><input type="number" min="0" step="0.01" placeholder="Valor do móvel sem frete (R$)" data-order-price="${order.id}"><button class="btn" data-save-price="${order.id}">Enviar preço ao cliente</button><select data-order-status="${order.id}">${["recebido","aguardando_pagamento","pago","em_producao","pronto","em_entrega","entregue","cancelado"].map(status => `<option ${status===order.status?"selected":""}>${status}</option>`).join("")}</select><input type="date" aria-label="Previsão de entrega" data-order-date="${order.id}" value="${escapeHTML(order.previsao_entrega || "")}"></div><input style="margin-top:8px" placeholder="Mensagem de atualização para o cliente" data-order-message="${order.id}"><button class="btn outline" style="margin-top:8px" data-save-order="${order.id}">Atualizar andamento</button></div>`).join("") || "Nenhum pedido.";
        if (typeof gaAdminExtend === "function") gaAdminExtend(data);
        if (typeof careAdmin === "function") careAdmin();
    } catch (error) { if ($("adminOrders")) $("adminOrders").textContent = error.message; }
}

async function createAdminProduct(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const formData = new FormData(form);
    const files = form.querySelector('input[type="file"]')?.files;
    const data = {
        nome: formData.get("nome"),
        categoria: formData.get("categoria"),
        preco: formData.get("preco"),
        imagem_url: formData.get("imagem_url") || "",
        descricao: formData.get("descricao") || "",
        desmontavel: formData.get("desmontavel") || "0",
        detalhe_desmontagem: formData.get("detalhe_desmontagem") || ""
    };
    try {
        const res = await api("/api/admin/products", {method:"POST", body:JSON.stringify(data)});
        const pid = res.produto.id;
        if (files && files.length > 0) {
            const csrf = await api("/api/csrf").then(r => r.token).catch(() => "");
            for (const file of files) {
                const fd = new FormData();
                fd.append("arquivo", file);
                const r = await fetch(`/api/admin/products/${pid}/media`, {
                    method: "POST",
                    headers: { "X-CSRF-Token": csrf },
                    body: fd
                });
                if (!r.ok) {
                    const err = await r.json().catch(() => ({}));
                    throw new Error(err.erro || "Falha ao enviar mídia.");
                }
            }
        }
        form.reset();
        await loadProducts();
        await loadAdminDashboard();
        if(typeof gaCatalog === "function") await gaCatalog();
        toast("Produto e mídias cadastrados com sucesso.");
    } catch (error) { toast(error.message); }
}

document.addEventListener("click", async event => {
    const priceButton = event.target.closest("[data-save-price]");
    if (priceButton) {
        const id = priceButton.dataset.savePrice;
        const input = document.querySelector(`[data-order-price="${id}"]`);
        const value = input?.value;
        if (value === "" || !Number.isFinite(Number(value)) || Number(value) < 0) { toast("Informe o novo preço do pedido."); return; }
        try { await api(`/api/admin/orders/${id}`, {method:"PATCH", body:JSON.stringify({novo_valor:Number(value), mensagem:"A marcenaria atualizou o preço. Confira e aprove no site."})}); toast("Novo preço enviado ao cliente."); await loadAdminDashboard(); }
        catch (error) { toast(error.message); }
        return;
    }
    const acceptButton = event.target.closest("[data-accept-price]");
    if (acceptButton) {
        try { await api(`/api/orders/${acceptButton.dataset.acceptPrice}/accept-price`, {method:"POST", body:JSON.stringify({valor_centavos:Number(acceptButton.dataset.approvedCents)})}); toast("Preço aprovado e pedido confirmado!"); await loadMyOrders(); }
        catch (error) { toast(error.message); }
        return;
    }
    const button = event.target.closest("[data-save-order]");
    if (!button) return;
    const id = button.dataset.saveOrder;
    const status = document.querySelector(`[data-order-status="${id}"]`).value;
    const previsao_entrega = document.querySelector(`[data-order-date="${id}"]`)?.value || null;
    const mensagem = document.querySelector(`[data-order-message="${id}"]`)?.value || "";
    try { await api(`/api/admin/orders/${id}`, {method:"PATCH", body:JSON.stringify({status, previsao_entrega, mensagem})}); toast("Pedido atualizado."); loadAdminDashboard(); }
    catch (error) { toast(error.message); }
});


/* =========================================================
   13. FORMULÁRIO DE CONTATO
   ========================================================= */

$("contactWhatsapp")?.addEventListener("click", () => {
    const name = $("contactName")?.value.trim() || "Não informado";
    const phone = $("contactPhone")?.value.trim() || "Não informado";

    const messageText =
        $("contactMessage")?.value.trim() ||
        "Quero conversar sobre um móvel sob medida.";

    const message = [
        "Olá! Gostaria de falar sobre um projeto.",
        `Nome: ${name}`,
        `Telefone: ${phone}`,
        `Mensagem: ${messageText}`
    ].join("\n");

    openWhatsApp(message);
});


/* =========================================================
   14. INICIALIZAÇÃO
   ========================================================= */

// Atualiza o ano exibido no rodapé.
if ($("year")) {
    $("year").textContent = new Date().getFullYear();
}

// Renderiza os produtos da página inicial.
renderHomeProducts();

// Renderiza a loja sem catálogo fixo; os itens vêm do banco.
renderProducts();

// Atualiza o contador e o conteúdo do carrinho.
saveCart();

// Calcula o orçamento inicial.
updateIdea();


/* Integração do catálogo com o banco de dados. */
async function loadProducts() {
    if (location.protocol === "file:") { populateCalculatorProducts(); return; }
    try {
        const data = await api("/api/products");
        products = (data.produtos || []).map(item => ({ id:Number(item.id), name:item.nome, category:item.categoria, price:Number(item.preco), image:item.imagem || "", midias:item.midias || [], tag:"", rating:"", desc:item.descricao || "", dismantlable:Boolean(item.desmontavel), dismantlingDetails:item.detalhe_desmontagem || "" }));
        cart = cart.filter(item => products.some(product => product.id === item.id));
        renderHomeProducts(); renderProducts(); saveCart();
        populateCalculatorProducts();
    } catch (error) { console.error("Não foi possível carregar o catálogo da API.", error); products = []; renderHomeProducts(); renderProducts(); populateCalculatorProducts(); }
}

refreshSession();
loadProducts();

document.addEventListener('click',async e=>{const b=e.target.closest('[data-save-payment]');if(!b)return;const id=b.dataset.savePayment;try{await api(`/api/admin/orders/${id}/payment-link`,{method:'POST',body:JSON.stringify({link:document.querySelector(`[data-payment-link="${id}"]`).value})});toast('Link salvo.');loadAdminDashboard()}catch(err){toast(err.message)}});

/* Foto com link quebrado: mostra "Sem foto" (sem manipulador dentro do HTML, compatível com a política de segurança do servidor). */
document.addEventListener("error", event => {
    const img = event.target;
    if (!(img instanceof HTMLImageElement) || !img.closest(".product-img, .calc-product-preview, .cart-item")) return;
    const aviso = document.createElement("div");
    aviso.className = "preview-placeholder";
    aviso.textContent = "Sem foto";
    img.replaceWith(aviso);
}, true);

async function loadAdminCategoriesSelect() {
    try {
        const res = await api("/api/categories");
        const select = $("adminCatSelect");
        if (select) {
            select.innerHTML = '<option value="">Selecione a categoria</option>' + res.categories.map(c => `<option value="${escapeHTML(c.nome)}">${escapeHTML(c.nome)}</option>`).join("");
        }
    } catch (_) {}
}

async function loadAdminProductsList() {
    const container = $("adminProductsList");
    if (!container) return;
    container.innerHTML = "<p style='color:#a1a1aa;'>Carregando produtos...</p>";
    try {
        const res = await api("/api/products");
        if (!res.produtos.length) {
            container.innerHTML = "<p style='color:#a1a1aa;'>Nenhum produto cadastrado.</p>";
            return;
        }
        container.innerHTML = `<table class="admin-table"><thead><tr><th>ID</th><th>Nome</th><th>Categoria</th><th>Preço</th><th>Ações</th></tr></thead><tbody>` +
            res.produtos.map(p => `<tr><td>#${p.id}</td><td><strong>${escapeHTML(p.nome)}</strong></td><td>${escapeHTML(p.categoria)}</td><td>${money(p.preco)}</td><td><button class="admin-btn outline" style="padding:6px 12px;font-size:12px;border-color:#ef4444;color:#ef4444;" data-admin-del-prod="${p.id}">Remover</button></td></tr>`).join("") +
            `</tbody></table>`;
    } catch (err) {
        container.innerHTML = `<p style="color:#ef4444;">Erro: ${escapeHTML(err.message)}</p>`;
    }
}

async function loadAdminCategoriesList() {
    const container = $("adminCategoriesList");
    if (!container) return;
    container.innerHTML = "<p style='color:#a1a1aa;'>Carregando categorias...</p>";
    try {
        const res = await api("/api/categories");
        container.innerHTML = `<table class="admin-table"><thead><tr><th>Nome</th><th>Descrição</th><th>Ações</th></tr></thead><tbody>` +
            res.categories.map(c => `<tr><td><strong>${escapeHTML(c.nome)}</strong></td><td>${escapeHTML(c.descricao || "Sem descrição")}</td><td><button class="admin-btn outline" style="padding:6px 12px;font-size:12px;border-color:#ef4444;color:#ef4444;" data-admin-del-cat="${escapeHTML(c.nome)}">Remover</button></td></tr>`).join("") +
            `</tbody></table>`;
    } catch (err) {
        container.innerHTML = `<p style="color:#ef4444;">Erro: ${escapeHTML(err.message)}</p>`;
    }
}

async function loadAdminSettings() {
    const root = $("adminConfigRoot");
    if (!root) return;
    try {
        const [store, checkout] = await Promise.all([api("/api/store-info"), api("/api/admin/checkout-config").catch(() => ({}))]);
        root.innerHTML = `
            <h3>Configurações do Sistema e Loja</h3>
            <p style="color:#a1a1aa;margin-bottom:16px;">Para alterar dados comerciais, configure via painel de atendimento/configuração existente.</p>
            <div style="background:#0b0c0e;padding:16px;border-radius:10px;border:1px solid #262a32;">
                <p><strong>E-mail comercial:</strong> ${escapeHTML(store.loja.email || "Não informado")}</p>
                <p><strong>Razão Social:</strong> ${escapeHTML(store.loja.razao_social || "Não informada")}</p>
                <p><strong>CNPJ:</strong> ${escapeHTML(store.loja.cnpj || "Não informado")}</p>
                <p><strong>Checkout InfinitePay:</strong> ${checkout.ativo ? "Habilitado" : "Desabilitado"}</p>
            </div>
        `;
    } catch (err) {
        root.innerHTML = `<p style="color:#ef4444;">Erro ao carregar configurações: ${escapeHTML(err.message)}</p>`;
    }
}

document.addEventListener("click", async e => {
    const delProd = e.target.closest("[data-admin-del-prod]");
    if (delProd) {
        if (!confirm("Deseja realmente remover este produto da loja?")) return;
        try {
            await api(`/api/admin/products/${delProd.dataset.adminDelProd}`, { method: "DELETE" });
            toast("Produto removido.");
            loadAdminProductsList();
            loadAdminDashboard();
            loadProducts();
        } catch (err) { toast(err.message); }
        return;
    }
    const delCat = e.target.closest("[data-admin-del-cat]");
    if (delCat) {
        if (!confirm("Deseja realmente remover esta categoria?")) return;
        try {
            await api(`/api/admin/categories/${encodeURIComponent(delCat.dataset.adminDelCat)}`, { method: "DELETE" });
            toast("Categoria removida.");
            loadAdminCategoriesList();
            loadAdminCategoriesSelect();
        } catch (err) { toast(err.message); }
    }
});

function updateVisualSimulator() {
    const len = $("length")?.value || "100";
    const hei = $("height")?.value || "80";
    const dimW = $("dimWidth");
    const dimH = $("dimHeight");
    if (dimW) dimW.textContent = `Largura: ${len}cm`;
    if (dimH) dimH.textContent = `Altura: ${hei}cm`;

    const tone = $("woodTone")?.value || "Natural claro";
    const stop1 = document.querySelector("#woodGrad stop:first-child");
    const stop2 = document.querySelector("#woodGrad stop:last-child");
    if (stop1 && stop2) {
        if (tone === "Preto" || tone === "Escuro") {
            stop1.setAttribute("stop-color", "#3f3f46"); stop2.setAttribute("stop-color", "#18181b");
        } else if (tone === "Branco") {
            stop1.setAttribute("stop-color", "#f4f4f5"); stop2.setAttribute("stop-color", "#e4e4e7");
        } else if (tone === "Mel") {
            stop1.setAttribute("stop-color", "#d97706"); stop2.setAttribute("stop-color", "#b45309");
        } else {
            stop1.setAttribute("stop-color", "#c98f4a"); stop2.setAttribute("stop-color", "#8a5a24");
        }
    }
}

document.addEventListener("input", e => {
    if (["length", "width", "height", "woodTone", "finishColor", "ideaName", "ideaDescription"].includes(e.target.id)) {
        updateVisualSimulator();
    }
});

$("sendSimulatedIdea")?.addEventListener("click", async () => {
    const name = $("ideaName")?.value.trim() || "Móvel sob medida";
    const desc = $("ideaDescription")?.value.trim() || "Projeto simulado pelo cliente no site.";
    const summary = typeof updateIdea === "function" ? updateIdea() : `${name} - ${desc}`;
    if (!currentUser) { toast("Entre ou crie uma conta para salvar e enviar sua ideia."); openLoginModal(); return; }
    try {
        const result = await api("/api/ideas", {
            method: "POST",
            body: JSON.stringify({ nome: name, resumo: summary })
        });
        toast(`Ideia ${result.codigo} enviada para orçamento com sucesso!`);
        showPage("pedidos");
        trackOrder();
    } catch(err) { toast(err.message); }
});
