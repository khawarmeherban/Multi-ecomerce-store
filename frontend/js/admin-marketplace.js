/**
 * NovaMart Admin Marketplace Controller: Sellers, Product Approvals, Hybrid Delivery, COD & Finance
 * Upgraded with skeleton loaders, KPI count-up, button loading spinners, row update highlights, and confirm dialogs.
 */
(function () {
  "use strict";

  const { apiFetch, formatCurrency, escapeHtml, showToast } = window.NovaAPI;
  const {
    animateCountUp,
    setButtonLoading,
    flashRow,
    renderTableSkeleton,
    renderErrorState,
    confirmDialog,
  } = window.NovaMotion;

  async function initSellersPage() {
    if (!document.getElementById("admin-sellers-root")) return;
    if (!(await window.NovaAdminShell.initAdminShell("sellers"))) return;

    const filterEl = document.getElementById("adm-seller-filter");
    const tbody = document.getElementById("adm-sellers-tbody");
    const prodBody = document.getElementById("adm-pending-products-tbody");

    async function loadSellers(highlightSellerId = null) {
      renderTableSkeleton(tbody, 5, 4);
      try {
        const qs = filterEl.value ? `?status=${encodeURIComponent(filterEl.value)}` : "";
        const sellers = await apiFetch(`/api/admin/sellers${qs}`);
        tbody.innerHTML = sellers.length
          ? sellers
              .map(
                (s) => `
                <tr data-seller-row="${s.id}" class="nm-fade-swap">
                  <td class="px-5 py-3.5">
                    <p class="font-semibold text-slate-900">${escapeHtml(s.business_name)}</p>
                    <p class="text-xs text-slate-500">Store: ${escapeHtml(s.store?.name || "—")}</p>
                  </td>
                  <td class="px-5 py-3.5 text-xs text-slate-600">${escapeHtml(s.business_email)}<br>${escapeHtml(s.business_phone)}</td>
                  <td class="px-5 py-3.5 capitalize text-xs font-medium">${escapeHtml(s.delivery_mode_preference)}</td>
                  <td class="px-5 py-3.5"><span class="px-2.5 py-0.5 rounded-full text-xs font-semibold capitalize ${s.status === "approved" ? "bg-emerald-100 text-emerald-700" : s.status === "suspended" || s.status === "rejected" ? "bg-rose-100 text-rose-700" : "bg-amber-100 text-amber-800"}">${escapeHtml(s.status)}</span></td>
                  <td class="px-5 py-3.5 text-right space-x-1.5">
                    ${s.status !== "approved" ? `<button type="button" data-approve-seller="${s.id}" class="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold shadow-sm">Approve</button>` : ""}
                    ${s.status === "pending" || s.status === "under_review" ? `<button type="button" data-reject-seller="${s.id}" class="px-3 py-1.5 rounded-lg bg-rose-100 hover:bg-rose-200 text-rose-700 text-xs font-semibold">Reject</button>` : ""}
                    ${s.status === "approved" ? `<button type="button" data-suspend-seller="${s.id}" class="px-3 py-1.5 rounded-lg bg-amber-100 hover:bg-amber-200 text-amber-800 text-xs font-semibold">Suspend</button>` : ""}
                  </td>
                </tr>`
              )
              .join("")
          : `<tr><td colspan="5" class="px-5 py-8 text-center text-slate-500">No sellers found for this filter.</td></tr>`;

        if (highlightSellerId) {
          flashRow(tbody.querySelector(`[data-seller-row="${highlightSellerId}"]`));
        }
      } catch (err) {
        tbody.innerHTML = `<tr><td colspan="5" class="p-4"><div id="adm-sellers-err"></div></td></tr>`;
        renderErrorState(document.getElementById("adm-sellers-err"), { title: "Unable to load sellers", message: err.message, onRetry: () => loadSellers() });
      }
    }

    async function loadPendingProducts() {
      renderTableSkeleton(prodBody, 5, 3);
      try {
        const data = await apiFetch("/api/admin/products?page_size=50");
        const pending = (data.items || []).filter((p) => p.approval_status === "pending");
        prodBody.innerHTML = pending.length
          ? pending
              .map(
                (p) => `
                <tr class="nm-fade-swap">
                  <td class="px-5 py-3.5 font-medium">${escapeHtml(p.name)} <span class="text-xs text-slate-400">(${escapeHtml(p.sku)})</span></td>
                  <td class="px-5 py-3.5 text-xs text-slate-600">${escapeHtml(p.store_name || "—")}</td>
                  <td class="px-5 py-3.5 font-semibold">${formatCurrency(p.effective_price)}</td>
                  <td class="px-5 py-3.5"><span class="px-2 py-0.5 rounded-full bg-amber-100 text-amber-800 text-xs font-semibold">Pending</span></td>
                  <td class="px-5 py-3.5 text-right space-x-1.5">
                    <button type="button" data-approve-prod="${p.id}" class="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold shadow-sm">Approve</button>
                    <button type="button" data-reject-prod="${p.id}" class="px-3 py-1.5 rounded-lg bg-rose-100 hover:bg-rose-200 text-rose-700 text-xs font-semibold">Reject</button>
                  </td>
                </tr>`
              )
              .join("")
          : `<tr><td colspan="5" class="px-5 py-8 text-center text-slate-500">All submitted products have been reviewed.</td></tr>`;
      } catch (err) {
        showToast(err.message, "error");
      }
    }

    tbody.addEventListener("click", async (e) => {
      const appBtn = e.target.closest("[data-approve-seller]");
      const rejBtn = e.target.closest("[data-reject-seller]");
      const susBtn = e.target.closest("[data-suspend-seller]");
      const btn = appBtn || rejBtn || susBtn;
      if (!btn) return;

      try {
        if (appBtn) {
          const sid = appBtn.dataset.approveSeller;
          setButtonLoading(appBtn, true, "Approving...");
          await apiFetch(`/api/admin/sellers/${sid}/approve`, { method: "POST", body: JSON.stringify({}) });
          showToast("Seller approved and store activated.", "success");
          await loadSellers(sid);
        } else if (rejBtn) {
          const ok = await confirmDialog({
            title: "Reject Seller Application?",
            message: "This seller will be notified and will not be able to list products or accept orders.",
            confirmText: "Reject Seller",
            variant: "danger",
          });
          if (!ok) return;
          const sid = rejBtn.dataset.rejectSeller;
          setButtonLoading(rejBtn, true, "Rejecting...");
          await apiFetch(`/api/admin/sellers/${sid}/reject`, { method: "POST", body: JSON.stringify({ reason: "Verification requirements not met." }) });
          showToast("Seller application rejected.", "info");
          await loadSellers(sid);
        } else if (susBtn) {
          const ok = await confirmDialog({
            title: "Suspend Seller Account?",
            message: "Suspending this seller immediately hides their store and products from the marketplace.",
            confirmText: "Suspend Seller",
            variant: "danger",
          });
          if (!ok) return;
          const sid = susBtn.dataset.suspendSeller;
          setButtonLoading(susBtn, true, "Suspending...");
          await apiFetch(`/api/admin/sellers/${sid}/suspend`, { method: "POST", body: JSON.stringify({ reason: "Suspended by platform admin." }) });
          showToast("Seller suspended.", "warning");
          await loadSellers(sid);
        }
      } catch (err) {
        setButtonLoading(btn, false);
        showToast(err.message, "error");
      }
    });

    prodBody.addEventListener("click", async (e) => {
      const appBtn = e.target.closest("[data-approve-prod]");
      const rejBtn = e.target.closest("[data-reject-prod]");
      const btn = appBtn || rejBtn;
      if (!btn) return;
      try {
        if (appBtn) {
          setButtonLoading(appBtn, true, "Approving...");
          await apiFetch(`/api/admin/products/${appBtn.dataset.approveProd}/approve`, { method: "POST" });
          showToast("Product approved and published.", "success");
          await loadPendingProducts();
        } else if (rejBtn) {
          const ok = await confirmDialog({
            title: "Reject Product Listing?",
            message: "The seller will be notified that this product did not meet catalog guidelines.",
            confirmText: "Reject Product",
            variant: "danger",
          });
          if (!ok) return;
          setButtonLoading(rejBtn, true, "Rejecting...");
          await apiFetch(`/api/admin/products/${rejBtn.dataset.rejectProd}/reject`, { method: "POST", body: JSON.stringify({ reason: "Catalog guidelines not met." }) });
          showToast("Product rejected.", "info");
          await loadPendingProducts();
        }
      } catch (err) {
        setButtonLoading(btn, false);
        showToast(err.message, "error");
      }
    });

    filterEl.addEventListener("change", () => loadSellers());
    await Promise.all([loadSellers(), loadPendingProducts()]);
  }

  async function initDeliveryPage() {
    if (!document.getElementById("admin-delivery-root")) return;
    if (!(await window.NovaAdminShell.initAdminShell("delivery"))) return;

    const tbody = document.getElementById("adm-shipments-tbody");
    let partners = [];
    let agents = [];

    async function loadData(highlightShipmentId = null) {
      renderTableSkeleton(tbody, 6, 4);
      try {
        const [pList, aList, shipments] = await Promise.all([
          apiFetch("/api/admin/delivery/partners"),
          apiFetch("/api/admin/delivery/agents"),
          apiFetch("/api/admin/shipments"),
        ]);
        partners = pList;
        agents = aList;
        tbody.innerHTML = shipments.length
          ? shipments
              .map(
                (s) => `
                <tr data-shipment-row="${s.id}" class="nm-fade-swap">
                  <td class="px-5 py-3.5">
                    <p class="font-semibold text-slate-900">${escapeHtml(s.shipment_number)}</p>
                    <p class="text-xs text-slate-500">${escapeHtml(s.seller_order_number || "")}</p>
                  </td>
                  <td class="px-5 py-3.5"><span class="px-2.5 py-0.5 rounded-full text-xs font-semibold ${s.delivery_mode === "platform" ? "bg-indigo-100 text-indigo-700" : "bg-slate-100 text-slate-700"}">${escapeHtml(s.delivery_mode)}</span></td>
                  <td class="px-5 py-3.5 text-xs">${escapeHtml(s.customer_name || "")}<br><span class="text-slate-500">${escapeHtml(s.shipping_city || "")}</span></td>
                  <td class="px-5 py-3.5 font-semibold">${formatCurrency(s.cod_expected_amount)}</td>
                  <td class="px-5 py-3.5 capitalize text-xs font-semibold">${escapeHtml(s.status)}</td>
                  <td class="px-5 py-3.5 text-right">
                    ${
                      s.delivery_mode === "platform" && agents.length
                        ? `<div class="inline-flex items-center gap-1.5">
                            <select data-agent-select="${s.id}" class="px-2.5 py-1.5 rounded-lg border border-slate-200 text-xs bg-white">
                              ${agents.map((a) => `<option value="${a.id}" ${a.id === s.delivery_agent_id ? "selected" : ""}>${escapeHtml(a.full_name)}</option>`).join("")}
                            </select>
                            <button type="button" data-assign-shipment="${s.id}" class="px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold shadow-sm">Assign</button>
                          </div>`
                        : `<span class="text-xs text-slate-500">${escapeHtml(s.courier_name || s.delivery_agent_name || "Seller Managed")}</span>`
                    }
                  </td>
                </tr>`
              )
              .join("")
          : `<tr><td colspan="6" class="px-5 py-8 text-center text-slate-500">No shipments created yet.</td></tr>`;

        if (highlightShipmentId) {
          flashRow(tbody.querySelector(`[data-shipment-row="${highlightShipmentId}"]`));
        }
      } catch (err) {
        tbody.innerHTML = `<tr><td colspan="6" class="p-4"><div id="adm-del-err"></div></td></tr>`;
        renderErrorState(document.getElementById("adm-del-err"), { title: "Unable to load shipments", message: err.message, onRetry: () => loadData() });
      }
    }

    document.getElementById("adm-partner-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const submitBtn = e.target.querySelector('button[type="submit"]');
      setButtonLoading(submitBtn, true, "Adding...");
      try {
        await apiFetch("/api/admin/delivery/partners", {
          method: "POST",
          body: JSON.stringify({
            name: document.getElementById("dp-name").value.trim(),
            code: document.getElementById("dp-code").value.trim(),
            contact_phone: document.getElementById("dp-phone").value.trim() || null,
          }),
        });
        showToast("Delivery partner added.", "success");
        e.target.reset();
        await loadData();
      } catch (err) {
        showToast(err.message, "error");
      } finally {
        setButtonLoading(submitBtn, false);
      }
    });

    tbody.addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-assign-shipment]");
      if (!btn) return;
      const sid = btn.dataset.assignShipment;
      const agentId = Number(tbody.querySelector(`[data-agent-select="${sid}"]`)?.value);
      setButtonLoading(btn, true, "Assigning...");
      try {
        await apiFetch(`/api/admin/shipments/${sid}/assign`, {
          method: "POST",
          body: JSON.stringify({
            delivery_partner_id: partners[0]?.id || null,
            delivery_agent_id: agentId,
          }),
        });
        showToast("Delivery agent assigned.", "success");
        await loadData(sid);
      } catch (err) {
        setButtonLoading(btn, false);
        showToast(err.message, "error");
      }
    });

    await loadData();
  }

  async function initFinancePage() {
    if (!document.getElementById("admin-finance-root")) return;
    if (!(await window.NovaAdminShell.initAdminShell("finance"))) return;

    const kpiHost = document.getElementById("adm-fin-kpis");
    const codBody = document.getElementById("adm-cod-tbody");
    const commList = document.getElementById("adm-comm-list");
    const settleSel = document.getElementById("settle-seller-id");
    const settleList = document.getElementById("adm-settle-list");

    async function loadAll(highlightCodId = null) {
      renderTableSkeleton(codBody, 6, 4);
      try {
        const [summary, cods, comms, settlements, sellers] = await Promise.all([
          apiFetch("/api/admin/marketplace-summary"),
          apiFetch("/api/admin/cod/collections"),
          apiFetch("/api/admin/commissions"),
          apiFetch("/api/admin/settlements"),
          apiFetch("/api/admin/sellers?status=approved"),
        ]);

        const kpiDefs = [
          { id: "fin-kpi-pending", label: "COD Pending", val: summary.cod_pending_amount, cls: "text-amber-600", featured: false },
          { id: "fin-kpi-unrec", label: "COD Collected (Unreconciled)", val: summary.cod_unreconciled_collected, cls: "text-indigo-600", featured: false },
          { id: "fin-kpi-rec", label: "COD Reconciled", val: summary.cod_reconciled_amount, cls: "text-emerald-600", featured: true },
          { id: "fin-kpi-comm", label: "Platform Commission", val: summary.reconciled_commission_revenue, cls: "text-slate-900", featured: false },
        ];
        kpiHost.innerHTML = kpiDefs
          .map(
            (k) => `
            <div class="nm-kpi-card ${k.featured ? "nm-kpi-featured" : "bg-white border-slate-200"} rounded-2xl border p-5">
              <p class="text-xs font-semibold uppercase tracking-wider text-slate-400">${k.label}</p>
              <p id="${k.id}" class="text-2xl font-extrabold mt-1.5 ${k.cls}">$0.00</p>
            </div>`
          )
          .join("");
        kpiDefs.forEach((k) => animateCountUp(document.getElementById(k.id), k.val, { isCurrency: true }));

        codBody.innerHTML = cods.length
          ? cods
              .map(
                (c) => `
                <tr data-cod-row="${c.id}" class="nm-fade-swap">
                  <td class="px-5 py-3.5 font-medium">#${c.id} (Sub-Order #${c.seller_order_id})</td>
                  <td class="px-5 py-3.5">${formatCurrency(c.expected_amount)}</td>
                  <td class="px-5 py-3.5 font-semibold">${formatCurrency(c.collected_amount)}</td>
                  <td class="px-5 py-3.5 ${Number(c.variance_amount) < 0 ? "text-rose-600 font-bold" : "text-slate-600"}">${formatCurrency(c.variance_amount)}</td>
                  <td class="px-5 py-3.5"><span class="px-2.5 py-0.5 rounded-full text-xs font-semibold capitalize ${c.status === "reconciled" ? "bg-emerald-100 text-emerald-700" : "bg-slate-100 text-slate-700"}">${escapeHtml(c.status)}</span></td>
                  <td class="px-5 py-3.5 text-right">
                    ${["collected", "handed_over"].includes(c.status) ? `<button type="button" data-reconcile="${c.id}" class="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold shadow-sm">Reconcile</button>` : `<span class="text-xs text-slate-400">—</span>`}
                  </td>
                </tr>`
              )
              .join("")
          : `<tr><td colspan="6" class="px-5 py-8 text-center text-slate-500">No COD records yet.</td></tr>`;

        if (highlightCodId) {
          flashRow(codBody.querySelector(`[data-cod-row="${highlightCodId}"]`));
        }

        commList.innerHTML = comms
          .map((r) => `<div class="flex justify-between p-3 rounded-xl bg-slate-50 border border-slate-100"><span><strong>${escapeHtml(r.name)}</strong> <span class="text-xs text-slate-500">(${escapeHtml(r.scope)})</span></span><span class="font-bold text-indigo-600">${r.rate_percent}%</span></div>`)
          .join("");

        settleSel.innerHTML = sellers.map((s) => `<option value="${s.id}">${escapeHtml(s.business_name)}</option>`).join("");

        settleList.innerHTML = settlements.length
          ? settlements
              .map(
                (st) => `
                <div class="flex items-center justify-between p-3 rounded-xl border border-slate-200/80 hover:border-indigo-200 transition">
                  <div>
                    <p class="font-semibold text-slate-900">${escapeHtml(st.settlement_number)} &bull; ${formatCurrency(st.net_payout_amount)}</p>
                    <p class="text-xs text-slate-500">Seller #${st.seller_id} &bull; Status: <span class="capitalize font-semibold">${escapeHtml(st.status)}</span></p>
                  </div>
                  ${st.status !== "paid" ? `<button type="button" data-pay-settlement="${st.id}" class="px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold shadow-sm">Mark Paid</button>` : `<span class="text-xs font-bold text-emerald-600">Paid (${escapeHtml(st.payout_reference || "")})</span>`}
                </div>`
              )
              .join("")
          : `<p class="text-xs text-slate-500">No settlements generated yet.</p>`;
      } catch (err) {
        codBody.innerHTML = `<tr><td colspan="6" class="p-4"><div id="adm-fin-err"></div></td></tr>`;
        renderErrorState(document.getElementById("adm-fin-err"), { title: "Unable to load COD financial data", message: err.message, onRetry: () => loadAll() });
      }
    }

    codBody.addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-reconcile]");
      if (!btn) return;
      const ok = await confirmDialog({
        title: "Reconcile COD Collection?",
        message: "This will verify the collected cash and append immutable credit and commission entries to the seller's ledger.",
        confirmText: "Reconcile Now",
        variant: "success",
      });
      if (!ok) return;
      const cid = btn.dataset.reconcile;
      setButtonLoading(btn, true, "Reconciling...");
      try {
        await apiFetch(`/api/admin/cod/reconcile/${cid}`, { method: "POST", body: JSON.stringify({}) });
        showToast("COD reconciled and seller ledger updated.", "success");
        await loadAll(cid);
      } catch (err) {
        setButtonLoading(btn, false);
        showToast(err.message, "error");
      }
    });

    document.getElementById("adm-comm-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = e.target.querySelector('button[type="submit"]');
      setButtonLoading(btn, true, "Saving...");
      try {
        await apiFetch("/api/admin/commissions", {
          method: "POST",
          body: JSON.stringify({
            name: document.getElementById("comm-name").value.trim(),
            scope: "global",
            rate_percent: Number(document.getElementById("comm-rate").value),
          }),
        });
        showToast("Commission rule created.", "success");
        e.target.reset();
        await loadAll();
      } catch (err) {
        showToast(err.message, "error");
      } finally {
        setButtonLoading(btn, false);
      }
    });

    document.getElementById("adm-settle-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = e.target.querySelector('button[type="submit"]');
      setButtonLoading(btn, true, "Generating...");
      try {
        await apiFetch("/api/admin/settlements", {
          method: "POST",
          body: JSON.stringify({ seller_id: Number(settleSel.value), payout_method: "bank_transfer" }),
        });
        showToast("Settlement batch created.", "success");
        await loadAll();
      } catch (err) {
        showToast(err.message, "error");
      } finally {
        setButtonLoading(btn, false);
      }
    });

    settleList.addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-pay-settlement]");
      if (!btn) return;
      const ok = await confirmDialog({
        title: "Confirm Settlement Payout?",
        message: "Marking this settlement as paid appends an immutable debit payout entry to the seller's ledger.",
        confirmText: "Confirm Payout",
        variant: "primary",
      });
      if (!ok) return;
      setButtonLoading(btn, true, "Paying...");
      try {
        await apiFetch(`/api/admin/settlements/${btn.dataset.paySettlement}/pay`, {
          method: "POST",
          body: JSON.stringify({ payout_reference: "TXN-" + Date.now().toString(36).toUpperCase() }),
        });
        showToast("Settlement payout recorded on seller ledger.", "success");
        await loadAll();
      } catch (err) {
        setButtonLoading(btn, false);
        showToast(err.message, "error");
      }
    });

    await loadAll();
  }

  document.addEventListener("DOMContentLoaded", () => {
    initSellersPage();
    initDeliveryPage();
    initFinancePage();
  });
})();
