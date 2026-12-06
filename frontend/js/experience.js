/* Interações decorativas independentes da lógica de pedidos e autenticação. */
(() => {
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
  const header = document.querySelector('header');
  const updateHeader = () => header?.classList.toggle('is-scrolled', window.scrollY > 24);
  window.addEventListener('scroll', updateHeader, { passive: true });
  updateHeader();
  if (reduced.matches) return;
  if ('IntersectionObserver' in window) {
    const observer = new IntersectionObserver(entries => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        entry.target.classList.add('is-visible');
        observer.unobserve(entry.target);
      }
    }, { threshold: 0.08 });
    const selector = '#homePage .section-head, #homePage .category, #homePage .dismantle, #homePage .product, #homePage .promo, #homePage .banner, .footer-intro';
    const register = () => document.querySelectorAll(selector).forEach((element, index) => {
      if (element.classList.contains('reveal-ready')) return;
      element.style.setProperty('--reveal-delay', `${(index % 4) * 45}ms`);
      element.classList.add('reveal-ready');
      observer.observe(element);
    });
    register();
    const products = document.querySelector('#homeProducts');
    if (products) new MutationObserver(register).observe(products, { childList: true, subtree: true });
  }
  const hero = document.querySelector('.hero-main');
  const stage = document.querySelector('.stage');
  if (hero && stage && matchMedia('(hover: hover) and (pointer: fine)').matches) {
    hero.addEventListener('pointermove', event => {
      const rect = hero.getBoundingClientRect();
      stage.style.setProperty('--mx', `${((event.clientX - rect.left) / rect.width - .5) * 12}px`);
      stage.style.setProperty('--my', `${((event.clientY - rect.top) / rect.height - .5) * 10}px`);
    });
    hero.addEventListener('pointerleave', () => {
      stage.style.setProperty('--mx', '0px');
      stage.style.setProperty('--my', '0px');
    });
  }
})();
