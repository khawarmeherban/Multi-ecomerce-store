/**
 * Shared Navigation Bar, Category Bar, Footer, Product Card Renderer & Quick Actions
 */

(function (global) {
  "use strict";

  const {
    apiFetch,
    getCurrentUser,
    clearAuthSession,
    resolveImageUrl,
    formatCurrency,
    escapeHtml,
    renderStars,
    showToast,
  } = global.NovaAPI;

  async function refreshCartBadge() {
    const badges = document.querySelectorAll("[data-cart-badge]");
    if (!badges.length) return;
    try {
      const cart = await apiFetch("/api/cart", { skipAuthClear: true });
      const count = cart?.item_count || 0;
      badges.forEach((el) => {
        const prev = Number(el.textContent || 0);
        el.textContent = String(count);
        el.classList.toggle("hidden", count === 0);
        if (count > 0 && count !== prev) {
          el.classList.remove("badge-pop");
          void el.offsetWidth;
          el.classList.add("badge-pop");
        }
      });
    } catch {
      // Ignore badge load error if backend offline
    }
  }

  async function refreshWishlistBadge() {
    const badge = document.getElementById("nm-wishlist-badge");
    if (!badge || !global.NovaAPI.getToken()) return;
    try {
      const wl = await apiFetch("/api/wishlist", { skipAuthClear: true });
      const count = wl?.item_count || 0;
      badge.textContent = String(count);
      badge.classList.toggle("hidden", count === 0);
    } catch {
      // Ignore if unauthenticated
    }
  }

  async function loadNavbarCategories() {
    const bar = document.getElementById("nm-category-nav");
    const mobileList = document.getElementById("nm-mobile-categories");
    const footerCats = document.getElementById("nm-footer-categories");
    try {
      const categories = await apiFetch("/api/categories");
      if (bar) {
        bar.innerHTML =
          `<a href="shop.html" class="px-3 py-1.5 rounded-lg text-sm font-medium text-slate-700 hover:text-indigo-600 hover:bg-indigo-50 transition whitespace-nowrap">All Products</a>` +
          categories
            .map(
              (c) => `
              <div class="relative group">
                <a href="shop.html?category=${encodeURIComponent(c.slug)}" class="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg text-sm font-medium text-slate-700 hover:text-indigo-600 hover:bg-indigo-50 transition whitespace-nowrap">
                  ${escapeHtml(c.name)}
                  ${c.subcategories && c.subcategories.length ? '<svg class="w-3.5 h-3.5 opacity-60" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 9l-7 7-7-7"/></svg>' : ""}
                </a>
                ${
                  c.subcategories && c.subcategories.length
                    ? `<div class="hidden group-hover:block absolute left-0 top-full pt-1 z-40 min-w-[200px]">
                        <div class="bg-white rounded-xl shadow-xl border border-slate-100 py-2">
                          <a href="shop.html?category=${encodeURIComponent(c.slug)}" class="block px-4 py-2 text-xs font-semibold uppercase tracking-wider text-indigo-600 hover:bg-slate-50">All ${escapeHtml(c.name)}</a>
                          ${c.subcategories
                            .map(
                              (sub) =>
                                `<a href="shop.html?category=${encodeURIComponent(sub.slug)}" class="block px-4 py-2 text-sm text-slate-700 hover:bg-slate-50 hover:text-indigo-600">${escapeHtml(sub.name)}</a>`
                            )
                            .join("")}
                        </div>
                      </div>`
                    : ""
                }
              </div>`
            )
            .join("");
      }

      if (mobileList) {
        mobileList.innerHTML = categories
          .map(
            (c) =>
              `<a href="shop.html?category=${encodeURIComponent(c.slug)}" class="block py-2 px-3 rounded-lg text-sm font-medium text-slate-700 hover:bg-slate-100">${escapeHtml(c.name)}</a>`
          )
          .join("");
      }

      if (footerCats) {
        footerCats.innerHTML = categories
          .slice(0, 6)
          .map(
            (c) =>
              `<li><a href="shop.html?category=${encodeURIComponent(c.slug)}" class="hover:text-white transition">${escapeHtml(c.name)}</a></li>`
          )
          .join("");
      }
    } catch {
      if (bar) {
        bar.innerHTML = `<a href="shop.html" class="px-3 py-1.5 text-sm font-medium text-slate-700">Shop All</a>`;
      }
    }
  }

  function initStorefrontShell(activePage = "") {
    const user = getCurrentUser();
    const role = user?.role || "";
    const isAdmin = role === "admin" || role === "super_admin";
    const isSeller = role === "seller" || role === "seller_staff";
    const isDelivery = role === "delivery_staff";
    const isSupport = role === "support_agent";
    const isNonBuyer = isAdmin || isSeller || isDelivery || isSupport;

    // Hide buyer actions for operational roles and send buyer-only URLs to the matching portal.
    if (isAdmin && ["cart", "checkout", "wishlist", "orders"].includes(activePage)) {
      window.location.replace("admin/dashboard.html");
      return false;
    }
    if (isSeller && ["cart", "checkout", "wishlist", "orders"].includes(activePage)) {
      window.location.replace("seller/dashboard.html");
      return false;
    }
    if (isDelivery && ["cart", "checkout", "wishlist", "orders"].includes(activePage)) {
      window.location.replace("delivery/dashboard.html");
      return false;
    }
    if (isSupport && ["cart", "checkout", "wishlist", "orders"].includes(activePage)) {
      window.location.replace("support/dashboard.html");
      return false;
    }

    const portalLink = isAdmin
      ? '<a href="admin/dashboard.html" class="block px-4 py-2 text-sm font-semibold text-indigo-600 hover:bg-indigo-50">Admin Console</a>'
      : isSeller
      ? '<a href="seller/dashboard.html" class="block px-4 py-2 text-sm font-semibold text-indigo-600 hover:bg-indigo-50">Seller Dashboard</a>'
      : isDelivery
      ? '<a href="delivery/dashboard.html" class="block px-4 py-2 text-sm font-semibold text-indigo-600 hover:bg-indigo-50">Delivery Dashboard</a>'
      : isSupport
      ? '<a href="support/dashboard.html" class="block px-4 py-2 text-sm font-semibold text-indigo-600 hover:bg-indigo-50">Support Desk</a>'
      : '<a href="orders.html" class="block px-4 py-2 text-sm text-slate-700 hover:bg-slate-50">My Orders</a><a href="wishlist.html" class="block px-4 py-2 text-sm text-slate-700 hover:bg-slate-50">Wishlist</a><a href="become-seller.html" class="block px-4 py-2 text-sm font-semibold text-emerald-600 hover:bg-emerald-50">Become a Seller</a>';
    const headerHost = document.getElementById("site-header");
    const footerHost = document.getElementById("site-footer");

    if (headerHost) {
      const authLinks = user
        ? `
          <div class="relative group">
            <button type="button" class="flex items-center gap-2 px-3 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-sm font-medium text-slate-800 transition">
              <span class="w-6 h-6 rounded-full bg-indigo-600 text-white text-xs font-bold flex items-center justify-center">${escapeHtml(user.full_name.charAt(0).toUpperCase())}</span>
              <span class="hidden md:inline max-w-[110px] truncate">${escapeHtml(user.full_name.split(" ")[0])}</span>
              <svg class="w-4 h-4 text-slate-500" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 9l-7 7-7-7"/></svg>
            </button>
            <div class="hidden group-hover:block absolute right-0 top-full pt-1.5 z-50 w-52">
              <div class="bg-white rounded-xl shadow-xl border border-slate-100 py-2">
                <div class="px-4 py-2 border-b border-slate-100">
                  <p class="text-xs font-semibold text-slate-900 truncate">${escapeHtml(user.full_name)}</p>
                  <p class="text-xs text-slate-500 truncate">${escapeHtml(user.email)}</p>
                </div>
                <a href="profile.html" class="block px-4 py-2 text-sm text-slate-700 hover:bg-slate-50">${isNonBuyer ? "Account Settings" : "My Profile"}</a>
                ${portalLink}
                <button type="button" id="nm-logout-btn" class="w-full text-left px-4 py-2 text-sm text-rose-600 hover:bg-rose-50 border-t border-slate-100 mt-1">Sign Out</button>
              </div>
            </div>
          </div>`
        : `
          <div class="flex items-center gap-2">
            <a href="login.html" class="px-3.5 py-2 text-sm font-medium text-slate-700 hover:text-indigo-600 transition">Sign In</a>
            <a href="register.html" class="hidden sm:inline-flex px-4 py-2 text-sm font-semibold text-white bg-indigo-600 hover:bg-indigo-700 rounded-xl shadow-sm transition">Join Free</a>
          </div>`;

      const currentSearch = new URLSearchParams(window.location.search).get("search") || "";

      headerHost.innerHTML = `
        <div class="bg-slate-900 text-slate-200 text-xs py-2 px-4">
          <div class="max-w-7xl mx-auto flex flex-wrap items-center justify-between gap-2">
            <span>Free standard delivery on orders over <strong>$100</strong> &bull; Use code <strong class="text-amber-300">WELCOME10</strong> for 10% off</span>
            <div class="hidden sm:flex items-center gap-4 text-slate-300">
              <a href="become-seller.html" class="text-amber-300 font-semibold hover:text-white">Sell on NovaMart</a>
              <a href="about.html" class="hover:text-white">About Us</a>
              <a href="contact.html" class="hover:text-white">Support</a>
              <a href="orders.html" class="hover:text-white">Track Order</a>
            </div>
          </div>
        </div>

        <header class="sticky top-0 z-40 bg-white/95 backdrop-blur border-b border-slate-200">
          <div class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-16 flex items-center justify-between gap-4">
            <div class="flex items-center gap-3">
              <button type="button" id="nm-mobile-menu-btn" class="lg:hidden p-2 rounded-lg text-slate-600 hover:bg-slate-100" aria-label="Open menu">
                <svg class="w-6 h-6" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 6h16M4 12h16M4 18h16"/></svg>
              </button>
              <a href="index.html" class="flex items-center gap-2.5 shrink-0">
                <div class="w-9 h-9 rounded-xl bg-indigo-600 text-white flex items-center justify-center font-extrabold text-lg shadow-sm">N</div>
                <span class="text-xl font-extrabold tracking-tight text-slate-900">Nova<span class="text-indigo-600">Mart</span></span>
              </a>
            </div>

            <form id="nm-header-search-form" class="hidden md:flex flex-1 max-w-xl relative">
              <input type="search" id="nm-header-search-input" value="${escapeHtml(currentSearch)}" placeholder="Search electronics, apparel, home, skincare..." class="w-full pl-4 pr-11 py-2.5 bg-slate-100 border border-transparent focus:bg-white focus:border-indigo-500 rounded-xl text-sm outline-none transition" />
              <button type="submit" class="absolute right-2 top-1/2 -translate-y-1/2 p-1.5 rounded-lg text-slate-500 hover:text-indigo-600" aria-label="Search">
                <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M21 21l-4.35-4.35M17 11a6 6 0 11-12 0 6 6 0 0112 0z"/></svg>
              </button>
            </form>

            <div class="flex items-center gap-2 sm:gap-3">
              <a href="categories.html" class="hidden xl:inline-flex px-3 py-2 rounded-lg text-sm font-medium ${activePage === "categories" ? "text-indigo-600 bg-indigo-50" : "text-slate-600 hover:text-slate-900"}">Categories</a>

              ${!isNonBuyer ? `<a href="wishlist.html" class="relative p-2 rounded-xl text-slate-600 hover:bg-slate-100 hover:text-rose-600 transition" title="Wishlist" aria-label="Wishlist">
                <svg class="w-6 h-6" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8" d="M4.318 6.318a4.5 4.5 0 000 6.364L12 20.364l7.682-7.682a4.5 4.5 0 00-6.364-6.364L12 7.636l-1.318-1.318a4.5 4.5 0 00-6.364 0z"/></svg>
                <span id="nm-wishlist-badge" class="hidden absolute -top-0.5 -right-0.5 min-w-[18px] h-[18px] px-1 rounded-full bg-rose-500 text-white text-[10px] font-bold flex items-center justify-center">0</span>
              </a>` : ""}

              ${!isNonBuyer ? `<a href="cart.html" class="relative p-2 rounded-xl text-slate-600 hover:bg-slate-100 hover:text-indigo-600 transition" title="Shopping Cart" aria-label="Shopping Cart">
                <svg class="w-6 h-6" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="1.8" d="M3 3h2l.4 2M7 13h10l4-8H5.4M7 13L5.4 5M7 13l-2.293 2.293c-.63.63-.184 1.707.707 1.707H17m0 0a2 2 0 100 4 2 2 0 000-4zm-8 2a2 2 0 11-4 0 2 2 0 014 0z"/></svg>
                <span data-cart-badge class="hidden absolute -top-0.5 -right-0.5 min-w-[18px] h-[18px] px-1 rounded-full bg-indigo-600 text-white text-[10px] font-bold flex items-center justify-center">0</span>
              </a>` : ""}

              ${authLinks}
            </div>
          </div>

          <!-- Category Navigation Bar -->
          <div class="hidden lg:block border-t border-slate-100 bg-white">
            <nav id="nm-category-nav" class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-11 flex items-center gap-1 overflow-x-auto"></nav>
          </div>

          <!-- Mobile Drawer -->
          <div id="nm-mobile-drawer" class="hidden lg:hidden border-t border-slate-200 bg-white px-4 py-4 space-y-3">
            <form id="nm-mobile-search-form" class="relative">
              <input type="search" id="nm-mobile-search-input" value="${escapeHtml(currentSearch)}" placeholder="Search products..." class="w-full pl-4 pr-10 py-2 bg-slate-100 rounded-xl text-sm outline-none" />
              <button type="submit" class="absolute right-3 top-1/2 -translate-y-1/2 text-slate-500">
                <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M21 21l-4.35-4.35M17 11a6 6 0 11-12 0 6 6 0 0112 0z"/></svg>
              </button>
            </form>
            <div class="space-y-1">
              <a href="shop.html" class="block py-2 px-3 rounded-lg text-sm font-semibold text-indigo-600 bg-indigo-50">Shop All Products</a>
              <a href="categories.html" class="block py-2 px-3 rounded-lg text-sm font-medium text-slate-700 hover:bg-slate-100">All Categories</a>
              <div id="nm-mobile-categories" class="space-y-1"></div>
            </div>
          </div>
        </header>
      `;

      const menuBtn = document.getElementById("nm-mobile-menu-btn");
      const drawer = document.getElementById("nm-mobile-drawer");
      if (menuBtn && drawer) {
        menuBtn.addEventListener("click", () => drawer.classList.toggle("hidden"));
      }

      const handleSearchSubmit = (inputId) => (e) => {
        e.preventDefault();
        const q = (document.getElementById(inputId)?.value || "").trim();
        window.location.href = q ? `shop.html?search=${encodeURIComponent(q)}` : "shop.html";
      };
      document.getElementById("nm-header-search-form")?.addEventListener("submit", handleSearchSubmit("nm-header-search-input"));
      document.getElementById("nm-mobile-search-form")?.addEventListener("submit", handleSearchSubmit("nm-mobile-search-input"));

      document.getElementById("nm-logout-btn")?.addEventListener("click", async () => {
        try {
          await apiFetch("/api/auth/logout", { method: "POST" });
        } catch {
          // Proceed with local session clear
        }
        clearAuthSession();
        showToast("Signed out successfully.", "info");
        setTimeout(() => (window.location.href = "index.html"), 400);
      });
    }

    if (footerHost) {
      footerHost.innerHTML = `
        <footer class="bg-slate-950 text-slate-300 mt-16 border-t border-slate-800">
          <div class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-14 grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-10">
            <div>
              <a href="index.html" class="flex items-center gap-2.5 mb-4">
                <div class="w-9 h-9 rounded-xl bg-indigo-600 text-white flex items-center justify-center font-extrabold text-lg">N</div>
                <span class="text-xl font-extrabold text-white">NovaMart</span>
              </a>
              <p class="text-sm text-slate-400 leading-relaxed mb-5">Curated multi-category essentials across electronics, fashion, home, beauty, fitness, and travel — backed by transparent pricing and reliable delivery.</p>
              <div class="flex items-center gap-2 text-xs text-slate-400">
                <span class="px-2.5 py-1 rounded bg-slate-900 border border-slate-800">Cash on Delivery</span>
                <span class="px-2.5 py-1 rounded bg-slate-900 border border-slate-800">256-bit SSL</span>
              </div>
            </div>

            <div>
              <h4 class="text-sm font-semibold text-white uppercase tracking-wider mb-4">Categories</h4>
              <ul id="nm-footer-categories" class="space-y-2.5 text-sm text-slate-400">
                <li><a href="shop.html" class="hover:text-white">All Products</a></li>
              </ul>
            </div>

            <div>
              <h4 class="text-sm font-semibold text-white uppercase tracking-wider mb-4">Customer Care</h4>
              <ul class="space-y-2.5 text-sm text-slate-400">
                <li><a href="about.html" class="hover:text-white transition">About Us</a></li>
                <li><a href="contact.html" class="hover:text-white transition">Contact Us</a></li>
                <li><a href="orders.html" class="hover:text-white transition">Track My Order</a></li>
                <li><a href="return-policy.html" class="hover:text-white transition">Return &amp; Refund Policy</a></li>
              </ul>
            </div>

            <div>
              <h4 class="text-sm font-semibold text-white uppercase tracking-wider mb-4">Legal &amp; Account</h4>
              <ul class="space-y-2.5 text-sm text-slate-400">
                <li><a href="privacy-policy.html" class="hover:text-white transition">Privacy Policy</a></li>
                <li><a href="terms.html" class="hover:text-white transition">Terms &amp; Conditions</a></li>
                <li><a href="profile.html" class="hover:text-white transition">My Account</a></li>
                <li><a href="wishlist.html" class="hover:text-white transition">Saved Wishlist</a></li>
              </ul>
            </div>
          </div>
          <div class="border-t border-slate-900 py-6 px-4 text-center text-xs text-slate-500">
            &copy; ${new Date().getFullYear()} NovaMart Commerce Inc. All rights reserved.
          </div>
        </footer>
      `;
    }

    loadNavbarCategories();
    if (!isNonBuyer) {
      refreshCartBadge();
      refreshWishlistBadge();
    }

    // Progressive scroll-reveal observer for .reveal-up sections
    const revealEls = document.querySelectorAll(".reveal-up");
    if (revealEls.length && "IntersectionObserver" in window) {
      const io = new IntersectionObserver(
        (entries) => {
          entries.forEach((entry) => {
            if (entry.isIntersecting) {
              entry.target.classList.add("is-visible");
              io.unobserve(entry.target);
            }
          });
        },
        { threshold: 0.08 }
      );
      revealEls.forEach((el) => io.observe(el));
    } else {
      revealEls.forEach((el) => el.classList.add("is-visible"));
    }
  }

  function renderProductCard(product) {
    const imgUrl = resolveImageUrl(product.primary_image);
    const hasDiscount = product.discount_price !== null && Number(product.discount_price) < Number(product.price);
    const discountPct = hasDiscount
      ? Math.round(((Number(product.price) - Number(product.discount_price)) / Number(product.price)) * 100)
      : 0;
    const outOfStock = Number(product.available_stock || 0) <= 0;
    const role = getCurrentUser()?.role || "";
    const isAdmin = ["admin", "super_admin", "seller", "seller_staff", "delivery_staff", "support_agent"].includes(role);

    return `
      <article class="nm-card group bg-white rounded-2xl border border-slate-200/80 overflow-hidden shadow-sm flex flex-col">
        <div class="relative aspect-[4/3] bg-slate-100 overflow-hidden">
          <a href="product.html?slug=${encodeURIComponent(product.slug)}" class="block w-full h-full">
            <img src="${escapeHtml(imgUrl)}" alt="${escapeHtml(product.name)}" loading="lazy" class="w-full h-full object-cover group-hover:scale-105 transition-transform duration-500 ease-out" />
          </a>
          <div class="absolute inset-x-0 bottom-0 h-16 bg-gradient-to-t from-slate-950/20 to-transparent opacity-0 group-hover:opacity-100 transition-opacity duration-300 pointer-events-none"></div>
          <div class="absolute top-3 left-3 flex flex-col gap-1.5">
            ${hasDiscount ? `<span class="px-2.5 py-1 rounded-full bg-rose-600 text-white text-xs font-bold shadow-md">-${discountPct}%</span>` : ""}
            ${product.is_best_seller ? `<span class="px-2.5 py-1 rounded-full bg-amber-400 text-slate-950 text-[11px] font-bold shadow-md">Best Seller</span>` : ""}
            ${outOfStock ? `<span class="px-2.5 py-1 rounded-full bg-slate-900/90 text-white text-xs font-semibold">Out of Stock</span>` : ""}
          </div>
          ${!isAdmin ? `<button type="button" data-wishlist-add="${product.id}" class="nm-btn-press absolute top-3 right-3 w-9 h-9 rounded-full bg-white/95 backdrop-blur hover:bg-white text-slate-600 hover:text-rose-600 hover:scale-110 shadow-md flex items-center justify-center transition-all duration-200" title="Add to Wishlist" aria-label="Add to Wishlist">
            <svg class="w-4.5 h-4.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4.318 6.318a4.5 4.5 0 000 6.364L12 20.364l7.682-7.682a4.5 4.5 0 00-6.364-6.364L12 7.636l-1.318-1.318a4.5 4.5 0 00-6.364 0z"/></svg>
          </button>` : ""}
        </div>

        <div class="p-4 flex flex-col flex-1">
          <div class="flex items-center justify-between gap-2 mb-1">
            <span class="text-[11px] font-bold uppercase tracking-wider text-indigo-600">${escapeHtml(product.category?.name || "")}</span>
            ${product.store_name ? `<span class="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-slate-100 text-slate-600 truncate max-w-[130px]" title="Sold by ${escapeHtml(product.store_name)}">${escapeHtml(product.store_name)}</span>` : ""}
          </div>
          <a href="product.html?slug=${encodeURIComponent(product.slug)}" class="font-semibold text-slate-900 hover:text-indigo-600 line-clamp-2 text-sm sm:text-base mb-1.5 transition">
            ${escapeHtml(product.name)}
          </a>

          <div class="flex items-center gap-1.5 mb-3">
            ${renderStars(product.rating_avg)}
            <span class="text-xs text-slate-500">(${product.review_count || 0})</span>
          </div>

          <div class="mt-auto pt-3 flex items-center justify-between gap-2 border-t border-slate-100">
            <div>
              <span class="text-lg font-extrabold text-slate-900">${formatCurrency(product.effective_price)}</span>
              ${hasDiscount ? `<span class="ml-1.5 text-xs text-slate-400 line-through">${formatCurrency(product.price)}</span>` : ""}
            </div>
            ${isAdmin ? `<a href="product.html?slug=${encodeURIComponent(product.slug)}" class="px-3.5 py-2 rounded-xl bg-slate-900 hover:bg-indigo-600 text-white text-xs font-semibold transition">View Details</a>` : `<button type="button" data-quick-cart="${product.id}" ${outOfStock ? "disabled" : ""} class="nm-btn-press px-3.5 py-2 rounded-xl text-xs font-semibold transition-all duration-200 ${
              outOfStock
                ? "bg-slate-100 text-slate-400 cursor-not-allowed"
                : "bg-slate-900 hover:bg-indigo-600 text-white shadow-sm hover:shadow-indigo-500/25"
            }">
              ${outOfStock ? "Sold Out" : "Add to Cart"}
            </button>`}
          </div>
        </div>
      </article>
    `;
  }

  function renderSkeletonCards(count = 4) {
    return Array.from({ length: count })
      .map(
        () => `
        <div class="bg-white rounded-2xl border border-slate-200 overflow-hidden p-4 space-y-3">
          <div class="aspect-[4/3] rounded-xl skeleton"></div>
          <div class="h-3 w-20 rounded skeleton"></div>
          <div class="h-4 w-3/4 rounded skeleton"></div>
          <div class="h-4 w-1/2 rounded skeleton"></div>
          <div class="flex justify-between pt-2">
            <div class="h-6 w-16 rounded skeleton"></div>
            <div class="h-8 w-24 rounded-xl skeleton"></div>
          </div>
        </div>`
      )
      .join("");
  }

  function renderErrorState(host, { title = "We couldn't load this content.", message, onRetry, retryLabel = "Try again" } = {}) {
    if (!host) return;
    host.innerHTML = `
      <div class="nm-error-state col-span-full" role="alert">
        <span class="nm-error-state-icon" aria-hidden="true">
          <svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 8v4m0 4h.01"/></svg>
        </span>
        <h3>${escapeHtml(title)}</h3>
        <p>${escapeHtml(message || "Please try again in a moment.")}</p>
        <button type="button" data-error-retry>${escapeHtml(retryLabel)}</button>
      </div>`;
    const retryButton = host.querySelector("[data-error-retry]");
    if (onRetry) retryButton?.addEventListener("click", onRetry);
    else retryButton?.remove();
  }

  // Global delegated click handlers for quick Add to Cart and Wishlist buttons
  document.addEventListener("click", async (event) => {
    const cartBtn = event.target.closest("[data-quick-cart]");
    if (cartBtn) {
      const productId = Number(cartBtn.getAttribute("data-quick-cart"));
      const origText = cartBtn.textContent;
      cartBtn.disabled = true;
      cartBtn.textContent = "Adding...";
      try {
        await apiFetch("/api/cart/items", {
          method: "POST",
          body: JSON.stringify({ product_id: productId, quantity: 1 }),
        });
        showToast("Added to your shopping cart.", "success");
        refreshCartBadge();
      } catch (err) {
        showToast(err.message, "error");
      } finally {
        cartBtn.disabled = false;
        cartBtn.textContent = origText;
      }
      return;
    }

    const wishBtn = event.target.closest("[data-wishlist-add]");
    if (wishBtn) {
      if (!global.NovaAPI.getToken()) {
        showToast("Please sign in to save items to your wishlist.", "warning");
        setTimeout(() => (window.location.href = "login.html?next=" + encodeURIComponent(window.location.href)), 900);
        return;
      }
      const productId = Number(wishBtn.getAttribute("data-wishlist-add"));
      try {
        await apiFetch("/api/wishlist/items", {
          method: "POST",
          body: JSON.stringify({ product_id: productId }),
        });
        wishBtn.classList.add("text-rose-600");
        showToast("Saved to your wishlist.", "success");
        refreshWishlistBadge();
      } catch (err) {
        showToast(err.message, "error");
      }
    }
  });

  global.NovaUI = {
    initStorefrontShell,
    refreshCartBadge,
    refreshWishlistBadge,
    renderProductCard,
    renderSkeletonCards,
    renderErrorState,
  };
})(window);
