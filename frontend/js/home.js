/**
 * Homepage Controller: Featured Categories, Trending, Best Sellers, New Arrivals, Newsletter
 */

(function () {
  "use strict";

  const { apiFetch, resolveImageUrl, escapeHtml, showToast } = window.NovaAPI;
  const { initStorefrontShell, renderProductCard, renderSkeletonCards, renderErrorState } = window.NovaUI;

  async function loadFeaturedCategories() {
    const grid = document.getElementById("home-categories-grid");
    if (!grid) return;
    try {
      const categories = await apiFetch("/api/categories");
      if (!categories.length) {
        grid.innerHTML = `<p class="col-span-full text-center text-slate-500 py-6">No categories available yet.</p>`;
        return;
      }
      grid.innerHTML = categories
        .slice(0, 6)
        .map(
          (cat) => `
          <a href="shop.html?category=${encodeURIComponent(cat.slug)}" class="group relative rounded-2xl overflow-hidden bg-slate-900 aspect-[4/3] shadow-sm hover:shadow-xl transition">
            <img src="${escapeHtml(resolveImageUrl(cat.image_url))}" alt="${escapeHtml(cat.name)}" loading="lazy" class="w-full h-full object-cover opacity-80 group-hover:scale-105 group-hover:opacity-70 transition duration-300" />
            <div class="absolute inset-0 bg-gradient-to-t from-slate-950/90 via-slate-950/30 to-transparent"></div>
            <div class="absolute bottom-0 inset-x-0 p-4 text-white">
              <h3 class="font-bold text-base sm:text-lg leading-tight">${escapeHtml(cat.name)}</h3>
              <p class="text-xs text-slate-300 mt-1">${cat.product_count} ${cat.product_count === 1 ? "Product" : "Products"}</p>
            </div>
          </a>`
        )
        .join("");
    } catch (err) {
      renderErrorState(grid, { message: err.message, onRetry: loadFeaturedCategories });
    }
  }

  async function loadProductSection(containerId, queryString) {
    const grid = document.getElementById(containerId);
    if (!grid) return;
    grid.innerHTML = renderSkeletonCards(4);
    try {
      const data = await apiFetch(`/api/products?${queryString}`);
      const items = data?.items || [];
      if (!items.length) {
        grid.innerHTML = `<p class="col-span-full text-center text-slate-500 py-8">No products found in this collection.</p>`;
        return;
      }
      grid.innerHTML = items.map(renderProductCard).join("");
    } catch (err) {
      renderErrorState(grid, { message: err.message, onRetry: () => loadProductSection(containerId, queryString) });
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    initStorefrontShell("home");
    loadFeaturedCategories();
    loadProductSection("home-trending-grid", "trending=true&page_size=4&sort=popular");
    loadProductSection("home-bestsellers-grid", "best_seller=true&page_size=4&sort=popular");
    loadProductSection("home-newarrivals-grid", "page_size=4&sort=newest");

    const nlForm = document.getElementById("home-newsletter-form");
    if (nlForm) {
      nlForm.addEventListener("submit", (e) => {
        e.preventDefault();
        const emailInput = document.getElementById("home-newsletter-email");
        if (!emailInput?.value.trim()) return;
        showToast("Newsletter sign-up isn't available yet. Please check back soon.", "info");
      });
    }
  });
})();
