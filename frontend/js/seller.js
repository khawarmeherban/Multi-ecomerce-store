/**
 * NovaMart Seller Dashboard Controller
 * Handles Seller/Staff RBAC Guard, Store Profile, KYC Docs, Products/Inventory, Orders/Shipping, Finance, and Staff.
 */
(function () {
  "use strict";

  const { apiFetch, getToken, setAuthSession, clearAuthSession, formatCurrency, escapeHtml, showToast } = window.NovaAPI;

  // Resolve the role from the API before loading store data; seller API routes also enforce ownership.
  async function requireSellerUser() {
    const token = getToken();
    if (!token) {
      window.location.href = "../login.html";
      return null;
    }
    try {
      const user = await apiFetch("/api/auth/me");
      if (!["seller", "seller_staff", "super_admin"].includes(user.role)) {
        showToast("Seller portal access required.", "error");
        setTimeout(() => (window.location.href = "../index.html"), 700);
        return null;
      }
      setAuthSession(token, user);
      return user;
    } catch {
      window.location.href = "../login.html";
      return null;
    }
  }

  async function initSellerShell(activePage) {
    const user = await requireSellerUser();
    if (!user) return null;

    const nav = [
      { key: "dashboard", label: "Store Dashboard", href: "dashboard.html" },
      { key: "products", label: "Products & Stock", href: "products.html" },
      { key: "orders", label: "Orders & Shipping", href: "orders.html" },
      { key: "finance", label: "Earnings & Ledger", href: "finance.html" },
      { key: "staff", label: "Store Staff", href: "staff.html" },
    ];

    const sidebar = document.getElementById("seller-sidebar");
    if (sidebar) {
      sidebar.innerHTML = `
        <div class="p-5 border-b border-slate-800">
          <a href="dashboard.html" class="flex items-center gap-2.5">
            <div class="w-9 h-9 rounded-xl bg-emerald-600 text-white flex items-center justify-center font-extrabold text-lg">S</div>
            <div>
              <span class="text-base font-extrabold text-white block leading-none">NovaMart</span>
              <span class="text-[11px] font-semibold text-emerald-400">Seller Portal</span>
            </div>
          </a>
        </div>
        <nav class="flex-1 p-4 space-y-1">
          ${nav
            .map(
              (n) =>
                `<a href="${n.href}" class="block px-3.5 py-2.5 rounded-xl text-sm font-medium transition ${
                  n.key === activePage ? "bg-emerald-600 text-white" : "text-slate-300 hover:bg-slate-900 hover:text-white"
                }">${n.label}</a>`
            )
            .join("")}
        </nav>
        <div class="p-4 border-t border-slate-800 space-y-2">
          <div class="px-3 py-2 rounded-xl bg-slate-900">
            <p class="text-xs font-bold text-white truncate">${escapeHtml(user.full_name)}</p>
            <p class="text-[11px] text-slate-400 truncate">${escapeHtml(user.email)}</p>
          </div>
          <a href="../index.html" class="block w-full text-center py-2 rounded-xl bg-slate-800 text-slate-200 text-xs font-semibold">Marketplace Home</a>
          <button type="button" id="seller-logout-btn" class="block w-full py-2 rounded-xl text-rose-400 hover:bg-rose-950/60 text-xs font-semibold">Sign Out</button>
        </div>`;
      document.getElementById("seller-logout-btn")?.addEventListener("click", () => {
        clearAuthSession();
        window.location.href = "../login.html";
      });
    }
    return user;
  }

  async function initDashboard() {
    if (!document.getElementById("seller-dashboard-root")) return;
    if (!(await initSellerShell("dashboard"))) return;

    const [seller, products, orders, ledger] = await Promise.all([
      apiFetch("/api/sellers/me"),
      apiFetch("/api/seller/products"),
      apiFetch("/api/seller/orders"),
      apiFetch("/api/seller/ledger"),
    ]);

    document.getElementById("seller-store-heading").textContent = seller.store?.name || seller.business_name;
    const banner = document.getElementById("seller-status-banner");
    if (seller.status !== "approved") {
      banner.innerHTML = `<div class="p-4 rounded-2xl bg-amber-50 border border-amber-200 text-amber-900 text-sm font-medium">Seller Status: <strong class="uppercase">${escapeHtml(seller.status)}</strong>. Your store and products will become live once approved by NovaMart Admin.</div>`;
    }

    document.getElementById("seller-kpi-grid").innerHTML = [
      ["Account Status", seller.status.toUpperCase(), seller.status === "approved" ? "text-emerald-600" : "text-amber-600"],
      ["My Products", String(products.length), "text-slate-900"],
      ["My Seller Orders", String(orders.length), "text-indigo-600"],
      ["Ledger Payable Balance", formatCurrency(ledger.current_balance), "text-emerald-600"],
    ]
      .map(
        ([label, val, cls]) => `
        <div class="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm">
          <p class="text-xs font-semibold text-slate-500">${label}</p>
          <p class="text-2xl font-extrabold mt-1 ${cls}">${val}</p>
        </div>`
      )
      .join("");

    if (seller.store) {
      document.getElementById("st-name").value = seller.store.name || "";
      document.getElementById("st-desc").value = seller.store.description || "";
      document.getElementById("st-pickup-addr").value = seller.store.pickup_address || "";
      document.getElementById("st-pickup-city").value = seller.store.pickup_city || "";
      document.getElementById("st-platform-del").checked = !!seller.store.supports_platform_delivery;
      document.getElementById("st-seller-del").checked = !!seller.store.supports_seller_delivery;
    }

    document.getElementById("seller-docs-list").innerHTML = (seller.documents || []).length
      ? seller.documents
          .map(
            (d) => `<div class="flex justify-between p-2.5 rounded-xl bg-slate-50"><span><strong>${escapeHtml(d.document_type)}</strong> (${escapeHtml(d.file_name)})</span><span class="capitalize font-semibold">${escapeHtml(d.verification_status)}</span></div>`
          )
          .join("")
      : `<p class="text-slate-500">No verification documents uploaded yet.</p>`;

    document.getElementById("seller-store-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await apiFetch("/api/stores/me", {
          method: "PUT",
          body: JSON.stringify({
            name: document.getElementById("st-name").value.trim(),
            description: document.getElementById("st-desc").value.trim() || null,
            pickup_address: document.getElementById("st-pickup-addr").value.trim() || null,
            pickup_city: document.getElementById("st-pickup-city").value.trim() || null,
            supports_platform_delivery: document.getElementById("st-platform-del").checked,
            supports_seller_delivery: document.getElementById("st-seller-del").checked,
          }),
        });
        showToast("Store profile updated.", "success");
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    document.getElementById("seller-doc-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData();
      fd.append("document_type", document.getElementById("doc-type").value);
      fd.append("file", document.getElementById("doc-file").files[0]);
      try {
        await apiFetch("/api/sellers/me/documents", { method: "POST", body: fd });
        showToast("Document uploaded for verification.", "success");
        window.location.reload();
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  }

  async function initProducts() {
    if (!document.getElementById("seller-products-root")) return;
    if (!(await initSellerShell("products"))) return;

    const catSel = document.getElementById("sp-category");
    const tbody = document.getElementById("sp-list-tbody");

    const cats = await apiFetch("/api/categories");
    const flatCats = [];
    cats.forEach((c) => {
      flatCats.push(c);
      (c.subcategories || []).forEach((s) => flatCats.push({ ...s, name: `${c.name} > ${s.name}` }));
    });
    catSel.innerHTML = flatCats.map((c) => `<option value="${c.id}">${escapeHtml(c.name)}</option>`).join("");

    async function loadProducts() {
      const items = await apiFetch("/api/seller/products");
      tbody.innerHTML = items.length
        ? items
            .map(
              (p) => `
              <tr>
                <td class="px-5 py-3 font-semibold text-slate-900">${escapeHtml(p.name)}</td>
                <td class="px-5 py-3 text-xs text-slate-500">${escapeHtml(p.sku)}</td>
                <td class="px-5 py-3 font-semibold">${formatCurrency(p.effective_price)}</td>
                <td class="px-5 py-3">${p.available_stock}</td>
                <td class="px-5 py-3"><span class="px-2 py-0.5 rounded-full text-xs font-semibold capitalize ${p.approval_status === "approved" ? "bg-emerald-100 text-emerald-700" : p.approval_status === "rejected" ? "bg-rose-100 text-rose-700" : "bg-amber-100 text-amber-800"}">${escapeHtml(p.approval_status)}</span></td>
              </tr>`
            )
            .join("")
        : `<tr><td colspan="5" class="px-5 py-6 text-center text-slate-500">No products yet.</td></tr>`;
    }

    document.getElementById("sp-create-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await apiFetch("/api/seller/products", {
          method: "POST",
          body: JSON.stringify({
            name: document.getElementById("sp-name").value.trim(),
            sku: document.getElementById("sp-sku").value.trim(),
            category_id: Number(catSel.value),
            price: Number(document.getElementById("sp-price").value),
            stock_quantity: Number(document.getElementById("sp-stock").value),
            delivery_mode: document.getElementById("sp-delivery-mode").value,
            short_description: document.getElementById("sp-desc").value.trim() || null,
          }),
        });
        showToast("Product submitted for admin approval.", "success");
        e.target.reset();
        await loadProducts();
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    await loadProducts();
  }

  async function initOrders() {
    if (!document.getElementById("seller-orders-root")) return;
    if (!(await initSellerShell("orders"))) return;

    const host = document.getElementById("seller-orders-list");
    async function loadOrders() {
      const orders = await apiFetch("/api/seller/orders");
      host.innerHTML = orders.length
        ? orders
            .map(
              (o) => `
              <div class="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-3">
                <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
                  <div>
                    <p class="font-extrabold text-slate-900">${escapeHtml(o.seller_order_number)}</p>
                    <p class="text-xs text-slate-500">Delivery Mode: <strong class="uppercase">${escapeHtml(o.delivery_mode)}</strong> &bull; COD: <strong>${formatCurrency(o.cod_amount)}</strong> &bull; Net: <strong class="text-emerald-600">${formatCurrency(o.seller_net_amount)}</strong></p>
                  </div>
                  <div class="flex items-center gap-2 text-xs">
                    <span class="px-2.5 py-1 rounded-full bg-indigo-100 text-indigo-700 font-semibold capitalize">${escapeHtml(o.status)}</span>
                    <span class="px-2.5 py-1 rounded-full bg-slate-100 text-slate-700 font-semibold">COD: ${escapeHtml(o.payment_collection_status)}</span>
                  </div>
                </div>
                <div class="text-xs text-slate-600 space-y-1">
                  ${(o.items || []).map((i) => `<p>&bull; ${escapeHtml(i.product_name)} &times; ${i.quantity} (${formatCurrency(i.line_total)})</p>`).join("")}
                </div>
                <div class="flex flex-wrap gap-2 pt-2">
                  ${o.status === "pending" ? `<button data-so-status="${o.id}:confirmed" class="px-3 py-1.5 rounded-lg bg-indigo-600 text-white text-xs font-semibold">Confirm Order</button>` : ""}
                  ${o.status === "confirmed" ? `<button data-so-status="${o.id}:packed" class="px-3 py-1.5 rounded-lg bg-slate-900 text-white text-xs font-semibold">Mark Packed</button>` : ""}
                  ${o.delivery_mode === "seller" && ["pending", "confirmed", "packed"].includes(o.status) ? `<button data-so-ship="${o.id}" class="px-3 py-1.5 rounded-lg bg-emerald-600 text-white text-xs font-semibold">Dispatch Seller Courier</button>` : ""}
                  ${o.delivery_mode === "seller" && o.status === "shipped" ? `<button data-so-deliver="${o.id}" class="px-3 py-1.5 rounded-lg bg-emerald-700 text-white text-xs font-semibold">Confirm Delivered</button>` : ""}
                  ${o.delivery_mode === "seller" && o.payment_collection_status === "pending" && o.status === "delivered" ? `<button data-so-cod="${o.id}:${o.cod_amount}" class="px-3 py-1.5 rounded-lg bg-amber-600 text-white text-xs font-semibold">Record COD Collected</button>` : ""}
                </div>
              </div>`
            )
            .join("")
        : `<div class="bg-white rounded-2xl border border-slate-200 p-8 text-center text-slate-500 text-sm">No seller orders yet.</div>`;
    }

    host.addEventListener("click", async (e) => {
      const stBtn = e.target.closest("[data-so-status]");
      const shipBtn = e.target.closest("[data-so-ship]");
      const delBtn = e.target.closest("[data-so-deliver]");
      const codBtn = e.target.closest("[data-so-cod]");
      try {
        if (stBtn) {
          const [id, status] = stBtn.dataset.soStatus.split(":");
          await apiFetch(`/api/seller/orders/${id}/status`, { method: "PATCH", body: JSON.stringify({ status }) });
          showToast(`Order marked ${status}.`, "success");
          await loadOrders();
        } else if (shipBtn) {
          const id = shipBtn.dataset.soShip;
          await apiFetch(`/api/seller/orders/${id}/ship`, {
            method: "POST",
            body: JSON.stringify({ courier_name: "Seller Express", tracking_number: "SLR-" + Date.now().toString(36).toUpperCase() }),
          });
          showToast("Seller shipment dispatched.", "success");
          await loadOrders();
        } else if (delBtn) {
          await apiFetch(`/api/seller/orders/${delBtn.dataset.soDeliver}/deliver`, { method: "POST", body: JSON.stringify({}) });
          showToast("Delivery confirmed. Record COD collection separately.", "success");
          await loadOrders();
        } else if (codBtn) {
          const [id, amt] = codBtn.dataset.soCod.split(":");
          await apiFetch(`/api/seller/orders/${id}/cod-collect`, { method: "POST", body: JSON.stringify({ collected_amount: Number(amt) }) });
          showToast("COD collection recorded.", "success");
          await loadOrders();
        }
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    await loadOrders();
  }

  async function initFinance() {
    if (!document.getElementById("seller-finance-root")) return;
    if (!(await initSellerShell("finance"))) return;

    const [ledger, settlements] = await Promise.all([apiFetch("/api/seller/ledger"), apiFetch("/api/seller/settlements")]);
    document.getElementById("sf-balance").textContent = formatCurrency(ledger.current_balance);
    document.getElementById("sf-ledger-tbody").innerHTML = (ledger.entries || []).length
      ? ledger.entries
          .map(
            (e) => `
            <tr>
              <td class="px-5 py-3 font-semibold">${escapeHtml(e.reference_code)}</td>
              <td class="px-5 py-3 text-xs uppercase">${escapeHtml(e.entry_type)}</td>
              <td class="px-5 py-3 text-xs text-slate-600">${escapeHtml(e.description || "")}</td>
              <td class="px-5 py-3 font-bold ${e.direction === "credit" ? "text-emerald-600" : "text-rose-600"}">${e.direction === "credit" ? "+" : "-"}${formatCurrency(e.amount)}</td>
              <td class="px-5 py-3 font-semibold">${formatCurrency(e.balance_after)}</td>
            </tr>`
          )
          .join("")
      : `<tr><td colspan="5" class="px-5 py-6 text-center text-slate-500">No ledger entries yet. Entries are appended after COD reconciliation.</td></tr>`;

    document.getElementById("sf-settlements-tbody").innerHTML = settlements.length
      ? settlements
          .map(
            (s) => `
            <tr>
              <td class="px-5 py-3 font-semibold">${escapeHtml(s.settlement_number)}</td>
              <td class="px-5 py-3">${formatCurrency(s.gross_amount)}</td>
              <td class="px-5 py-3 text-rose-600">-${formatCurrency(s.commission_amount)}</td>
              <td class="px-5 py-3 font-bold text-emerald-600">${formatCurrency(s.net_payout_amount)}</td>
              <td class="px-5 py-3 capitalize">${escapeHtml(s.status)}</td>
              <td class="px-5 py-3 text-xs">${escapeHtml(s.payout_reference || "—")}</td>
            </tr>`
          )
          .join("")
      : `<tr><td colspan="6" class="px-5 py-6 text-center text-slate-500">No settlements yet.</td></tr>`;
  }

  async function initStaff() {
    if (!document.getElementById("seller-staff-root")) return;
    if (!(await initSellerShell("staff"))) return;

    const tbody = document.getElementById("ss-list-tbody");
    async function loadStaff() {
      const staff = await apiFetch("/api/sellers/me/staff");
      tbody.innerHTML = staff.length
        ? staff
            .map(
              (s) => `
              <tr>
                <td class="px-5 py-3 font-semibold">${escapeHtml(s.full_name)}</td>
                <td class="px-5 py-3 text-xs text-slate-600">${escapeHtml(s.email)}</td>
                <td class="px-5 py-3 capitalize">${escapeHtml(s.staff_role)}</td>
                <td class="px-5 py-3">${s.is_active ? '<span class="text-emerald-600 font-semibold">Active</span>' : '<span class="text-rose-600">Inactive</span>'}</td>
              </tr>`
            )
            .join("")
        : `<tr><td colspan="4" class="px-5 py-6 text-center text-slate-500">No staff members added yet.</td></tr>`;
    }

    document.getElementById("ss-add-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await apiFetch("/api/sellers/me/staff", {
          method: "POST",
          body: JSON.stringify({
            full_name: document.getElementById("ss-name").value.trim(),
            email: document.getElementById("ss-email").value.trim(),
            password: document.getElementById("ss-pass").value,
            staff_role: document.getElementById("ss-role").value,
          }),
        });
        showToast("Staff member created.", "success");
        e.target.reset();
        await loadStaff();
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    await loadStaff();
  }

  document.addEventListener("DOMContentLoaded", () => {
    initDashboard();
    initProducts();
    initOrders();
    initFinance();
    initStaff();
  });
})();
