/* TSun BanCheck V2 — same API contract as before:
   GET /bancheck?uid=<numeric> -> combined JSON; 400 bad uid;
   503/500 may carry partial data + error. No backend changes.
   Verdict is rendered as a rubber stamp on the verification pass. */
(function () {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const form = $('lookupForm'), uidInput = $('uidInput'), checkBtn = $('checkBtn'),
        clearBtn = $('clearBtn'), loader = $('loader'), errorMsg = $('errorMessage'),
        ticket = $('check'), stamp = $('statusHero'), stampIcon = $('statusIcon'),
        stampWord = $('statusBadge'), statusMessage = $('statusMessage'),
        nicknameEl = $('nickname'), rawPanel = $('rawPanel'), rawJson = $('rawJson'),
        rawToggle = $('rawToggle'), scanline = $('scanline');
  const checkLabel = checkBtn.textContent;
  let isChecking = false;

  function setText(id, value) {
    const el = $(id);
    if (el) el.textContent = value != null && value !== '' ? String(value) : 'N/A';
  }
  function showError(msg) { errorMsg.textContent = msg; errorMsg.hidden = false; }
  function hideError() { errorMsg.textContent = ''; errorMsg.hidden = true; }
  function setLoading(on) {
    checkBtn.disabled = on;
    checkBtn.textContent = on ? 'STAMPING…' : checkLabel;
    uidInput.disabled = on;
    loader.hidden = !on;
    scanline.hidden = !on;
  }
  function syncClear() { clearBtn.hidden = !uidInput.value; }

  function setStamp(state, icon, word, animate) {
    stamp.className = 'stamp state-' + state;
    stampIcon.textContent = icon;
    stampWord.textContent = word;
    if (animate) {
      void stamp.offsetWidth; /* restart the stamp-in animation */
      stamp.classList.add('stamp-in');
    }
  }

  function clearResult(uid) {
    setText('nickname', null); setText('region', null);
    nicknameEl.className = 'account-name is-unknown';
    setStamp('unknown', '?', 'CHECKING…', false);
    statusMessage.textContent = 'Checking account…';
    $('checkedAt').textContent = 'Not available';
    $('responseInfo').textContent = 'N/A';
    $('statusText').textContent = uid || 'N/A';
    $('responseState').textContent = 'Loading';
    $('serialNo').textContent = uid || '— — —';
    $('stubSerial').textContent = uid || '000000000';
    rawJson.textContent = '{}';
  }

  function updateUI(data, partial) {
    setText('nickname', data.nickname);
    setText('region', data.region);
    $('checkedAt').textContent = data.Last_Login || data.AccountLastLogin || 'Not available';
    $('statusText').textContent = data.uid || 'N/A';
    $('responseInfo').textContent = data.AccountLevel != null ? String(data.AccountLevel) : 'N/A';
    if (data.uid) {
      $('serialNo').textContent = data.uid;
      $('stubSerial').textContent = data.uid;
    }

    const banned = data.is_banned === true ||
      (data.is_banned == null && typeof data.status === 'string' && data.status.toUpperCase() === 'BANNED');
    const clean = data.is_banned === false;

    if (banned) {
      setStamp('banned', '⊘', 'BANNED', true);
      statusMessage.textContent = 'This account appears to be banned.';
      nicknameEl.className = 'account-name is-banned';
    } else if (clean && partial) {
      setStamp('partial', '!', 'PARTIAL', true);
      statusMessage.textContent = 'No ban detected, but profile data is incomplete right now.';
      nicknameEl.className = 'account-name is-unknown';
    } else if (clean) {
      setStamp('clean', '✓', 'CLEAN', true);
      statusMessage.textContent = 'No ban detected for this account.';
      nicknameEl.className = 'account-name is-clean';
    } else {
      setStamp('unknown', '?', 'UNKNOWN', true);
      statusMessage.textContent = 'Ban status is not available for this lookup.';
      nicknameEl.className = 'account-name is-unknown';
    }
  }

  function showRaw(data) {
    try { rawJson.textContent = JSON.stringify(data, null, 2); }
    catch { rawJson.textContent = String(data); }
    /* Panel stays closed; user opens it when wanted. */
  }

  function scrollToResult() {
    if (window.innerWidth < 960) {
      const target = errorMsg.hidden ? ticket : errorMsg;
      const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      target.scrollIntoView({ behavior: reduced ? 'auto' : 'smooth', block: 'start' });
    }
  }

  async function performCheck() {
    if (isChecking) return;
    const uid = uidInput.value.trim();
    if (!uid) { showError('Please enter a Player UID.'); uidInput.focus(); return; }
    if (!/^\d+$/.test(uid)) { showError('Invalid UID format. UID must contain numbers only.'); uidInput.focus(); return; }

    hideError(); clearResult(uid); setLoading(true); isChecking = true;
    try {
      const startMs = Date.now();
      const response = await fetch(`/bancheck?uid=${encodeURIComponent(uid)}`);
      const latencyMs = Date.now() - startMs;
      const data = await response.json();

      $('lookupSpeed').textContent = latencyMs < 1200 ? 'Fast Lookup' : 'Lookup Active';
      $('apiStatus').textContent = response.ok ? 'Operational' : 'Error';
      $('responseState').textContent = data.status ||
        (data.is_banned === true ? 'BANNED' : data.is_banned === false ? 'OK'
          : (response.ok ? 'Unknown' : `HTTP ${response.status}`));

      if (response.ok) {
        updateUI(data, !!data.error); showRaw(data);
        if (data.error) showError(data.error + ' (partial results shown)');
      } else if (response.status === 400) {
        showError(data.error || 'Invalid UID. Please check and try again.');
        setStamp('unknown', '?', 'AWAITING CHECK', false);
        statusMessage.textContent = 'No result yet. Enter a UID above.';
      } else if (response.status === 503 || response.status === 500) {
        updateUI(data, true); showRaw(data);
        showError((data.error || 'One or more upstream services are temporarily unavailable.') + ' (partial results shown)');
      } else {
        setStamp('unknown', '?', 'UNKNOWN', true);
        statusMessage.textContent = 'Ban status is not available for this lookup.';
        showError(data.error || `Unexpected error (HTTP ${response.status}). Please try again.`);
      }
      scrollToResult();
    } catch (err) {
      console.error('[TSun] Lookup failed:', err);
      $('responseState').textContent = 'Network Error';
      $('apiStatus').textContent = 'Unavailable';
      setStamp('unknown', '?', 'UNKNOWN', true);
      statusMessage.textContent = 'Ban status is not available for this lookup.';
      showError('Unable to reach the server. Check your connection and try again.');
      scrollToResult();
    } finally {
      setLoading(false); isChecking = false;
    }
  }

  form.addEventListener('submit', (e) => { e.preventDefault(); performCheck(); });
  uidInput.addEventListener('input', () => {
    uidInput.value = uidInput.value.replace(/[^\d]/g, '');
    syncClear();
  });
  clearBtn.addEventListener('click', () => { uidInput.value = ''; syncClear(); uidInput.focus(); });

  rawToggle.addEventListener('click', () => {
    const open = rawPanel.hidden;
    rawPanel.hidden = !open;
    rawToggle.setAttribute('aria-expanded', String(open));
    rawToggle.querySelector('.accordion-chevron').textContent = open ? '−' : '+';
  });

  async function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      try { await navigator.clipboard.writeText(text); return; }
      catch { /* fall through to the legacy path */ }
    }
    const area = document.createElement('textarea');
    area.value = text;
    area.style.position = 'fixed';
    area.style.opacity = '0';
    document.body.appendChild(area);
    area.select();
    try {
      if (!document.execCommand('copy')) throw new Error('copy failed');
    } finally { area.remove(); }
  }

  document.querySelectorAll('.copy-btn').forEach((button) => {
    const orig = button.textContent;
    let restoreTimer = null;
    button.addEventListener('click', async () => {
      const block = button.closest('.code-block');
      const row = button.closest('.endpoint-row');
      const code = (block && block.querySelector('code')) || (row && row.querySelector('code'));
      if (!code) return;
      clearTimeout(restoreTimer);
      try {
        await copyText(code.textContent);
        button.textContent = 'COPIED!';
      } catch { button.textContent = 'FAILED'; }
      restoreTimer = setTimeout(() => { button.textContent = orig; }, 1800);
    });
  });

  syncClear();
})();
