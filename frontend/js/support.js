/**
 * NovaMart Support Agent Dashboard Controller
 */
(function () {
  "use strict";

  const { apiFetch, getToken, clearAuthSession, formatCurrency, escapeHtml, showToast } = window.NovaAPI;

  document.addEventListener("DOMContentLoaded", async () => {
    if (!getToken()) {
      window.location.href = "../login.html";
      return;
    }
    // Confirm the support role from the backend before loading tickets; endpoint permissions remain authoritative.
    const user = await apiFetch("/api/auth/me");
    if (!["support_agent", "admin", "super_admin"].includes(user.role)) {
      showToast("Support desk access required.", "error");
      setTimeout(() => (window.location.href = "../index.html"), 700);
      return;
    }
    document.getElementById("sup-agent-name").textContent = user.full_name;
    document.getElementById("sup-logout-btn").addEventListener("click", () => {
      clearAuthSession();
      window.location.href = "../login.html";
    });

    const filterEl = document.getElementById("sup-filter");
    const listHost = document.getElementById("sup-tickets-list");
    const returnsHost = document.getElementById("sup-returns-list");

    async function loadTickets() {
      const qs = filterEl.value ? `?status=${encodeURIComponent(filterEl.value)}` : "";
      const tickets = await apiFetch(`/api/support/tickets${qs}`);
      listHost.innerHTML = tickets.length
        ? tickets
            .map(
              (t) => `
              <div class="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-3">
                <div class="flex flex-wrap justify-between gap-2 border-b border-slate-100 pb-2">
                  <div>
                    <p class="font-bold text-slate-900">${escapeHtml(t.ticket_number)} — ${escapeHtml(t.subject)}</p>
                    <p class="text-xs text-slate-500">From: ${escapeHtml(t.user_name || "")} (${escapeHtml(t.user_email || "")}) &bull; Priority: <strong class="uppercase">${escapeHtml(t.priority)}</strong></p>
                  </div>
                  <span class="px-2.5 py-0.5 rounded-full text-xs font-semibold capitalize ${t.is_escalated ? "bg-rose-100 text-rose-700" : "bg-sky-100 text-sky-700"}">${escapeHtml(t.status)}</span>
                </div>
                <div class="space-y-1.5 text-xs bg-slate-50 p-3 rounded-xl">
                  ${(t.messages || []).map((m) => `<p><strong>${escapeHtml(m.sender_name || "User")}:</strong> ${escapeHtml(m.message)}</p>`).join("")}
                </div>
                <div class="flex flex-wrap gap-2">
                  <button data-reply="${t.id}" class="px-3 py-1.5 rounded-lg bg-indigo-600 text-white text-xs font-semibold">Send Reply</button>
                  ${!t.is_escalated ? `<button data-escalate="${t.id}" class="px-3 py-1.5 rounded-lg bg-rose-100 text-rose-700 text-xs font-semibold">Escalate</button>` : ""}
                  ${t.status !== "resolved" ? `<button data-resolve="${t.id}" class="px-3 py-1.5 rounded-lg bg-emerald-600 text-white text-xs font-semibold">Mark Resolved</button>` : ""}
                </div>
              </div>`
            )
            .join("")
        : `<div class="bg-white rounded-2xl border border-slate-200 p-8 text-center text-slate-500 text-sm">No tickets in this queue.</div>`;
    }

    async function loadReturns() {
      const rets = await apiFetch("/api/returns");
      returnsHost.innerHTML = rets.length
        ? rets
            .map(
              (r) => `
              <div class="p-3 rounded-xl bg-slate-50 space-y-1">
                <p class="font-semibold">Return #${r.id} (Sub-Order #${r.seller_order_id})</p>
                <p class="text-slate-600">${escapeHtml(r.reason)}</p>
                <div class="flex items-center justify-between pt-1">
                  <span class="capitalize font-bold">${escapeHtml(r.status)}</span>
                  ${r.status === "requested" ? `<button data-approve-ret="${r.id}" class="px-2 py-1 rounded bg-emerald-600 text-white font-semibold">Approve</button>` : ""}
                </div>
              </div>`
            )
            .join("")
        : `<p class="text-slate-500">No return requests.</p>`;
    }

    listHost.addEventListener("click", async (e) => {
      const rep = e.target.closest("[data-reply]");
      const esc = e.target.closest("[data-escalate]");
      const res = e.target.closest("[data-resolve]");
      try {
        if (rep) {
          const msg = window.prompt("Enter reply to customer:");
          if (!msg) return;
          await apiFetch(`/api/support/tickets/${rep.dataset.reply}/messages`, { method: "POST", body: JSON.stringify({ message: msg }) });
          showToast("Reply sent.", "success");
          await loadTickets();
        } else if (esc) {
          await apiFetch(`/api/support/tickets/${esc.dataset.escalate}`, { method: "PATCH", body: JSON.stringify({ is_escalated: true, escalation_reason: "Escalated by support agent" }) });
          showToast("Ticket escalated to Admin.", "warning");
          await loadTickets();
        } else if (res) {
          await apiFetch(`/api/support/tickets/${res.dataset.resolve}`, { method: "PATCH", body: JSON.stringify({ status: "resolved" }) });
          showToast("Ticket resolved.", "success");
          await loadTickets();
        }
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    returnsHost.addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-approve-ret]");
      if (!btn) return;
      try {
        await apiFetch(`/api/returns/${btn.dataset.approveRet}`, { method: "PATCH", body: JSON.stringify({ status: "approved", resolution_notes: "Approved by support" }) });
        showToast("Return request approved.", "success");
        await loadReturns();
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    document.getElementById("sup-lookup-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const num = document.getElementById("sup-order-num").value.trim();
      try {
        const o = await apiFetch(`/api/support/orders/lookup?order_number=${encodeURIComponent(num)}`);
        document.getElementById("sup-order-result").innerHTML = `
          <div class="p-3 rounded-xl bg-slate-50 space-y-1.5">
            <p class="font-bold text-slate-900">${escapeHtml(o.order_number)} (${escapeHtml(o.status)})</p>
            <p>${escapeHtml(o.customer_name)} &bull; Total COD: <strong>${formatCurrency(o.total_amount)}</strong></p>
            ${o.seller_orders.map((s) => `<p class="text-[11px]">&bull; ${escapeHtml(s.seller_order_number)}: ${escapeHtml(s.status)} | ${escapeHtml(s.delivery_mode)} | COD: ${escapeHtml(s.payment_collection_status)}</p>`).join("")}
          </div>`;
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    filterEl.addEventListener("change", loadTickets);
    await Promise.all([loadTickets(), loadReturns()]);
  });
})();
