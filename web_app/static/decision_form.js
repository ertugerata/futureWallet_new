/* Shared Decision Form Module — used by dashboard modal and decision_form.html */
'use strict';

/**
 * Reads form configuration from a `<script type="application/json">` block
 * with id "decision-form-cfg" that must exist in the same document.
 * Returns a config object suitable for passing to renderDecisionForm().
 */
function _readFormConfig() {
    const cfgEl = document.getElementById('decision-form-cfg')
    if (!cfgEl) return null
    try {
        const raw = cfgEl.innerHTML.trim()
        if (!raw) return null
        const cfg = JSON.parse(raw)
        return {
            currency: cfg.currency || 'TRY',
            onSubmit: async (formData) => {
                const url = cfg['data-onsubmit-url'] || '/api/decisions'
                const method = cfg['data-onsubmit-method'] || 'POST'
                const headers = JSON.parse(cfg['data-onsubmit-headers'] || '{"Content-Type":"application/json"}')
                const credentials = cfg['data-onsubmit-credentials'] || 'same-origin'
                const res = await fetch(url, { method, headers, credentials, body: JSON.stringify(formData) })
                if (res.status === 401) {
                    window.location.href = '/web/login'
                    return
                }
                if (res.ok) {
                    window.location.href = '/web/'
                } else {
                    const err = await res.json().catch(() => ({ detail: res.statusText }))
                    const msg = Array.isArray(err.detail)
                        ? err.detail.map(d => (d.loc || []).join('.') + ': ' + d.msg).join('\n')
                        : (err.detail || res.statusText)
                    throw new Error(msg)
                }
            },
            onCancel: cfg.onCancel, // undefined → caller may omit cancel button
        }
    } catch (e) {
        console.error('decision-form config read error', e)
        return null
    }
}

/**
 * Renders a decision form into the given container.
 * @param {HTMLElement} container - The container element to render the form into
 * @param {Object} options - Configuration options
 * @param {Function} options.onSubmit - Callback function(formData) to handle form submission
 * @param {Function} [options.onCancel] - Optional callback for cancel button
 * @param {Object} [options.initialData] - Optional initial form data
 * @param {string} [options.currency='TRY'] - Current currency for display (TRY|USD)
 * @returns {HTMLFormElement} The created form element
 */
function renderDecisionForm(container, options) {
    const cfg = _readFormConfig() || options
    const { onSubmit, onCancel, initialData = {}, currency = cfg.currency } = cfg

    const formHtml = `
        <div class="form-row">
            <label>Varlık Sembolü</label>
            <input type="text" name="asset_symbol" required placeholder="BTC, ETH, GC=F, THYAO.IS…" value="${escapeHtml(initialData.asset_symbol || '')}">
        </div>
        <div class="form-row">
            <label>Eylem</label>
            <select name="action" required>
                <option value="BUY" ${initialData.action === 'BUY' ? 'selected' : ''}>Alış (BUY)</option>
                <option value="SELL" ${initialData.action === 'SELL' ? 'selected' : ''}>Satış (SELL)</option>
                <option value="HOLD" ${initialData.action === 'HOLD' ? 'selected' : ''}>Tut (HOLD)</option>
            </select>
        </div>
        <div class="form-row">
            <label>Duygu / Neden (Sentiment)</label>
            <select name="sentiment" required>
                <option value="FOMO" ${initialData.sentiment === 'FOMO' ? 'selected' : ''}>FOMO – korku/kaçırma</option>
                <option value="STRATEGIC" ${initialData.sentiment === 'STRATEGIC' ? 'selected' : ''}>Stratejik Analiz</option>
                <option value="PANIC" ${initialData.sentiment === 'PANIC' ? 'selected' : ''}>Panik Satışı</option>
                <option value="DIVIDEND" ${initialData.sentiment === 'DIVIDEND' ? 'selected' : ''}>Temettü / Gelir</option>
                <option value="OPPORTUNITY" ${initialData.sentiment === 'OPPORTUNITY' ? 'selected' : ''}>Fırsat</option>
            </select>
        </div>
        <div class="form-row form-row-wide">
            <label>Gerekçesi (Rationale)</label>
            <textarea name="rationale" rows="3" required placeholder="Neden bu kararı aldın?">${escapeHtml(initialData.rationale || '')}</textarea>
        </div>
        <div class="form-row form-row-wide">
            <label>Hedef Fiyat (opsiyonel, ${currency})</label>
            <input type="number" name="target_price" step="0.01" placeholder="örn: 50000" value="${escapeHtml(initialData.target_price || '')}">
        </div>
        <div class="form-row">
            <label>Hedef Tarih (opsiyonel)</label>
            <input type="date" name="target_date" value="${escapeHtml(initialData.target_date || '')}">
        </div>
        <div class="form-row">
            <label>Karar Tarihi (opsiyonel, geçmiş olabilir)</label>
            <input type="date" name="decision_date" value="${escapeHtml(initialData.decision_date || '')}">
        </div>
        <div class="modal-actions">
            <button type="submit" class="btn btn-primary">Kaydet</button>
            ${onCancel ? '<button type="button" class="btn btn-ghost btn-cancel">İptal</button>' : ''}
        </div>
        <p class="login-error" id="formError" hidden></p>
    `;

    container.innerHTML = formHtml;
    const form = container.querySelector('form');
    const errEl = container.querySelector('#formError');

    function showError(msg) {
        errEl.textContent = msg;
        errEl.hidden = false;
    }

    form.addEventListener('submit', async function (e) {
        e.preventDefault();
        errEl.hidden = true;

        const formData = new FormData(form);
        const data = {};
        for (const kv of formData) {
            if (kv[1] !== '' && kv[1] != null) data[kv[0]] = kv[1];
        }

        try {
            await onSubmit(data);
        } catch (err) {
            showError('Hata: ' + err.message);
        }
    });

    const cancelBtn = container.querySelector('.btn-cancel');
    if (cancelBtn && onCancel) {
        cancelBtn.addEventListener('click', onCancel);
    }

    return form;
}

function escapeHtml(text) {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
}

// Export for module usage
if (typeof module !== 'undefined' && module.exports) {
    module.exports = { renderDecisionForm, escapeHtml };
}