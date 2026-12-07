/**
 * Checkout Controller: Address Autofill, Shipping Selection, Coupon, COD & Future Payment, Atomic Order Submission
 */

(function () {
  "use strict";

  const { apiFetch, getToken, getCurrentUser, formatCurrency, escapeHtml, showToast } = window.NovaAPI;
  const { initStorefrontShell, refreshCartBadge } = window.NovaUI;
  const IDEMPOTENCY_KEY = "novamart_pending_checkout_key";

  let selectedShippingId = null;
  let selectedAddressId = null;
  let submittingOrder = false;

  function getCheckoutIdempotencyKey() {
    let key = sessionStorage.getItem(IDEMPOTENCY_KEY);
    if (!key) {
      key = window.crypto?.randomUUID
        ? window.crypto.randomUUID()
        : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}-${Math.random().toString(36).slice(2)}`;
      sessionStorage.setItem(IDEMPOTENCY_KEY, key);
    }
    return key;
  }

  function syncPlaceOrderButton() {
    const button = document.getElementById("co-place-order-btn");
    if (!button || submittingOrder) return;
    const connected = window.NovaAPI.getConnectionState() === "connected";
    button.disabled = !connected;
    button.textContent = connected ? "Place Order" : "Waiting for connection...";
    button.title = connected ? "" : "Checkout will be available when Nova Mart reconnects.";
  }

  function renderOrderSummary(cart) {
    const itemsHost = document.getElementById("co-summary-items");
    if (!cart || !cart.items || !cart.items.length) {
      window.location.href = "cart.html";
      return;
    }

    if (cart.seller_groups && cart.seller_groups.length > 0) {
      itemsHost.innerHTML = cart.seller_groups
        .map(
          (grp) => `
          <div class="rounded-xl border border-slate-100 bg-slate-50/60 p-3 space-y-2">
            <div class="flex items-center justify-between text-xs font-bold text-indigo-700 border-b border-slate-200/70 pb-1.5">
              <span>Store: ${escapeHtml(grp.store_name)}</span>
              <span>${formatCurrency(grp.subtotal)}</span>
            </div>
            ${grp.items
              .map(
                (item) => `
                <div class="flex items-center justify-between gap-3 text-sm">
                  <div class="min-w-0">
                    <p class="font-medium text-slate-900 truncate">${escapeHtml(item.product_name)}</p>
                    <p class="text-xs text-slate-500">Qty ${item.quantity}${item.variant_label ? " &bull; " + escapeHtml(item.variant_label) : ""}</p>
                  </div>
                  <span class="font-semibold text-slate-900 shrink-0">${formatCurrency(item.line_total)}</span>
                </div>`
              )
              .join("")}
          </div>`
        )
        .join("");
    } else {
      itemsHost.innerHTML = cart.items
        .map(
          (item) => `
          <div class="flex items-center justify-between gap-3 text-sm">
            <div class="min-w-0">
              <p class="font-medium text-slate-900 truncate">${escapeHtml(item.product_name)}</p>
              <p class="text-xs text-slate-500">Qty ${item.quantity}${item.variant_label ? " &bull; " + escapeHtml(item.variant_label) : ""}</p>
            </div>
            <span class="font-semibold text-slate-900 shrink-0">${formatCurrency(item.line_total)}</span>
          </div>`
        )
        .join("");
    }

    document.getElementById("co-subtotal").textContent = formatCurrency(cart.subtotal);
    document.getElementById("co-discount").textContent = "-" + formatCurrency(cart.discount_amount);
    document.getElementById("co-shipping").textContent = Number(cart.shipping_cost) === 0 ? "FREE" : formatCurrency(cart.shipping_cost);
    document.getElementById("co-total").textContent = formatCurrency(cart.total_amount);

    const discRow = document.getElementById("co-discount-row");
    if (cart.coupon_code && Number(cart.discount_amount) > 0) {
      discRow?.classList.remove("hidden");
      document.getElementById("co-coupon-label").textContent = cart.coupon_code;
    } else {
      discRow?.classList.add("hidden");
    }
  }

  async function refreshSummary() {
    const qs = selectedShippingId ? `?shipping_method_id=${selectedShippingId}` : "";
    const cart = await apiFetch(`/api/cart${qs}`);
    renderOrderSummary(cart);
    return cart;
  }

  function fillAddressFields(addr) {
    selectedAddressId = addr.id;
    document.getElementById("co-name").value = addr.full_name || "";
    document.getElementById("co-phone").value = addr.phone || "";
    document.getElementById("co-address").value = [addr.address_line1, addr.address_line2].filter(Boolean).join(", ");
    document.getElementById("co-city").value = addr.city || "";
    document.getElementById("co-postal").value = addr.postal_code || "";
    document.getElementById("co-country").value = addr.country || "United States";
  }

  document.addEventListener("DOMContentLoaded", async () => {
    if (!initStorefrontShell("checkout")) return;

    if (!getToken()) {
      window.location.href = "login.html?next=" + encodeURIComponent("checkout.html");
      return;
    }

    const user = getCurrentUser();
    if (user) {
      document.getElementById("co-name").value = user.full_name || "";
      document.getElementById("co-email").value = user.email || "";
      document.getElementById("co-phone").value = user.phone || "";
    }

    try {
      const [methods, addresses] = await Promise.all([
        apiFetch("/api/shipping-methods"),
        apiFetch("/api/addresses"),
      ]);

      const shipContainer = document.getElementById("co-shipping-methods");
      if (shipContainer && methods.length) {
        selectedShippingId = methods[0].id;
        shipContainer.innerHTML = methods
          .map(
            (m, idx) => `
            <label class="flex items-center justify-between gap-3 p-3.5 rounded-xl border cursor-pointer transition ${
              idx === 0 ? "border-indigo-600 bg-indigo-50/50" : "border-slate-200 bg-white hover:border-slate-300"
            }">
              <div class="flex items-center gap-3">
                <input type="radio" name="shipping_method" value="${m.id}" ${idx === 0 ? "checked" : ""} class="text-indigo-600" />
                <div>
                  <p class="text-sm font-semibold text-slate-900">${escapeHtml(m.name)}</p>
                  <p class="text-xs text-slate-500">${escapeHtml(m.estimated_days || "")} &bull; ${escapeHtml(m.description || "")}</p>
                </div>
              </div>
              <span class="text-sm font-bold text-slate-900">${formatCurrency(m.cost)}</span>
            </label>`
          )
          .join("");

        shipContainer.addEventListener("change", (e) => {
          selectedShippingId = Number(e.target.value);
          refreshSummary();
        });
      }

      const savedAddrSection = document.getElementById("co-saved-addresses");
      if (savedAddrSection && addresses.length) {
        savedAddrSection.classList.remove("hidden");
        const list = document.getElementById("co-saved-addresses-list");
        list.innerHTML = addresses
          .map(
            (a) => `
            <button type="button" data-addr-id="${a.id}" class="text-left p-3 rounded-xl border border-slate-200 hover:border-indigo-500 bg-white transition text-xs">
              <p class="font-bold text-slate-900">${escapeHtml(a.label || "Saved Address")} ${a.is_default ? '<span class="text-indigo-600">(Default)</span>' : ""}</p>
              <p class="text-slate-600 mt-0.5">${escapeHtml(a.address_line1)}, ${escapeHtml(a.city)} ${escapeHtml(a.postal_code)}</p>
            </button>`
          )
          .join("");

        const def = addresses.find((a) => a.is_default) || addresses[0];
        fillAddressFields(def);

        list.addEventListener("click", (e) => {
          const btn = e.target.closest("[data-addr-id]");
          if (!btn) return;
          const found = addresses.find((a) => a.id === Number(btn.getAttribute("data-addr-id")));
          if (found) fillAddressFields(found);
        });
      }

      await refreshSummary();
    } catch (err) {
      showToast(err.message, "error");
    }

    document.getElementById("co-coupon-btn")?.addEventListener("click", async () => {
      const code = document.getElementById("co-coupon-input")?.value.trim();
      if (!code) return;
      try {
        const qs = selectedShippingId ? `?shipping_method_id=${selectedShippingId}` : "";
        const cart = await apiFetch(`/api/cart/coupon${qs}`, {
          method: "POST",
          body: JSON.stringify({ code }),
        });
        renderOrderSummary(cart);
        showToast(`Coupon ${cart.coupon_code} applied!`, "success");
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    const checkoutForm = document.getElementById("checkout-form");
    checkoutForm?.addEventListener("invalid", () => {
      showToast("Please check the required fields.", "warning", { key: "checkout-validation" });
    }, true);
    window.NovaAPI.onConnectionChange(syncPlaceOrderButton);
    syncPlaceOrderButton();

    checkoutForm?.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (submittingOrder) return;
      if (window.NovaAPI.getConnectionState() !== "connected") {
        showToast("Checkout is temporarily unavailable while we reconnect.", "warning", { key: "checkout-unavailable" });
        window.NovaAPI.retryConnection();
        return;
      }

      const submitBtn = document.getElementById("co-place-order-btn");
      submittingOrder = true;
      submitBtn.disabled = true;
      submitBtn.textContent = "Placing Order...";
      const loadingToast = showToast("Submitting your order securely...", "loading", { key: "checkout-submitting" });

      try {
        const payload = {
          customer_name: document.getElementById("co-name").value.trim(),
          customer_email: document.getElementById("co-email").value.trim(),
          customer_phone: document.getElementById("co-phone").value.trim(),
          shipping_address: document.getElementById("co-address").value.trim(),
          shipping_city: document.getElementById("co-city").value.trim(),
          shipping_postal_code: document.getElementById("co-postal").value.trim(),
          shipping_country: document.getElementById("co-country").value.trim() || "United States",
          address_id: selectedAddressId,
          shipping_method_id: selectedShippingId,
          payment_method: document.querySelector('input[name="payment_method"]:checked')?.value || "cod",
          notes: document.getElementById("co-notes")?.value.trim() || null,
        };

        const order = await apiFetch("/api/orders", {
          method: "POST",
          headers: { "Idempotency-Key": getCheckoutIdempotencyKey() },
          body: JSON.stringify(payload),
        });
        loadingToast.dismiss();
        sessionStorage.removeItem(IDEMPOTENCY_KEY);
        refreshCartBadge();
        showToast("Your order has been placed successfully.", "success");
        window.location.href = `order-detail.html?id=${order.id}&placed=1`;
      } catch (err) {
        loadingToast.dismiss();
        if (err.code === "TIMEOUT") {
          showToast("We couldn't confirm your order yet. Please check your orders before trying again.", "warning");
        } else {
          showToast(err.message, "error");
        }
      } finally {
        submittingOrder = false;
        syncPlaceOrderButton();
      }
    });
  });
})();
