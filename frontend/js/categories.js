/**
 * Category Directory Controller
 */

(function () {
  "use strict";

  const { apiFetch, resolveImageUrl, escapeHtml } = window.NovaAPI;
  const { initStorefrontShell } = window.NovaUI;

  document.addEventListener("DOMContentLoaded", async () => {
    initStorefrontShell("categories");
    const container = document.getElementById("categories-directory");
    if (!container) return;

    try {
      const categories = await apiFetch("/api/categories");
      if (!categories.length) {
        container.innerHTML = `<p class="col-span-full text-center text-slate-500 py-12">No categories configured yet.</p>`;
        return;
      }

      container.innerHTML = categories
        .map(
          (cat) => `
          <div class="bg-white rounded-2xl border border-slate-200 overflow-hidden shadow-sm hover:shadow-lg transition flex flex-col">
            <a href="shop.html?category=${encodeURIComponent(cat.slug)}" class="block aspect-[16/9] bg-slate-100 overflow-hidden relative">
              <img src="${escapeHtml(resolveImageUrl(cat.image_url))}" alt="${escapeHtml(cat.name)}" class="w-full h-full object-cover hover:scale-105 transition duration-300" />
              <span class="absolute top-3 right-3 px-2.5 py-1 rounded-full bg-white/95 text-slate-800 text-xs font-semibold shadow">${cat.product_count} Items</span>
            </a>
            <div class="p-5 flex-1 flex flex-col">
              <h2 class="text-lg font-bold text-slate-900">
                <a href="shop.html?category=${encodeURIComponent(cat.slug)}" class="hover:text-indigo-600 transition">${escapeHtml(cat.name)}</a>
              </h2>
              <p class="text-sm text-slate-500 mt-1 mb-4">${escapeHtml(cat.description || "")}</p>
              ${
                cat.subcategories && cat.subcategories.length
                  ? `<div class="mt-auto pt-3 border-t border-slate-100">
                      <p class="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-2">Subcategories</p>
                      <div class="flex flex-wrap gap-2">
                        ${cat.subcategories
                          .map(
                            (sub) =>
                              `<a href="shop.html?category=${encodeURIComponent(sub.slug)}" class="px-3 py-1 rounded-full bg-slate-100 hover:bg-indigo-50 hover:text-indigo-600 text-xs font-medium text-slate-700 transition">${escapeHtml(sub.name)} (${sub.product_count})</a>`
                          )
                          .join("")}
                      </div>
                    </div>`
                  : ""
              }
            </div>
          </div>`
        )
        .join("");
    } catch (err) {
      container.innerHTML = `<div class="col-span-full rounded-xl bg-rose-50 border border-rose-200 text-rose-700 p-5 text-sm">${escapeHtml(err.message)}</div>`;
    }
  });
})();
