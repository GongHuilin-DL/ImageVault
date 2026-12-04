'use strict';
(function () {
  const $ = s => document.querySelector(s);
  const DEFAULT_UI = { column_count: 0, column_width: 240, gap: 14, card_max_height: 260,
    long_image_ratio: 1.8, page_size: 60, theme: 'dark', show_title: true, show_meta: true, thumb_fit: 'cover' };
  let UI = Object.assign({}, DEFAULT_UI);
  try { Object.assign(UI, JSON.parse(localStorage.getItem('gal_ui') || '{}')); } catch (e) {}
  let views = {};
  try { views = JSON.parse(localStorage.getItem('gal_views') || '{}'); } catch (e) {}
  let history = [];
  try { history = JSON.parse(localStorage.getItem('gal_history') || '[]'); } catch (e) {}

  const state = { q: '', sort: 'id', order: 'desc', page: 1, pageSize: UI.page_size,
    total: 0, items: [], loading: false, done: false, focus: -1, took: 0 };
  const lb = { open: false, data: null, i: 0, zoom: 1, tx: 0, ty: 0, mode: 'fit' };

  const gallery = $('#gallery'), sentinel = $('#sentinel');
  let toastTimer;
  function toast(msg) {
    let t = $('#toast');
    if (!t) { t = document.createElement('div'); t.id = 'toast'; t.className = 'toast'; document.body.appendChild(t); }
    t.textContent = msg; t.classList.add('show');
    clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.remove('show'), 1800);
  }
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  async function copy(text, what) {
    if (!text) return;
    try { await navigator.clipboard.writeText(text); toast('已复制' + what); }
    catch (e) {
      const ta = document.createElement('textarea'); ta.value = text; document.body.appendChild(ta);
      ta.select(); try { document.execCommand('copy'); toast('已复制' + what); } catch (_) { toast('复制失败'); }
      document.body.removeChild(ta);
    }
  }
  function openUrl(u) { if (u) window.open(u, '_blank'); }
  function openFolder(p) { if (!p) return; fetch('/api/open?path=' + encodeURIComponent(p), { method: 'POST' }).catch(() => toast('打开文件夹失败（仅本机可用）')); }

  function applyUI() {
    const r = document.documentElement.style;
    r.setProperty('--cols', UI.column_count);
    r.setProperty('--colw', UI.column_width + 'px');
    r.setProperty('--gap', UI.gap + 'px');
    r.setProperty('--cardh', UI.card_max_height + 'px');
    r.setProperty('--fit', UI.thumb_fit);
    document.documentElement.setAttribute('data-theme', UI.theme);
    state.pageSize = UI.page_size;
  }
  function saveUI() { localStorage.setItem('gal_ui', JSON.stringify(UI)); }
  function saveViews() { localStorage.setItem('gal_views', JSON.stringify(views)); }
  function saveHistory() { localStorage.setItem('gal_history', JSON.stringify(history.slice(0, 30))); }

  function cardHTML(v) {
    const c = v.cover;
    const sub = UI.show_meta ? '<div class="sub"><span>P' + v.page + '</span><span>' + (v.image_count || 0) + ' 张</span></div>' : '';
    const thumb = c
      ? '<img src="/api/image/' + c.id + '/thumb?h=' + Math.min(UI.card_max_height * 2, 640) + '" loading="lazy" alt="">'
      : '<div style="height:100%;display:grid;place-items:center;color:var(--fg2)">无图片</div>';
    return '<div class="card' + (c && c.is_long ? ' long' : '') + '" data-id="' + v.id + '" tabindex="0">' +
      '<div class="thumb">' + thumb + '<div class="badges">' + (c && c.is_long ? '<span class="badge long">长图</span>' : '') +
      '<span class="badge page">P' + v.page + '</span></div></div>' +
      (UI.show_title ? '<div class="meta"><div class="title">' + (esc(v.video_title) || '<i>（无标题）</i>') + '</div>' + sub + '</div>' : '') +
      '</div>';
  }
  function render(append) {
    if (!append) { gallery.innerHTML = ''; state.focus = -1; }
    const start = gallery.children.length;
    const frag = document.createDocumentFragment();
    for (let i = start; i < state.items.length; i++) {
      const d = document.createElement('div'); d.innerHTML = cardHTML(state.items[i]);
      frag.appendChild(d.firstChild);
    }
    gallery.appendChild(frag);
    $('#empty').classList.toggle('hidden', !(state.total === 0 && state.done));
    if (!append && state.items.length) setFocus(0);
  }
  function setFocus(i) {
    const n = gallery.children.length;
    if (!n) return;
    i = Math.max(0, Math.min(n - 1, i));
    Array.from(gallery.children).forEach((el, k) => { el.classList.toggle('focus', k === i); el.tabIndex = k === i ? 0 : -1; });
    gallery.children[i].scrollIntoView({ block: 'center' });
    gallery.children[i].focus({ preventScroll: true });
    state.focus = i;
  }
  function gridCols() {
    const cs = getComputedStyle(gallery).gridTemplateColumns;
    return Math.max(1, cs.split(' ').filter(Boolean).length);
  }
  function move(dx, dy) {
    if (!gallery.children.length) return;
    if (state.focus < 0) { setFocus(0); return; }
    setFocus(state.focus + dx + dy * gridCols());
  }

  async function refresh(append) {
    if (state.loading) return;
    if (append && state.done) return;
    state.loading = true;
    if (!append) { state.page = 1; state.items = []; state.done = false; }
    $('#loading').classList.remove('hidden');
    try {
      const res = await fetch('/api/search', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query: state.q, sort: state.sort, order: state.order, page: state.page, page_size: state.pageSize })
      });
      if (!res.ok) { const e = await res.json().catch(() => ({})); throw new Error(e.detail || res.status); }
      const d = await res.json();
      state.total = d.total; state.took = d.took_ms;
      state.items = append ? state.items.concat(d.items) : d.items;
      state.done = state.items.length >= d.total;
      render(append);
      $('#stat').textContent = d.total + ' 个视频 · ' + d.took_ms + ' ms';
    } catch (e) {
      toast('检索失败: ' + e.message);
      if (!append) { $('#empty').classList.remove('hidden'); }
    } finally {
      state.loading = false;
      $('#loading').classList.add('hidden');
    }
  }
  function doSearch() {
    const q = $('#q').value.trim();
    if (q && (history[0] !== q)) { history.unshift(q); saveHistory(); renderHistory(); }
    state.q = q;
    gallery.scrollTop = 0;
    refresh(false);
  }
  function renderHistory() {
    const box = $('#historyList');
    box.innerHTML = history.map(h => '<div data-q="' + esc(h) + '">' + esc(h) + '</div>').join('');
    box.classList.toggle('hidden', !history.length);
  }
  function renderViews() {
    $('#views').innerHTML = Object.keys(views).map(k =>
      '<button data-q="' + esc(views[k]) + '" title="' + esc(views[k]) + '">★ ' + esc(k) + '</button>').join('');
  }

  /* ---------- 灯箱 ---------- */
  const imgUrl = id => '/api/image/' + id + '/file';
  function lbShow(data, i) {
    if (!data || !Array.isArray(data.images)) { toast('该视频无可用截图'); return; }
    lb.open = true; lb.data = data; lb.i = i; lb.zoom = 1; lb.tx = 0; lb.ty = 0; lb.mode = 'fit';
    $('#lightbox').classList.remove('hidden');
    $('#lbTitle').textContent = data.video_title || '（无标题）';
    $('#lbMeta').textContent = 'P' + data.page + ' · ' + data.local_dir + ' · ' + (data.image_count || data.images.length) + ' 张';
    $('#lbStrip').innerHTML = data.images.map((im, k) =>
      '<img data-k="' + k + '" src="/api/image/' + im.id + '/thumb?w=120&h=90" class="' + (k === i ? 'on' : '') + '">').join('');
    Array.from($('#lbStrip').children).forEach(el => el.onclick = () => lbGo(+el.dataset.k));
    lbRender();
  }
  function lbRender() {
    const im = lb.data.images[lb.i];
    if (!im) return;
    $('#lbImg').src = imgUrl(im.id);
    $('#lbImgIdx').textContent = lb.i + 1;
    $('#lbImgTotal').textContent = lb.data.images.length;
    Array.from($('#lbStrip').children).forEach((el, k) => el.classList.toggle('on', k === lb.i));
    const pos = state.items.findIndex(v => v.id === lb.data.id);
    const pct = state.total > 1 ? (pos < 0 ? 0 : pos) / (state.total - 1) * 100 : 0;
    $('#lbProgress').style.width = pct + '%';
    applyZoom();
  }
  function applyZoom() {
    const im = $('#lbImg');
    im.style.transform = lb.zoom === 1 && !lb.tx && !lb.ty ? '' : 'translate(' + lb.tx + 'px,' + lb.ty + 'px) scale(' + lb.zoom + ')';
    im.classList.toggle('zoom', lb.zoom > 1);
    $('#lbZoomInfo').classList.toggle('hidden', lb.mode === 'fit');
    if (lb.mode !== 'fit') $('#lbZoomInfo').textContent = Math.round((lb.mode === 'raw' ? 1 : lb.zoom) * 100) + '%';
  }
  function setZoom(z, mode) {
    lb.zoom = Math.max(0.1, Math.min(z, 8));
    if (mode) lb.mode = mode; else lb.mode = lb.zoom > 1.001 ? 'zoom' : 'fit';
    if (lb.mode !== 'zoom') { lb.zoom = 1; lb.tx = 0; lb.ty = 0; }
    applyZoom();
  }
  function lbGo(k) {
    const n = lb.data.images.length;
    lb.i = (k + n) % n; lb.zoom = 1; lb.tx = 0; lb.ty = 0; lb.mode = 'fit';
    lbRender();
  }
  function lbClose() { lb.open = false; $('#lightbox').classList.add('hidden'); if (document.fullscreenElement) document.exitFullscreen(); }
  async function openVideo(id, keepLb) {
    const res = await fetch('/api/video/' + id);
    if (!res.ok) { toast('加载失败'); return; }
    const d = await res.json();
    lbShow(d, 0);
  }
  async function lbNav(dir) {
    if (!lb.data) return;
    try {
      const res = await fetch('/api/search', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query: state.q, sort: 'id', order: 'desc', page: 1, page_size: 1,
          cursor: dir < 0 ? 'before' : 'after', cursor_id: lb.data.id })
      });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const d = await res.json();
      if (d.cursor) { lbShow(d.cursor, 0); } else { toast(dir < 0 ? '已是第一个' : '已是最后一个'); }
    } catch (err) {
      console.error('lbNav failed:', err);
      toast('切换视频失败，详见控制台');
    }
  }
  $('#lbImg').addEventListener('load', () => { if (lb.mode !== 'zoom') setZoom(1, 'fit'); });
  let dragging = null;
  $('#lbImageArea').addEventListener('mousedown', e => {
    if (e.button === 0 && lb.zoom > 1) { dragging = { x: e.clientX - lb.tx, y: e.clientY - lb.ty }; e.preventDefault(); }
  });
  window.addEventListener('mousemove', e => { if (dragging) { lb.tx = e.clientX - dragging.x; lb.ty = e.clientY - dragging.y; applyZoom(); } });
  window.addEventListener('mouseup', () => { dragging = null; });
  $('#lbImageArea').addEventListener('wheel', e => {
    if (!lb.open) return;
    e.preventDefault();
    if (e.ctrlKey || lb.zoom > 1 || lb.mode === 'raw') setZoom(lb.zoom * (e.deltaY < 0 ? 1.15 : 1 / 1.15), lb.mode === 'fit' ? 'zoom' : lb.mode);
  }, { passive: false });
  $('#lbImageArea').addEventListener('click', e => {
    if (!lb.open || dragging) return;
    const id = lb.data.id;
    if (e.button !== 0) return;
    if (e.target.id === 'lbImg') {
      if (e.detail === 1) setTimeout(() => { if (!lb._dclick) setZoom(lb.zoom > 1 ? 1 : 2, lb.zoom > 1 ? 'fit' : 'zoom'); }, 220);
      else { lb._dclick = true; setZoom(1, lb.mode === 'raw' ? 'fit' : 'raw'); setTimeout(() => { lb._dclick = false; }, 50); }
      return;
    }
  });
  $('#lbImageArea').addEventListener('contextmenu', e => { e.preventDefault(); if (e.target.id === 'lbImg') copy(lb.data.video_title, '标题'); });
  $('#lbPrevImg').onclick = () => lbGo(lb.i - 1);
  $('#lbNextImg').onclick = () => lbGo(lb.i + 1);
  $('#lbClose').onclick = lbClose;
  $('#lbZoomIn').onclick = () => setZoom(lb.zoom * 1.25, 'zoom');
  $('#lbZoomOut').onclick = () => setZoom(lb.zoom / 1.25, lb.mode === 'raw' ? 'raw' : 'zoom');
  $('#lbOmni').onclick = () => setZoom(1, lb.mode === 'fit' ? 'raw' : 'fit');
  $('#lbFullscreen').onclick = () => {
    if (document.fullscreenElement) document.exitFullscreen();
    else ($('#lightbox').requestFullscreen ? $('#lightbox').requestFullscreen() : Promise.reject()).catch(() => toast('全屏失败'));
  };
  $('#lbCopyTitle').onclick = () => copy(lb.data && lb.data.video_title, '标题');
  $('#lbCopyUrl').onclick = () => copy(lb.data && lb.data.video_url, '链接');
  $('#lbCopyPath').onclick = () => copy(lb.data && lb.data.local_dir, '本地路径');
  $('#lbOpenUrl').onclick = () => openUrl(lb.data && lb.data.video_url);
  $('#lbOpenFolder').onclick = () => openFolder(lb.data && lb.data.local_dir);
  $('#lbPrev').onclick = () => lbNav(-1);
  $('#lbNext').onclick = () => lbNav(1);
  $('#lbProgress').parentElement.onclick = e => {
    const r = e.currentTarget.getBoundingClientRect();
    const idx = Math.round((e.clientX - r.left) / r.width * (state.total - 1));
    const v = state.items[Math.max(0, Math.min(state.items.length - 1, idx))];
    if (v) openVideo(v.id);
  };

  /* ---------- 网格交互 ---------- */
  gallery.addEventListener('click', e => {
    const card = e.target.closest('.card'); if (!card) return;
    const v = state.items.find(x => x.id === +card.dataset.id);
    setFocus(gallery.children.length && Array.from(gallery.children).indexOf(card));
    if (v) openVideo(v.id);
  });
  gallery.addEventListener('keydown', e => {
    if (e.target.classList.contains('card')) {
      const card = e.target;
      const v = state.items.find(x => x.id === +card.dataset.id);
      if (e.key === 'Enter' && v) openVideo(v.id);
    }
  });
  let io;
  if ('IntersectionObserver' in window) {
    io = new IntersectionObserver(es => { if (es.some(x => x.isIntersecting)) { if (!state.done) { state.page++; refresh(true); } } });
    io.observe(sentinel);
  }

  /* ---------- 顶栏与弹窗 ---------- */
  $('#btnSearch').onclick = doSearch;
  $('#q').addEventListener('keydown', e => {
    if (e.key === 'Enter') { e.preventDefault(); doSearch(); $('#q').blur(); }
  });
  $('#btnClearQ').onclick = () => { $('#q').value = ''; doSearch(); };
  $('#btnSaveView').onclick = () => {
    const q = $('#q').value.trim(); if (!q) return;
    const k = prompt('视图名称？'); if (k) { views[k] = q; saveViews(); renderViews(); }
  };
  $('#views').onclick = e => { const b = e.target.closest('button'); if (b) { $('#q').value = b.dataset.q; doSearch(); } };
  $('#btnHistory').onclick = e => {
    e.stopPropagation();
    const box = $('#historyList');
    const willShow = box.classList.contains('hidden');
    renderHistory();
    if (willShow && history.length) box.classList.remove('hidden');
    else box.classList.add('hidden');
  };
  $('#historyList').onclick = e => { const d = e.target.closest('[data-q]'); if (d) { $('#q').value = d.dataset.q; doSearch(); $('#historyList').classList.add('hidden'); } };
  let syntaxMdLoaded = false;
  $('#btnHelp').onclick = () => {
    $('#helpModal').classList.remove('hidden');
    if (syntaxMdLoaded) return;
    syntaxMdLoaded = true;
    fetch('/搜索语法.md', { cache: 'no-cache' })
      .then(r => r.ok ? r.text() : Promise.reject(new Error('HTTP ' + r.status)))
      .then(md => {
        $('#helpSyntax').textContent = md2txt(md) || '（未能解析文档，请点上方链接查看）';
      })
      .catch(e => { $('#helpSyntax').textContent = '语法文档加载失败：' + e.message + '（可点上方链接直接打开）'; syntaxMdLoaded = false; });
  };
  // 极简 Markdown → 纯文本：去 # 标记、表格竖线转空格、去代码块围栏
  function md2txt(md) {
    return md.replace(/\r/g, '')
      .replace(/```[a-zA-Z]*\n?([\s\S]*?)```/g, (_, c) => '\n' + c.trim() + '\n')
      .split('\n')
      .map(l => l.replace(/^#{1,6}\s*/, m => (m ? '■ ' : ''))
                 .replace(/^\s*>\s?/, '')
                 .replace(/\*\*(.+?)\*\*/g, '$1')
                 .replace(/`([^`]+)`/g, '$1')
                 .replace(/\|/g, '  '))
      .map(l => l.replace(/\s{2,}/g, ' ').replace(/\s+$/, ''))
      .filter(l => l.trim())
      .join('\n');
  }
  $('#helpMd').onclick = () => {
    const a = document.createElement('a');
    a.href = '/搜索语法.md'; a.download = '搜索语法.md';
    document.body.appendChild(a); a.click(); document.body.removeChild(a);
  };
  $('#helpCopy').onclick = () => copy([
    '/ 聚焦搜索  Enter 搜索/打开  Esc 关闭/退出',
    '←↑→↓ 网格移动焦点  空格 下一张/下一页',
    '灯箱: ↑/↓/空格 切图  +=/- 缩放  Ctrl+0 适应  Ctrl+1 原图  WASD 平移  F 全屏',
    'Q/E 上/下一个视频  C 复制标题  U 复制链接  P 复制路径  N 新增  Ctrl+, 设置'
  ].join('\n'), '快捷键速查');
  document.addEventListener('click', e => { if (!e.target.closest('#btnHistory') && !e.target.closest('#historyList')) $('#historyList').classList.add('hidden'); });

  function fillSettings() {
    ['setCols:column_count', 'setColW:column_width', 'setGap:gap', 'setCardH:card_max_height',
     'setLong:long_image_ratio', 'setPageSize:page_size'].forEach(p => {
      const [a, b] = p.split(':'); const el = document.getElementById(a); if (el) el.value = UI[b];
    });
    $('#setTheme').value = UI.theme; $('#setFit').value = UI.thumb_fit;
    $('#setTitle').checked = UI.show_title; $('#setMeta').checked = UI.show_meta;
  }
  $('#btnSettings').onclick = () => { fillSettings(); $('#setModal').classList.remove('hidden'); };
  $('#setOk').onclick = () => {
    UI.column_count = +$('#setCols').value || 0; UI.column_width = +$('#setColW').value || 240;
    UI.gap = +$('#setGap').value || 14; UI.card_max_height = +$('#setCardH').value || 260;
    UI.long_image_ratio = +$('#setLong').value || 1.8; UI.page_size = +$('#setPageSize').value || 60;
    UI.theme = $('#setTheme').value; UI.thumb_fit = $('#setFit').value;
    UI.show_title = $('#setTitle').checked; UI.show_meta = $('#setMeta').checked;
    applyUI(); saveUI(); $('#setModal').classList.add('hidden'); refresh(false);
  };
  $('#setReset').onclick = () => { UI = Object.assign({}, DEFAULT_UI); fillSettings(); };
  ['setModal', 'helpModal', 'addModal'].forEach(id => {
    const m = document.getElementById(id);
    const x = m.querySelector('header button, [id$="Close"]');
    if (x) x.onclick = () => m.classList.add('hidden');
  });
  $('#addCancel').onclick = () => $('#addModal').classList.add('hidden');
  $('#btnAdd').onclick = () => $('#addModal').classList.remove('hidden');
  $('#addOk').onclick = async () => {
    const body = {
      page: +$('#addPage').value, video_name: $('#addName').value.trim(),
      video_title: $('#addTitle').value.trim(), video_url: $('#addUrl').value.trim(),
      image_urls: $('#addUrls').value.split('\n').map(s => s.trim()).filter(Boolean),
      image_paths: $('#addPaths').value.split('\n').map(s => s.trim()).filter(Boolean)
    };
    if (!body.page || !body.video_name) { $('#addMsg').textContent = '页码和文件夹名必填'; return; }
    try {
      const res = await fetch('/api/add', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      const d = await res.json();
      if (!res.ok) throw new Error(d.detail || res.status);
      $('#addMsg').textContent = '已入库 ✓';
      setTimeout(() => { $('#addModal').classList.add('hidden'); $('#addMsg').textContent = ''; }, 600);
      refresh(false);
    } catch (e) { $('#addMsg').textContent = '失败: ' + e.message; }
  };

  /* ---------- 键盘 ---------- */
  const typing = () => /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName);
  const anyModal = () => ['addModal', 'setModal', 'helpModal'].some(id => !document.getElementById(id).classList.contains('hidden'));
  window.addEventListener('keydown', e => {
    if (e.key === 'Escape') {
      if (anyModal()) { ['addModal', 'setModal', 'helpModal'].forEach(id => document.getElementById(id).classList.add('hidden')); return; }
      if (lb.open) { lbClose(); return; }
      if (typing()) { $('#q').blur(); return; }
      $('#q').value = ''; doSearch(); return;
    }
    if (e.key === '/' && !typing() && !lb.open && !anyModal()) { e.preventDefault(); $('#q').focus(); return; }
    if (lb.open && !anyModal()) {
      if (typing()) return;
      const k = e.key.toLowerCase();
      if (e.key === 'ArrowUp') { e.preventDefault(); lbGo(lb.i - 1); }
      else if (e.key === 'ArrowDown' || e.key === ' ') { e.preventDefault(); lb.i + 1 < lb.data.images.length ? lbGo(lb.i + 1) : lbGo(0); }
      else if (e.key === 'ArrowLeft') lbNav(-1);
      else if (e.key === 'ArrowRight') lbNav(1);
      else if (k === 'q') lbNav(-1);
      else if (k === 'e') lbNav(1);
      else if (k === 'f') { e.preventDefault(); $('#lbFullscreen').click(); }
      else if (e.key === '=' || e.key === '+') setZoom(lb.zoom * 1.25, 'zoom');
      else if (e.key === '-' || e.key === '_') setZoom(lb.zoom / 1.25, lb.mode === 'raw' ? 'raw' : 'zoom');
      else if (e.ctrlKey && e.key === '0') setZoom(1, 'fit');
      else if (e.ctrlKey && e.key === '1') setZoom(1, 'raw');
      else if (k === 'w') { lb.ty += 40; applyZoom(); }
      else if (k === 's') { lb.ty -= 40; applyZoom(); }
      else if (k === 'a') { lb.tx += 40; applyZoom(); }
      else if (k === 'd') { lb.tx -= 40; applyZoom(); }
      else if (k === 'c') copy(lb.data.video_title, '标题');
      else if (k === 'u') copy(lb.data.video_url, '链接');
      else if (k === 'p') copy(lb.data.local_dir, '本地路径');
      return;
    }
    if (anyModal() || typing()) return;
    if (e.key === 'Enter') { doSearch(); return; }
    if (e.key === 'PageDown' || e.key === ' ') {
      e.preventDefault();
      if (state.done || state.items.length === 0) return;
      if (window.innerHeight + window.scrollY >= document.body.scrollHeight - 200) { state.page++; refresh(true); }
      else window.scrollBy(0, window.innerHeight * 0.8);
      return;
    }
    if (e.key.startsWith('Arrow')) {
      e.preventDefault();
      const d = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key];
      move(d[0], d[1]);
    } else if (e.key === 'Enter' && state.focus >= 0) {
      const v = state.items[state.focus]; if (v) openVideo(v.id);
    } else if (e.key.toLowerCase() === 'n') { $('#btnAdd').click(); }
    else if (e.ctrlKey && e.key === ',') { e.preventDefault(); $('#btnSettings').click(); }
  });

  /* ---------- 启动 ---------- */
  fetch('/api/config').then(r => r.json()).then(c => {
    if (c && c.ui) { const saved = !!localStorage.getItem('gal_ui'); if (!saved) UI = Object.assign({}, c.ui, UI); }
    applyUI(); fillSettings();
    const st = (c && c.stats) || {};
    $('#stat').textContent = (st.video_count != null ? st.video_count + ' 个视频 · ' + (st.image_count || 0) + ' 张图' : '');
  }).catch(() => applyUI());
  renderViews(); renderHistory(); refresh(false);
})();
