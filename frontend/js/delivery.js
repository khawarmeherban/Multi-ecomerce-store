/**
 * NovaMart Delivery Staff Portal Controller
 */
(function () {
  "use strict";

  const { apiFetch, getToken, clearAuthSession, formatCurrency, escapeHtml, showToast } = window.NovaAPI;

  document.addEventListener("DOMContentLoaded", async () => {
    if (!getToken()) {
      window.location.href = "../login.html";
      return;
    }
    // The profile check selects the correct portal; shipment/COD endpoints still apply permission checks.
    const user = await apiFetch("/api/auth/me");
    if (!["delivery_staff", "super_admin"].includes(user.role)) {
      showToast("Delivery staff access required.", "error");
      setTimeout(() => (window.location.href = "../index.html"), 700);
      return;
    }
    document.getElementById("del-agent-name").textContent = user.full_name;
    document.getElementById("del-logout-btn").addEventListener("click", () => {
      clearAuthSession();
      window.location.href = "../login.html";
    });

    const listHost = document.getElementById("del-shipments-list");
    const handoverHost = document.getElementById("del-handovers-list");
    let currentShipments = [];

    async function loadAll() {
      const [shipments, handovers] = await Promise.all([
        apiFetch("/api/delivery/shipments"),
        apiFetch("/api/cod/handovers"),
      ]);
      currentShipments = shipments;

      listHost.innerHTML = shipments.length
        ? shipments
            .map(
              (s) => `
              <div class="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-3">
                <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
                  <div>
                    <p class="font-extrabold text-slate-900">${escapeHtml(s.shipment_number)} <span class="text-xs font-normal text-slate-500">(${escapeHtml(s.seller_order_number || "")})</span></p>
                    <p class="text-xs text-slate-600 mt-0.5">${escapeHtml(s.customer_name || "")} &bull; ${escapeHtml(s.customer_phone || "")} &bull; ${escapeHtml(s.shipping_address || "")}, ${escapeHtml(s.shipping_city || "")}</p>
                  </div>
                  <div class="text-right">
                    <span class="px-2.5 py-1 rounded-full bg-indigo-100 text-indigo-700 text-xs font-semibold capitalize">${escapeHtml(s.status)}</span>
                    <p class="text-xs font-bold text-emerald-700 mt-1">COD: ${formatCurrency(s.cod_expected_amount)} (${escapeHtml(s.cod_status)})</p>
                  </div>
                </div>
                <div class="flex flex-wrap gap-2">
                  ${s.status === "assigned" ? `<button data-step="${s.id}:picked_up" class="px-3 py-1.5 rounded-lg bg-slate-900 text-white text-xs font-semibold">Record Pickup</button>` : ""}
                  ${s.status === "picked_up" ? `<button data-step="${s.id}:out_for_delivery" class="px-3 py-1.5 rounded-lg bg-indigo-600 text-white text-xs font-semibold">Out for Delivery</button>` : ""}
                  ${["picked_up", "in_transit", "out_for_delivery"].includes(s.status) ? `<button data-step="${s.id}:delivered" class="px-3 py-1.5 rounded-lg bg-emerald-600 text-white text-xs font-semibold">Confirm Delivered</button>` : ""}
                  ${["picked_up", "in_transit", "out_for_delivery"].includes(s.status) ? `<button data-step="${s.id}:failed" class="px-3 py-1.5 rounded-lg bg-rose-100 text-rose-700 text-xs font-semibold">Failed Delivery</button>` : ""}
                  ${s.cod_status === "pending" && ["out_for_delivery", "delivered"].includes(s.status) ? `<button data-collect="${s.id}:${s.cod_expected_amount}" class="px-3 py-1.5 rounded-lg bg-amber-500 text-slate-950 text-xs font-bold">Collect COD (${formatCurrency(s.cod_expected_amount)})</button>` : ""}
                </div>
              </div>`
            )
            .join("")
        : `<div class="bg-white rounded-2xl border border-slate-200 p-8 text-center text-slate-500 text-sm">No shipments assigned to you yet.</div>`;

      handoverHost.innerHTML = handovers.length
        ? handovers
            .map(
              (h) => `
              <div class="flex justify-between p-3 rounded-xl bg-slate-50">
                <span><strong>${escapeHtml(h.handover_number)}</strong> &bull; Handed Over: ${formatCurrency(h.handed_over_amount)} (Expected: ${formatCurrency(h.expected_amount)})</span>
                <span class="capitalize font-semibold ${h.status === "verified" ? "text-emerald-600" : "text-amber-600"}">${escapeHtml(h.status)}</span>
              </div>`
            )
            .join("")
        : `<p class="text-xs text-slate-500">No cash handovers submitted yet.</p>`;
    }

    listHost.addEventListener("click", async (e) => {
      const stepBtn = e.target.closest("[data-step]");
      const colBtn = e.target.closest("[data-collect]");
      try {
        if (stepBtn) {
          const [id, status] = stepBtn.dataset.step.split(":");
          await apiFetch(`/api/delivery/shipments/${id}/status`, {
            method: "PATCH",
            body: JSON.stringify({ status, failed_reason: status === "failed" ? "Recipient unavailable" : null }),
          });
          showToast(`Shipment marked ${status}.`, "success");
          await loadAll();
        } else if (colBtn) {
          const [id, amt] = colBtn.dataset.collect.split(":");
          await apiFetch(`/api/delivery/shipments/${id}/cod-collect`, {
            method: "POST",
            body: JSON.stringify({ collected_amount: Number(amt) }),
          });
          showToast("COD cash collection recorded.", "success");
          await loadAll();
        }
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    document.getElementById("del-handover-btn").addEventListener("click", async () => {
      const collected = currentShipments.filter((s) => s.cod_status === "collected");
      if (!collected.length) {
        showToast("No collected COD shipments pending handover.", "info");
        return;
      }
      showToast("Use the Finance handover API or collect COD first.", "info");
    });

    await loadAll();
  });
})();
