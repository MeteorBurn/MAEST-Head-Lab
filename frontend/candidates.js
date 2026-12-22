'use strict';
// Analyse tracks once, then listen to the ones a trained head finds similar.
const playerPages = ['annotate', 'analyze', 'hunt'];
let library = { status: 'idle' }, libraryTask = null, libraryTimer;
let hunt = null, huntOrder = 0, huntOffset = 0, analyzeLimit = '';
const device = () => modelDevice.toLowerCase();

async function syncLibrary() {
  clearTimeout(libraryTimer);
  const before = library.status;
  library = await api('analysis?device=' + device());
  if (library.status === 'running') {
    libraryTask ??= { id: 'library', cancelled: false };
    libraryTimer = setTimeout(() => syncLibrary().catch(fail), 1000);
    if (before === 'running') {
      if ($('libraryState')) $('libraryState').innerHTML = libraryState();
      return;
    }
  } else {
    libraryTask = null;
    if (before === 'running') {
      if (library.status === 'error') fail(new Error(library.message));
      else notice(library.status === 'done' ? tr('Анализ завершён') : tr('Анализ остановлен. Готовые треки сохранены.'));
      if (page === 'hunt') return reloadList();
    }
  }
  if (page === 'hunt') render();
}
async function startAnalysis(refreshOnly = false) {
  await flush();
  const limit = refreshOnly ? 0 : analyzeLimit ? Number(analyzeLimit) : null;
  if (!refreshOnly && limit !== null && (!Number.isInteger(limit) || limit < 1)) {
    notice(tr('Укажите целое число треков или оставьте поле пустым'));
    return $('analyzeLimit').focus();
  }
  library = await jsonPost('analysis', { device: device(), limit, run: run?.id || '' });
  libraryTask = { id: 'library', cancelled: false };
  render();
  await syncLibrary();
}
function libraryState() {
  const { analyzed = 0, tracks = 0, failed = 0, errors = [] } = library;
  const active = library.status === 'running';
  return `<div class="spread s13"><span>${tr`Проанализировано`} <b class="white">${analyzed.toLocaleString(lang)}</b> ${tr`из ${tracks.toLocaleString(lang)}`}</span>
    <span class="sub">${active ? esc(libraryTask?.cancelled ? tr('Останавливаю…') : library.message) : ''}</span></div>
    ${meter(tracks ? analyzed / tracks : 0)}
    ${failed ? `<details class="failures"><summary>${tr`Не удалось прочитать: ${failed}`}</summary>${errors.map((e) => `<p class="sub">${esc(e)}</p>`).join('')}</details>` : ''}`;
}
function libraryPanel() {
  const active = library.status === 'running';
  const locked = !installed() || job.status === 'running' || analyzing;
  const finished = library.tracks > 0 && library.analyzed === library.tracks;
  const controls = active ? btn('stopLibrary', tr('Остановить'), 'X', 'sm') : finished ? '' :
    `<label class="inputbox"><input id="analyzeLimit" type="number" min="1" inputmode="numeric" value="${esc(analyzeLimit)}" placeholder="${tr`Все треки`}" aria-label="${tr`Сколько треков проанализировать`}"></label>
     ${btn('startLibrary', tr('Проанализировать'), 'AudioLines', run ? 'sm' : 'light sm').replace('<button ', `<button ${locked || !library.tracks ? 'disabled' : ''} `)}`;
  return `<section class="panel library ${finished ? 'finished' : ''}" title="${tr`MAEST слушает каждый трек один раз. Результат сохраняется, анализ можно остановить и продолжить.`}">
    <div id="libraryState">${libraryState()}</div>
    ${controls ? `<div class="row library-actions">${controls}</div>` : ''}
    ${!installed() ? tip(esc(modelText())) : ''}</section>`;
}
function huntRows() {
  if (!run) return `<div class="empty">${tr`Сначала обучите голову на своих метках. Для этого нужны хотя бы три «Да» и три «Нет».`}</div>`;
  if (!kinds.length) return `<div class="empty">${tr`Сначала добавьте жанр.`}</div>`;
  const genre = `<select id="quickGenre" aria-label="${tr`Жанр`}" title="${esc(kinds[gsel])}">${kinds.map((name, i) =>
    `<option value="${i}" ${gsel === i ? 'selected' : ''}>${esc(name)}</option>`).join('')}</select>`;
  const empty = !hunt ? tr('Загружаю…')
    : hunt.threshold === null ? tr('В этой голове нет такого жанра. Обучите новую голову.')
    : tr('Кандидатов пока нет. Проанализируйте треки или нажмите «Обновить кандидатов».');
  const end = huntOffset + items.length;
  return `<div class="gridlist"><table class="tbl tracks hunt-table"><thead><tr><th class="idx" aria-label="${tr`Плеер`}">${ico('Headphones', 15)}</th><th>${tr`Трек`}</th><th class="time">${tr`Длина`}</th><th class="sure">${tr`Уверенность`}</th><th class="quick">${genre}</th></tr></thead>
    <tbody>${items.map((t) => `<tr tabindex="0" class="${index === t.id ? 'current' : ''} ${t.marks[gsel] === 'unknown' ? '' : 'answered'}" data-act="track:${t.id}" aria-selected="${index === t.id}"><td class="idx">${rowPlay(t)}</td>
      <td title="${fullname(t)}">${trackName(t)}</td><td class="time">${mm(t.duration)}</td>
      <td class="sure ${t.score >= hunt?.threshold ? 'cyan' : ''}">${Number.isFinite(t.score) ? `<span>${meter(t.score, t.score >= hunt?.threshold ? '' : 'disabled')}${genrePct(t.score)}</span>` : '—'}</td>
      <td class="quick">${markButtons(t, gsel, true)}</td></tr>`).join('')}</tbody></table>
    ${items.length ? '' : `<div class="empty">${empty}</div>`}</div>
    <div class="spread pages"><span>${items.length ? tr`${huntOffset + 1}–${end} из ${matches}` : ''}</span><div class="row g6">
    ${sq('huntPage:-1', 'ChevronLeft', tr('Предыдущие кандидаты'), 16).replace('<button ', `<button ${huntOffset ? '' : 'disabled'} `)}
    ${sq('huntPage:1', 'ChevronRight', tr('Следующие кандидаты'), 16).replace('<button ', `<button ${items.length && end < matches ? '' : 'disabled'} `)}</div></div>`;
}
function hunting() {
  if (!state()[0]) return welcome('tracks');
  return `${libraryPanel()}
    <div class="spread sample-heading"><h2>${tr`Кандидаты`}</h2>${seg('order', [tr('Самые похожие'), tr('Сомнительные')], huntOrder)}</div>
    <div id="rows">${huntRows()}</div>`;
}
function huntPanel() {
  const [[missed, below], [right_, wrong]] = hunt?.checked || [[0, 0], [0, 0]];
  const heard = right_ + wrong;
  const busy = library.status === 'running' || job.status === 'running' || !installed();
  return inspector(tr('Проверка на слух'), [], !run ? tip(tr('Здесь появится, сколько ответов модели вы подтвердили.')) :
    runSwitch() +
    (kinds.length ? box(esc(kinds[gsel]),
      kv(tr('Модель ответила «Да»'), (hunt?.matching ?? 0) + heard) +
      kv(tr('Порог'), measure(hunt?.threshold, 2)) + '<hr class="rule">' +
      kv(tr('Вы проверили'), heard) +
      kv(tr('Подтвердили «Да»'), `<b class="cyan" id="confirmed">${heard ? `${right_} · ${pct(right_ / heard)}` : '—'}</b>`) +
      kv(tr('Пропущено моделью'), missed + below ? tr`${missed} из ${missed + below}` : '—')) : '') +
    `<div class="muted-note">${tip(huntOrder
      ? tr('Здесь модель сомневается. Ответы по этим трекам учат её лучше всего.')
      : tr('Слушайте и ставьте «Да» или «Нет». Новые ответы войдут в следующее обучение.'))}</div>`,
    btn('train', tr('Обучить снова'), 'ChartSpline', 'light full') +
    (run ? `<div class="hint"><button class="link" data-act="refreshHunt" ${busy ? 'disabled' : ''}>${tr`Обновить кандидатов`}</button></div>` : ''));
}
function fetchHunt(size) {
  return api('candidates?' + new URLSearchParams({
    run: run.id, genre: gsel, order: huntOrder ? 'doubt' : 'best', offset: huntOffset, size,
  }));
}
async function huntPage(dir, last = false) {
  // Answered rows leave the list on reload, so the next page starts that much earlier.
  const answered = items.filter((t) => t.marks[gsel] !== 'unknown').length;
  huntOffset = Math.max(0, dir > 0 ? huntOffset + items.length - answered : huntOffset - pageSize);
  await reloadList({ pick: true });
  if (last && items.length) selectTrack(items.at(-1).id);
}
