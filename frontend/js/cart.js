/**
 * Shopping Cart Controller: Items, Quantities, Coupons, Shipping Estimator, Totals
 */

(function () {
  "use strict";

  const { apiFetch, resolveImageUrl, formatCurrency, escapeHtml, showToast } = window.NovaAPI;
  const { initStorefrontShell, refreshCartBadge, renderErrorState } = window.NovaUI;

  let selectedShippingId = null;
  let shippingMethods = [];

  async function loadShippingMethods() {
    try {
      shippingMethods = await apiFetch("/api/shipping-methods");
      const select = document.getElementById("cart-shipping-select");
      if (select && shippingMethods.length) {
        select.innerHTML = shippingMethods
          .map(
            (m) =>
              `<option value="${m.id}">${escapeHtml(m.name)} (${escapeHtml(m.estimated_days || "")}) — ${formatCurrency(m.cost)}</option>`
          )
          .join("");
        if (!selectedShippingId) {
          selectedShippingId = shippingMethods[0].id;
        }
        select.value = String(selectedShippingId);
      }
    } catch {
      // Ignore if unavailable
    }
  }

  function renderCart(cart) {
    const emptyBox = document.getElementById("cart-empty-state");
    const contentGrid = document.getElementById("cart-content-grid");
    const itemsHost = document.getElementById("cart-items-list");

    if (!cart || !cart.items || !cart.items.length) {
      emptyBox?.classList.remove("hidden");
      contentGrid?.classList.add("hidden");
      return;
    }

    emptyBox?.classList.add("hidden");
    contentGrid?.classList.remove("hidden");

    itemsHost.innerHTML = cart.items
      .map(
        (item) => `
        <div class="p-5 flex flex-col sm:flex-row gap-4 sm:items-center justify-between border-b border-slate-100 last:border-b-0">
          <div class="flex items-center gap-4">
            <a href="product.html?slug=${encodeURIComponent(item.product_slug)}" class="w-20 h-20 rounded-xl overflow-hidden bg-slate-100 border border-slate-200 shrink-0">
              <img src="${escapeHtml(resolveImageUrl(item.image_url))}" alt="${escapeHtml(item.product_name)}" class="w-full h-full object-cover" />
            </a>
            <div>
              <a href="product.html?slug=${encodeURIComponent(item.product_slug)}" class="font-semibold text-slate-900 hover:text-indigo-600 text-sm sm:text-base">${escapeHtml(item.product_name)}</a>
              <div class="text-xs text-slate-500 mt-0.5 space-x-2">
                <span>SKU: ${escapeHtml(item.sku)}</span>
                ${item.variant_label ? `<span>&bull; ${escapeHtml(item.variant_label)}</span>` : ""}
              </div>
              <div class="text-sm font-bold text-slate-900 mt-1">${formatCurrency(item.unit_price)} each</div>
            </div>
          </div>

          <div class="flex items-center justify-between sm:justify-end gap-5">
            <div class="inline-flex items-center border border-slate-200 rounded-xl bg-slate-50">
              <button type="button" data-qty-dec="${item.id}" data-qty="${item.quantity}" class="px-3 py-1.5 text-slate-700 hover:text-slate-950 font-bold">&minus;</button>
              <span class="px-3 py-1.5 text-sm font-semibold text-slate-900">${item.quantity}</span>
              <button type="button" data-qty-inc="${item.id}" data-qty="${item.quantity}" data-max="${item.available_stock}" class="px-3 py-1.5 text-slate-700 hover:text-slate-950 font-bold">+</button>
            </div>
            <div class="text-right min-w-[80px]">
              <div class="font-bold text-slate-900">${formatCurrency(item.line_total)}</div>
              <button type="button" data-remove-item="${item.id}" class="text-xs font-medium text-rose-600 hover:underline mt-0.5">Remove</button>
            </div>
          </div>
        </div>`
      )
      .join("");

    document.getElementById("cart-subtotal").textContent = formatCurrency(cart.subtotal);
    document.getElementById("cart-discount").textContent = "-" + formatCurrency(cart.discount_amount);
    document.getElementById("cart-shipping").textContent = Number(cart.shipping_cost) === 0 ? "FREE" : formatCurrency(cart.shipping_cost);
    document.getElementById("cart-total").textContent = formatCurrency(cart.total_amount);

    const discountRow = document.getElementById("cart-discount-row");
    const activeCouponBox = document.getElementById("cart-active-coupon");
    const activeCouponText = document.getElementById("cart-active-coupon-code");

    if (cart.coupon_code && Number(cart.discount_amount) > 0) {
      discountRow?.classList.remove("hidden");
      activeCouponBox?.classList.remove("hidden");
      if (activeCouponText) activeCouponText.textContent = cart.coupon_code;
    } else {
      discountRow?.classList.add("hidden");
      activeCouponBox?.classList.add("hidden");
    }
  }

  async function refreshCart() {
    try {
      const qs = selectedShippingId ? `?shipping_method_id=${selectedShippingId}` : "";
      const cart = await apiFetch(`/api/cart${qs}`);
      document.getElementById("cart-error-state")?.classList.add("hidden");
      renderCart(cart);
      refreshCartBadge();
    } catch (err) {
      showToast(err.message, "error");
      const errorState = document.getElementById("cart-error-state");
      const itemsHost = document.getElementById("cart-items-list");
      if (errorState && !itemsHost?.children.length) {
        document.getElementById("cart-empty-state")?.classList.add("hidden");
        document.getElementById("cart-content-grid")?.classList.add("hidden");
        errorState.classList.remove("hidden");
        renderErrorState(errorState, {
          title: "Your cart couldn't be loaded.",
          message: err.message,
          onRetry: refreshCart,
        });
      }
    }
  }

  document.addEventListener("DOMContentLoaded", async () => {
    if (!initStorefrontShell("cart")) return;
    await loadShippingMethods();
    await refreshCart();

    document.getElementById("cart-items-list")?.addEventListener("click", async (e) => {
      const decBtn = e.target.closest("[data-qty-dec]");
      const incBtn = e.target.closest("[data-qty-inc]");
      const remBtn = e.target.closest("[data-remove-item]");

      try {
        if (decBtn) {
          const itemId = decBtn.getAttribute("data-qty-dec");
          const currentQty = Number(decBtn.getAttribute("data-qty"));
          if (currentQty <= 1) {
            await apiFetch(`/api/cart/items/${itemId}`, { method: "DELETE" });
          } else {
            await apiFetch(`/api/cart/items/${itemId}`, {
              method: "PUT",
              body: JSON.stringify({ quantity: currentQty - 1 }),
            });
          }
          await refreshCart();
        } else if (incBtn) {
          const itemId = incBtn.getAttribute("data-qty-inc");
          const currentQty = Number(incBtn.getAttribute("data-qty"));
          const maxQty = Number(incBtn.getAttribute("data-max"));
          if (currentQty >= maxQty) {
            showToast(`Maximum available stock (${maxQty}) reached.`, "warning");
            return;
          }
          await apiFetch(`/api/cart/items/${itemId}`, {
            method: "PUT",
            body: JSON.stringify({ quantity: currentQty + 1 }),
          });
          await refreshCart();
        } else if (remBtn) {
          const itemId = remBtn.getAttribute("data-remove-item");
          await apiFetch(`/api/cart/items/${itemId}`, { method: "DELETE" });
          showToast("Item removed from cart.", "info");
          await refreshCart();
        }
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    document.getElementById("cart-shipping-select")?.addEventListener("change", (e) => {
      selectedShippingId = Number(e.target.value);
      refreshCart();
    });

    document.getElementById("cart-coupon-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const code = document.getElementById("cart-coupon-input")?.value.trim();
      if (!code) return;
      try {
        const qs = selectedShippingId ? `?shipping_method_id=${selectedShippingId}` : "";
        const cart = await apiFetch(`/api/cart/coupon${qs}`, {
          method: "POST",
          body: JSON.stringify({ code }),
        });
        renderCart(cart);
        showToast(`Coupon ${cart.coupon_code} applied!`, "success");
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    document.getElementById("cart-remove-coupon-btn")?.addEventListener("click", async () => {
      try {
        const qs = selectedShippingId ? `?shipping_method_id=${selectedShippingId}` : "";
        const cart = await apiFetch(`/api/cart/coupon${qs}`, { method: "DELETE" });
        renderCart(cart);
        showToast("Coupon removed.", "info");
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    document.getElementById("cart-clear-btn")?.addEventListener("click", async () => {
      try {
        const cart = await apiFetch("/api/cart", { method: "DELETE" });
        renderCart(cart);
        refreshCartBadge();
        showToast("Shopping cart cleared.", "info");
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  });
})();
