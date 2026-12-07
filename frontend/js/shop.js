/**
 * Shop / All Products Controller: Category filters, Price range, Search, Sort, Pagination
 */

(function () {
  "use strict";

  const { apiFetch, escapeHtml } = window.NovaAPI;
  const { initStorefrontShell, renderProductCard, renderSkeletonCards, renderErrorState } = window.NovaUI;

  const state = {
    category: "",
    search: "",
    min_price: "",
    max_price: "",
    sort: "newest",
    in_stock: false,
    featured: false,
    trending: false,
    best_seller: false,
    page: 1,
    page_size: 12,
  };

  function readParamsFromUrl() {
    const params = new URLSearchParams(window.location.search);
    state.category = params.get("category") || "";
    state.search = params.get("search") || "";
    state.min_price = params.get("min_price") || "";
    state.max_price = params.get("max_price") || "";
    state.sort = params.get("sort") || "newest";
    state.in_stock = params.get("in_stock") === "true";
    state.featured = params.get("featured") === "true";
    state.trending = params.get("trending") === "true";
    state.best_seller = params.get("best_seller") === "true";
    state.page = Math.max(1, Number(params.get("page") || 1));
  }

  function syncUrl() {
    const params = new URLSearchParams();
    if (state.category) params.set("category", state.category);
    if (state.search) params.set("search", state.search);
    if (state.min_price) params.set("min_price", state.min_price);
    if (state.max_price) params.set("max_price", state.max_price);
    if (state.sort && state.sort !== "newest") params.set("sort", state.sort);
    if (state.in_stock) params.set("in_stock", "true");
    if (state.featured) params.set("featured", "true");
    if (state.trending) params.set("trending", "true");
    if (state.best_seller) params.set("best_seller", "true");
    if (state.page > 1) params.set("page", String(state.page));
    const qs = params.toString();
    window.history.replaceState({}, "", qs ? `shop.html?${qs}` : "shop.html");
  }

  async function loadCategoryFilters() {
    const host = document.getElementById("shop-category-list");
    if (!host) return;
    try {
      const categories = await apiFetch("/api/categories");
      host.innerHTML =
        `<button type="button" data-cat-slug="" class="w-full text-left px-3 py-2 rounded-lg text-sm font-medium transition ${
          !state.category ? "bg-indigo-600 text-white" : "text-slate-700 hover:bg-slate-100"
        }">All Categories</button>` +
        categories
          .map((cat) => {
            const active = state.category === cat.slug;
            const subs = (cat.subcategories || [])
              .map((sub) => {
                const subActive = state.category === sub.slug;
                return `<button type="button" data-cat-slug="${escapeHtml(sub.slug)}" class="w-full text-left pl-6 pr-3 py-1.5 rounded-lg text-xs font-medium transition flex items-center justify-between ${
                  subActive ? "bg-indigo-50 text-indigo-700 font-semibold" : "text-slate-600 hover:bg-slate-100"
                }"><span>${escapeHtml(sub.name)}</span><span class="text-slate-400">${sub.product_count}</span></button>`;
              })
              .join("");

            return `
              <div class="space-y-1">
                <button type="button" data-cat-slug="${escapeHtml(cat.slug)}" class="w-full text-left px-3 py-2 rounded-lg text-sm font-medium transition flex items-center justify-between ${
                  active ? "bg-indigo-600 text-white" : "text-slate-800 hover:bg-slate-100"
                }">
                  <span>${escapeHtml(cat.name)}</span>
                  <span class="text-xs ${active ? "text-indigo-100" : "text-slate-400"}">${cat.product_count}</span>
                </button>
                ${subs}
              </div>`;
          })
          .join("");
    } catch (err) {
      renderErrorState(host, {
        title: "Categories are temporarily unavailable.",
        message: err.message,
        onRetry: loadCategoryFilters,
      });
    }
  }

  async function loadProducts() {
    const grid = document.getElementById("shop-products-grid");
    const countLabel = document.getElementById("shop-results-count");
    const paginationHost = document.getElementById("shop-pagination");
    if (!grid) return;

    grid.innerHTML = renderSkeletonCards(8);

    const qs = new URLSearchParams({
      page: String(state.page),
      page_size: String(state.page_size),
      sort: state.sort,
    });
    if (state.category) qs.set("category_slug", state.category);
    if (state.search) qs.set("search", state.search);
    if (state.min_price) qs.set("min_price", state.min_price);
    if (state.max_price) qs.set("max_price", state.max_price);
    if (state.in_stock) qs.set("in_stock", "true");
    if (state.featured) qs.set("featured", "true");
    if (state.trending) qs.set("trending", "true");
    if (state.best_seller) qs.set("best_seller", "true");

    try {
      const data = await apiFetch(`/api/products?${qs.toString()}`);
      const items = data.items || [];
      const meta = data.meta || { page: 1, total_items: 0, total_pages: 0 };

      if (countLabel) {
        countLabel.textContent = `Showing ${items.length} of ${meta.total_items} products`;
      }

      if (!items.length) {
        grid.innerHTML = `
          <div class="col-span-full bg-white rounded-2xl border border-slate-200 p-12 text-center">
            <div class="w-14 h-14 mx-auto rounded-full bg-slate-100 flex items-center justify-center text-slate-400 mb-4">
              <svg class="w-7 h-7" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8" d="M21 21l-4.35-4.35M17 11a6 6 0 11-12 0 6 6 0 0112 0z"/></svg>
            </div>
            <h3 class="text-lg font-bold text-slate-900">No matching products</h3>
            <p class="text-sm text-slate-500 mt-1 mb-5">Try adjusting your category, price range, or search keywords.</p>
            <button type="button" id="shop-empty-reset" class="px-5 py-2.5 rounded-xl bg-indigo-600 text-white text-sm font-semibold hover:bg-indigo-700 transition">Reset All Filters</button>
          </div>`;
        document.getElementById("shop-empty-reset")?.addEventListener("click", resetAllFilters);
      } else {
        grid.innerHTML = items.map(renderProductCard).join("");
      }

      renderPagination(paginationHost, meta);
    } catch (err) {
      if (paginationHost) paginationHost.innerHTML = "";
      renderErrorState(grid, { message: err.message, onRetry: loadProducts });
    }
  }

  function renderPagination(host, meta) {
    if (!host) return;
    if (!meta.total_pages || meta.total_pages <= 1) {
      host.innerHTML = "";
      return;
    }

    let buttons = `<button type="button" data-page="${meta.page - 1}" ${meta.page <= 1 ? "disabled" : ""} class="px-3.5 py-2 rounded-xl border border-slate-200 bg-white text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-40">Previous</button>`;
    for (let p = 1; p <= meta.total_pages; p++) {
      buttons += `<button type="button" data-page="${p}" class="px-3.5 py-2 rounded-xl text-sm font-semibold transition ${
        p === meta.page ? "bg-indigo-600 text-white shadow-sm" : "border border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
      }">${p}</button>`;
    }
    buttons += `<button type="button" data-page="${meta.page + 1}" ${meta.page >= meta.total_pages ? "disabled" : ""} class="px-3.5 py-2 rounded-xl border border-slate-200 bg-white text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-40">Next</button>`;
    host.innerHTML = buttons;
  }

  function syncInputsFromState() {
    const searchEl = document.getElementById("shop-search-input");
    const minEl = document.getElementById("shop-min-price");
    const maxEl = document.getElementById("shop-max-price");
    const sortEl = document.getElementById("shop-sort-select");
    const stockEl = document.getElementById("shop-instock-toggle");
    if (searchEl) searchEl.value = state.search;
    if (minEl) minEl.value = state.min_price;
    if (maxEl) maxEl.value = state.max_price;
    if (sortEl) sortEl.value = state.sort;
    if (stockEl) stockEl.checked = state.in_stock;
  }

  function resetAllFilters() {
    state.category = "";
    state.search = "";
    state.min_price = "";
    state.max_price = "";
    state.sort = "newest";
    state.in_stock = false;
    state.featured = false;
    state.trending = false;
    state.best_seller = false;
    state.page = 1;
    syncInputsFromState();
    syncUrl();
    loadCategoryFilters();
    loadProducts();
  }

  document.addEventListener("DOMContentLoaded", () => {
    initStorefrontShell("shop");
    readParamsFromUrl();
    syncInputsFromState();
    loadCategoryFilters();
    loadProducts();

    document.getElementById("shop-category-list")?.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-cat-slug]");
      if (!btn) return;
      state.category = btn.getAttribute("data-cat-slug") || "";
      state.page = 1;
      syncUrl();
      loadCategoryFilters();
      loadProducts();
    });

    document.getElementById("shop-filter-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      state.search = document.getElementById("shop-search-input")?.value.trim() || "";
      state.min_price = document.getElementById("shop-min-price")?.value.trim() || "";
      state.max_price = document.getElementById("shop-max-price")?.value.trim() || "";
      state.in_stock = Boolean(document.getElementById("shop-instock-toggle")?.checked);
      state.page = 1;
      syncUrl();
      loadProducts();
    });

    document.getElementById("shop-sort-select")?.addEventListener("change", (e) => {
      state.sort = e.target.value;
      state.page = 1;
      syncUrl();
      loadProducts();
    });

    document.getElementById("shop-reset-btn")?.addEventListener("click", resetAllFilters);

    document.getElementById("shop-pagination")?.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-page]");
      if (!btn || btn.disabled) return;
      state.page = Number(btn.getAttribute("data-page"));
      syncUrl();
      loadProducts();
      window.scrollTo({ top: 0, behavior: "smooth" });
    });
  });
})();
