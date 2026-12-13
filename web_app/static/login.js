/* FutureWallet giriş ekranı — /api/auth/login → HttpOnly cookie (fw_session) */
(function () {
  'use strict';
    var form = document.getElementById('loginForm');
    var errEl = document.getElementById('loginError');
    var btn = document.getElementById('btnLogin');

    form.addEventListener('submit', async function (e) {
        e.preventDefault();
        btn.disabled = true;
        btn.textContent = 'Giriş yapılıyor…';
        errEl.hidden = true;
        try {
            var res = await fetch('/api/auth/login', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-Requested-With': 'XMLHttpRequest',
                },
                credentials: 'same-origin',
                body: JSON.stringify({
                    identity: document.getElementById('email').value.trim(),
                    password: document.getElementById('password').value,
                }),
            });
      if (!res.ok) {
        var detail = await res.json().catch(function () { return {}; });
        throw new Error(detail.detail || detail.message || ('HTTP ' + res.status));
      }
      // Cookie tarayıcı tarafından otomatik saklanır (HttpOnly)
      window.location.href = '/web/';
    } catch (err) {
      errEl.textContent = 'Giriş başarısız: ' + err.message;
      errEl.hidden = false;
      btn.disabled = false;
      btn.textContent = 'Giriş Yap';
    }
  });
})();
