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
const decimal = (n, d = 3) => n.toFixed(d).replace('.', ',');
const pct = (n) => Math.round(n * 100) + '%';
const genrePct = (n) => decimal(n * 100, 1) + '%';
const meter = (v, extra = '') => `<span class="line ${extra}"><i style="width:${pct(v)}"></i></span>`;
const metric = (label, value, icon, sub) =>
  `<div class="stat"><div class="base"><div class="label spread"><span>${label}</span>${ico(icon, 17)}</div><div class="value">${value}</div></div><div class="stripe">${sub}</div></div>`;
const kv = (k, v) => `<div class="detail-row"><span>${k}</span><span>${v}</span></div>`;
const tip = (s) => `<div class="info">${ico('Info', 15)}<span>${s}</span></div>`;
const badge = (text, c = '') => `<span class="badge ${c}">${text}</span>`;

const kinds = [],
  items = [];
let model,
  readiness,
  runs = [],
  run = null,
  baseOnly = false,
  positiveGroups,
  job = {},
  result,
  analyzing = false;
let phase = 'Загрузка',
  importing = false;
const projects = ['Все', 'Без меток', 'На проверку', 'Готово'];
const what = (t) => (t.marks.every((s) => s === 'unknown') ? 1 : t.marks.some((s) => s === 'unknown') ? 2 : 3);
const names = {
  annotate: 'Разметка',
  genres: 'Жанры',
  train: 'Обучение',
  analyze: 'Распознавание',
  export: 'Экспорт головы',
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
  headTitle = 'Мой проект',
  modelDevice = 'CPU',
  epochCount = 30;
const statusFor = (t) => badge(projects[what(t)], ['', '', 'review', 'ok'][what(t)]);
const state = () => [items.length, ...[1, 2, 3].map((i) => items.filter((t) => what(t) === i).length)];
const chosen = () => items[index];
const inferenceRun = () => (baseOnly ? null : run);
const tooShort = (t) => !t.missing && t.duration < model.min_seconds;
const fullname = (t) => esc(t.artist ? t.artist + ' — ' + t.title : t.title);
const filtered = () =>
  items.filter(
    (t) =>
      (!filter || what(t) === filter) &&
      [t.artist, t.title, t.group, ...kinds.filter((s, i) => t.marks[i] === 'yes')]
        .join(' ')
        .toLowerCase()
        .includes(query.toLowerCase().trim()),
  );

function navrow(code, label, name, val = '', active = false) {
  const help = code === 'help' ? 'aria-haspopup="dialog" aria-keyshortcuts="F1"' : '';
  return `<button class="navbtn ${active ? 'current' : ''}" data-act="${code}" title="${label}" ${help} ${active ? 'aria-current="page"' : ''}>${ico(name, 18)}<span>${label}</span>${val !== '' ? `<i>${val}</i>` : ''}</button>`;
}
const logo = `<svg class="logo" width="25" height="26" viewBox="0 0 26 26" aria-hidden="true"><path d="M2 10.5v5M6.4 6.25v13.5M10.8 2.8v20.4M15.2 7.8v10.4M19.6 5v16M24 10v6"/></svg>`;
function sidebar() {
  const [n, , review] = state();
  return `<aside class="rail"><div class="brand">${logo}<span>MAEST Head Lab</span>${sq('rail', 'X', 'Закрыть меню', 18, 'close-nav')}</div>
 ${btn('import', importing ? 'Импорт…' : 'Добавить треки', 'FolderPlus', 'light')}
 <nav><div class="group"><div class="group-title">Датасет</div>
 ${navrow('annotate', 'Разметка', 'ListMusic', n, page === 'annotate' && filter !== 2)}
 ${navrow('genres', 'Жанры', 'Tags', kinds.length, page === 'genres')}
 ${navrow('review', 'На проверку', 'ScanSearch', review, page === 'annotate' && filter === 2)}
 </div><div class="group"><div class="group-title">Классификатор</div>
 ${navrow('train', 'Обучение', 'ChartSpline', '', page === 'train')}
 ${navrow('analyze', 'Распознавание', 'AudioLines', '', page === 'analyze')}
 ${navrow('export', 'Экспорт головы', 'Package', '', page === 'export')}
 </div></nav>
 <div class="rail-footer">
 ${navrow('shortcuts', 'Горячие клавиши', 'Keyboard')}
 ${navrow('backup', 'Скачать разметку', 'Download')}
 ${navrow('settings', 'Настройки', 'Settings')}
 ${navrow('help', 'Справка', 'CircleHelp')}
 <button data-act="model" class="module" title="Базовая модель MAEST"><div class="icon middle">${ico('Layers3', 18)}</div>
 <span class="grow"><b class="clip">MAEST</b><small class="clip sub">Discogs-519</small></span>${ico('ChevronsUpDown', 15)}</button>
 </div></aside>`;
}
function topbar() {
  const action = {
    annotate: btn('train', 'К обучению', '', 'light', ico('ArrowRight', 16)),
    genres: btn('addgenre', 'Добавить жанр', 'Plus', 'light'),
    train: btn('export', 'Экспорт головы', 'Download', 'light'),
    analyze: btn('annotate', 'К разметке', 'ListMusic', 'light'),
    export: btn('attach', 'Подключить ZIP', 'Upload', 'light'),
  }[page];
  return `<header class="top"><div class="row grow">
 ${sq('rail', 'PanelLeft', 'Показать или скрыть меню', 18, 'first')}<i class="pipe"></i><h1>${page === 'annotate' && filter === 2 ? 'На проверку' : names[page]}</h1>
 <span class="where clip">${esc(headTitle)}</span><span class="tag" id="phase">${esc(phase)}</span></div><div class="row actions">${action}${!right ? sq('open', 'PanelRightOpen', 'Показать детали') : ''}</div></header>`;
}
function inspector(heading, sections, content, footer = '') {
  return `<aside class="drawer"><div class="drawer-title"><h2 class="clip">${heading}</h2>${sq('close', 'X', 'Скрыть панель', 17)}</div>
 ${sections.length ? `<div class="tabs">${sections.map((s, i) => `<button class="tab ${i === tab ? 'on' : ''}" data-act="tab:${i}" aria-pressed="${i === tab}">${s}</button>`).join('')}</div>` : ''}
 <div class="drawer-body">${content}</div>${footer ? `<div class="drawer-bottom">${footer}</div>` : ''}</aside>`;
}
function totals() {
  const [n, , review, done] = state(),
    seconds = items.reduce((a, t) => a + t.duration, 0);
  const hours =
    seconds < 3600 ? mm(seconds) : `${Math.floor(seconds / 3600)} ч ${fmt(Math.floor(seconds / 60) % 60)} мин`;
  return `<div class="stats">
 ${metric('Всего треков', n, 'ListMusic', hours)}
 ${metric('Размечено', done, 'CircleCheck', `<span class="cyan">${pct(n ? done / n : 0)}</span>${meter(n ? done / n : 0, 'little')}`)}
 ${metric('На проверку', review, 'CircleHelp', `<span class="gold">${items.filter((t) => what(t) === 2).reduce((s, t) => s + t.marks.filter((m) => m === 'unknown').length, 0)} × «?»</span>`)}
 ${metric('Свои жанры', kinds.length, 'Tags', `<button class="link row g6" data-act="genres"><span>Все жанры</span>${ico('ArrowUpRight', 14)}</button>`)}
 </div>`;
}
function waveform(t) {
  if (t.missing) return '<div class="empty">Файл недоступен. Повторите импорт исходного трека.</div>';
  if (!t.peaks) return '<div class="empty" id="loadingWave">Загружаю форму сигнала…</div>';
  const w = 1360;
  const bars = t.peaks
    .map(
      (v, i) =>
        `M${(((i + 0.5) * w) / t.peaks.length).toFixed(2)} ${(55 - (53 * v) / 255).toFixed(2)}v${((106 * v) / 255).toFixed(2)}`,
    )
    .join('');
  let ticks = '<span class="tick begin" style="left:0">00:00</span>',
    grid = '';
  const inc =
    [1, 2, 5, 10, 15, 30, 60, 120, 180, 300, 600, 1200, 2400].find(
      (n) => n >= t.duration / (innerWidth < 620 ? 3.5 : 7),
    ) || 3600;
  for (let sec = inc; sec < t.duration - 0.65 * inc; sec += inc) {
    const v = sec / t.duration;
    grid += `<path d="M${v * w} 0V110" stroke="#343536" stroke-width="1"/>`;
    ticks += `<span class="tick ${sec === 0 ? 'begin' : ''}" style="left:${pctExact(v)}">${mm(sec)}</span>`;
  }
  const ratio = t.pos / (t.duration || 1);
  return `<div class="wavebox" id="wave" role="slider" aria-label="Позиция в треке" aria-valuemin="0" aria-valuemax="${t.duration}" aria-valuenow="${Math.floor(t.pos)}" tabindex="0" title="Изменить позицию">
 <div style="position:absolute;top:24px;left:0;right:0;bottom:22px">
 <svg viewBox="0 0 1360 110" preserveAspectRatio="none"><defs>
 <linearGradient id="progress" x1="0" x2="1" y1="0" y2="0">
 <stop id="progressA" offset="${ratio}" stop-color="#76dce4"/><stop id="progressB" offset="${ratio}" stop-color="#9c9ea1"/></linearGradient></defs>
 ${grid}<path d="M0 55H1360" stroke="#68696a"/><path d="${bars}" fill="none" stroke="url(#progress)" stroke-width="1.6"/></svg>
 </div>${ticks}<span class="tick end" style="left:100%">${mm(t.duration)}</span>
 <div id="needle" class="wavepin" style="left:${pctExact(ratio)}"><span id="cue">${mm(t.pos)}</span></div></div>`;
}
function pctExact(v) {
  return `${(v * 100).toFixed(3)}%`;
}
function player(t) {
  if (!t) return welcome('tracks');
  return `<div class="panel player">
 <div class="spread"><div class="row now g12"><div class="middle song-icon">${ico('AudioLines', 23)}</div>
 <div class="grow"><h2 class="clip">${fullname(t)}</h2><div class="file-info clip">${esc([t.ext, t.depth, t.sr].filter(Boolean).join(' · '))}</div></div></div>
 <span class="tracknum">Трек ${index + 1} из ${items.length}</span></div>
 ${waveform(t)}
 <div class="transport">
 <div class="clock"><b class="regular" id="readTime">${mm(t.pos)}</b><span> / ${mm(t.duration)}</span></div>
 <div class="row g12 trackctrl">
 ${sq('prev', 'SkipBack', 'Предыдущий трек', 18, '', 'fill')}
 ${sq('back', 'RotateCcw', 'Назад на 10 секунд', 18)}
 ${sq('play', playing ? 'Pause' : 'Play', 'Пауза или воспроизведение · пробел', 17, 'play', 'fill')}
 ${sq('ahead', 'RotateCw', 'Вперёд на 10 секунд', 18)}
 ${sq('next', 'SkipForward', 'Следующий трек', 18, '', 'fill')}
 </div>
 <div class="row volume g6">${sq('loop', 'Repeat2', 'Повтор трека', 17, loop ? 'on cyan' : '')}${sq('mute', volume ? 'Volume2' : 'VolumeX', 'Выключить или включить звук', 18)}
 <input type="range" id="vol" min="0" max="100" value="${volume}" style="--vol:${volume}%" aria-label="Громкость"></div>
 </div></div>`;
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
  Math.max(4, Math.floor((innerHeight - (innerHeight <= 865 ? 573 : 695)) / (innerHeight <= 865 ? 39 : 43)));
function dataRows() {
  const shown = filtered(),
    r = numRows();
  const n = shown.length;
  const pages = Math.max(1, Math.ceil(n / r));
  step = Math.min(step, pages - 1);
  return `<div class="gridlist">
 <table class="tbl tracks"><thead><tr><th class="idx">№</th><th>Трек</th><th class="time">Длина</th><th class="tagcol">Жанры</th><th class="statecol">Статус</th></tr></thead>
 <tbody>${shown
   .slice(step * r, (step + 1) * r)
   .map(
     (
       t,
     ) => `<tr tabindex="0" class="${index === t.id ? 'current' : ''}" data-act="track:${t.id}" aria-selected="${index === t.id}"><td class="idx">${index === t.id ? `<div class="middle cyan">${ico('AudioLines', 17, 'heavy')}</div>` : t.id + 1}</td><td title="${fullname(t)}">${fullname(t)}</td>
 <td class="time">${mm(t.duration)}</td><td class="tagcol">${chips(t)}</td><td class="statecol">${statusFor(t)}</td></tr>`,
   )
   .join('')}</tbody>
 </table>${!n ? '<div class="empty">По этому запросу треков нет</div>' : ''}</div>
 <div class="spread pages"><span>${n ? `${step * r + 1}–${Math.min(n, (step + 1) * r)} из ${n}` : '0 треков'}</span>
 <div class="row g12"><span>Страница ${step + 1} из ${pages}</span><div class="row g6">${sq('firstpage', 'ChevronLeft', 'Предыдущая страница', 16).replace('<button ', `<button ${step === 0 ? 'disabled' : ''} `)}${sq('morepage', 'ChevronRight', 'Следующая страница', 16).replace('<button ', `<button ${step === pages - 1 ? 'disabled' : ''} `)}</div></div></div>`;
}
function annotation() {
  if (!items.length) return welcome('tracks');
  const counts = state();
  return `${totals()}${player(chosen())}
 <div class="toolbar"><div class="segment">${[0, 1, 2, 3].map((i) => `<button data-act="filter:${i}" class="${i === filter ? 'active' : ''}">${projects[i]}<span class="count">${counts[i]}</span></button>`).join('')}</div>
 <label class="field">${ico('Search', 16)}<input id="search" aria-label="Поиск треков" placeholder="Поиск треков" value="${esc(query)}"></label></div>
 <div id="rows">${dataRows()}</div>`;
}
function labelPanel() {
  if (!items.length || !kinds.length) return intro();
  const t = chosen(),
    n = t.marks.filter((m) => m !== 'unknown').length;
  const decisions = [
    ['no', 'Нет'],
    ['unknown', '?'],
    ['yes', 'Да'],
  ];
  const group = `<div class="sheet groupcard ${tab === 1 ? 'groupmore' : ''}"><h3>Группа трека</h3>
 <label class="inputbox groupin">${ico('Layers', 16)}<input id="group" placeholder="Артист или релиз" aria-label="Группа по артисту или релизу" value="${esc(t.group)}">${ico('PencilLine', 15)}</label>
 <p class="inside-hint">Треки одной группы остаются в одной выборке при обучении и проверке.</p></div>`;
  let content =
    tab === 0
      ? `<div class="sheet choices"><div class="spread headrow"><span class="heading">Метки жанров</span><span class="sub s13">${n} из ${kinds.length}</span></div>
 <div class="block-meter">${kinds.map((g, i) => `<i class="${t.marks[i] !== 'unknown' ? 'filled' : ''}"></i>`).join('')}</div>
 ${kinds.map((g, i) => `<div class="choose"><div class="row title"><kbd>${i + 1}</kbd><span class="clip" title="${esc(g)}">${esc(g)}</span></div><div class="marks">${decisions.map(([code, text]) => `<button class="${code === 'unknown' ? 'mid' : ''} ${code === t.marks[i] ? 'mark-' + code : ''}" aria-pressed="${code === t.marks[i]}" aria-label="${esc(g)} · ${code === 'unknown' ? 'Не уверен' : text}" data-act="decide:${i}:${code}">${text}</button>`).join('')}</div></div>`).join('')}</div>
 <div class="muted-note">${tip('Если сомневаетесь, оставьте «?». Модель пропустит эту метку при обучении.')}</div>${group}`
      : tab === 1
        ? `<div class="sheet"><h3>Об аудиофайле</h3>${kv('Трек', esc(t.title))}${kv('Артист', esc(t.artist))}${kv('Формат', t.ext)}${kv('Частота', esc(t.sr || '—'))}${kv('Разрядность', esc(t.depth || '—'))}${kv('Длительность', mm(t.duration))}</div>${group}`
        : `<div class="sheet"><h3>Заметки к треку</h3><textarea class="noteText" id="memo" placeholder="Что стоит переслушать?">${esc(t.note)}</textarea><p class="sub">Заметки сохраняются в локальном проекте.</p></div>`;
  return inspector(
    fullname(t),
    ['Жанры', 'Сведения', 'Заметки'],
    content,
    `${btn('continue', 'Сохранить и дальше', '', 'light full', `<kbd>${ico('CornerDownLeft', 13)}</kbd>`)}
 <div class="hint"><button class="link" data-act="next">Пропустить трек</button></div>`,
  );
}

const countsFor = (i) => ['yes', 'no', 'unknown'].map((mark) => items.filter((t) => t.marks[i] === mark).length);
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
  const cnt = stats.reduce((a, b) => a.map((n, i) => n + b[i]), [0, 0, 0]),
    n = items.length;
  const sel = showMark === 0 ? 'yes' : showMark === 1 ? 'no' : 'unknown';
  const sample = items.filter((t) => t.marks[gsel] === sel);
  return `<div class="stats">${metric('Жанры', kinds.length, 'Tags', 'Одна голова')}${metric('Треки', n, 'ListMusic', `${state()[3]} размечено`)}
  ${metric('Ответы «Да»', cnt[0], 'Check', 'Жанр подходит')}${metric('Ответы «Нет»', cnt[1], 'X', 'Жанр не подходит')}</div>
  <div class="panel distribution">${panelTitle('Баланс примеров', 'Каждая полоса охватывает все треки', legend(key('Да', 'teal') + key('Нет', 'silver') + key('Без ответа', 'ash')))}
  <div class="balance">
  <div class="g-legend"><span>Жанр</span><span class="spread"><i>0%</i><i>25%</i><i>50%</i><i>75%</i><i>100%</i></span><span class="right">Да</span><span class="right">Нет</span><span class="right">?</span></div>
  ${stats
    .map(
      (
        v,
        i,
      ) => `<button class="growbar ${i === gsel ? 'selected' : ''}" data-act="group:${i}" aria-pressed="${i === gsel}"><span class="clip" title="${esc(kinds[i])}">${esc(kinds[i])}</span>
   <span class="stack">${v.map((s, j) => `<i class="${['teal', 'silver', 'ash'][j]}" style="flex:${s}"></i>`).join('')}</span><span class="right cyan">${v[0]}</span><span class="right">${v[1]}</span><span class="right sub">${v[2]}</span></button>`,
    )
    .join('')}</div></div>
   <div class="spread sample-heading"><h2 class="clip">${esc(kinds[gsel])} <span class="sub regular">· ${sample.length}</span></h2>${seg('sample', ['Да', 'Нет', 'Без ответа'], showMark)}</div>
   <div class="gridlist candidates scroll"><table class="tbl"><thead><tr><th>Трек</th><th class="time">Длина</th><th class="tagcol">Жанры</th><th class="statecol">Статус</th></tr></thead>
   <tbody>${sample.map((t) => `<tr tabindex="0" data-act="show:${t.id}"><td>${fullname(t)}</td><td class="time">${mm(t.duration)}</td><td class="tagcol">${chips(t)}</td><td class="statecol">${statusFor(t)}</td></tr>`).join('')}</tbody></table>${!sample.length ? '<div class="empty">Для этого ответа пока нет примеров</div>' : ''}</div>`;
}
function genrePanel() {
  if (!kinds.length) return intro();
  const n = esc(kinds[gsel]),
    [yes, no, unknown] = countsFor(gsel);
  const groupExamples = items.filter((t) => t.marks[gsel] === 'yes');
  const cross = kinds
    .map((g, i) => ({ g, i, n: items.filter((t) => t.marks[i] === 'yes' && t.marks[gsel] === 'yes').length }))
    .filter((d) => d.i !== gsel && d.n)
    .sort((a, b) => b.n - a.n);
  const content =
    tab === 0
      ? box(
          'Название жанра',
          `<div class="inputbox"><input id="rename" maxlength="80" aria-label="Название жанра" value="${n}">${sq('rename', 'PencilLine', 'Переименовать жанр', 15)}</div>
   <p class="inside-hint" style="margin-top:12px">Жанр входит в общую голову вместе с остальными метками проекта.</p>`,
        ) +
        box(
          'Разметка',
          `<div class="spread s13 sub"><span>Проверено</span><span class="white">${yes + no} из ${items.length}</span></div><div style="margin:10px 0 18px">${meter((yes + no) / (items.length || 1))}</div>` +
            kv('Подходит', `<b class="cyan">${yes}</b>`) +
            kv('Не подходит', no) +
            kv('Без ответа', unknown) +
            '<hr class="rule">' +
            kv('Групп с ответом «Да»', `<span id="yesGroups">${positiveGroups?.[kinds[gsel]] ?? '…'}</span>`),
        ) +
        box(
          'Встречается вместе с',
          cross.length
            ? cross
                .slice(0, 4)
                .map((d) => kv(esc(d.g), d.n))
                .join('')
            : '<p class="sub">Общих примеров пока нет.</p>',
        ) +
        `<div class="muted-note">${tip('Для одного трека можно подтвердить несколько жанров. Каждая метка оценивается отдельно.')}</div>`
      : box(
          'Треки с ответом «Да»',
          groupExamples
            .map(
              (t) =>
                `<button class="navbtn" data-act="show:${t.id}"><span class="clip">${fullname(t)}</span><i>${ico('ArrowRight', 14)}</i></button>`,
            )
            .join('') || '<p class="sub">Примеров пока нет.</p>',
        );
  return inspector(
    n,
    ['Свойства', 'Примеры'],
    content,
    btn('unmarked', 'Разметить треки', '', 'light full', ico('ArrowRight', 16)) +
      `<div class="hint">Сначала откроются треки без ответа</div>`,
  );
}
const baseInfo = () =>
  box(
    'Базовая модель',
    kv('Модель', 'MAEST Discogs-519') +
      kv('Признаки', '768 на блок') +
      kv('Нормализация', 'LayerNorm') +
      kv('Веса MAEST', `<span class="row g6">${ico('LockKeyhole', 13)}<span>Заморожены</span></span>`),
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
  root.className = [
    page,
    left && !narrow ? 'collapsed' : '',
    !right ? 'hidden-ins' : '',
    mobileMenu && narrow ? 'menu-open' : '',
  ].join(' ');
  const area = { annotate: annotation, genres: genres, train: training, analyze: analyze, export: exported }[
    page
  ]();
  const detail = {
    annotate: labelPanel,
    genres: genrePanel,
    train: learnPanel,
    analyze: comparePanel,
    export: exportPanel,
  }[page]();
  root.innerHTML =
    `<div class="rail-shade" data-act="rail"></div>` +
    sidebar() +
    `<main>${topbar()}<div class="space">${area}</div></main>` +
    detail;
  // Keep the draft and selection only while editing the same genre.
  if (rename && rename.defaultValue === $('rename')?.defaultValue) {
    $('rename').replaceWith(rename);
    if (rename === active) rename.focus({ preventScroll: true });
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
  if (!$('wave') || !chosen()?.duration) return;
  const t = chosen(),
    v = Math.min(1, t.pos / t.duration);
  $('needle').style.left = pctExact(v);
  $('readTime').textContent = $('cue').textContent = mm(t.pos);
  const w = $('wave').clientWidth,
    shift = Math.max(0, 22 - v * w) - Math.max(0, 22 - (1 - v) * w);
  $('cue').style.setProperty('--offset', `${shift}px`);
  $('progressA').setAttribute('offset', v);
  $('progressB').setAttribute('offset', v);
  $('wave').setAttribute('aria-valuenow', Math.floor(t.pos));
}
function notice(s) {
  $('hint').textContent = s;
  clearTimeout(toast);
  toast = setTimeout(() => ($('hint').textContent = ''), 2450);
}
function go(id) {
  result = null;
  pause();
  mobileMenu = false;
  tab = 0;
  right = true;
  page = id === 'review' ? 'annotate' : id;
  if (page === 'train') readiness = null;
  if (page === 'genres') positiveGroups = null;
  if (page === 'annotate') {
    query = '';
    filter = id === 'review' ? 2 : 0;
    const found = filtered();
    if (filter && found.length) index = found[0].id;
    step = Math.max(0, Math.floor(found.indexOf(chosen()) / numRows()));
  }
  render(true);
  if (page === 'genres' && kinds.length) refreshGroups().catch(fail);
  if (['train', 'analyze', 'export'].includes(page)) syncStatus().catch(fail);
}
function selectTrack(id) {
  result = null;
  pause();
  tab = 0;
  index = id;
  right = true;
  if (page === 'annotate') step = Math.max(0, Math.floor(filtered().indexOf(chosen()) / numRows()));
  render(innerWidth <= 880);
}
function advance(dir) {
  const arr = page === 'analyze' ? items : filtered();
  if (!arr.length) return notice('В текущем списке нет треков');
  const match = arr.indexOf(chosen());
  const t = match < 0 ? arr.find((t) => t.id > index) || arr[0] : arr[(match + arr.length + dir) % arr.length];
  selectTrack(t.id);
}
function popup(title, body, ok = '', caption = 'Готово') {
  mobileMenu = false;
  $('root').classList.remove('menu-open');
  pause();
  render();
  $('overlay').innerHTML = `<section class="modal" role="dialog" aria-labelledby="mtitle" aria-modal="true">
     <div class="spread"><h2 id="mtitle">${esc(title)}</h2>${sq('cancel', 'X', 'Закрыть')}</div>${body}${ok ? btn(ok, caption, '', 'light full') : ''}</section>`;
  ($('overlay').querySelector('input') || $('overlay').querySelector('button')).focus();
}
const dismiss = () => {
  $('overlay').textContent = '';
};
