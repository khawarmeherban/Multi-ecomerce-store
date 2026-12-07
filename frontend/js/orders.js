/**
 * My Orders & Order Details / Tracking Controller
 */

(function () {
  "use strict";

  const { apiFetch, getToken, formatCurrency, escapeHtml, showToast } = window.NovaAPI;
  const { initStorefrontShell, renderErrorState } = window.NovaUI;

  const STATUS_BADGE = {
    pending: "bg-amber-100 text-amber-800",
    confirmed: "bg-sky-100 text-sky-800",
    processing: "bg-indigo-100 text-indigo-800",
    shipped: "bg-purple-100 text-purple-800",
    delivered: "bg-emerald-100 text-emerald-800",
    cancelled: "bg-rose-100 text-rose-800",
  };

  function statusBadge(status) {
    const cls = STATUS_BADGE[status] || "bg-slate-100 text-slate-700";
    return `<span class="px-2.5 py-1 rounded-full text-xs font-semibold capitalize ${cls}">${escapeHtml(status)}</span>`;
  }

  async function loadMyOrders(page = 1) {
    const listHost = document.getElementById("orders-list");
    if (!listHost) return;

    if (!getToken()) {
      window.location.href = "login.html?next=orders.html";
      return;
    }

    try {
      const data = await apiFetch(`/api/orders?page=${page}&page_size=10`);
      const items = data.items || [];
      if (!items.length) {
        listHost.innerHTML = `
          <div class="bg-white rounded-3xl border border-slate-200 p-12 text-center">
            <h2 class="text-xl font-bold text-slate-900">No orders placed yet</h2>
            <p class="text-sm text-slate-500 mt-1 mb-6">When you place an order, you can track its delivery status right here.</p>
            <a href="shop.html" class="inline-flex px-6 py-3 rounded-xl bg-indigo-600 text-white font-semibold text-sm hover:bg-indigo-700 transition">Start Shopping</a>
          </div>`;
        return;
      }

      listHost.innerHTML = items
        .map(
          (o) => `
          <div class="bg-white rounded-2xl border border-slate-200 p-5 sm:p-6 shadow-sm flex flex-col sm:flex-row sm:items-center justify-between gap-4">
            <div class="space-y-1">
              <div class="flex flex-wrap items-center gap-2.5">
                <span class="font-bold text-slate-900">${escapeHtml(o.order_number)}</span>
                ${statusBadge(o.status)}
                <span class="text-xs text-slate-400">${new Date(o.created_at).toLocaleDateString()}</span>
              </div>
              <p class="text-xs text-slate-500">${o.items.length} item(s) &bull; Payment: ${escapeHtml(o.payment_method.toUpperCase())} (${escapeHtml(o.payment_status)})</p>
              ${o.tracking_number ? `<p class="text-xs font-medium text-indigo-600">Tracking #: ${escapeHtml(o.tracking_number)}</p>` : ""}
            </div>

            <div class="flex items-center justify-between sm:justify-end gap-4">
              <div class="text-right">
                <p class="text-xs text-slate-500">Order Total</p>
                <p class="text-lg font-extrabold text-slate-900">${formatCurrency(o.total_amount)}</p>
              </div>
              <a href="order-detail.html?id=${o.id}" class="px-4 py-2.5 rounded-xl bg-slate-900 hover:bg-indigo-600 text-white text-xs font-semibold transition">
                View &amp; Track
              </a>
            </div>
          </div>`
        )
        .join("");
    } catch (err) {
      renderErrorState(listHost, {
        title: "Your orders couldn't be loaded.",
        message: err.message,
        onRetry: () => loadMyOrders(page),
      });
    }
  }

  function renderTrackingStepper(currentStatus) {
    const steps = ["pending", "confirmed", "processing", "shipped", "delivered"];
    if (currentStatus === "cancelled") {
      return `<div class="rounded-xl bg-rose-50 border border-rose-200 text-rose-700 px-4 py-3 text-sm font-semibold">This order has been cancelled and inventory was restored.</div>`;
    }
    const activeIdx = Math.max(0, steps.indexOf(currentStatus));
    return `
      <div class="grid grid-cols-5 gap-2">
        ${steps
          .map((step, idx) => {
            const done = idx <= activeIdx;
            return `
              <div class="text-center">
                <div class="h-2 rounded-full mb-2 ${done ? "bg-indigo-600" : "bg-slate-200"}"></div>
                <span class="text-xs font-semibold capitalize ${done ? "text-indigo-700" : "text-slate-400"}">${step}</span>
              </div>`;
          })
          .join("")}
      </div>`;
  }

  async function loadOrderDetail() {
    const detailRoot = document.getElementById("order-detail-root");
    if (!detailRoot) return;

    if (!getToken()) {
      window.location.href = "login.html?next=" + encodeURIComponent(window.location.href);
      return;
    }

    const params = new URLSearchParams(window.location.search);
    const orderId = params.get("id");
    if (!orderId) {
      window.location.href = "orders.html";
      return;
    }

    if (params.get("placed") === "1") {
      document.getElementById("od-placed-banner")?.classList.remove("hidden");
    }

    try {
      const order = await apiFetch(`/api/orders/${orderId}`);
      document.getElementById("od-number").textContent = order.order_number;
      document.getElementById("od-date").textContent = "Placed on " + new Date(order.created_at).toLocaleString();
      document.getElementById("od-status-badge").innerHTML = statusBadge(order.status);
      document.getElementById("od-stepper").innerHTML = renderTrackingStepper(order.status);
      document.getElementById("od-tracking").textContent = order.tracking_number || "Assigned once shipped";

      document.getElementById("od-shipping-block").innerHTML = `
        <p class="font-semibold text-slate-900">${escapeHtml(order.customer_name)}</p>
        <p>${escapeHtml(order.customer_phone)} &bull; ${escapeHtml(order.customer_email)}</p>
        <p>${escapeHtml(order.shipping_address)}</p>
        <p>${escapeHtml(order.shipping_city)}, ${escapeHtml(order.shipping_postal_code)}, ${escapeHtml(order.shipping_country)}</p>
      `;

      document.getElementById("od-payment-block").innerHTML = `
        <p>Method: <strong class="uppercase text-slate-900">${escapeHtml(order.payment_method)}</strong></p>
        <p>Payment Status: <strong class="capitalize text-slate-900">${escapeHtml(order.payment_status)}</strong></p>
      `;

      if (order.seller_orders && order.seller_orders.length) {
        document.getElementById("od-items-list").innerHTML = order.seller_orders
          .map(
            (so) => `
            <div class="rounded-xl border border-slate-200 p-4 mb-3 space-y-2.5 bg-slate-50/40">
              <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200/70 pb-2">
                <div>
                  <span class="font-bold text-slate-900 text-sm">${escapeHtml(so.seller_order_number)}</span>
                  <span class="ml-2 px-2 py-0.5 rounded-full bg-indigo-100 text-indigo-700 text-[11px] font-semibold uppercase">${escapeHtml(so.delivery_mode)} delivery</span>
                </div>
                <div class="text-xs flex items-center gap-2">
                  <span class="font-semibold capitalize text-slate-700">Status: ${escapeHtml(so.status)}</span>
                  <span class="font-bold text-emerald-700">COD: ${formatCurrency(so.cod_amount)}</span>
                </div>
              </div>
              ${(so.shipments || [])
                .map(
                  (shp) =>
                    `<p class="text-xs text-slate-600">Shipment <strong>${escapeHtml(shp.shipment_number)}</strong> &bull; Tracking: <strong>${escapeHtml(shp.tracking_number || "Pending")}</strong> &bull; Status: <span class="capitalize font-semibold">${escapeHtml(shp.status)}</span></p>`
                )
                .join("")}
              <div class="divide-y divide-slate-100">
                ${(so.items || [])
                  .map(
                    (item) => `
                    <div class="flex items-center justify-between gap-4 py-2 text-sm">
                      <div>
                        <p class="font-semibold text-slate-900">${escapeHtml(item.product_name)}</p>
                        <p class="text-xs text-slate-500">SKU: ${escapeHtml(item.product_sku)}${item.variant_label ? " &bull; " + escapeHtml(item.variant_label) : ""} &bull; Qty ${item.quantity} &times; ${formatCurrency(item.unit_price)}</p>
                      </div>
                      <span class="font-bold text-slate-900">${formatCurrency(item.line_total)}</span>
                    </div>`
                  )
                  .join("")}
              </div>
              ${so.status === "delivered" ? `<button type="button" data-return-so="${so.id}" class="px-3 py-1.5 rounded-lg border border-slate-300 text-xs font-semibold text-slate-700 hover:bg-slate-100">Request Return</button>` : ""}
            </div>`
          )
          .join("");

        document.getElementById("od-items-list").addEventListener("click", async (e) => {
          const btn = e.target.closest("[data-return-so]");
          if (!btn) return;
          const reason = window.prompt("Please describe the reason for returning this sub-order:");
          if (!reason) return;
          try {
            await apiFetch("/api/returns", {
              method: "POST",
              body: JSON.stringify({ seller_order_id: Number(btn.dataset.returnSo), reason }),
            });
            showToast("Return request submitted to Support.", "success");
          } catch (err) {
            showToast(err.message, "error");
          }
        });
      } else {
        document.getElementById("od-items-list").innerHTML = order.items
          .map(
            (item) => `
            <div class="flex items-center justify-between gap-4 py-3 border-b border-slate-100 last:border-b-0 text-sm">
              <div>
                <p class="font-semibold text-slate-900">${escapeHtml(item.product_name)}</p>
                <p class="text-xs text-slate-500">SKU: ${escapeHtml(item.product_sku)}${item.variant_label ? " &bull; " + escapeHtml(item.variant_label) : ""} &bull; Qty ${item.quantity} &times; ${formatCurrency(item.unit_price)}</p>
              </div>
              <span class="font-bold text-slate-900">${formatCurrency(item.line_total)}</span>
            </div>`
          )
          .join("");
      }

      document.getElementById("od-subtotal").textContent = formatCurrency(order.subtotal);
      document.getElementById("od-discount").textContent = "-" + formatCurrency(order.discount_amount);
      document.getElementById("od-shipping").textContent = Number(order.shipping_cost) === 0 ? "FREE" : formatCurrency(order.shipping_cost);
      document.getElementById("od-total").textContent = formatCurrency(order.total_amount);

      const cancelBtn = document.getElementById("od-cancel-btn");
      if (cancelBtn && ["pending", "confirmed"].includes(order.status)) {
        cancelBtn.classList.remove("hidden");
        cancelBtn.onclick = async () => {
          if (!confirm("Are you sure you want to cancel this order?")) return;
          try {
            await apiFetch(`/api/orders/${order.id}/cancel`, { method: "POST" });
            showToast("Order cancelled.", "info");
            loadOrderDetail();
          } catch (err) {
            showToast(err.message, "error");
          }
        };
      } else if (cancelBtn) {
        cancelBtn.classList.add("hidden");
      }

      detailRoot.classList.remove("hidden");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    if (!initStorefrontShell("orders")) return;
    loadMyOrders();
    loadOrderDetail();
  });
})();
