/* GA Marcenaria — madeira viva.
   1) Títulos "escritos" com massa por uma espátula.
   2) Furadeira furando uma placa pendurada, conforme a rolagem.
   Só efeito visual: não mexe em login, pedidos nem carrinho. */
(() => {
    const reduced = matchMedia('(prefers-reduced-motion: reduce)');
    const clamp = (v, a = 0, b = 1) => Math.min(b, Math.max(a, v));
    const ease = t => 1 - Math.pow(1 - t, 3);

    /* ---------- 1. TÍTULOS COM MASSA ---------- */
    // auto: escreve sozinho quando aparece. scroll: escreve conforme a rolagem.
    const groups = [
        ['auto', '.page-title, .ga-slide h1'],
        ['scroll', '#homePage .section-head h2, .ga-team h2, .banner h2, .dismantle h2, .footer-intro h2']
    ];
    const items = [];

    function setP(item, p) {
        if (item.last === p) return;
        item.last = p;
        item.box.style.setProperty('--p', p.toFixed(3));
        item.box.style.setProperty('--t', Math.min(clamp(p * 14), clamp((1 - p) * 14)).toFixed(2));
    }

    function wrap(el, mode) {
        if (el.dataset.putty) return;
        const text = document.createElement('span');
        text.className = 'putty-text';
        while (el.firstChild) text.appendChild(el.firstChild);
        const box = document.createElement('span');
        box.className = 'putty';
        const tool = document.createElement('i');
        tool.className = 'putty-tool';
        tool.setAttribute('aria-hidden', 'true');
        box.append(text, tool);
        el.appendChild(box);
        el.dataset.putty = mode;
        const item = { el, box, mode, shown: false, start: 0, last: null };
        items.push(item);
        setP(item, reduced.matches ? 1 : 0);
    }

    groups.forEach(([mode, selector]) => document.querySelectorAll(selector).forEach(el => wrap(el, mode)));

    /* ---------- 2. FURADEIRA ---------- */
    const band = document.getElementById('fxBand');
    let bandState = '';

    function drill(p) {
        // 0-.35 desce | .35-.8 fura | .8-1 sobe de novo
        let dy;
        if (p < .35) dy = -260 * (1 - ease(p / .35));
        else if (p < .8) dy = 30 * ((p - .35) / .45);
        else dy = 30 - 120 * ease((p - .8) / .2);
        const hole = clamp((p - .35) / .45);
        const on = p > .33 && p < .82;
        const key = `${dy.toFixed(1)}|${hole.toFixed(2)}|${on}`;
        if (key === bandState) return;
        bandState = key;
        band.style.setProperty('--dy', dy.toFixed(1));
        band.style.setProperty('--hole', hole.toFixed(2));
        band.classList.toggle('is-drilling', on && !reduced.matches);
    }
    if (band) drill(reduced.matches ? 1 : 0);
    // a placa só balança enquanto a faixa está na tela
    if (band && 'IntersectionObserver' in window) new IntersectionObserver(en => band.classList.toggle('is-live', en[0].isIntersecting), { rootMargin: '80px' }).observe(band);

    /* ---------- laço de animação ----------
       Só roda quando algo muda (rolagem, troca de página, animação em curso).
       Parado, não gasta bateria nem trava o celular. */
    let raf = 0;
    const kick = () => { if (!raf) raf = requestAnimationFrame(frame); };

    function frame(now) {
        raf = 0;
        const vh = innerHeight;
        let busy = false;
        for (const item of items) {
            if (item.mode === 'scroll' && item.done) continue;
            if (item.box.offsetWidth === 0) {          // escondido (outra página ou outro banner)
                if (item.shown) { item.shown = false; setP(item, reduced.matches ? 1 : 0); }
                continue;
            }
            if (reduced.matches) { setP(item, 1); item.done = true; continue; }
            if (item.mode === 'auto') {
                if (!item.shown) { item.shown = true; item.start = now + 250; }
                const p = ease(clamp((now - item.start) / 1300));
                setP(item, p);
                if (p < 1) busy = true;
            } else {
                // O título termina de aparecer logo que entra na tela e não apaga mais ao voltar.
                const top = item.el.getBoundingClientRect().top;
                const p = clamp((vh * .98 - top) / (vh * .24));
                setP(item, p);
                if (p >= 1) item.done = true;
            }
        }
        if (band) {
            const r = band.getBoundingClientRect();
            if (r.bottom > 0 && r.top < vh) {
                drill(reduced.matches ? 1 : clamp((vh * .9 - r.top) / (r.height + vh * .1)));
            }
        }
        if (busy) kick();
    }
    addEventListener('scroll', kick, { passive: true });
    addEventListener('resize', kick);
    addEventListener('hashchange', kick);
    addEventListener('load', kick);
    document.addEventListener('click', () => setTimeout(kick, 80));
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(kick);
    const mainEl = document.querySelector('main');
    if (mainEl) new MutationObserver(kick).observe(mainEl, { attributes: true, attributeFilter: ['class', 'hidden'], subtree: true });
    kick();
    /* ---------- 3. CATEGORIAS VINDAS DO CADASTRO ---------- */
    // Junta: categorias padrão + GET /api/categories (se existir) + categorias dos produtos cadastrados.
    // Categoria nova aparece no carrossel, na página Categorias, nos filtros da loja e no cadastro do ADM.
    (() => {
        const home = document.querySelector('#homePage #categorias .categories');
        if (!home) return;
        const pageGrid = document.querySelector('#categoriasPage .categories');
        const filters = document.getElementById('filters');
        const esc = s => String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
        const GENERIC = '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 7l9-4 9 4v10l-9 4-9-4zM3 7l9 4 9-4M12 11v10"/></svg>';
        const key = s => String(s).trim().toLocaleLowerCase('pt-BR');
        const defaults = new Map();
        home.querySelectorAll('[data-category]').forEach(b => defaults.set(b.dataset.category, {
            icon: b.querySelector('.cat-icon')?.innerHTML || GENERIC,
            desc: b.querySelector('small')?.textContent || ''
        }));
        let apiList = [], signature = '';

        async function loadApi() {
            if (location.protocol === 'file:' || typeof api !== 'function') return;
            try {
                const data = await api('/api/categories');
                const raw = Array.isArray(data) ? data : (data.categorias || data.categories || []);
                apiList = raw
                    .map(c => typeof c === 'string' ? { name: c } : { name: c.nome || c.name, desc: c.descricao || c.description || '' })
                    .filter(c => c.name);
            } catch (_) { /* Mantém as categorias locais e tenta novamente na próxima atualização. */ }
        }

        function collect() {
            const map = new Map();
            const add = (name, desc) => {
                name = String(name || '').trim();
                if (!name || map.has(key(name))) return;
                const base = [...defaults].find(([n]) => key(n) === key(name))?.[1];
                map.set(key(name), { name, icon: base?.icon || GENERIC, desc: desc || base?.desc || 'Ver modelos' });
            };
            defaults.forEach((_, n) => add(n));
            apiList.forEach(c => add(c.name, c.desc));
            (typeof products !== 'undefined' ? products : []).forEach(p => add(p.category));
            return [...map.values()];
        }

        const card = (c, clone) => `<button type="button" class="category${clone ? ' cat-clone' : ''}" data-category="${esc(c.name)}"${clone ? ' tabindex="-1" aria-hidden="true"' : ''}><div class="cat-icon">${c.icon}</div><strong>${esc(c.name)}</strong><small>${esc(c.desc)}</small></button>`;

        function renderHome(list) {
            const n = list.length > 1 ? 2 : 1;
            const lanes = Array.from({ length: n }, () => []);
            list.forEach((c, i) => lanes[i % n].push(c));
            home.innerHTML = lanes.map((l, i) => `<div class="cat-lane" data-lane="${i}"><div class="cat-lane-track">${l.map(c => card(c, false)).join('')}</div></div>`).join('');
            fit();
        }

        // Ajusta o tamanho dos cartões e duplica a faixa para o giro nunca ter emenda.
        function fit() {
            const w = home.clientWidth;
            if (!w) return;
            const gap = 12, visible = w < 520 ? 1.7 : 2.5;
            const cw = Math.min(320, Math.max(120, Math.round((Math.min(w, innerWidth) - gap * Math.floor(visible)) / visible)));
            home.style.setProperty('--cw', cw + 'px');
            const mark = el => { el.classList.add('cat-clone'); el.tabIndex = -1; el.setAttribute('aria-hidden', 'true'); return el; };
            home.querySelectorAll('.cat-lane').forEach((lane, li) => {
                const track = lane.querySelector('.cat-lane-track');
                track.querySelectorAll('.cat-clone').forEach(el => el.remove());
                const originals = [...track.children];
                if (!originals.length) return;
                const reps = Math.max(1, Math.ceil((w + cw) / (originals.length * (cw + gap))));
                for (let r = 1; r < reps; r++) originals.forEach(el => track.appendChild(mark(el.cloneNode(true))));
                [...track.children].forEach(el => track.appendChild(mark(el.cloneNode(true))));
                spin(track, (reps * originals.length * (cw + gap)) / 36, li);
            });
            syncSpin();
        }

        // O giro é feito por JavaScript: funciona mesmo com "reduzir animações" ligado no aparelho.
        let hovering = false, onScreen = true;
        function spin(track, seconds, index) {
            const ms = Math.max(8000, seconds * 1000);
            const before = track._spin ? (track._spin.currentTime || 0) % ms : 0;
            if (track._spin) track._spin.cancel();
            if (!track.animate) { track.classList.add('css-spin'); track.style.setProperty('--dur', seconds.toFixed(1) + 's'); return; }
            track._spin = track.animate(
                [{ transform: 'translate3d(0,0,0)' }, { transform: 'translate3d(-50%,0,0)' }],
                { duration: ms, iterations: Infinity, easing: 'linear', direction: index % 2 ? 'reverse' : 'normal' }
            );
            track._spin.currentTime = before;
        }
        function syncSpin() {
            const run = onScreen && !hovering && !document.hidden;
            home.querySelectorAll('.cat-lane-track').forEach(t => { if (t._spin) run ? t._spin.play() : t._spin.pause(); });
        }
        if (matchMedia('(hover: hover)').matches) {
            home.addEventListener('mouseenter', () => { hovering = true; syncSpin(); });
            home.addEventListener('mouseleave', () => { hovering = false; syncSpin(); });
        }
        home.addEventListener('focusin', e => { if (e.target.matches && e.target.matches(':focus-visible')) { hovering = true; syncSpin(); } });
        home.addEventListener('focusout', () => { hovering = false; syncSpin(); });
        document.addEventListener('visibilitychange', syncSpin);
        if ('IntersectionObserver' in window) new IntersectionObserver(en => { onScreen = en[0].isIntersecting; syncSpin(); }, { rootMargin: '120px' }).observe(home);

        function renderOthers(list) {
            if (pageGrid) pageGrid.innerHTML = list.map(c => card({ ...c, desc: 'Modelos e tamanhos' }, false)).join('');
            if (filters) {
                filters.innerHTML = ['Todos', ...list.map(c => c.name)]
                    .map(n => `<button type="button" data-filter="${esc(n)}">${esc(n)}</button>`).join('')
                    + '<button type="button" class="special" data-filter="Desmontáveis">Desmontáveis</button>';
                if (typeof renderProducts === 'function') renderProducts();
            }
            const dl = document.getElementById('gaCategorias');
            if (dl) dl.innerHTML = list.map(c => `<option value="${esc(c.name)}"></option>`).join('');
        }

        async function refresh() {
            await loadApi();
            const list = collect();
            const sig = list.map(c => c.name).join('|');
            if (sig === signature) return;
            signature = sig;
            renderHome(list);
            renderOthers(list);
        }
        window.gaRefreshCategorias = refresh;

        // No cadastro do ADM a categoria vira um campo com sugestões: escolhe uma existente ou digita uma nova.
        function adminField() {
            const select = document.querySelector('#adminProductForm select[name="categoria"]');
            if (!select) return;
            const input = document.createElement('input');
            input.name = 'categoria'; input.required = true; input.maxLength = 60; input.autocomplete = 'off';
            input.setAttribute('list', 'gaCategorias');
            input.placeholder = 'Escolha ou digite uma nova categoria';
            const list = document.createElement('datalist'); list.id = 'gaCategorias';
            const hint = document.createElement('small'); hint.className = 'muted';
            hint.textContent = 'Categoria nova aparece sozinha na loja e no carrossel.';
            select.replaceWith(input);
            input.after(list, hint);
            signature = '';
            refresh();
        }
        const main = document.querySelector('main');
        if (main) new MutationObserver(adminField).observe(main, { childList: true });

        // Sempre que o catálogo é recarregado (início, depois de salvar um produto), as categorias são atualizadas.
        if (typeof window.populateCalculatorProducts === 'function') {
            const original = window.populateCalculatorProducts;
            window.populateCalculatorProducts = function () { const r = original.apply(this, arguments); refresh(); return r; };
        }
        if ('ResizeObserver' in window) new ResizeObserver(() => fit()).observe(home);
        refresh();
    })();
})();
