/**
 * Product Details Controller: Gallery, Variants, Stock, Quantity, Cart, Wishlist, Related & Reviews
 */

(function () {
  "use strict";

  const { apiFetch, getToken, getCurrentUser, resolveImageUrl, formatCurrency, escapeHtml, renderStars, showToast } = window.NovaAPI;
  const { initStorefrontShell, refreshCartBadge, refreshWishlistBadge, renderProductCard, renderErrorState } = window.NovaUI;

  let currentProduct = null;
  let selectedVariantId = null;

  function getSelectedVariant() {
    if (!currentProduct || !currentProduct.variants?.length) return null;
    return currentProduct.variants.find((v) => v.id === selectedVariantId) || currentProduct.variants[0];
  }

  function updatePriceAndStockDisplay() {
    if (!currentProduct) return;
    const variant = getSelectedVariant();
    const baseEffective = Number(currentProduct.effective_price);
    const adj = variant ? Number(variant.price_adjustment || 0) : 0;
    const finalPrice = Math.max(0, baseEffective + adj);

    const priceEl = document.getElementById("pd-price");
    const stockEl = document.getElementById("pd-stock-badge");
    const skuEl = document.getElementById("pd-sku");
    const qtyInput = document.getElementById("pd-qty-input");
    const addCartBtn = document.getElementById("pd-add-cart-btn");

    if (priceEl) priceEl.textContent = formatCurrency(finalPrice);
    if (skuEl) skuEl.textContent = variant ? variant.sku : currentProduct.sku;

    const stock = variant ? Number(variant.available_stock || 0) : Number(currentProduct.available_stock || 0);
    if (stockEl) {
      if (stock > 5) {
        stockEl.className = "inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-emerald-50 text-emerald-700 text-xs font-semibold";
        stockEl.textContent = `In Stock (${stock} available)`;
      } else if (stock > 0) {
        stockEl.className = "inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-amber-50 text-amber-700 text-xs font-semibold";
        stockEl.textContent = `Low Stock — Only ${stock} left`;
      } else {
        stockEl.className = "inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-rose-50 text-rose-700 text-xs font-semibold";
        stockEl.textContent = "Out of Stock";
      }
    }

    if (qtyInput) {
      qtyInput.max = String(Math.max(1, stock));
      if (Number(qtyInput.value) > stock && stock > 0) qtyInput.value = String(stock);
    }
    if (addCartBtn) {
      addCartBtn.disabled = stock <= 0;
      addCartBtn.textContent = stock <= 0 ? "Out of Stock" : "Add to Cart";
    }
  }

  function renderGallery(images) {
    const mainImg = document.getElementById("pd-main-image");
    const thumbsHost = document.getElementById("pd-thumbnails");
    const list = images?.length ? images : [{ image_url: null, alt_text: currentProduct?.name }];
    if (mainImg) {
      mainImg.src = resolveImageUrl(list[0].image_url);
      mainImg.alt = list[0].alt_text || currentProduct?.name || "Product";
    }
    if (thumbsHost) {
      thumbsHost.innerHTML = list
        .map(
          (img, idx) => `
          <button type="button" data-img-src="${escapeHtml(resolveImageUrl(img.image_url))}" class="aspect-square rounded-xl overflow-hidden border-2 ${
            idx === 0 ? "border-indigo-600" : "border-slate-200 hover:border-slate-400"
          } bg-slate-100 transition">
            <img src="${escapeHtml(resolveImageUrl(img.image_url))}" alt="${escapeHtml(img.alt_text || "")}" class="w-full h-full object-cover" />
          </button>`
        )
        .join("");

      thumbsHost.querySelectorAll("[data-img-src]").forEach((btn) => {
        btn.addEventListener("click", () => {
          if (mainImg) mainImg.src = btn.getAttribute("data-img-src");
          thumbsHost.querySelectorAll("[data-img-src]").forEach((b) => {
            b.classList.remove("border-indigo-600");
            b.classList.add("border-slate-200");
          });
          btn.classList.remove("border-slate-200");
          btn.classList.add("border-indigo-600");
        });
      });
    }
  }

  function renderVariants(variants) {
    const host = document.getElementById("pd-variants-section");
    if (!host) return;
    if (!variants || !variants.length) {
      host.classList.add("hidden");
      return;
    }

    host.classList.remove("hidden");
    selectedVariantId = variants[0].id;
    const listHost = document.getElementById("pd-variants-list");
    listHost.innerHTML = variants
      .map((v) => {
        const label = [v.size, v.color].filter(Boolean).join(" / ") || v.sku;
        const active = v.id === selectedVariantId;
        return `
          <button type="button" data-variant-id="${v.id}" class="inline-flex items-center gap-2 px-3.5 py-2 rounded-xl border text-sm font-medium transition ${
            active
              ? "border-indigo-600 bg-indigo-50 text-indigo-700 shadow-sm"
              : "border-slate-200 bg-white text-slate-700 hover:border-slate-300"
          }">
            ${v.color_hex ? `<span class="w-3.5 h-3.5 rounded-full border border-slate-300" style="background:${escapeHtml(v.color_hex)}"></span>` : ""}
            <span>${escapeHtml(label)}</span>
          </button>`;
      })
      .join("");

    listHost.querySelectorAll("[data-variant-id]").forEach((btn) => {
      btn.addEventListener("click", () => {
        selectedVariantId = Number(btn.getAttribute("data-variant-id"));
        listHost.querySelectorAll("[data-variant-id]").forEach((b) => {
          const isSel = Number(b.getAttribute("data-variant-id")) === selectedVariantId;
          b.className = `inline-flex items-center gap-2 px-3.5 py-2 rounded-xl border text-sm font-medium transition ${
            isSel
              ? "border-indigo-600 bg-indigo-50 text-indigo-700 shadow-sm"
              : "border-slate-200 bg-white text-slate-700 hover:border-slate-300"
          }`;
        });
        updatePriceAndStockDisplay();
      });
    });
  }

  function renderReviews(reviews) {
    const host = document.getElementById("pd-reviews-list");
    if (!host) return;
    if (!reviews || !reviews.length) {
      host.innerHTML = `<p class="text-sm text-slate-500 py-6">No customer reviews yet. Be the first to review this product!</p>`;
      return;
    }
    host.innerHTML = reviews
      .map(
        (r) => `
        <div class="bg-white rounded-2xl border border-slate-200 p-5">
          <div class="flex flex-wrap items-center justify-between gap-2 mb-2">
            <div class="flex items-center gap-2.5">
              <span class="font-semibold text-slate-900 text-sm">${escapeHtml(r.author_name)}</span>
              ${r.is_verified_purchase ? '<span class="px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 text-[11px] font-semibold">Verified Purchase</span>' : ""}
            </div>
            <span class="text-xs text-slate-400">${new Date(r.created_at).toLocaleDateString()}</span>
          </div>
          <div class="mb-2">${renderStars(r.rating)}</div>
          ${r.title ? `<h4 class="font-semibold text-slate-900 text-sm mb-1">${escapeHtml(r.title)}</h4>` : ""}
          <p class="text-sm text-slate-600 leading-relaxed">${escapeHtml(r.comment || "")}</p>
        </div>`
      )
      .join("");
  }

  async function loadRelatedProducts(productId) {
    const grid = document.getElementById("pd-related-grid");
    if (!grid) return;
    try {
      const items = await apiFetch(`/api/products/${productId}/related?limit=4`);
      if (!items.length) {
        document.getElementById("pd-related-section")?.classList.add("hidden");
        return;
      }
      grid.innerHTML = items.map(renderProductCard).join("");
    } catch {
      document.getElementById("pd-related-section")?.classList.add("hidden");
    }
  }

  document.addEventListener("DOMContentLoaded", async () => {
    initStorefrontShell("shop");
    const params = new URLSearchParams(window.location.search);
    const slug = params.get("slug");
    const id = params.get("id");

    const wrapper = document.getElementById("pd-content-wrapper");
    const errorBox = document.getElementById("pd-error-box");

    if (!slug && !id) {
      window.location.href = "shop.html";
      return;
    }

    try {
      const endpoint = slug ? `/api/products/slug/${encodeURIComponent(slug)}` : `/api/products/${encodeURIComponent(id)}`;
      const product = await apiFetch(endpoint);
      currentProduct = product;
      if (getCurrentUser()?.role === "admin") {
        document.getElementById("pd-admin-manage").classList.remove("hidden");
        document.getElementById("pd-admin-manage").href = `admin/products.html?search=${encodeURIComponent(product.sku)}`;
        document.getElementById("pd-add-cart-btn").classList.add("hidden");
        document.getElementById("pd-wishlist-btn").classList.add("hidden");
        document.getElementById("pd-review-form").classList.add("hidden");
      }
      document.title = `${product.name} | NovaMart`;

      document.getElementById("pd-breadcrumb-cat").textContent = product.category?.name || "Shop";
      document.getElementById("pd-breadcrumb-cat").href = `shop.html?category=${encodeURIComponent(product.category?.slug || "")}`;
      document.getElementById("pd-breadcrumb-name").textContent = product.name;
      document.getElementById("pd-brand").textContent = product.brand || product.category?.name || "";
      document.getElementById("pd-title").textContent = product.name;
      document.getElementById("pd-short-desc").textContent = product.short_description || "";
      document.getElementById("pd-description").textContent = product.description || product.short_description || "";
      document.getElementById("pd-rating-stars").innerHTML = renderStars(product.rating_avg);
      document.getElementById("pd-rating-text").textContent = `${Number(product.rating_avg).toFixed(1)} (${product.review_count} reviews)`;

      if (product.discount_price !== null && Number(product.discount_price) < Number(product.price)) {
        const orig = document.getElementById("pd-original-price");
        orig.textContent = formatCurrency(product.price);
        orig.classList.remove("hidden");
      }

      renderGallery(product.images);
      renderVariants(product.variants);
      updatePriceAndStockDisplay();
      renderReviews(product.reviews);
      loadRelatedProducts(product.id);

      wrapper?.classList.remove("hidden");
    } catch (err) {
      if (errorBox) {
        errorBox.classList.remove("hidden");
        renderErrorState(errorBox, {
          title: "This product couldn't be loaded.",
          message: err.message,
          onRetry: () => window.location.reload(),
        });
      }
      return;
    }

    const qtyInput = document.getElementById("pd-qty-input");
    document.getElementById("pd-qty-minus")?.addEventListener("click", () => {
      qtyInput.value = String(Math.max(1, Number(qtyInput.value || 1) - 1));
    });
    document.getElementById("pd-qty-plus")?.addEventListener("click", () => {
      const max = Number(qtyInput.max || 99);
      qtyInput.value = String(Math.min(max, Number(qtyInput.value || 1) + 1));
    });

    document.getElementById("pd-add-cart-btn")?.addEventListener("click", async () => {
      const qty = Math.max(1, Number(qtyInput?.value || 1));
      const variant = getSelectedVariant();
      try {
        await apiFetch("/api/cart/items", {
          method: "POST",
          body: JSON.stringify({
            product_id: currentProduct.id,
            variant_id: variant ? variant.id : null,
            quantity: qty,
          }),
        });
        showToast(`Added ${qty} × ${currentProduct.name} to cart.`, "success");
        refreshCartBadge();
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    document.getElementById("pd-wishlist-btn")?.addEventListener("click", async () => {
      if (!getToken()) {
        showToast("Please sign in to save items to your wishlist.", "warning");
        setTimeout(() => (window.location.href = "login.html?next=" + encodeURIComponent(window.location.href)), 900);
        return;
      }
      const variant = getSelectedVariant();
      try {
        await apiFetch("/api/wishlist/items", {
          method: "POST",
          body: JSON.stringify({
            product_id: currentProduct.id,
            variant_id: variant ? variant.id : null,
          }),
        });
        showToast("Saved to wishlist!", "success");
        refreshWishlistBadge();
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    document.getElementById("pd-review-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!getToken()) {
        showToast("Please sign in to submit a review.", "warning");
        setTimeout(() => (window.location.href = "login.html?next=" + encodeURIComponent(window.location.href)), 900);
        return;
      }
      const rating = Number(document.getElementById("pd-review-rating").value);
      const title = document.getElementById("pd-review-title").value.trim();
      const comment = document.getElementById("pd-review-comment").value.trim();
      try {
        await apiFetch(`/api/products/${currentProduct.id}/reviews`, {
          method: "POST",
          body: JSON.stringify({ rating, title: title || null, comment: comment || null }),
        });
        showToast("Thank you! Your review has been published.", "success");
        const refreshed = await apiFetch(`/api/products/${currentProduct.id}`);
        currentProduct = refreshed;
        document.getElementById("pd-rating-stars").innerHTML = renderStars(refreshed.rating_avg);
        document.getElementById("pd-rating-text").textContent = `${Number(refreshed.rating_avg).toFixed(1)} (${refreshed.review_count} reviews)`;
        renderReviews(refreshed.reviews);
        e.target.reset();
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  });
})();
