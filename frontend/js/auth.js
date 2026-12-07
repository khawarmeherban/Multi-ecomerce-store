/**
 * Customer Authentication, Registration, Profile, Password Change, and Address Book Controller
 */

(function () {
  "use strict";

  const { apiFetch, getToken, setAuthSession, escapeHtml, showToast } = window.NovaAPI;
  const { initStorefrontShell } = window.NovaUI;

  // Staff land in their own portal; buyer redirects are honored only when same-origin and outside staff portals.
  function getNextRedirect(user) {
    const role = user?.role;
    if (role === "admin" || role === "super_admin") return "admin/dashboard.html";
    if (role === "seller" || role === "seller_staff") return "seller/dashboard.html";
    if (role === "delivery_staff") return "delivery/dashboard.html";
    if (role === "support_agent") return "support/dashboard.html";
    const next = new URLSearchParams(window.location.search).get("next");
    if (next) {
      try {
        const destination = new URL(next, window.location.href);
        const pathParts = destination.pathname.split("/").filter(Boolean);
        if (destination.origin === window.location.origin && !pathParts.some((p) => ["admin", "seller", "delivery", "support"].includes(p))) {
          return destination.pathname + destination.search + destination.hash;
        }
      } catch {
        return "index.html";
      }
    }
    return "index.html";
  }

  function initLoginPage() {
    const form = document.getElementById("login-form");
    if (!form) return;

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = document.getElementById("login-submit-btn");
      btn.disabled = true;
      btn.textContent = "Signing in...";

      try {
        const email = document.getElementById("login-email").value.trim();
        const password = document.getElementById("login-password").value;
        const data = await apiFetch("/api/auth/login", {
          method: "POST",
          body: JSON.stringify({ email, password }),
        });
        setAuthSession(data.access_token, data.user);
        showToast(`Welcome back, ${data.user.full_name}!`, "success");
        setTimeout(() => (window.location.href = getNextRedirect(data.user)), 350);
      } catch (err) {
        showToast(err.message, "error");
        btn.disabled = false;
        btn.textContent = "Sign In";
      }
    });
  }

  function initRegisterPage() {
    const form = document.getElementById("register-form");
    if (!form) return;

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const password = document.getElementById("reg-password").value;
      const confirm = document.getElementById("reg-confirm").value;
      if (password !== confirm) {
        showToast("Passwords do not match.", "error");
        return;
      }

      const btn = document.getElementById("reg-submit-btn");
      btn.disabled = true;
      btn.textContent = "Creating Account...";

      try {
        const payload = {
          full_name: document.getElementById("reg-name").value.trim(),
          email: document.getElementById("reg-email").value.trim(),
          phone: document.getElementById("reg-phone").value.trim() || null,
          password,
        };
        const data = await apiFetch("/api/auth/register", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        setAuthSession(data.access_token, data.user);
        showToast("Account created successfully!", "success");
        setTimeout(() => (window.location.href = getNextRedirect(data.user)), 400);
      } catch (err) {
        showToast(err.message, "error");
        btn.disabled = false;
        btn.textContent = "Create Account";
      }
    });
  }

  async function loadAddresses() {
    const list = document.getElementById("profile-addresses-list");
    if (!list) return;
    try {
      const addresses = await apiFetch("/api/addresses");
      if (!addresses.length) {
        list.innerHTML = `<p class="text-sm text-slate-500">No saved addresses yet.</p>`;
        return;
      }
      list.innerHTML = addresses
        .map(
          (a) => `
          <div class="p-4 rounded-xl border ${a.is_default ? "border-indigo-500 bg-indigo-50/30" : "border-slate-200"} flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div class="text-sm">
              <div class="flex items-center gap-2">
                <span class="font-bold text-slate-900">${escapeHtml(a.label || "Address")}</span>
                ${a.is_default ? '<span class="px-2 py-0.5 rounded-full bg-indigo-100 text-indigo-700 text-[11px] font-semibold">Default</span>' : ""}
              </div>
              <p class="text-slate-700 mt-1">${escapeHtml(a.full_name)} &bull; ${escapeHtml(a.phone)}</p>
              <p class="text-slate-500 text-xs mt-0.5">${escapeHtml(a.address_line1)}${a.address_line2 ? ", " + escapeHtml(a.address_line2) : ""}, ${escapeHtml(a.city)} ${escapeHtml(a.postal_code)}, ${escapeHtml(a.country)}</p>
            </div>
            <div class="flex items-center gap-2">
              ${!a.is_default ? `<button type="button" data-default-addr="${a.id}" class="px-3 py-1.5 rounded-lg border border-slate-200 text-xs font-semibold hover:bg-slate-50">Set Default</button>` : ""}
              <button type="button" data-delete-addr="${a.id}" class="px-3 py-1.5 rounded-lg text-xs font-semibold text-rose-600 hover:bg-rose-50">Delete</button>
            </div>
          </div>`
        )
        .join("");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function initProfilePage() {
    const profileForm = document.getElementById("profile-form");
    if (!profileForm) return;

    if (!getToken()) {
      window.location.href = "login.html?next=profile.html";
      return;
    }

    try {
      const me = await apiFetch("/api/auth/me");
      document.getElementById("prof-name").value = me.full_name || "";
      document.getElementById("prof-email").value = me.email || "";
      document.getElementById("prof-phone").value = me.phone || "";
      document.getElementById("prof-role-badge").textContent = me.role.toUpperCase();
    } catch (err) {
      if (err.status === 401) {
        window.location.href = "login.html?next=profile.html";
        return;
      }
      showToast(err.message, "error");
      const cachedUser = window.NovaAPI.getCurrentUser();
      document.getElementById("prof-name").value = cachedUser?.full_name || "";
      document.getElementById("prof-email").value = cachedUser?.email || "";
      document.getElementById("prof-phone").value = cachedUser?.phone || "";
      document.getElementById("prof-role-badge").textContent = cachedUser?.role?.toUpperCase() || "CUSTOMER";
    }

    loadAddresses();

    profileForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const updated = await apiFetch("/api/auth/me", {
          method: "PUT",
          body: JSON.stringify({
            full_name: document.getElementById("prof-name").value.trim(),
            phone: document.getElementById("prof-phone").value.trim() || null,
          }),
        });
        setAuthSession(getToken(), updated);
        showToast("Profile updated.", "success");
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    document.getElementById("password-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await apiFetch("/api/auth/change-password", {
          method: "POST",
          body: JSON.stringify({
            current_password: document.getElementById("pw-current").value,
            new_password: document.getElementById("pw-new").value,
          }),
        });
        e.target.reset();
        showToast("Password changed successfully.", "success");
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    document.getElementById("address-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await apiFetch("/api/addresses", {
          method: "POST",
          body: JSON.stringify({
            label: document.getElementById("addr-label").value.trim() || "Home",
            full_name: document.getElementById("addr-name").value.trim(),
            phone: document.getElementById("addr-phone").value.trim(),
            address_line1: document.getElementById("addr-line1").value.trim(),
            city: document.getElementById("addr-city").value.trim(),
            postal_code: document.getElementById("addr-postal").value.trim(),
            country: document.getElementById("addr-country").value.trim() || "United States",
            is_default: document.getElementById("addr-default").checked,
          }),
        });
        e.target.reset();
        showToast("Shipping address added.", "success");
        loadAddresses();
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    document.getElementById("profile-addresses-list")?.addEventListener("click", async (e) => {
      const defBtn = e.target.closest("[data-default-addr]");
      const delBtn = e.target.closest("[data-delete-addr]");
      try {
        if (defBtn) {
          await apiFetch(`/api/addresses/${defBtn.getAttribute("data-default-addr")}`, {
            method: "PUT",
            body: JSON.stringify({ is_default: true }),
          });
          showToast("Default address updated.", "success");
          loadAddresses();
        } else if (delBtn) {
          await apiFetch(`/api/addresses/${delBtn.getAttribute("data-delete-addr")}`, {
            method: "DELETE",
          });
          showToast("Address deleted.", "info");
          loadAddresses();
        }
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    initStorefrontShell("auth");
    document.querySelectorAll("form").forEach((form) => {
      form.addEventListener("invalid", () => {
        showToast("Please check the required fields.", "warning", { key: "form-validation" });
      }, true);
    });
    initLoginPage();
    initRegisterPage();
    initProfilePage();
  });
})();
