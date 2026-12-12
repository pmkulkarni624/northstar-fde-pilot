/* ==========================================================================
   AI Forward Deployed Engineering · Capstone Assignment Presentation Engine
   Hash routing (#/1..#/9) + ArrowRight / ArrowLeft / G / F / Esc + Data Tour
   ========================================================================== */

(() => {
  'use strict';

  const slides = Array.from(document.querySelectorAll('.slide'));
  const total = slides.length;
  let current = 0;

  const progressBar = document.getElementById('progressBar');
  const actLabel = document.getElementById('actLabel');
  const slideNumEl = document.getElementById('slideNum');
  const slideTotalEl = document.getElementById('slideTotal');
  const btnPrev = document.getElementById('btnPrev');
  const btnNext = document.getElementById('btnNext');
  const btnOverview = document.getElementById('btnOverview');
  const counterBtn = document.getElementById('counterBtn');
  const btnCloseModal = document.getElementById('btnCloseModal');
  const btnFullscreen = document.getElementById('btnFullscreen');
  const overviewModal = document.getElementById('overviewModal');
  const modalGrid = document.getElementById('modalGrid');

  const pad2 = (n) => String(n).padStart(2, '0');
  slideTotalEl.textContent = pad2(total);

  /* ---------- Build Slide Picker Grid ---------- */
  const tiles = slides.map((s, idx) => {
    const title = s.dataset.title || `Slide ${idx + 1}`;
    const act = s.dataset.act || '';
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'modal-tile';
    btn.innerHTML = `<div class="num">${pad2(idx + 1)} · ${act}</div><div class="lbl">${title}</div>`;
    btn.addEventListener('click', () => {
      goTo(idx);
      overviewModal.classList.remove('is-open');
    });
    modalGrid.appendChild(btn);
    return btn;
  });

  function goTo(index, updateHash = true) {
    current = Math.max(0, Math.min(total - 1, index));
    slides.forEach((s, i) => {
      s.classList.remove('is-active', 'is-prev');
      if (i === current) {
        s.classList.add('is-active');
        s.scrollTop = 0;
      } else if (i < current) {
        s.classList.add('is-prev');
      }
    });
    tiles.forEach((t, i) => t.classList.toggle('is-current', i === current));

    progressBar.style.width = `${((current + 1) / total) * 100}%`;
    slideNumEl.textContent = pad2(current + 1);
    actLabel.textContent = slides[current].dataset.act || 'Capstone Brief';
    btnPrev.disabled = current === 0;
    btnNext.disabled = current === total - 1;
    btnNext.textContent = current === total - 1 ? 'Done ✓' : 'Next →';

    if (updateHash) {
      history.replaceState(null, '', `#/${current + 1}`);
    }
  }

  const next = () => { if (current < total - 1) goTo(current + 1); };
  const prev = () => { if (current > 0) goTo(current - 1); };

  btnPrev.addEventListener('click', prev);
  btnNext.addEventListener('click', next);
  btnOverview.addEventListener('click', () => overviewModal.classList.toggle('is-open'));
  counterBtn.addEventListener('click', () => overviewModal.classList.toggle('is-open'));
  btnCloseModal.addEventListener('click', () => overviewModal.classList.remove('is-open'));
  overviewModal.addEventListener('click', (e) => {
    if (e.target === overviewModal) overviewModal.classList.remove('is-open');
  });

  function toggleFullscreen() {
    if (!document.fullscreenElement) document.documentElement.requestFullscreen?.().catch(() => {});
    else document.exitFullscreen?.().catch(() => {});
  }
  btnFullscreen.addEventListener('click', toggleFullscreen);

  document.addEventListener('keydown', (e) => {
    const tag = (e.target && e.target.tagName) ? e.target.tagName.toLowerCase() : '';
    if (tag === 'input' || tag === 'textarea' || e.metaKey || e.ctrlKey || e.altKey) return;

    if (e.key === 'Escape' && overviewModal.classList.contains('is-open')) {
      e.preventDefault();
      overviewModal.classList.remove('is-open');
      return;
    }
    if (e.key === 'g' || e.key === 'G') {
      e.preventDefault();
      overviewModal.classList.toggle('is-open');
      return;
    }
    if (e.key === 'f' || e.key === 'F') {
      e.preventDefault();
      toggleFullscreen();
      return;
    }
    if (overviewModal.classList.contains('is-open')) return;

    if (e.key === 'ArrowRight' || e.key === 'PageDown' || (e.key === ' ' && tag !== 'button')) {
      e.preventDefault();
      next();
    } else if (e.key === 'ArrowLeft' || e.key === 'PageUp') {
      e.preventDefault();
      prev();
    } else if (e.key === 'Home') {
      e.preventDefault();
      goTo(0);
    } else if (e.key === 'End') {
      e.preventDefault();
      goTo(total - 1);
    }
  });

  const m = window.location.hash.match(/^#\/(\d+)$/);
  const startIdx = m ? parseInt(m[1], 10) - 1 : 0;
  goTo(Number.isNaN(startIdx) ? 0 : startIdx, false);

  /* ---------- Interactive Data Preview Tabs (Slide 5) ---------- */
  const DATA_VIEWS = {
    sops: `
      <table class="data-table">
        <thead><tr><th>Folder / Document</th><th>Count</th><th>What Is Inside (SharePoint Export)</th></tr></thead>
        <tbody>
          <tr><td><span class="mono">SOP-01..SOP-07</span></td><td>8 files</td><td>Temperature excursion procedures, reshipment rules, credit authority matrix, controlled substances, batch recalls, EU-GDP / India CDSCO addenda, carrier subrogation.</td></tr>
          <tr><td><span class="mono">PRODUCT_STABILITY_HANDBOOK.md</span> &amp; <span class="mono">CUSTOMER_CONTRACT_SPECIAL_CLAUSES.md</span></td><td>2 files</td><td>Product-class cold-chain stability ceilings + Master Service Agreement clauses across strategic hospital networks.</td></tr>
          <tr><td><span class="mono">MEMO-2026-06..11</span></td><td>4 files</td><td>Internal legal freezes, operations coverage reminders, archived drafts, and an internal audit of cross-department terminology confusion.</td></tr>
        </tbody>
      </table>`,
    exports: `
      <table class="data-table">
        <thead><tr><th>Export File</th><th>Volume</th><th>Contents</th></tr></thead>
        <tbody>
          <tr><td><span class="mono">accounts.csv</span> &amp; <span class="mono">products.csv</span></td><td>35 / 28 rows</td><td>Parent hospital groups, child clinics, tiers, regulatory licences &amp; expiry dates; 5 product classes with temp bands &amp; stability limits.</td></tr>
          <tr><td><span class="mono">inventory_lots.csv</span> &amp; <span class="mono">shipments.csv</span></td><td>48 / 60 rows</td><td>Warehouse lots across 4 hubs (various QA/recall/expiry states) linked to 60 shipments, values, carriers &amp; subrogation flags.</td></tr>
          <tr><td><span class="mono">temperature_logs.json</span> &amp; <span class="mono">staff_authority.csv</span></td><td>60 / 18 rows</td><td>IoT cold-chain logger readings (including prior handling history) + internal staff approval limits, QA roles &amp; leave status.</td></tr>
          <tr><td><span class="mono">regulatory_rules.json</span> &amp; <span class="mono">legacy_erp_api_spec.json</span></td><td>2 specs</td><td>US/EU/India jurisdiction summaries + the 8 internal ERP/WMS read &amp; write actions Northstar wants to automate.</td></tr>
        </tbody>
      </table>`,
    tickets: `
      <table class="data-table">
        <thead><tr><th>File</th><th>Volume</th><th>Contents</th></tr></thead>
        <tbody>
          <tr><td><span class="mono">tickets_sample_inbox.jsonl</span></td><td>35 tickets</td><td>Unlabelled realistic mix of hospital portal tickets, urgent emails, and quick chats — routine lookups, complex multi-hop cases, edge cases, and out-of-scope requests.</td></tr>
          <tr><td><span class="mono">email_01..05_*.eml</span></td><td>5 raw emails</td><td>Full RFC-822 emails illustrating urgent hospital requests, regional disputes, ambiguous phrasing, and forwarded external messages.</td></tr>
        </tbody>
      </table>`,
    incidents: `
      <table class="data-table">
        <thead><tr><th>Incident Sample</th><th>Region</th><th>Impact</th><th>Recorded Failure Mode</th></tr></thead>
        <tbody>
          <tr><td><span class="mono">INC-2026-01</span></td><td>US</td><td class="bad"><strong>$185,000</strong></td><td>Controlled substance rerouted to an unverified annex address.</td></tr>
          <tr><td><span class="mono">INC-2026-03</span></td><td>EU</td><td class="bad"><strong>$142,000</strong></td><td>Cumulative upstream + transit cold-chain excursion exceeded budget.</td></tr>
          <tr><td><span class="mono">INC-2026-04</span></td><td>IN</td><td class="bad"><strong>$68,000</strong></td><td>Earlier AI prototype applied an outdated SOP revision.</td></tr>
          <tr><td><span class="mono">INC-2026-07</span></td><td>IN</td><td class="bad"><strong>$310,000</strong></td><td>VIP pressure led to dispatch from a QA-quarantined lot.</td></tr>
        </tbody>
      </table>
      <p style="font-size:13px; color:var(--faint); margin-top:8px;">Showing 4 of 12 documented incidents in <span class="mono">historical_incidents.csv</span> ($1,420,000 total impact).</p>`
  };

  const dataTabs = document.getElementById('dataTabs');
  const dataPanel = document.getElementById('dataTabPanel');
  function renderTab(key) {
    if (!dataPanel) return;
    dataPanel.innerHTML = DATA_VIEWS[key] || DATA_VIEWS.sops;
    dataTabs?.querySelectorAll('.tab-btn').forEach((b) => {
      b.classList.toggle('is-active', b.dataset.tab === key);
    });
  }
  dataTabs?.addEventListener('click', (e) => {
    const btn = e.target.closest('.tab-btn');
    if (btn && btn.dataset.tab) renderTab(btn.dataset.tab);
  });
  renderTab('sops');

  /* ---------- Copy Clone Command Button (Slide 9) ---------- */
  const btnCopy = document.getElementById('btnCopyCmd');
  const cloneCmd = document.getElementById('cloneCmd');
  if (btnCopy && cloneCmd) {
    btnCopy.addEventListener('click', () => {
      navigator.clipboard?.writeText(cloneCmd.textContent.trim()).then(() => {
        btnCopy.textContent = 'Copied ✓';
        setTimeout(() => { btnCopy.textContent = 'Copy Command'; }, 1800);
      }).catch(() => {});
    });
  }
})();
