'use strict';
// MAEST Head Lab, see ../AGENTS.md
const $ = (id) => document.getElementById(id);
const esc = (s) =>
  String(s).replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
  );
const ico = (name, sz = 18, c = '') =>
  `<svg class="ic ${c}" aria-hidden="true" style="--sz:${sz}px" viewBox="0 0 24 24"><use href="#ic-${name}" xlink:href="#ic-${name}"/></svg>`;
const btn = (action, text = '', icon = '', mod = '', tail = '') =>
  `<button class="btn ${mod}" aria-label="${esc(text)}" data-act="${action}">${icon ? ico(icon, 17) : ''}${text ? `<span>${text}</span>` : ''}${tail}</button>`;
const sq = (action, icon, title, size = 18, mod = '', icoMod = '') =>
  `<button class="square ${mod}" title="${title}" aria-label="${title}" data-act="${action}">${ico(icon, size, icoMod)}</button>`;
const fmt = (v) => String(v).padStart(2, '0');
const mm = (v) => `${fmt(Math.floor(v / 60))}:${fmt(Math.floor(v) % 60)}`;
const decimal = (n, d = 3) => (lang === 'ru' ? n.toFixed(d).replace('.', ',') : n.toFixed(d));
const pct = (n) => Math.round(n * 100) + '%';
const genrePct = (n) => decimal(n * 100, 1) + '%';
const meter = (v, extra = '') => `<span class="line ${extra}"><i style="width:${pct(v)}"></i></span>`;
const metric = (label, value, icon, sub) =>
  `<div class="stat"><div class="label spread"><span>${label}</span>${ico(icon, 16)}</div><div class="value">${value}</div>${sub ? `<div class="stat-note">${sub}</div>` : ''}</div>`;
const kv = (k, v) => `<div class="detail-row"><span>${k}</span><span>${v}</span></div>`;
const tip = (s) => `<div class="info">${ico('Info', 15)}<span>${s}</span></div>`;
const badge = (text, c = '') => `<span class="badge ${c}">${text}</span>`;

const kinds = [];
let model,
  readiness,
  runs = [],
  run = null,
  baseOnly = false,
  job = {},
  result,
  analyzing = false;
let phase = tr('Загрузка'),
  importing = false;
const projects = [tr('Все'), tr('Без меток'), tr('На проверку'), tr('Готово')];
const what = (t) => (t.marks.every((s) => s === 'unknown') ? 1 : t.marks.some((s) => s === 'unknown') ? 2 : 3);
const names = {
  annotate: tr('Разметка'),
  genres: tr('Жанры'),
  train: tr('Обучение'),
  hunt: tr('Кандидаты'),
  analyze: tr('Распознавание'),
  export: tr('Экспорт головы'),
};
let page = 'annotate',
  index = 0,
  filter = 0,
  step = 0,
  query = '',
  tab = 0,
  gsel = 0,
  currentEpoch = 1,
  chartMode = 0;
let left = false,
  right = true,
  loop = false,
  volume = 72,
  beforeVol = 72,
  playing = false,
  toast;
let mobileMenu = false,
  headTitle = tr('Мой проект'),
  modelDevice = 'CPU',
  epochCount = 30;
const statusFor = (t) => badge(projects[what(t)], ['', '', 'review', 'ok'][what(t)]);
const state = () => stats.counts;
const chosen = () => selected;
const inferenceRun = () => (baseOnly ? null : run);
const tooShort = (t) => !t.missing && t.duration < model.min_seconds;
const fullname = (t) => esc(t.artist ? t.artist + ' — ' + t.title : t.title);
// The title leads, the artist steps back. Screen readers and tooltips keep the full name.
const trackName = (t) => (t.artist ? `<span class="by">${esc(t.artist)} — </span>` : '') + esc(t.title);
function navrow(code, label, name, val = '', active = false) {
  const help = code === 'help' ? 'aria-haspopup="dialog" aria-keyshortcuts="F1"' : '';
  return `<button aria-label="${esc(label)}" class="navbtn ${active ? 'current' : ''}" data-act="${code}" title="${label}" ${help} ${active ? 'aria-current="page"' : ''}>${ico(name, 18)}<span>${label}</span>${val !== '' ? `<i>${val}</i>` : ''}</button>`;
}
const logo = `<svg class="logo" width="25" height="26" viewBox="0 0 26 26" aria-hidden="true"><path d="M2 10.5v5M6.4 6.25v13.5M10.8 2.8v20.4M15.2 7.8v10.4M19.6 5v16M24 10v6"/></svg>`;
function sidebar() {
  const [n, , review] = state();
  return `<aside class="rail"><div class="brand">${logo}<span>MAEST Head Lab</span>${sq('rail', 'X', tr('Закрыть меню'), 18, 'close-nav')}</div>
 ${btn('import', importing ? tr('Импорт…') : tr('Добавить треки'), 'FileAudio')}
 ${btn('folder', tr('Добавить папку'), 'FolderPlus')}
 <nav><div class="group"><div class="group-title">${tr`Коллекция`}</div>
 ${navrow('annotate', tr('Разметка'), 'ListMusic', n, page === 'annotate' && filter !== 2)}
 ${navrow('genres', tr('Жанры'), 'Tags', kinds.length, page === 'genres')}
 ${navrow('review', tr('На проверку'), 'ScanSearch', review, page === 'annotate' && filter === 2)}
 </div><div class="group"><div class="group-title">${tr`Модель`}</div>
 ${navrow('train', tr('Обучение'), 'ChartSpline', '', page === 'train')}
 ${navrow('hunt', tr('Кандидаты'), 'Sparkles', '', page === 'hunt')}
 ${navrow('analyze', tr('Распознавание'), 'AudioLines', '', page === 'analyze')}
 ${navrow('export', tr('Экспорт головы'), 'Package', '', page === 'export')}
 </div></nav>
 <div class="rail-footer">
 ${navrow('shortcuts', tr('Горячие клавиши'), 'Keyboard')}
 ${navrow('backup', tr('Скачать разметку'), 'Download')}
 ${navrow('settings', tr('Настройки'), 'Settings')}
 ${navrow('help', tr('Справка'), 'CircleHelp')}
 <button data-act="model" class="module" title="${tr`Базовая модель MAEST`}"><div class="icon middle">${ico('Layers3', 18)}</div>
 <span class="grow"><b class="clip">MAEST</b><small class="clip sub">Discogs-519</small></span>${ico('ChevronsUpDown', 15)}</button>
 </div></aside>`;
}
function topbar() {
  const action = {
    annotate: state()[0] && page === 'annotate'
      ? progressLine() + sq('clearTracks', 'Trash2', tr('Удалить все треки из проекта'))
      : '',
    genres: kinds.length ? btn('addgenre', tr('Добавить жанр'), 'Plus') : '',
    train: run ? btn('hunt', tr('Кандидаты'), 'Sparkles') : '',
    hunt: btn('annotate', tr('К разметке'), 'ListMusic'),
    analyze: btn('annotate', tr('К разметке'), 'ListMusic'),
    export: btn('attach', tr('Подключить ZIP'), 'Upload'),
  }[page];
  return `<header class="top${importing && analyzing ? ' concurrent' : ''}"><div class="row grow">
 ${sq('rail', 'PanelLeft', tr('Показать или скрыть меню'), 18, 'first')}<i class="pipe"></i><h1>${page === 'annotate' && filter === 2 ? tr('На проверку') : names[page]}</h1>
 <span class="where clip">${esc(headTitle)}</span><span class="tag" id="phase" role="status">${esc(phase)}</span></div><div class="row actions">
 ${importing ? btn('stopImport', importing.cancelled ? tr('Остановка…') : tr('Отменить импорт'), 'X') : ''}
 ${analyzing ? btn('stopAnalysis', analyzing.cancelled ? tr('Остановка…') : tr('Отменить анализ'), 'X') : ''}
 ${!importing && !analyzing ? action : ''}
 ${!right ? sq('open', 'PanelRightOpen', tr('Показать детали')) : ''}</div></header>`;
}
function inspector(heading, sections, content, footer = '') {
  return `<aside class="drawer"${!right && innerWidth > 880 ? ' inert' : ''}><div class="drawer-title"><h2 class="clip">${heading}</h2>${sq('close', 'X', tr('Скрыть панель'), 17)}</div>
 ${sections.length ? `<div class="tabs">${sections.map((s, i) => `<button class="tab ${i === tab ? 'on' : ''}" data-act="tab:${i}" aria-pressed="${i === tab}">${s}</button>`).join('')}</div>` : ''}
 <div class="drawer-body">${content}</div>${footer ? `<div class="drawer-bottom">${footer}</div>` : ''}</aside>`;
}
function progressLine() {
  const done = state()[3], ratio = done / state()[0];
  return `<div class="collection-progress" title="${tr`Размечено по всем жанрам`}">
   <span>${tr`Готово`} <b>${done}</b> ${tr`из ${state()[0]}`}</span>${meter(ratio)}<span class="cyan">${pct(ratio)}</span>
  </div>`;
}
function waveform(t) {
  if (t.missing) return `<div class="empty">${tr`Файл недоступен. Повторите импорт.`}</div>`;
  if (t.skipWave) return `<div class="empty"><button class="link" data-act="retryWave">${tr`Показать форму сигнала`}</button></div>`;
  if (!t.peaks) return `<div class="empty" id="loadingWave">${tr`Строю волну…`} <button class="link" data-act="stopWave">${tr`Отменить`}</button></div>`;
  const w = 1360;
  const bars = t.peaks
    .map(
      (v, i) =>
        `M${(((i + 0.5) * w) / t.peaks.length).toFixed(2)} ${(55 - (53 * v) / 255).toFixed(2)}v${((106 * v) / 255).toFixed(2)}`,
    )
    .join('');
  const ratio = t.pos / (t.duration || 1);
  return `<div class="wavebox" id="wave" role="slider" aria-label="${tr`Позиция в треке`}" aria-valuemin="0" aria-valuemax="${t.duration}" aria-valuenow="${Math.floor(t.pos)}" tabindex="0" title="${tr`Изменить позицию`}">
 <svg viewBox="0 0 1360 110" preserveAspectRatio="none"><defs>
 <linearGradient id="progress" x1="0" x2="1" y1="0" y2="0">
 <stop id="progressA" offset="${ratio}" stop-color="#76dce4"/><stop id="progressB" offset="${ratio}" stop-color="#9c9ea1"/></linearGradient></defs>
 <path d="M0 55H1360" stroke="#68696a"/><path d="${bars}" fill="none" stroke="url(#progress)" stroke-width="1.6"/></svg>
 <div id="needle" class="wavepin" style="left:${pctExact(ratio)}"></div></div>`;
}
function pctExact(v) {
  return `${(v * 100).toFixed(3)}%`;
}
function player() {
  return `<footer id="playerBar" class="player transport" aria-label="${tr`Плеер`}">
 <div class="now" id="nowPlaying"><h2 class="clip"></h2><div class="file-info clip"></div></div>
 <div class="row trackctrl">
 ${sq('prev', 'SkipBack', tr('Предыдущий трек'), 18, '', 'fill')}
 ${sq('back', 'RotateCcw', tr('Назад на 10 секунд'), 18)}
 ${sq('play', playing ? 'Pause' : 'Play', tr('Пауза или воспроизведение · пробел'), 17, 'play', 'fill')}
 ${sq('ahead', 'RotateCw', tr('Вперёд на 10 секунд'), 18)}
 ${sq('next', 'SkipForward', tr('Следующий трек'), 18, '', 'fill')}
 </div>
 <div class="timeline"><span id="readTime"></span><div id="waveSlot"></div><span id="endTime"></span></div>
 <div class="row volume">${sq('loop', 'Repeat2', tr('Повтор трека'), 17, loop ? 'on cyan' : '')}${sq('mute', volume ? 'Volume2' : 'VolumeX', tr('Выключить или включить звук'), 18)}
 <input type="range" id="vol" min="0" max="100" value="${volume}" style="--vol:${volume}%" aria-label="${tr`Громкость`}"></div>
 </footer>`;
}
let playerTrack = null;
function syncPlayer(track) {
  if (playerTrack === track) return;
  playerTrack = track;
  if (!track) {
    $('playerBar')?.remove();
    return;
  }
  if (!$('playerBar')) $('root').insertAdjacentHTML('beforeend', player());
  const now = $('nowPlaying');
  now.title = track.artist ? `${track.artist} — ${track.title}` : track.title || track.name;
  now.querySelector('h2').textContent = track.title || track.name;
  now.querySelector('.file-info').textContent = track.artist;
  $('endTime').textContent = mm(track.duration);
  $('waveSlot').innerHTML = waveform(track);
}
function chips(t) {
  const a = kinds.filter((g, i) => t.marks[i] === 'yes');
  if (!a.length) return `<span class="dim">—</span>`;
  const count = (a.length > 1 && a[0].length + a[1].length > 19) || window.innerWidth < 1490 ? 1 : 2;
  return `<span class="chips" title="${esc(a.join(', '))}">${a
    .slice(0, count)
    .map((g) => `<span class="token"><span class="clip">${esc(g)}</span></span>`)
    .join(
      '',
    )}${a.length > count ? `<small class="sub" style="margin-left:7px">+${a.length - count}</small>` : ''}</span>`;
}
const numRows = () =>
  Math.min(200, Math.max(4, Math.floor((innerHeight - (innerHeight <= 865 ? 294 : 348)) / (innerHeight <= 865 ? 39 : 43))));
const decisions = [['no', tr('Нет')], ['unknown', '?'], ['yes', tr('Да')]];
function markButtons(t, genre, inline = false) {
  const action = inline ? `mark:${t.id}` : `decide:${genre}`;
  const label = (inline ? fullname(t) + ' · ' : '') + esc(kinds[genre]);
  return `<div class="marks">${decisions.map(([code, text]) =>
    `<button class="${code === 'unknown' ? 'mid' : ''} ${code === t.marks[genre] ? 'mark-' + code : ''}" aria-pressed="${code === t.marks[genre]}" aria-label="${label} · ${code === 'unknown' ? tr('Не уверен') : text}" data-act="${action}:${code}">${text}</button>`,
  ).join('')}</div>`;
}
function rowPlay(t) {
  const on = t === chosen() && playing;
  const label = on ? tr('Пауза') : tr('Воспроизвести');
  return `<button class="square row-play" data-act="listen:${t.id}" aria-label="${label} · ${fullname(t)}" title="${label}" ${t.missing ? 'disabled' : ''}>${ico(on ? 'Pause' : 'Play', 13, 'fill')}</button>`;
}
function pager(n = matches, current = step, side = false) {
  const pages = Math.max(1, Math.ceil(n / pageSize));
  if (page !== 'annotate' && pages === 1) return '';
  const prev = side ? 'examples:-1' : 'firstpage', next = side ? 'examples:1' : 'morepage';
  const range = n ? tr`${current * pageSize + 1}–${Math.min(n, (current + 1) * pageSize)} из ${n}` : tr('0 треков');
  return `<div class="spread pages"><span>${range}</span>
    <div class="row g12">${page === 'annotate' ? `<span>${tr`Страница ${current + 1} из ${pages}`}</span>` : ''}
    <div class="row g6">${sq(prev, 'ChevronLeft', tr('Предыдущая страница'), 16).replace('<button ', `<button ${current === 0 ? 'disabled' : ''} `)}${sq(next, 'ChevronRight', tr('Следующая страница'), 16).replace('<button ', `<button ${current >= pages - 1 ? 'disabled' : ''} `)}</div></div></div>`;
}
function dataRows() {
  const genre = kinds.length ? `<th class="quick">
    <select id="quickGenre" aria-label="${tr`Жанр для разметки в таблице`}" title="${tr`Жанр для разметки · ${esc(kinds[gsel])}`}">
    ${kinds.map((name, i) => `<option value="${i}" ${gsel === i ? 'selected' : ''}>${esc(name)}</option>`).join('')}</select></th>` : '';
  return `<div class="gridlist">
 <table class="tbl tracks"><thead><tr><th class="idx" aria-label="${tr`Плеер`}">${ico('Headphones', 15)}</th><th>${tr`Трек`}</th><th class="time">${tr`Длина`}</th><th class="tagcol">${tr`Жанры`}</th><th class="statecol">${tr`Статус`}</th>${genre}</tr></thead>
 <tbody>${items.map((t) =>
   `<tr tabindex="0" class="${index === t.id ? 'current' : ''}" data-act="track:${t.id}" aria-selected="${index === t.id}"><td class="idx">${rowPlay(t)}</td><td title="${fullname(t)}">${trackName(t)}</td>
   <td class="time">${mm(t.duration)}</td><td class="tagcol">${chips(t)}</td><td class="statecol">${statusFor(t)}</td>
   ${genre ? `<td class="quick">${markButtons(t, gsel, true)}</td>` : ''}</tr>`,
 ).join('')}</tbody>
 </table>${!matches ? `<div class="empty">${tr`По этому запросу треков нет`}</div>` : ''}</div>${pager()}`;
}
function annotation() {
  if (!chosen()) return welcome('tracks');
  const counts = state();
  return `
 <div class="toolbar"><div class="segment">${[0, 1, 2, 3].map((i) => `<button data-act="filter:${i}" aria-pressed="${i === filter}" class="${i === filter ? 'active' : ''}">${projects[i]}<span class="count">${counts[i]}</span></button>`).join('')}</div>
 <label class="field">${ico('Search', 16)}<input id="search" maxlength="1024" aria-label="${tr`Поиск треков`}" placeholder="${tr`Поиск треков`}" value="${esc(query)}"></label></div>
 <div id="rows">${dataRows()}</div>`;
}
function labelPanel() {
  if (!chosen() || !kinds.length) return intro();
  const t = chosen(),
    n = t.marks.filter((m) => m !== 'unknown').length;
  let content =
    tab === 0
      ? `<div class="sheet choices"><div class="spread headrow"><span class="heading">${tr`Ответы`}</span><span class="sub s13">${tr`${n} из ${kinds.length}`}</span></div>
 <div class="block-meter">${kinds.map((g, i) => `<i class="${t.marks[i] !== 'unknown' ? 'filled' : ''}"></i>`).join('')}</div>
 ${kinds.map((g, i) => `<div class="choose"><div class="row title">${i < 9 ? `<kbd>${i + 1}</kbd>` : ''}<span title="${esc(g)}">${esc(g)}</span></div>${markButtons(t, i)}</div>`).join('')}</div>`
      : tab === 1
        ? `<div class="sheet"><h3>${tr`Об аудиофайле`}</h3>${kv(tr('Трек'), esc(t.title))}${kv(tr('Артист'), esc(t.artist))}${kv(tr('Формат'), t.ext)}${kv(tr('Частота'), esc(t.sr || '—'))}${kv(tr('Разрядность'), esc(t.depth || '—'))}${kv(tr('Длительность'), mm(t.duration))}</div>`
        : `<div class="sheet"><h3>${tr`Заметки к треку`}</h3><textarea class="noteText" id="memo" placeholder="${tr`Что стоит переслушать?`}">${esc(t.note)}</textarea><p class="sub">${tr`Заметки сохраняются в локальном проекте.`}</p></div>`;
  return inspector(
    tr('Разметка трека'),
    [tr('Жанры'), tr('Сведения'), tr('Заметки')],
    content,
    `${btn('continue', tr('Сохранить и дальше'), '', 'light full', `<kbd>${ico('CornerDownLeft', 13)}</kbd>`)}
 <div class="hint"><button class="link" data-act="next">${tr`Пропустить трек`}</button></div>`,
  );
}

function countsFor(i) {
  const [yes, no] = stats.genres[i];
  return [yes, no, state()[0] - yes - no];
}
const key = (s, cls = '') => `<span class="row g6"><i class="swatch ${cls}"></i><span>${s}</span></span>`;
const legend = (s) => `<div class="row g16 legend">${s}</div>`;
const panelTitle = (s, line = '', extra = '') =>
  `<div class="spread panel-head"><div><h2>${s}</h2>${line ? `<p>${line}</p>` : ''}</div>${extra}</div>`;
const box = (ttl, body) => `<div class="sheet"><h3>${ttl}</h3>${body}</div>`;
const seg = (id, arr, current) =>
  `<div class="segment">${arr.map((s, i) => `<button data-act="${id}:${i}" class="${i === current ? 'active' : ''}" aria-pressed="${i === current}">${s}</button>`).join('')}</div>`;
let showMark = 0,
  focusMetric = 0;
function genres() {
  if (!kinds.length) return welcome('genres');
  const stats = kinds.map((g, i) => countsFor(i));
  const n = state()[0];
  return `
  <div class="panel distribution">${panelTitle(tr('Баланс примеров'), `${tr`Треков в коллекции ·`} ` + n, legend(key(tr('Да'), 'teal') + key(tr('Нет'), 'silver') + key(tr('Без ответа'), 'ash')))}
  <div class="balance">
  <div class="g-legend"><span>${tr`Жанр`}</span><span class="spread"><i>0%</i><i>25%</i><i>50%</i><i>75%</i><i>100%</i></span><span class="right">${tr`Да`}</span><span class="right">${tr`Нет`}</span><span class="right">?</span></div>
  ${stats
    .map(
      (
        v,
        i,
      ) => `<button class="growbar ${i === gsel ? 'selected' : ''}" data-act="group:${i}" aria-pressed="${i === gsel}"><span class="clip" title="${esc(kinds[i])}">${esc(kinds[i])}</span>
   <span class="stack">${v.map((s, j) => `<i class="${['teal', 'silver', 'ash'][j]}" style="flex:${s}"></i>`).join('')}</span><span class="right cyan">${v[0]}</span><span class="right">${v[1]}</span><span class="right sub">${v[2]}</span></button>`,
    )
    .join('')}</div></div>
   <div class="spread sample-heading"><h2 class="clip">${esc(kinds[gsel])} <span class="sub regular">· ${stats[gsel][showMark]}</span></h2>${seg('sample', [tr('Да'), tr('Нет'), tr('Без ответа')], showMark)}</div>
   <div class="gridlist candidates scroll"><table class="tbl"><thead><tr><th>${tr`Трек`}</th><th class="time">${tr`Длина`}</th><th class="tagcol">${tr`Жанры`}</th><th class="statecol">${tr`Статус`}</th></tr></thead>
   <tbody>${items.map((t) => `<tr tabindex="0" data-act="show:${t.id}"><td title="${fullname(t)}">${trackName(t)}</td><td class="time">${mm(t.duration)}</td><td class="tagcol">${chips(t)}</td><td class="statecol">${statusFor(t)}</td></tr>`).join('')}</tbody></table>${!items.length ? `<div class="empty">${tr`Для этого ответа пока нет примеров`}</div>` : ''}</div>${pager()}`;
}
function genrePanel() {
  if (!kinds.length) return intro();
  const n = esc(kinds[gsel]),
    [yes, no, unknown] = countsFor(gsel);
  const cross = (genreDetails?.cross || []).map(([i, n]) => ({ g: kinds[i], n }));
  const content =
    tab === 0
      ? box(
          tr('Название жанра'),
          `<div class="inputbox"><input id="rename" maxlength="80" aria-label="${tr`Название жанра`}" value="${n}">${sq('rename', 'PencilLine', tr('Переименовать жанр'), 15)}</div>`,
        ) +
        box(
          tr('Разметка'),
          `<div class="spread s13 sub"><span>${tr`Проверено`}</span><span class="white">${tr`${yes + no} из ${state()[0]}`}</span></div><div style="margin:10px 0 18px">${meter((yes + no) / (state()[0] || 1))}</div>` +
            kv(tr('Подходит'), `<b class="cyan">${yes}</b>`) +
            kv(tr('Не подходит'), no) +
            kv(tr('Без ответа'), unknown),
        ) +
        (cross.length ? box(tr('Встречается вместе с'), cross.slice(0, 4).map((d) => kv(esc(d.g), d.n)).join('')) : '')
      : box(
          tr('Треки с ответом «Да»'),
          (examples
            .map(
              (t) =>
                `<button class="navbtn" data-act="show:${t.id}"><span class="clip">${fullname(t)}</span><i>${ico('ArrowRight', 14)}</i></button>`,
            )
            .join('') || `<p class="sub">${tr`Примеров пока нет.`}</p>`) + pager(yes, exampleStep, true),
        );
  return inspector(
    n,
    [tr('Свойства'), tr('Примеры')],
    content,
    btn('unmarked', tr('Разметить треки'), '', 'light full', ico('ArrowRight', 16)) +
      `<div class="hint">${tr`Сначала откроются треки без ответа`}</div>`,
  );
}
const baseInfo = () =>
  box(
    tr('Базовая модель'),
    kv(tr('Модель'), 'MAEST Discogs-519') +
      kv(tr('Признаки'), tr('768 на блок')) +
      kv(tr('Нормализация'), 'LayerNorm') +
      kv(tr('Веса MAEST'), `<span class="row g6">${ico('LockKeyhole', 13)}<span>${tr`Заморожены`}</span></span>`),
  );
function fileRow(icoName, name, about) {
  return `<div class="package-file">${ico(icoName, 23)}<div class="grow"><strong>${name}</strong><small>${about}</small></div></div>`;
}
function scores(arr, labels, lim = []) {
  const percentage = lim.length ? genrePct : pct;
  return arr
    .map((v, i) => ({ v, g: labels[i], on: v >= (lim[i] || 0) }))
    .sort((a, b) => b.v - a.v)
    .map(
      ({ v, g, on }) =>
        `<div class="confidence"><span class="clip" title="${esc(g)}">${esc(g)}</span>${meter(v, on ? '' : 'disabled')}<span class="right ${on ? 'cyan' : 'sub'}">${percentage(v)}</span></div>`,
    )
    .join('');
}
function render(reset = false) {
  const root = $('root'),
    narrow = innerWidth <= 1180;
  const main = document.querySelector('main'),
    side = document.querySelector('.drawer-body');
  const scroll = main && !reset ? main.scrollTop : 0,
    scroll2 = side && !reset ? side.scrollTop : 0;
  const active = document.activeElement;
  const key = active?.getAttribute('data-act');
  const rename = !reset && $('rename');
  const editor = !reset && root.contains(active) && ['search', 'audioSearch', 'memo', 'analyzeLimit'].includes(active.id);
  const expanded = !reset && root.querySelector('.space details[open]');
  const showPlayer = chosen() && playerPages.includes(page);
  root.className = [
    page,
    showPlayer ? 'has-player' : '',
    left && !narrow ? 'collapsed' : '',
    !right ? 'hidden-ins' : '',
    mobileMenu && narrow ? 'menu-open' : '',
  ].join(' ');
  const area = { annotate: annotation, genres: genres, train: training, hunt: hunting, analyze: analyze, export: exported }[
    page
  ]();
  const detail = {
    annotate: labelPanel,
    genres: genrePanel,
    train: learnPanel,
    hunt: huntPanel,
    analyze: comparePanel,
    export: exportPanel,
  }[page]();
  $('workspace').innerHTML =
    `<div class="rail-shade" data-act="rail"></div>` +
    sidebar() +
    `<main>${topbar()}<div class="space">${area}</div></main>` +
    detail;
  syncPlayer(showPlayer ? chosen() : null);
  if (expanded) root.querySelector('.space details')?.setAttribute('open', '');
  // Keep the draft and selection only while editing the same genre.
  if (rename && rename.defaultValue === $('rename')?.defaultValue) {
    $('rename').replaceWith(rename);
    if (rename === active) rename.focus({ preventScroll: true });
  }
  if (editor && $(active.id)?.value === active.value) {
    $(active.id).replaceWith(active);
    active.focus({ preventScroll: true });
  }
  document.querySelector('main').scrollTop = scroll;
  document.querySelector('.drawer-body').scrollTop = scroll2;
  if (reset) window.scrollTo(0, 0);
  if (!reset && key) {
    const b = root.querySelector(`[data-act="${key}"]`);
    if (b) b.focus({ preventScroll: true });
  }
  syncAudio();
  refreshTime();
}
function refreshTime() {
  const time = $('readTime');
  if (time && time.textContent !== mm(chosen().pos)) time.textContent = mm(chosen().pos);
  if (!$('wave') || !chosen()?.duration) return;
  const t = chosen(),
    v = Math.min(1, t.pos / t.duration);
  $('needle').style.left = pctExact(v);
  $('progressA').setAttribute('offset', v);
  $('progressB').setAttribute('offset', v);
  $('wave').setAttribute('aria-valuenow', Math.floor(t.pos));
}
function notice(s) {
  $('hint').textContent = s;
  clearTimeout(toast);
  toast = setTimeout(() => ($('hint').textContent = ''), 2450);
}
function go(id, track = selected) {
  ++listRequest;
  clearTimeout(searchTimer);
  result = null;
  pause();
  mobileMenu = false;
  tab = step = exampleStep = 0;
  right = true;
  page = id === 'review' ? 'annotate' : id;
  filter = id === 'review' ? 2 : 0;
  query = '';
  if (track) {
    selected = track;
    index = track.id;
  }
  if (page === 'train') readiness = null;
  genreDetails = hunt = null;
  huntOffset = 0;
  items = examples = [];
  matches = 0;
  render(true);
  if (page === 'genres' && kinds.length) reloadList().catch(fail);
  if (page === 'annotate' || page === 'analyze')
    reloadList({ anchor: filter ? null : index, pick: !!filter }).catch(fail);
  if (['train', 'analyze', 'export'].includes(page)) syncStatus().catch(fail);
  if (page === 'hunt') syncStatus().then(syncLibrary).catch(fail);
}
function selectTrack(id, keepPosition = false) {
  const t = items.find((track) => track.id === id);
  if (!t) return;
  manualSelection++;
  result = null;
  pause();
  tab = 0;
  index = id;
  selected = t;
  if (!keepPosition) right = true;
  render(!keepPosition && innerWidth <= 880);
}
function advance(dir) {
  const at = items.indexOf(chosen());
  if (page === 'hunt') {
    if (items[at + dir]) return selectTrack(items[at + dir].id);
    if (dir > 0 ? huntOffset + items.length < matches : huntOffset) return huntPage(dir, dir < 0).catch(fail);
    return;
  }
  if (at >= 0 && items[at + dir] && !((filter || query) && (dirty || saveTask))) {
    return selectTrack(items[at + dir].id);
  }
  return reloadList({ anchor: index, move: dir, pick: true, reset: innerWidth <= 880 }).catch(fail);
}
let modalOpener;
function popup(title, body, ok = '', caption = tr('Готово')) {
  modalOpener = mobileMenu ? 'rail' : document.activeElement.dataset.act;
  mobileMenu = false;
  $('root').classList.remove('menu-open');
  pause();
  render();
  $('root').inert = true;
  $('overlay').innerHTML = `<section class="modal" role="dialog" aria-labelledby="mtitle" aria-modal="true">
     <div class="spread"><h2 id="mtitle">${esc(title)}</h2>${sq('cancel', 'X', tr('Закрыть'))}</div>${body}${ok ? btn(ok, caption, '', 'light full') : ''}</section>`;
  ($('overlay').querySelector('input') || $('overlay').querySelector('button')).focus();
}
const dismiss = () => {
  if (clearingTracks) return;
  if ($('cleanupDialog')) return cleanupBack();
  cancelTask(transfer);
  $('overlay').textContent = '';
  $('root').inert = false;
  const opener = modalOpener === 'rail' ? '.top [data-act="rail"]' : `[data-act="${modalOpener}"]`;
  if (modalOpener) document.querySelector(opener)?.focus({ preventScroll: true });
  modalOpener = null;
};
