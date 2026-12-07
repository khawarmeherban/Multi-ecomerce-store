/**
 * Wishlist Controller: Saved Items, Move to Cart, Remove
 */

(function () {
  "use strict";

  const { apiFetch, getToken, resolveImageUrl, formatCurrency, escapeHtml, showToast } = window.NovaAPI;
  const { initStorefrontShell, refreshCartBadge, refreshWishlistBadge, renderErrorState } = window.NovaUI;

  function renderWishlist(wl) {
    const emptyBox = document.getElementById("wl-empty-state");
    const grid = document.getElementById("wl-grid");
    const items = wl?.items || [];

    if (!items.length) {
      emptyBox?.classList.remove("hidden");
      grid.innerHTML = "";
      return;
    }

    emptyBox?.classList.add("hidden");
    grid.innerHTML = items
      .map(
        (item) => `
        <div class="bg-white rounded-2xl border border-slate-200 overflow-hidden shadow-sm flex flex-col">
          <a href="product.html?slug=${encodeURIComponent(item.product_slug)}" class="aspect-[4/3] bg-slate-100 overflow-hidden">
            <img src="${escapeHtml(resolveImageUrl(item.image_url))}" alt="${escapeHtml(item.product_name)}" class="w-full h-full object-cover hover:scale-105 transition duration-300" />
          </a>
          <div class="p-4 flex flex-col flex-1">
            <a href="product.html?slug=${encodeURIComponent(item.product_slug)}" class="font-semibold text-slate-900 hover:text-indigo-600 text-sm sm:text-base line-clamp-2">${escapeHtml(item.product_name)}</a>
            ${item.variant_label ? `<p class="text-xs text-slate-500 mt-1">${escapeHtml(item.variant_label)}</p>` : ""}
            <div class="mt-2 font-bold text-slate-900">${formatCurrency(item.effective_price)}</div>
            <div class="mt-auto pt-4 flex gap-2">
              <button type="button" data-move-cart="${item.id}" ${item.available_stock <= 0 ? "disabled" : ""} class="flex-1 py-2 px-3 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold transition disabled:bg-slate-200 disabled:text-slate-400">
                ${item.available_stock <= 0 ? "Out of Stock" : "Move to Cart"}
              </button>
              <button type="button" data-remove-wl="${item.id}" class="py-2 px-3 rounded-xl border border-slate-200 hover:bg-rose-50 hover:text-rose-600 text-slate-600 text-xs font-semibold transition">
                Remove
              </button>
            </div>
          </div>
        </div>`
      )
      .join("");
  }

  async function loadWishlist() {
    try {
      const wl = await apiFetch("/api/wishlist");
      document.getElementById("wl-error-state")?.classList.add("hidden");
      renderWishlist(wl);
      refreshWishlistBadge();
    } catch (err) {
      showToast(err.message, "error");
      const grid = document.getElementById("wl-grid");
      const errorState = document.getElementById("wl-error-state");
      if (errorState && !grid?.children.length) {
        document.getElementById("wl-empty-state")?.classList.add("hidden");
        errorState.classList.remove("hidden");
        renderErrorState(errorState, {
          title: "Your wishlist couldn't be loaded.",
          message: err.message,
          onRetry: loadWishlist,
        });
      }
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    if (!initStorefrontShell("wishlist")) return;
    if (!getToken()) {
      document.getElementById("wl-auth-prompt")?.classList.remove("hidden");
      return;
    }

    loadWishlist();

    document.getElementById("wl-grid")?.addEventListener("click", async (e) => {
      const moveBtn = e.target.closest("[data-move-cart]");
      const remBtn = e.target.closest("[data-remove-wl]");
      try {
        if (moveBtn) {
          const id = moveBtn.getAttribute("data-move-cart");
          await apiFetch(`/api/wishlist/items/${id}/move-to-cart`, { method: "POST" });
          showToast("Moved item to shopping cart.", "success");
          refreshCartBadge();
          await loadWishlist();
        } else if (remBtn) {
          const id = remBtn.getAttribute("data-remove-wl");
          const updated = await apiFetch(`/api/wishlist/items/${id}`, { method: "DELETE" });
          renderWishlist(updated);
          refreshWishlistBadge();
          showToast("Removed from wishlist.", "info");
        }
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  });
})();
