/**
 * NovaMart Admin Dashboard Controller
 * Handles RBAC guard, Admin Shell, Dashboard & Reports, Products/Images/Variants/Inventory,
 * Categories, Orders, Customers, Coupons, and Reviews.
 */

(function () {
  "use strict";

  const {
    apiFetch,
    getToken,
    setAuthSession,
    clearAuthSession,
    resolveImageUrl,
    formatCurrency,
    escapeHtml,
    renderStars,
    showToast,
  } = window.NovaAPI;

  const STATUS_BADGE = {
    pending: "bg-amber-100 text-amber-800",
    confirmed: "bg-sky-100 text-sky-800",
    processing: "bg-indigo-100 text-indigo-800",
    shipped: "bg-purple-100 text-purple-800",
    delivered: "bg-emerald-100 text-emerald-800",
    cancelled: "bg-rose-100 text-rose-800",
  };

  // Local storage is only a session hint; verify the token and current role with the backend before showing admin UI.
  async function requireAdminUser() {
    const token = getToken();
    if (!token) {
      window.location.href = "../login.html?next=" + encodeURIComponent(window.location.pathname.split("/").slice(-2).join("/"));
      return null;
    }

    try {
      const user = await apiFetch("/api/auth/me");
      if (!["admin", "super_admin"].includes(user.role)) {
        showToast("Administrator access required.", "error");
        setTimeout(() => (window.location.href = "../index.html"), 700);
        return null;
      }
      setAuthSession(token, user);
      return user;
    } catch (error) {
      if (error.status === 401) {
        window.location.href = "../login.html?next=" + encodeURIComponent(window.location.pathname.split("/").slice(-2).join("/"));
      } else {
        showToast(error.message, "error");
      }
      return null;
    }
  }

  // =========================================================================
  // Motion, Skeleton, Count-Up, Spinner & Confirmation Dialog Utilities
  // =========================================================================
  const SIDEBAR_COLLAPSED_KEY = "novamart_admin_sidebar_collapsed";

  function prefersReducedMotion() {
    return window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  }

  function animateCountUp(el, targetValue, { isCurrency = false, duration = 620 } = {}) {
    if (!el) return;
    const numericTarget = Number(targetValue || 0);
    if (prefersReducedMotion() || !Number.isFinite(numericTarget)) {
      el.textContent = isCurrency ? formatCurrency(numericTarget) : Math.round(numericTarget).toLocaleString("en-US");
      return;
    }
    const start = performance.now();
    const step = (now) => {
      const progress = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - progress, 3);
      const current = numericTarget * eased;
      el.textContent = isCurrency ? formatCurrency(current) : Math.round(current).toLocaleString("en-US");
      if (progress < 1) requestAnimationFrame(step);
      else el.textContent = isCurrency ? formatCurrency(numericTarget) : Math.round(numericTarget).toLocaleString("en-US");
    };
    requestAnimationFrame(step);
  }

  function setButtonLoading(btn, isLoading, loadingText = "Processing...") {
    if (!btn) return;
    if (isLoading) {
      if (!btn.dataset.origHtml) btn.dataset.origHtml = btn.innerHTML;
      btn.disabled = true;
      btn.innerHTML = `<span class="nm-btn-spinner" aria-hidden="true"></span>${escapeHtml(loadingText)}`;
    } else {
      btn.disabled = false;
      if (btn.dataset.origHtml) {
        btn.innerHTML = btn.dataset.origHtml;
        delete btn.dataset.origHtml;
      }
    }
  }

  function flashRow(rowEl) {
    if (!rowEl) return;
    rowEl.classList.remove("nm-row-updated");
    void rowEl.offsetWidth;
    rowEl.classList.add("nm-row-updated");
  }

  function renderTableSkeleton(tbody, cols = 5, rows = 4) {
    if (!tbody) return;
    tbody.innerHTML = Array.from({ length: rows })
      .map(
        () => `
        <tr aria-hidden="true">
          ${Array.from({ length: cols })
            .map((_, idx) => `<td class="px-5 py-3.5"><div class="h-4 rounded-md skeleton ${idx === 0 ? "w-36" : "w-20"}"></div></td>`)
            .join("")}
        </tr>`
      )
      .join("");
  }

  function renderChartSkeleton(container, bars = 7) {
    if (!container) return;
    const heights = [45, 70, 52, 85, 60, 76, 65];
    container.innerHTML = Array.from({ length: bars })
      .map(
        (_, i) => `
        <div class="flex flex-col items-center gap-2 flex-1" aria-hidden="true">
          <div class="h-3 w-12 rounded skeleton"></div>
          <div class="w-full max-w-[44px] h-36 bg-slate-100 rounded-xl flex items-end p-1">
            <div class="w-full rounded-lg skeleton" style="height:${heights[i % heights.length]}%"></div>
          </div>
          <div class="h-3 w-10 rounded skeleton"></div>
        </div>`
      )
      .join("");
  }

  function renderErrorState(container, { title = "Unable to load data", message = "Please check your connection and try again.", onRetry } = {}) {
    if (!container) return;
    container.innerHTML = `
      <div class="nm-error-state nm-fade-swap">
        <div class="nm-error-state-icon">
          <svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 8v5m0 3h.01"/></svg>
        </div>
        <h3>${escapeHtml(title)}</h3>
        <p>${escapeHtml(message)}</p>
        ${onRetry ? '<button type="button" data-nm-retry>Retry</button>' : ""}
      </div>`;
    if (onRetry) {
      container.querySelector("[data-nm-retry]")?.addEventListener("click", onRetry);
    }
  }

  function confirmDialog({ title = "Confirm Action", message = "Are you sure you want to continue?", confirmText = "Confirm", cancelText = "Cancel", variant = "danger" } = {}) {
    return new Promise((resolve) => {
      const overlay = document.createElement("div");
      overlay.className = "fixed inset-0 z-[120] bg-slate-950/55 nm-modal-backdrop flex items-center justify-center p-4";
      const btnCls =
        variant === "danger"
          ? "bg-rose-600 hover:bg-rose-700 text-white"
          : variant === "success"
          ? "bg-emerald-600 hover:bg-emerald-700 text-white"
          : "bg-indigo-600 hover:bg-indigo-700 text-white";
      overlay.innerHTML = `
        <div class="nm-modal-panel bg-white rounded-2xl border border-slate-200 max-w-md w-full p-6 space-y-4" role="dialog" aria-modal="true">
          <div class="space-y-1.5">
            <h3 class="text-lg font-extrabold text-slate-900">${escapeHtml(title)}</h3>
            <p class="text-sm text-slate-600 leading-relaxed">${escapeHtml(message)}</p>
          </div>
          <div class="flex items-center justify-end gap-2.5 pt-2">
            <button type="button" data-dlg-cancel class="px-4 py-2 rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 text-sm font-semibold">${escapeHtml(cancelText)}</button>
            <button type="button" data-dlg-confirm class="px-4 py-2 rounded-xl ${btnCls} text-sm font-semibold shadow-sm">${escapeHtml(confirmText)}</button>
          </div>
        </div>`;

      const close = (result) => {
        document.removeEventListener("keydown", onKey);
        overlay.remove();
        resolve(result);
      };
      const onKey = (e) => {
        if (e.key === "Escape") close(false);
      };
      overlay.addEventListener("click", (e) => {
        if (e.target === overlay) close(false);
      });
      overlay.querySelector("[data-dlg-cancel]").addEventListener("click", () => close(false));
      overlay.querySelector("[data-dlg-confirm]").addEventListener("click", () => close(true));
      document.addEventListener("keydown", onKey);
      document.body.appendChild(overlay);
      overlay.querySelector("[data-dlg-confirm]").focus();
    });
  }

  function enhanceExistingModals() {
    document.querySelectorAll('[id$="-modal"]').forEach((modal) => {
      modal.classList.add("nm-modal-backdrop");
      const panel = modal.firstElementChild;
      if (panel) panel.classList.add("nm-modal-panel");
    });
  }

  window.NovaMotion = {
    prefersReducedMotion,
    animateCountUp,
    setButtonLoading,
    flashRow,
    renderTableSkeleton,
    renderChartSkeleton,
    renderErrorState,
    confirmDialog,
    enhanceExistingModals,
  };

  async function initAdminShell(activePage) {
    const user = await requireAdminUser();
    if (!user) return false;
    document.body.classList.remove("admin-auth-pending");

    const mainEl = document.querySelector("main");
    if (mainEl) {
      mainEl.classList.add("nm-admin-main", "nm-admin-page-enter");
    }
    enhanceExistingModals();

    const navGroups = [
      {
        id: "core",
        title: "Overview",
        items: [
          { key: "dashboard", label: "Dashboard & Reports", href: "dashboard.html", icon: "M3 12l2-2m0 0l7-7 7 7M5 10v10a1 1 0 001 1h3m10-11l2 2m-2-2v10a1 1 0 01-1 1h-3m-6 0a1 1 0 001-1v-4a1 1 0 011-1h2a1 1 0 011 1v4a1 1 0 001 1m-6 0h6" },
        ],
      },
      {
        id: "marketplace",
        title: "Marketplace Ops",
        items: [
          { key: "sellers", label: "Sellers & Approvals", href: "sellers.html", icon: "M19 21V5a2 2 0 00-2-2H7a2 2 0 00-2 2v16m14 0h2m-2 0h-5m-9 0H3m2 0h5M9 7h1m-1 4h1m4-4h1m-1 4h1m-5 10v-5a1 1 0 011-1h2a1 1 0 011 1v5m-4 0h4" },
          { key: "orders", label: "Orders", href: "orders.html", icon: "M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2" },
          { key: "delivery", label: "Delivery & Shipments", href: "delivery.html", icon: "M13 16V6a1 1 0 00-1-1H4a1 1 0 00-1 1v10a1 1 0 001 1h1m8-1a1 1 0 01-1 1H9m4-1V8a1 1 0 011-1h2.586a1 1 0 01.707.293l3.414 3.414a1 1 0 01.293.707V16a1 1 0 01-1 1h-1" },
          { key: "finance", label: "COD & Finance", href: "finance.html", icon: "M12 8c-1.657 0-3 .895-3 2s1.343 2 3 2 3 .895 3 2-1.343 2-3 2m0-8V7m0 1v8m0 0v1m9-5a9 9 0 11-18 0 9 9 0 0118 0z" },
        ],
      },
      {
        id: "catalog",
        title: "Catalog & Customers",
        items: [
          { key: "products", label: "Products & Stock", href: "products.html", icon: "M20 7l-8-4-8 4m16 0l-8 4m8-4v10l-8 4m0-10L4 7m8 4v10M4 7v10l8 4" },
          { key: "categories", label: "Categories", href: "categories.html", icon: "M4 6a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2H6a2 2 0 01-2-2V6zM14 6a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2h-2a2 2 0 01-2-2V6zM4 16a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2H6a2 2 0 01-2-2v-2zM14 16a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2h-2a2 2 0 01-2-2v-2z" },
          { key: "customers", label: "Customers", href: "customers.html", icon: "M12 4.354a4 4 0 110 5.292M15 21H3v-1a6 6 0 0112 0v1zm0 0h6v-1a6 6 0 00-9-5.197M13 7a4 4 0 11-8 0 4 4 0 018 0z" },
          { key: "coupons", label: "Coupons", href: "coupons.html", icon: "M7 7h.01M7 3h5c.512 0 1.024.195 1.414.586l7 7a2 2 0 010 2.828l-7 7a2 2 0 01-2.828 0l-7-7A1.994 1.994 0 013 12V7a4 4 0 014-4z" },
          { key: "reviews", label: "Reviews", href: "reviews.html", icon: "M11.049 2.927c.3-.921 1.603-.921 1.902 0l1.519 4.674a1 1 0 00.95.69h4.915c.969 0 1.371 1.24.588 1.81l-3.976 2.888a1 1 0 00-.363 1.118l1.518 4.674c.3.922-.755 1.688-1.538 1.118l-3.976-2.888a1 1 0 00-1.176 0l-3.976 2.888c-.783.57-1.838-.197-1.538-1.118l1.518-4.674a1 1 0 00-.363-1.118l-3.976-2.888c-.784-.57-.38-1.81.588-1.81h4.914a1 1 0 00.951-.69l1.519-4.674z" },
        ],
      },
    ];

    function buildNavHtml(isMobile = false) {
      return navGroups
        .map(
          (g) => `
          <div class="mb-3">
            <button type="button" data-nav-group="${g.id}" aria-expanded="true" class="nm-nav-group-btn w-full flex items-center justify-between px-3 py-1.5 text-[10px] font-bold uppercase tracking-widest text-slate-500 hover:text-slate-300 transition">
              <span class="nm-sidebar-section-title">${g.title}</span>
              <svg class="nm-nav-chevron w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 9l-7 7-7-7"/></svg>
            </button>
            <div class="nm-nav-group-body" data-nav-body="${g.id}">
              <div class="nm-nav-group-inner space-y-1 pt-1">
                ${g.items
                  .map((n) => {
                    const active = n.key === activePage;
                    return `
                      <a href="${n.href}" title="${n.label}" class="nm-nav-item flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-sm font-medium ${
                        active ? "is-active" : "text-slate-300"
                      }">
                        <svg class="w-5 h-5 shrink-0" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8" d="${n.icon}"/></svg>
                        <span class="${isMobile ? "" : "nm-sidebar-label"}">${n.label}</span>
                      </a>`;
                  })
                  .join("")}
              </div>
            </div>
          </div>`
        )
        .join("");
    }

    const sidebar = document.getElementById("admin-sidebar");
    if (sidebar) {
      if (localStorage.getItem(SIDEBAR_COLLAPSED_KEY) === "1") {
        sidebar.classList.add("nm-sidebar-collapsed");
      }
      sidebar.innerHTML = `
        <div class="p-4 border-b border-slate-800/80 flex items-center justify-between gap-2">
          <a href="dashboard.html" class="flex items-center gap-2.5 min-w-0">
            <div class="w-9 h-9 rounded-xl bg-gradient-to-br from-indigo-500 to-indigo-700 text-white flex items-center justify-center font-extrabold text-lg shrink-0 shadow-md shadow-indigo-900/40">N</div>
            <div class="nm-sidebar-label">
              <span class="text-base font-extrabold text-white block leading-none">NovaMart</span>
              <span class="text-[11px] font-semibold text-indigo-400">Admin Console</span>
            </div>
          </a>
          <button type="button" id="admin-sidebar-toggle" title="Collapse sidebar" aria-label="Toggle sidebar" class="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800/80 transition shrink-0">
            <svg class="nm-sidebar-collapse-icon w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M11 19l-7-7 7-7m8 14l-7-7 7-7"/></svg>
          </button>
        </div>

        <nav class="flex-1 p-3 overflow-y-auto">
          ${buildNavHtml(false)}
        </nav>

        <div class="p-3 border-t border-slate-800/80 space-y-2">
          <div class="px-3 py-2 rounded-xl bg-slate-900/90 nm-user-meta">
            <p class="text-xs font-bold text-white truncate">${escapeHtml(user.full_name)}</p>
            <p class="text-[11px] text-slate-400 truncate">${escapeHtml(user.email)}</p>
          </div>
          <a href="../index.html" title="View Storefront" class="flex items-center justify-center gap-2 w-full py-2 rounded-xl bg-slate-800/90 hover:bg-slate-700 text-slate-200 text-xs font-semibold transition">
            <span class="nm-sidebar-label">View Storefront</span>
          </a>
          <button type="button" id="admin-logout-btn" title="Sign Out" class="block w-full py-2 rounded-xl text-rose-400 hover:bg-rose-950/60 text-xs font-semibold transition">
            <span class="nm-sidebar-label">Sign Out</span>
          </button>
        </div>
      `;

      document.getElementById("admin-sidebar-toggle")?.addEventListener("click", () => {
        const collapsed = sidebar.classList.toggle("nm-sidebar-collapsed");
        localStorage.setItem(SIDEBAR_COLLAPSED_KEY, collapsed ? "1" : "0");
      });

      sidebar.querySelectorAll("[data-nav-group]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const gid = btn.dataset.navGroup;
          const body = sidebar.querySelector(`[data-nav-body="${gid}"]`);
          const expanded = btn.getAttribute("aria-expanded") !== "false";
          btn.setAttribute("aria-expanded", expanded ? "false" : "true");
          body?.classList.toggle("is-collapsed", expanded);
        });
      });

      document.getElementById("admin-logout-btn")?.addEventListener("click", () => {
        clearAuthSession();
        window.location.href = "../login.html";
      });
    }

    const mobileBar = document.getElementById("admin-mobile-bar");
    if (mobileBar) {
      mobileBar.innerHTML = `
        <div class="flex items-center justify-between px-4 h-14 bg-slate-950 text-white border-b border-slate-800 lg:hidden">
          <button type="button" id="admin-mobile-drawer-open" aria-label="Open menu" class="p-2 -ml-2 rounded-lg text-slate-300 hover:text-white hover:bg-slate-800 transition">
            <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 6h16M4 12h16M4 18h16"/></svg>
          </button>
          <a href="dashboard.html" class="font-extrabold text-base">NovaMart <span class="text-indigo-400 text-xs">Admin</span></a>
          <span class="w-8"></span>
        </div>
        <div id="admin-mobile-backdrop" class="nm-mobile-drawer-backdrop lg:hidden"></div>
        <aside id="admin-mobile-drawer" class="nm-mobile-drawer-panel lg:hidden" aria-label="Mobile Navigation">
          <div class="p-4 border-b border-slate-800 flex items-center justify-between">
            <span class="font-extrabold text-base">NovaMart <span class="text-indigo-400 text-xs">Admin</span></span>
            <button type="button" id="admin-mobile-drawer-close" aria-label="Close menu" class="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800">
              <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M6 18L18 6M6 6l12 12"/></svg>
            </button>
          </div>
          <nav class="flex-1 p-3 overflow-y-auto">${buildNavHtml(true)}</nav>
          <div class="p-3 border-t border-slate-800 space-y-2">
            <a href="../index.html" class="block w-full text-center py-2 rounded-xl bg-slate-800 text-slate-200 text-xs font-semibold">View Storefront</a>
            <button type="button" id="admin-mobile-logout" class="block w-full py-2 rounded-xl text-rose-400 hover:bg-rose-950/60 text-xs font-semibold">Sign Out</button>
          </div>
        </aside>
      `;

      const backdrop = document.getElementById("admin-mobile-backdrop");
      const drawer = document.getElementById("admin-mobile-drawer");
      const toggleDrawer = (open) => {
        backdrop?.classList.toggle("is-open", open);
        drawer?.classList.toggle("is-open", open);
      };
      document.getElementById("admin-mobile-drawer-open")?.addEventListener("click", () => toggleDrawer(true));
      document.getElementById("admin-mobile-drawer-close")?.addEventListener("click", () => toggleDrawer(false));
      backdrop?.addEventListener("click", () => toggleDrawer(false));
      document.addEventListener("keydown", (e) => {
        if (e.key === "Escape") toggleDrawer(false);
      });
      document.getElementById("admin-mobile-logout")?.addEventListener("click", () => {
        clearAuthSession();
        window.location.href = "../login.html";
      });
    }

    return true;
  }

  window.NovaAdminShell = { initAdminShell };

  // =========================================================================
  // 1. DASHBOARD & REPORTS PAGE
  // =========================================================================
  async function initDashboardPage() {
    const root = document.getElementById("admin-dashboard-root");
    if (!root) return;
    if (!(await initAdminShell("dashboard"))) return;

    const chartHost = document.getElementById("dash-sales-chart");
    const lowHost = document.getElementById("dash-low-stock");
    const recentHost = document.getElementById("dash-recent-orders");
    const catRevHost = document.getElementById("dash-category-report");
    const topHost = document.getElementById("dash-top-products");

    renderChartSkeleton(chartHost, 7);
    renderTableSkeleton(lowHost, 3, 4);
    renderTableSkeleton(recentHost, 4, 4);

    let analyticsData = [];
    let chartMode = "revenue";

    function renderSalesChart() {
      if (!chartHost) return;
      const isRev = chartMode === "revenue";
      const maxVal = Math.max(1, ...analyticsData.map((d) => Number(isRev ? d.revenue : d.orders)));
      chartHost.innerHTML = analyticsData
        .map((pt, idx) => {
          const val = Number(isRev ? pt.revenue : pt.orders);
          const pct = Math.max(6, Math.round((val / maxVal) * 100));
          const label = pt.date.slice(5);
          const topLabel = isRev ? formatCurrency(pt.revenue) : `${pt.orders}`;
          return `
            <div class="nm-chart-bar-wrap flex flex-col items-center gap-2 flex-1" tabindex="0">
              <div class="nm-chart-tooltip">
                <p class="font-bold text-indigo-300">${escapeHtml(pt.date)}</p>
                <p>Revenue: <strong>${formatCurrency(pt.revenue)}</strong></p>
                <p>Orders: <strong>${pt.orders}</strong></p>
              </div>
              <span class="text-[11px] font-semibold text-slate-600">${topLabel}</span>
              <div class="w-full max-w-[44px] h-36 bg-slate-100 rounded-xl flex items-end overflow-hidden p-1">
                <div class="nm-chart-bar w-full rounded-lg bg-gradient-to-t from-indigo-600 to-indigo-400" style="height:${pct}%; animation-delay:${idx * 45}ms"></div>
              </div>
              <span class="text-[11px] text-slate-500">${label}</span>
            </div>`;
        })
        .join("");
    }

    const revBtn = document.getElementById("chart-mode-revenue");
    const ordBtn = document.getElementById("chart-mode-orders");
    const setChartMode = (mode) => {
      chartMode = mode;
      revBtn?.classList.toggle("bg-white", mode === "revenue");
      revBtn?.classList.toggle("text-indigo-700", mode === "revenue");
      revBtn?.classList.toggle("shadow-sm", mode === "revenue");
      ordBtn?.classList.toggle("bg-white", mode === "orders");
      ordBtn?.classList.toggle("text-indigo-700", mode === "orders");
      ordBtn?.classList.toggle("shadow-sm", mode === "orders");
      renderSalesChart();
    };
    revBtn?.addEventListener("click", () => setChartMode("revenue"));
    ordBtn?.addEventListener("click", () => setChartMode("orders"));

    async function loadDashboard() {
      try {
        const [dash, reports] = await Promise.all([
          apiFetch("/api/admin/dashboard"),
          apiFetch("/api/admin/reports"),
        ]);

        animateCountUp(document.getElementById("kpi-sales"), dash.total_sales, { isCurrency: true });
        animateCountUp(document.getElementById("kpi-orders"), dash.total_orders);
        animateCountUp(document.getElementById("kpi-customers"), dash.total_customers);
        animateCountUp(document.getElementById("kpi-products"), dash.total_products);
        animateCountUp(document.getElementById("kpi-aov"), reports.average_order_value, { isCurrency: true });

        analyticsData = dash.sales_analytics || [];
        renderSalesChart();

        lowHost.innerHTML = dash.low_stock_products.length
          ? dash.low_stock_products
              .map(
                (inv) => `
                <tr class="border-b border-slate-100 last:border-b-0">
                  <td class="py-3 pr-3 font-medium text-slate-900">${escapeHtml(inv.product_name)}${inv.variant_label ? ` <span class="text-xs text-slate-500">(${escapeHtml(inv.variant_label)})</span>` : ""}</td>
                  <td class="py-3 pr-3 text-xs text-slate-500">${escapeHtml(inv.variant_sku || inv.product_sku)}</td>
                  <td class="py-3 text-right"><span class="px-2 py-0.5 rounded-full bg-rose-100 text-rose-700 text-xs font-bold">${inv.available_quantity} left</span></td>
                </tr>`
              )
              .join("")
          : `<tr><td colspan="3" class="py-6 text-center text-slate-500 text-sm">All products have healthy stock levels.</td></tr>`;

        recentHost.innerHTML = dash.recent_orders.length
          ? dash.recent_orders
              .map(
                (o) => `
                <tr class="border-b border-slate-100 last:border-b-0">
                  <td class="py-3 pr-3 font-semibold text-indigo-600"><a href="orders.html" class="hover:underline">${escapeHtml(o.order_number)}</a></td>
                  <td class="py-3 pr-3 text-slate-700">${escapeHtml(o.customer_name)}</td>
                  <td class="py-3 pr-3"><span class="px-2 py-0.5 rounded-full text-xs font-semibold capitalize ${STATUS_BADGE[o.status] || "bg-slate-100"}">${escapeHtml(o.status)}</span></td>
                  <td class="py-3 text-right font-bold text-slate-900">${formatCurrency(o.total_amount)}</td>
                </tr>`
              )
              .join("")
          : `<tr><td colspan="4" class="py-6 text-center text-slate-500 text-sm">No orders yet.</td></tr>`;

        const maxCatRev = Math.max(1, ...(reports.revenue_by_category || []).map((c) => Number(c.revenue)));
        catRevHost.innerHTML = reports.revenue_by_category.length
          ? reports.revenue_by_category
              .map((c, idx) => {
                const w = Math.max(6, Math.round((Number(c.revenue) / maxCatRev) * 100));
                return `
                  <div class="py-2.5 border-b border-slate-100 last:border-b-0 space-y-1.5 text-sm">
                    <div class="flex items-center justify-between">
                      <span class="font-medium text-slate-800">${escapeHtml(c.category_name)}</span>
                      <span class="text-slate-500 text-xs">${c.units_sold} units &bull; <strong class="text-slate-900">${formatCurrency(c.revenue)}</strong></span>
                    </div>
                    <div class="h-1.5 w-full rounded-full bg-slate-100 overflow-hidden">
                      <div class="nm-progress-fill h-full rounded-full bg-indigo-500" style="width:${w}%; animation-delay:${idx * 50}ms"></div>
                    </div>
                  </div>`;
              })
              .join("")
          : `<p class="text-sm text-slate-500">No sales recorded yet.</p>`;

        topHost.innerHTML = reports.top_products.length
          ? reports.top_products
              .map(
                (p) => `
                <div class="flex items-center justify-between py-2.5 border-b border-slate-100 last:border-b-0 text-sm">
                  <span class="font-medium text-slate-800 truncate pr-3">${escapeHtml(p.name)}</span>
                  <span class="text-slate-500 text-xs shrink-0">${p.sales_count} sold &bull; <strong class="text-slate-900">${formatCurrency(p.revenue)}</strong></span>
                </div>`
              )
              .join("")
          : `<p class="text-sm text-slate-500">No product sales recorded yet.</p>`;
      } catch (err) {
        showToast(err.message, "error");
        renderErrorState(chartHost, { title: "Unable to load analytics", message: err.message, onRetry: loadDashboard });
      }
    }

    await loadDashboard();
  }

  // =========================================================================
  // 2. PRODUCTS, IMAGES, VARIANTS & INVENTORY PAGE
  // =========================================================================
  function flattenCategories(tree, depth = 0) {
    const out = [];
    for (const c of tree) {
      out.push({ id: c.id, name: `${"— ".repeat(depth)}${c.name}` });
      if (c.subcategories?.length) {
        out.push(...flattenCategories(c.subcategories, depth + 1));
      }
    }
    return out;
  }

  async function initProductsPage() {
    if (!document.getElementById("admin-products-root")) return;
    if (!(await initAdminShell("products"))) return;

    let flatCats = [];
    let currentEditingProductId = null;

    async function loadCategoriesDropdown() {
      const tree = await apiFetch("/api/admin/categories");
      flatCats = flattenCategories(tree);
      const select = document.getElementById("prod-category-id");
      if (select) {
        select.innerHTML = flatCats
          .map((c) => `<option value="${c.id}">${escapeHtml(c.name)}</option>`)
          .join("");
      }
    }

    async function loadProductsTable() {
      const search = document.getElementById("adm-prod-search")?.value.trim() || "";
      const qs = new URLSearchParams({ page: "1", page_size: "100" });
      const categoryId = new URLSearchParams(window.location.search).get("category_id");
      if (categoryId) qs.set("category_id", categoryId);
      if (search) qs.set("search", search);
      const data = await apiFetch(`/api/admin/products?${qs.toString()}`);
      const tbody = document.getElementById("adm-products-tbody");
      tbody.innerHTML = data.items.length
        ? data.items
            .map(
              (p) => `
              <tr class="border-b border-slate-100 hover:bg-slate-50/70">
                <td class="py-3 px-4">
                  <div class="flex items-center gap-3">
                    <img src="${escapeHtml(resolveImageUrl(p.primary_image))}" alt="" class="w-11 h-11 rounded-lg object-cover bg-slate-100 border border-slate-200 shrink-0" />
                    <div>
                      <p class="font-semibold text-slate-900 text-sm">${escapeHtml(p.name)}</p>
                      <p class="text-xs text-slate-500">SKU: ${escapeHtml(p.sku)} &bull; ${escapeHtml(p.category?.name || "")}</p>
                    </div>
                  </div>
                </td>
                <td class="py-3 px-4 text-sm">
                  <span class="font-bold text-slate-900">${formatCurrency(p.effective_price)}</span>
                  ${p.discount_price ? `<span class="block text-xs text-slate-400 line-through">${formatCurrency(p.price)}</span>` : ""}
                </td>
                <td class="py-3 px-4 text-sm font-semibold ${p.available_stock <= 5 ? "text-rose-600" : "text-slate-700"}">${p.available_stock}</td>
                <td class="py-3 px-4"><span class="px-2.5 py-1 rounded-full text-xs font-semibold ${p.available_stock > 0 ? "bg-emerald-100 text-emerald-700" : "bg-rose-100 text-rose-700"}">${p.available_stock > 0 ? "Available" : "Out of stock"}</span></td>
                <td class="py-3 px-4">
                  <button type="button" data-toggle-prod="${p.id}" data-active="${p.is_active}" class="px-2.5 py-1 rounded-full text-xs font-semibold ${
                    p.is_active ? "bg-emerald-100 text-emerald-700" : "bg-slate-200 text-slate-600"
                  }">${p.is_active ? "Active" : "Inactive"}</button>
                </td>
                <td class="py-3 px-4 text-right space-x-2 whitespace-nowrap">
                  <button type="button" data-manage-prod="${p.id}" class="px-3 py-1.5 rounded-lg bg-slate-100 hover:bg-indigo-50 hover:text-indigo-600 text-xs font-semibold">View / Edit / Media / Variants</button>
                  <button type="button" data-del-prod="${p.id}" class="px-3 py-1.5 rounded-lg text-xs font-semibold text-rose-600 hover:bg-rose-50">Delete</button>
                </td>
              </tr>`
            )
            .join("")
        : `<tr><td colspan="6" class="py-8 text-center text-slate-500 text-sm">No products found.</td></tr>`;
    }

    async function loadInventoryTable() {
      const rows = await apiFetch("/api/admin/inventory");
      const tbody = document.getElementById("adm-inventory-tbody");
      tbody.innerHTML = rows
        .map(
          (inv) => `
          <tr class="border-b border-slate-100">
            <td class="py-3 px-4 text-sm font-medium text-slate-900">${escapeHtml(inv.product_name)}${inv.variant_label ? ` <span class="text-xs text-slate-500">(${escapeHtml(inv.variant_label)})</span>` : ""}</td>
            <td class="py-3 px-4 text-xs text-slate-500">${escapeHtml(inv.variant_sku || inv.product_sku)}</td>
            <td class="py-3 px-4">
              <input type="number" min="0" value="${inv.quantity}" data-inv-qty="${inv.id}" class="w-20 px-2.5 py-1 rounded-lg border border-slate-200 text-sm" />
            </td>
            <td class="py-3 px-4">
              <input type="number" min="0" value="${inv.low_stock_threshold}" data-inv-thresh="${inv.id}" class="w-20 px-2.5 py-1 rounded-lg border border-slate-200 text-sm" />
            </td>
            <td class="py-3 px-4 text-right">
              <button type="button" data-save-inv="${inv.id}" class="px-3 py-1.5 rounded-lg bg-slate-900 hover:bg-indigo-600 text-white text-xs font-semibold transition">Save</button>
            </td>
          </tr>`
        )
        .join("");
    }

    function openProductModal(product = null) {
      const modal = document.getElementById("prod-modal");
      const form = document.getElementById("prod-form");
      const extras = document.getElementById("prod-media-variants-panel");
      form.reset();

      if (product) {
        currentEditingProductId = product.id;
        document.getElementById("prod-modal-title").textContent = `Edit Product: ${product.name}`;
        document.getElementById("prod-name").value = product.name;
        document.getElementById("prod-sku").value = product.sku;
        document.getElementById("prod-category-id").value = String(product.category.id);
        document.getElementById("prod-brand").value = product.brand || "";
        document.getElementById("prod-price").value = product.price;
        document.getElementById("prod-discount").value = product.discount_price || "";
        document.getElementById("prod-stock").value = product.available_stock;
        document.getElementById("prod-short-desc").value = product.short_description || "";
        document.getElementById("prod-desc").value = product.description || "";
        document.getElementById("prod-featured").checked = product.is_featured;
        document.getElementById("prod-trending").checked = product.is_trending;
        document.getElementById("prod-bestseller").checked = product.is_best_seller;
        document.getElementById("prod-active").checked = product.is_active;
        document.getElementById("prod-initial-img-row").classList.add("hidden");
        extras.classList.remove("hidden");
        renderModalExtras(product);
      } else {
        currentEditingProductId = null;
        document.getElementById("prod-modal-title").textContent = "Add New Product";
        document.getElementById("prod-active").checked = true;
        document.getElementById("prod-initial-img-row").classList.remove("hidden");
        extras.classList.add("hidden");
      }

      modal.classList.remove("hidden");
    }

    function renderModalExtras(product) {
      const imgList = document.getElementById("prod-modal-images");
      imgList.innerHTML = product.images?.length
        ? product.images
            .map(
              (img) => `
              <div class="relative group rounded-xl overflow-hidden border border-slate-200 aspect-square bg-slate-100">
                <img src="${escapeHtml(resolveImageUrl(img.image_url))}" class="w-full h-full object-cover" />
                <button type="button" data-del-img="${img.id}" class="absolute top-1 right-1 w-6 h-6 rounded-full bg-rose-600 text-white text-xs font-bold opacity-90 hover:opacity-100">&times;</button>
              </div>`
            )
            .join("")
        : `<p class="col-span-full text-xs text-slate-500">No images uploaded yet.</p>`;

      const varList = document.getElementById("prod-modal-variants");
      varList.innerHTML = product.variants?.length
        ? product.variants
            .map(
              (v) => `
              <div class="flex items-center justify-between gap-2 p-2.5 rounded-xl bg-slate-50 border border-slate-200 text-xs">
                <div>
                  <strong class="text-slate-900">${escapeHtml(v.sku)}</strong>
                  <span class="text-slate-600 ml-2">${escapeHtml([v.size, v.color].filter(Boolean).join(" / ") || "Standard")}</span>
                  <span class="text-indigo-600 ml-2">Stock: ${v.available_stock}</span>
                </div>
                <button type="button" data-del-var="${v.id}" class="text-rose-600 font-semibold hover:underline">Delete</button>
              </div>`
            )
            .join("")
        : `<p class="text-xs text-slate-500">No variants configured (uses product-level stock).</p>`;
    }

    await loadCategoriesDropdown();
    await Promise.all([loadProductsTable(), loadInventoryTable()]);

    document.getElementById("adm-prod-search-btn")?.addEventListener("click", loadProductsTable);
    document.getElementById("adm-new-prod-btn")?.addEventListener("click", () => openProductModal(null));
    document.getElementById("prod-modal-close")?.addEventListener("click", () => {
      document.getElementById("prod-modal").classList.add("hidden");
    });

    document.getElementById("prod-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const discountVal = document.getElementById("prod-discount").value.trim();
      const payload = {
        category_id: Number(document.getElementById("prod-category-id").value),
        name: document.getElementById("prod-name").value.trim(),
        sku: document.getElementById("prod-sku").value.trim(),
        brand: document.getElementById("prod-brand").value.trim() || null,
        price: document.getElementById("prod-price").value,
        discount_price: discountVal || null,
        stock_quantity: Number(document.getElementById("prod-stock").value || 0),
        short_description: document.getElementById("prod-short-desc").value.trim() || null,
        description: document.getElementById("prod-desc").value.trim() || null,
        is_featured: document.getElementById("prod-featured").checked,
        is_trending: document.getElementById("prod-trending").checked,
        is_best_seller: document.getElementById("prod-bestseller").checked,
        is_active: document.getElementById("prod-active").checked,
      };

      try {
        if (currentEditingProductId) {
          if (!discountVal) payload.clear_discount_price = true;
          await apiFetch(`/api/admin/products/${currentEditingProductId}`, {
            method: "PUT",
            body: JSON.stringify(payload),
          });
          showToast("Product updated!", "success");
        } else {
          const initialImgUrl = document.getElementById("prod-initial-img").value.trim();
          if (initialImgUrl) {
            payload.images = [{ image_url: initialImgUrl, is_primary: true }];
          }
          await apiFetch("/api/admin/products", {
            method: "POST",
            body: JSON.stringify(payload),
          });
          showToast("Product created!", "success");
        }
        document.getElementById("prod-modal").classList.add("hidden");
        await Promise.all([loadProductsTable(), loadInventoryTable()]);
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    document.getElementById("adm-products-tbody")?.addEventListener("click", async (e) => {
      const toggleBtn = e.target.closest("[data-toggle-prod]");
      const editBtn = e.target.closest("[data-manage-prod]");
      const delBtn = e.target.closest("[data-del-prod]");

      try {
        if (toggleBtn) {
          const id = toggleBtn.getAttribute("data-toggle-prod");
          const curr = toggleBtn.getAttribute("data-active") === "true";
          await apiFetch(`/api/admin/products/${id}`, {
            method: "PUT",
            body: JSON.stringify({ is_active: !curr }),
          });
          showToast(`Product ${!curr ? "activated" : "deactivated"}.`, "info");
          loadProductsTable();
        } else if (editBtn) {
          const id = editBtn.getAttribute("data-manage-prod");
          const detail = await apiFetch(`/api/admin/products/${id}`);
          if (detail) openProductModal(detail);
        } else if (delBtn) {
          if (!confirm("Delete this product? Products with order history will be safely deactivated.")) return;
          const res = await apiFetch(`/api/admin/products/${delBtn.getAttribute("data-del-prod")}`, {
            method: "DELETE",
          });
          showToast(res.message, "info");
          await Promise.all([loadProductsTable(), loadInventoryTable()]);
        }
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    document.getElementById("prod-upload-img-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!currentEditingProductId) return;
      const fd = new FormData();
      const fileInput = document.getElementById("prod-img-file");
      const urlInput = document.getElementById("prod-img-url");
      if (fileInput.files[0]) {
        fd.append("file", fileInput.files[0]);
      } else if (urlInput.value.trim()) {
        fd.append("image_url", urlInput.value.trim());
      } else {
        showToast("Choose an image file or enter an image URL.", "warning");
        return;
      }
      fd.append("is_primary", String(document.getElementById("prod-img-primary").checked));

      try {
        await apiFetch(`/api/admin/products/${currentEditingProductId}/images`, {
          method: "POST",
          body: fd,
        });
        e.target.reset();
        showToast("Image uploaded!", "success");
        const detail = await apiFetch(`/api/admin/products/${currentEditingProductId}`);
        renderModalExtras(detail);
        loadProductsTable();
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    document.getElementById("prod-modal-images")?.addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-del-img]");
      if (!btn || !currentEditingProductId) return;
      try {
        await apiFetch(`/api/admin/products/${currentEditingProductId}/images/${btn.getAttribute("data-del-img")}`, {
          method: "DELETE",
        });
        const detail = await apiFetch(`/api/admin/products/${currentEditingProductId}`);
        renderModalExtras(detail);
        loadProductsTable();
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    document.getElementById("prod-add-variant-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!currentEditingProductId) return;
      try {
        await apiFetch(`/api/admin/products/${currentEditingProductId}/variants`, {
          method: "POST",
          body: JSON.stringify({
            sku: document.getElementById("var-sku").value.trim(),
            size: document.getElementById("var-size").value.trim() || null,
            color: document.getElementById("var-color").value.trim() || null,
            color_hex: document.getElementById("var-hex").value.trim() || null,
            stock_quantity: Number(document.getElementById("var-stock").value || 0),
          }),
        });
        e.target.reset();
        showToast("Variant added!", "success");
        const detail = await apiFetch(`/api/admin/products/${currentEditingProductId}`);
        renderModalExtras(detail);
        await Promise.all([loadProductsTable(), loadInventoryTable()]);
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    document.getElementById("prod-modal-variants")?.addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-del-var]");
      if (!btn || !currentEditingProductId) return;
      try {
        await apiFetch(`/api/admin/variants/${btn.getAttribute("data-del-var")}`, { method: "DELETE" });
        const detail = await apiFetch(`/api/admin/products/${currentEditingProductId}`);
        renderModalExtras(detail);
        await Promise.all([loadProductsTable(), loadInventoryTable()]);
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    document.getElementById("adm-inventory-tbody")?.addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-save-inv]");
      if (!btn) return;
      const invId = btn.getAttribute("data-save-inv");
      const qty = Number(document.querySelector(`[data-inv-qty="${invId}"]`).value);
      const thresh = Number(document.querySelector(`[data-inv-thresh="${invId}"]`).value);
      try {
        await apiFetch(`/api/admin/inventory/${invId}`, {
          method: "PATCH",
          body: JSON.stringify({ quantity: qty, low_stock_threshold: thresh }),
        });
        showToast("Inventory updated!", "success");
        loadProductsTable();
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  }

  // =========================================================================
  // 3. CATEGORIES PAGE
  // =========================================================================
  async function initCategoriesPage() {
    if (!document.getElementById("admin-categories-root")) return;
    if (!(await initAdminShell("categories"))) return;

    let editingCatId = null;

    async function loadCategories() {
      const tree = await apiFetch("/api/admin/categories");
      const parentSelect = document.getElementById("cat-parent-id");
      parentSelect.innerHTML =
        `<option value="">None (Top-level Category)</option>` +
        tree.map((c) => `<option value="${c.id}">${escapeHtml(c.name)}</option>`).join("");

      const tbody = document.getElementById("adm-categories-tbody");
      const rows = [];
      for (const c of tree) {
        rows.push({ ...c, depth: 0 });
        for (const sub of c.subcategories || []) {
          rows.push({ ...sub, depth: 1 });
        }
      }

      tbody.innerHTML = rows
        .map(
          (c) => `
          <tr class="border-b border-slate-100 hover:bg-slate-50">
            <td class="py-3 px-4">
              <div class="flex items-center gap-3 min-w-[190px]">
                <img src="${escapeHtml(resolveImageUrl(c.image_url))}" alt="" loading="lazy" class="w-10 h-10 rounded-lg object-cover bg-slate-100 border border-slate-200 shrink-0" />
                <div class="min-w-0">
                  <p class="font-semibold text-slate-900 text-sm">${c.depth ? '<span class="text-slate-400 mr-2">&lfloor;</span>' : ""}${escapeHtml(c.name)}</p>
                  <p class="text-xs text-slate-500 truncate">${escapeHtml(c.slug)}</p>
                </div>
              </div>
            </td>
            <td class="py-3 px-4 text-xs text-slate-600 max-w-sm"><p class="line-clamp-2">${escapeHtml(c.description || "No description provided.")}</p></td>
            <td class="py-3 px-4 text-sm text-slate-700">${c.product_count}</td>
            <td class="py-3 px-4"><span class="px-2 py-0.5 rounded-full text-xs font-semibold ${c.is_active ? "bg-emerald-100 text-emerald-700" : "bg-slate-200 text-slate-600"}">${c.is_active ? "Active" : "Hidden"}</span></td>
            <td class="py-3 px-4 text-right space-x-2">
              <a href="products.html?category_id=${c.id}" class="inline-flex px-3 py-1.5 rounded-lg border border-slate-200 hover:bg-slate-100 text-xs font-semibold">View Products</a>
              <button type="button" data-edit-cat='${escapeHtml(JSON.stringify({ id: c.id, name: c.name, slug: c.slug, parent_id: c.parent_id, description: c.description || "", image_url: c.image_url || "", sort_order: c.sort_order, is_active: c.is_active }))}' class="px-3 py-1.5 rounded-lg bg-slate-100 hover:bg-indigo-50 text-xs font-semibold">Edit</button>
              <button type="button" data-del-cat="${c.id}" class="px-3 py-1.5 rounded-lg text-xs font-semibold text-rose-600 hover:bg-rose-50">Delete</button>
            </td>
          </tr>`
        )
        .join("");
    }

    await loadCategories();

    document.getElementById("cat-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const parentVal = document.getElementById("cat-parent-id").value;
      const payload = {
        name: document.getElementById("cat-name").value.trim(),
        slug: document.getElementById("cat-slug").value.trim() || null,
        parent_id: parentVal ? Number(parentVal) : null,
        description: document.getElementById("cat-desc").value.trim() || null,
        image_url: document.getElementById("cat-img").value.trim() || null,
        sort_order: Number(document.getElementById("cat-order").value || 0),
        is_active: document.getElementById("cat-active").checked,
      };
      try {
        if (editingCatId) {
          await apiFetch(`/api/admin/categories/${editingCatId}`, {
            method: "PUT",
            body: JSON.stringify(payload),
          });
          showToast("Category updated!", "success");
        } else {
          await apiFetch("/api/admin/categories", {
            method: "POST",
            body: JSON.stringify(payload),
          });
          showToast("Category created!", "success");
        }
        editingCatId = null;
        document.getElementById("cat-form-title").textContent = "Create Category / Subcategory";
        e.target.reset();
        document.getElementById("cat-active").checked = true;
        await loadCategories();
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    document.getElementById("cat-reset-btn")?.addEventListener("click", () => {
      editingCatId = null;
      document.getElementById("cat-form-title").textContent = "Create Category / Subcategory";
      document.getElementById("cat-form").reset();
      document.getElementById("cat-active").checked = true;
    });

    document.getElementById("adm-categories-tbody")?.addEventListener("click", async (e) => {
      const editBtn = e.target.closest("[data-edit-cat]");
      const delBtn = e.target.closest("[data-del-cat]");
      if (editBtn) {
        const c = JSON.parse(editBtn.getAttribute("data-edit-cat"));
        editingCatId = c.id;
        document.getElementById("cat-form-title").textContent = `Edit Category: ${c.name}`;
        document.getElementById("cat-name").value = c.name;
        document.getElementById("cat-slug").value = c.slug;
        document.getElementById("cat-parent-id").value = c.parent_id ? String(c.parent_id) : "";
        document.getElementById("cat-desc").value = c.description;
        document.getElementById("cat-img").value = c.image_url;
        document.getElementById("cat-order").value = c.sort_order;
        document.getElementById("cat-active").checked = c.is_active;
      } else if (delBtn) {
        if (!confirm("Delete this category?")) return;
        try {
          await apiFetch(`/api/admin/categories/${delBtn.getAttribute("data-del-cat")}`, { method: "DELETE" });
          showToast("Category deleted.", "info");
          await loadCategories();
        } catch (err) {
          showToast(err.message, "error");
        }
      }
    });
  }

  // =========================================================================
  // 4. ORDERS MANAGEMENT PAGE
  // =========================================================================
  async function initOrdersPage() {
    if (!document.getElementById("admin-orders-root")) return;
    if (!(await initAdminShell("orders"))) return;

    let selectedOrderId = null;

    async function loadOrders() {
      const statusFilter = document.getElementById("adm-order-status-filter").value;
      const search = document.getElementById("adm-order-search").value.trim();
      const qs = new URLSearchParams({ page: "1", page_size: "50" });
      if (statusFilter) qs.set("status", statusFilter);
      if (search) qs.set("search", search);

      const data = await apiFetch(`/api/admin/orders?${qs.toString()}`);
      const tbody = document.getElementById("adm-orders-tbody");
      tbody.innerHTML = data.items.length
        ? data.items
            .map(
              (o) => `
              <tr class="border-b border-slate-100 hover:bg-slate-50">
                <td class="py-3 px-4 font-bold text-slate-900 text-sm">${escapeHtml(o.order_number)}</td>
                <td class="py-3 px-4 text-sm">
                  <p class="font-medium text-slate-900">${escapeHtml(o.customer_name)}</p>
                  <p class="text-xs text-slate-500">${escapeHtml(o.customer_email)}</p>
                </td>
                <td class="py-3 px-4 text-xs text-slate-500">${new Date(o.created_at).toLocaleDateString()}</td>
                <td class="py-3 px-4"><span class="px-2.5 py-1 rounded-full text-xs font-semibold capitalize ${STATUS_BADGE[o.status] || "bg-slate-100"}">${escapeHtml(o.status)}</span></td>
                <td class="py-3 px-4 text-xs font-semibold uppercase text-slate-600">${escapeHtml(o.payment_method)} (${escapeHtml(o.payment_status)})</td>
                <td class="py-3 px-4 font-bold text-slate-900 text-sm">${formatCurrency(o.total_amount)}</td>
                <td class="py-3 px-4 text-right">
                  <button type="button" data-open-order="${o.id}" class="px-3 py-1.5 rounded-lg bg-slate-900 hover:bg-indigo-600 text-white text-xs font-semibold transition">Manage</button>
                </td>
              </tr>`
            )
            .join("")
        : `<tr><td colspan="7" class="py-8 text-center text-slate-500 text-sm">No orders match your filter.</td></tr>`;
    }

    await loadOrders();

    document.getElementById("adm-order-filter-btn")?.addEventListener("click", loadOrders);
    document.getElementById("adm-order-status-filter")?.addEventListener("change", loadOrders);
    document.getElementById("order-modal-close")?.addEventListener("click", () => {
      document.getElementById("order-modal").classList.add("hidden");
    });

    document.getElementById("adm-orders-tbody")?.addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-open-order]");
      if (!btn) return;
      selectedOrderId = btn.getAttribute("data-open-order");
      try {
        const order = await apiFetch(`/api/admin/orders/${selectedOrderId}`);
        document.getElementById("ord-modal-title").textContent = `Order ${order.order_number}`;
        document.getElementById("ord-modal-customer").innerHTML = `
          <p><strong>${escapeHtml(order.customer_name)}</strong> (${escapeHtml(order.customer_email)})</p>
          <p>${escapeHtml(order.customer_phone)}</p>
          <p>${escapeHtml(order.shipping_address)}, ${escapeHtml(order.shipping_city)} ${escapeHtml(order.shipping_postal_code)}</p>
        `;
        document.getElementById("ord-modal-items").innerHTML = order.items
          .map(
            (i) => `
            <div class="flex justify-between py-2 border-b border-slate-100 text-xs">
              <span>${escapeHtml(i.product_name)} ${i.variant_label ? `(${escapeHtml(i.variant_label)})` : ""} &times; ${i.quantity}</span>
              <strong>${formatCurrency(i.line_total)}</strong>
            </div>`
          )
          .join("");
        document.getElementById("ord-status-select").value = order.status;
        document.getElementById("ord-pay-select").value = order.payment_status;
        document.getElementById("ord-tracking-input").value = order.tracking_number || "";
        document.getElementById("order-modal").classList.remove("hidden");
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    document.getElementById("ord-update-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!selectedOrderId) return;
      try {
        await apiFetch(`/api/admin/orders/${selectedOrderId}/status`, {
          method: "PATCH",
          body: JSON.stringify({
            status: document.getElementById("ord-status-select").value,
            payment_status: document.getElementById("ord-pay-select").value,
            tracking_number: document.getElementById("ord-tracking-input").value.trim() || null,
          }),
        });
        showToast("Order updated!", "success");
        document.getElementById("order-modal").classList.add("hidden");
        loadOrders();
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  }

  // =========================================================================
  // 5. CUSTOMERS PAGE
  // =========================================================================
  async function initCustomersPage() {
    if (!document.getElementById("admin-customers-root")) return;
    if (!(await initAdminShell("customers"))) return;

    async function loadCustomers() {
      const search = document.getElementById("adm-cust-search").value.trim();
      const qs = search ? `?search=${encodeURIComponent(search)}` : "";
      const list = await apiFetch(`/api/admin/customers${qs}`);
      const tbody = document.getElementById("adm-customers-tbody");
      tbody.innerHTML = list.length
        ? list
            .map(
              (c) => `
              <tr class="border-b border-slate-100 hover:bg-slate-50">
                <td class="py-3 px-4 font-semibold text-slate-900 text-sm">${escapeHtml(c.full_name)}</td>
                <td class="py-3 px-4 text-sm text-slate-600">${escapeHtml(c.email)}</td>
                <td class="py-3 px-4 text-sm text-slate-700">${c.order_count}</td>
                <td class="py-3 px-4 text-sm font-bold text-slate-900">${formatCurrency(c.total_spent)}</td>
                <td class="py-3 px-4">
                  <span class="px-2.5 py-1 rounded-full text-xs font-semibold ${c.is_active ? "bg-emerald-100 text-emerald-700" : "bg-rose-100 text-rose-700"}">${c.is_active ? "Active" : "Deactivated"}</span>
                </td>
                <td class="py-3 px-4 text-right space-x-2">
                  <button type="button" data-cust-detail="${c.id}" class="px-3 py-1.5 rounded-lg bg-slate-100 hover:bg-indigo-50 text-xs font-semibold">History</button>
                  <button type="button" data-cust-toggle="${c.id}" data-active="${c.is_active}" class="px-3 py-1.5 rounded-lg text-xs font-semibold ${
                    c.is_active ? "text-rose-600 hover:bg-rose-50" : "text-emerald-600 hover:bg-emerald-50"
                  }">${c.is_active ? "Deactivate" : "Activate"}</button>
                </td>
              </tr>`
            )
            .join("")
        : `<tr><td colspan="6" class="py-8 text-center text-slate-500 text-sm">No customers found.</td></tr>`;
    }

    await loadCustomers();

    document.getElementById("adm-cust-search-btn")?.addEventListener("click", loadCustomers);
    document.getElementById("cust-modal-close")?.addEventListener("click", () => {
      document.getElementById("cust-modal").classList.add("hidden");
    });

    document.getElementById("adm-customers-tbody")?.addEventListener("click", async (e) => {
      const detailBtn = e.target.closest("[data-cust-detail]");
      const toggleBtn = e.target.closest("[data-cust-toggle]");
      try {
        if (detailBtn) {
          const data = await apiFetch(`/api/admin/customers/${detailBtn.getAttribute("data-cust-detail")}`);
          document.getElementById("cust-modal-name").textContent = `${data.customer.full_name} (${data.customer.email})`;
          document.getElementById("cust-modal-orders").innerHTML = data.orders.length
            ? data.orders
                .map(
                  (o) => `
                  <div class="flex items-center justify-between py-2.5 border-b border-slate-100 text-xs">
                    <div>
                      <strong class="text-slate-900">${escapeHtml(o.order_number)}</strong>
                      <span class="text-slate-500 ml-2">${new Date(o.created_at).toLocaleDateString()}</span>
                    </div>
                    <div class="flex items-center gap-3">
                      <span class="capitalize font-semibold">${escapeHtml(o.status)}</span>
                      <strong>${formatCurrency(o.total_amount)}</strong>
                    </div>
                  </div>`
                )
                .join("")
            : `<p class="text-sm text-slate-500 py-4">No orders placed by this customer yet.</p>`;
          document.getElementById("cust-modal").classList.remove("hidden");
        } else if (toggleBtn) {
          const id = toggleBtn.getAttribute("data-cust-toggle");
          const curr = toggleBtn.getAttribute("data-active") === "true";
          await apiFetch(`/api/admin/customers/${id}/status`, {
            method: "PATCH",
            body: JSON.stringify({ is_active: !curr }),
          });
          showToast(`Customer ${!curr ? "activated" : "deactivated"}.`, "info");
          loadCustomers();
        }
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  }

  // =========================================================================
  // 6. COUPONS PAGE
  // =========================================================================
  async function initCouponsPage() {
    if (!document.getElementById("admin-coupons-root")) return;
    if (!(await initAdminShell("coupons"))) return;

    async function loadCoupons() {
      const list = await apiFetch("/api/admin/coupons");
      const tbody = document.getElementById("adm-coupons-tbody");
      tbody.innerHTML = list.length
        ? list
            .map(
              (c) => `
              <tr class="border-b border-slate-100">
                <td class="py-3 px-4 font-bold text-indigo-600 text-sm">${escapeHtml(c.code)}</td>
                <td class="py-3 px-4 text-sm">${c.discount_type === "percentage" ? `${c.discount_value}%` : formatCurrency(c.discount_value)}</td>
                <td class="py-3 px-4 text-sm">${formatCurrency(c.min_order_amount)}</td>
                <td class="py-3 px-4 text-sm">${c.used_count} / ${c.usage_limit || "&infin;"}</td>
                <td class="py-3 px-4"><span class="px-2 py-0.5 rounded-full text-xs font-semibold ${c.is_active ? "bg-emerald-100 text-emerald-700" : "bg-slate-200"}">${c.is_active ? "Active" : "Inactive"}</span></td>
                <td class="py-3 px-4 text-right space-x-2">
                  <button type="button" data-toggle-cpn="${c.id}" data-active="${c.is_active}" class="text-xs font-semibold text-indigo-600 hover:underline">${c.is_active ? "Disable" : "Enable"}</button>
                  <button type="button" data-del-cpn="${c.id}" class="text-xs font-semibold text-rose-600 hover:underline">Delete</button>
                </td>
              </tr>`
            )
            .join("")
        : `<tr><td colspan="6" class="py-8 text-center text-slate-500 text-sm">No coupons created yet.</td></tr>`;
    }

    await loadCoupons();

    document.getElementById("cpn-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await apiFetch("/api/admin/coupons", {
          method: "POST",
          body: JSON.stringify({
            code: document.getElementById("cpn-code").value.trim(),
            description: document.getElementById("cpn-desc").value.trim() || null,
            discount_type: document.getElementById("cpn-type").value,
            discount_value: document.getElementById("cpn-val").value,
            min_order_amount: document.getElementById("cpn-min").value || "0",
            usage_limit: document.getElementById("cpn-limit").value ? Number(document.getElementById("cpn-limit").value) : null,
          }),
        });
        e.target.reset();
        showToast("Coupon created!", "success");
        loadCoupons();
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    document.getElementById("adm-coupons-tbody")?.addEventListener("click", async (e) => {
      const tog = e.target.closest("[data-toggle-cpn]");
      const del = e.target.closest("[data-del-cpn]");
      try {
        if (tog) {
          const curr = tog.getAttribute("data-active") === "true";
          await apiFetch(`/api/admin/coupons/${tog.getAttribute("data-toggle-cpn")}`, {
            method: "PUT",
            body: JSON.stringify({ is_active: !curr }),
          });
          loadCoupons();
        } else if (del) {
          await apiFetch(`/api/admin/coupons/${del.getAttribute("data-del-cpn")}`, { method: "DELETE" });
          showToast("Coupon deleted.", "info");
          loadCoupons();
        }
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  }

  // =========================================================================
  // 7. REVIEWS MODERATION PAGE
  // =========================================================================
  async function initReviewsPage() {
    if (!document.getElementById("admin-reviews-root")) return;
    if (!(await initAdminShell("reviews"))) return;

    async function loadReviews() {
      const list = await apiFetch("/api/admin/reviews");
      const host = document.getElementById("adm-reviews-list");
      host.innerHTML = list.length
        ? list
            .map(
              (r) => `
              <div class="bg-white rounded-2xl border border-slate-200 p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                <div class="space-y-1">
                  <div class="flex items-center gap-2.5">
                    <span class="font-bold text-slate-900 text-sm">${escapeHtml(r.author_name)}</span>
                    ${renderStars(r.rating)}
                    <span class="px-2 py-0.5 rounded-full text-[11px] font-semibold ${r.is_approved ? "bg-emerald-100 text-emerald-700" : "bg-amber-100 text-amber-800"}">${r.is_approved ? "Approved" : "Hidden"}</span>
                  </div>
                  ${r.title ? `<p class="font-semibold text-slate-800 text-sm">${escapeHtml(r.title)}</p>` : ""}
                  <p class="text-xs text-slate-600">${escapeHtml(r.comment || "")}</p>
                </div>
                <div class="flex items-center gap-2 shrink-0">
                  <button type="button" data-mod-rev="${r.id}" data-approved="${r.is_approved}" class="px-3 py-1.5 rounded-lg bg-slate-100 hover:bg-indigo-50 text-xs font-semibold">${r.is_approved ? "Hide" : "Approve"}</button>
                  <button type="button" data-del-rev="${r.id}" class="px-3 py-1.5 rounded-lg text-rose-600 hover:bg-rose-50 text-xs font-semibold">Delete</button>
                </div>
              </div>`
            )
            .join("")
        : `<p class="text-sm text-slate-500 py-8 text-center">No customer reviews submitted yet.</p>`;
    }

    await loadReviews();

    document.getElementById("adm-reviews-list")?.addEventListener("click", async (e) => {
      const mod = e.target.closest("[data-mod-rev]");
      const del = e.target.closest("[data-del-rev]");
      try {
        if (mod) {
          const curr = mod.getAttribute("data-approved") === "true";
          await apiFetch(`/api/admin/reviews/${mod.getAttribute("data-mod-rev")}`, {
            method: "PATCH",
            body: JSON.stringify({ is_approved: !curr }),
          });
          loadReviews();
        } else if (del) {
          await apiFetch(`/api/admin/reviews/${del.getAttribute("data-del-rev")}`, { method: "DELETE" });
          showToast("Review deleted.", "info");
          loadReviews();
        }
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    initDashboardPage();
    initProductsPage();
    initCategoriesPage();
    initOrdersPage();
    initCustomersPage();
    initCouponsPage();
    initReviewsPage();
  });
})();
