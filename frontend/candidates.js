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
      else notice(library.status === 'done' ? 'Анализ завершён' : 'Анализ остановлен. Готовые треки сохранены.');
      if (page === 'hunt') return reloadList();
    }
  }
  if (page === 'hunt') render();
}
async function startAnalysis(refreshOnly = false) {
  await flush();
  const limit = refreshOnly ? 0 : analyzeLimit ? Number(analyzeLimit) : null;
  if (!refreshOnly && limit !== null && (!Number.isInteger(limit) || limit < 1)) {
    notice('Укажите целое число треков или оставьте поле пустым');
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
  return `<div class="spread s13"><span>Проанализировано <b class="white">${analyzed.toLocaleString('ru')}</b> из ${tracks.toLocaleString('ru')}</span>
    <span class="sub">${active ? esc(libraryTask?.cancelled ? 'Останавливаю…' : library.message) : ''}</span></div>
    ${meter(tracks ? analyzed / tracks : 0)}
    ${failed ? `<details class="failures"><summary>Не удалось прочитать: ${failed}</summary>${errors.map((e) => `<p class="sub">${esc(e)}</p>`).join('')}</details>` : ''}`;
}
function libraryPanel() {
  const active = library.status === 'running';
  const locked = !installed() || job.status === 'running' || analyzing;
  const finished = library.tracks > 0 && library.analyzed === library.tracks;
  return `<section class="panel library">${panelTitle('Анализ треков', 'MAEST слушает каждый трек один раз. Результат сохраняется, анализ можно остановить и продолжить.')}
    <div id="libraryState">${libraryState()}</div>
    <div class="row g12 library-actions">${active
      ? btn('stopLibrary', 'Остановить', 'X')
      : `<label class="inputbox"><input id="analyzeLimit" type="number" min="1" inputmode="numeric" value="${esc(analyzeLimit)}" placeholder="Все треки" aria-label="Сколько треков проанализировать"></label>
         ${btn('startLibrary', finished ? 'Всё проанализировано' : 'Проанализировать', 'AudioLines', run ? '' : 'light').replace('<button ', `<button ${locked || finished || !library.tracks ? 'disabled' : ''} `)}`}
    </div>${!installed() ? tip(esc(modelText())) : ''}</section>`;
}
function huntRows() {
  if (!run) return `<div class="empty">Сначала обучите голову на своих метках. Для этого нужны хотя бы три «Да» и три «Нет».</div>`;
  if (!kinds.length) return '<div class="empty">Сначала добавьте жанр.</div>';
  const genre = `<select id="quickGenre" aria-label="Жанр" title="${esc(kinds[gsel])}">${kinds.map((name, i) =>
    `<option value="${i}" ${gsel === i ? 'selected' : ''}>${esc(name)}</option>`).join('')}</select>`;
  const empty = !hunt ? 'Загружаю…'
    : hunt.threshold === null ? 'В этой голове нет такого жанра. Обучите новую голову.'
    : 'Кандидатов пока нет. Проанализируйте треки или нажмите «Обновить кандидатов».';
  const end = huntOffset + items.length;
  return `<div class="gridlist"><table class="tbl tracks hunt-table"><thead><tr><th class="idx" aria-label="Плеер">${ico('Headphones', 15)}</th><th>Трек</th><th class="time">Длина</th><th class="sure">Уверенность</th><th class="quick">${genre}</th></tr></thead>
    <tbody>${items.map((t) => `<tr tabindex="0" class="${index === t.id ? 'current' : ''}" data-act="track:${t.id}" aria-selected="${index === t.id}"><td class="idx">${rowPlay(t)}</td>
      <td title="${fullname(t)}">${fullname(t)}</td><td class="time">${mm(t.duration)}</td>
      <td class="sure ${t.score >= hunt?.threshold ? 'cyan' : ''}">${Number.isFinite(t.score) ? genrePct(t.score) : '—'}</td>
      <td class="quick">${markButtons(t, gsel, true)}</td></tr>`).join('')}</tbody></table>
    ${items.length ? '' : `<div class="empty">${empty}</div>`}</div>
    <div class="spread pages"><span>${items.length ? `${huntOffset + 1}–${end} из ${matches}` : ''}</span><div class="row g6">
    ${sq('huntPage:-1', 'ChevronLeft', 'Предыдущие кандидаты', 16).replace('<button ', `<button ${huntOffset ? '' : 'disabled'} `)}
    ${sq('huntPage:1', 'ChevronRight', 'Следующие кандидаты', 16).replace('<button ', `<button ${items.length && end < matches ? '' : 'disabled'} `)}</div></div>`;
}
function hunting() {
  if (!state()[0]) return welcome('tracks');
  return `${libraryPanel()}
    <div class="spread sample-heading"><h2>Кандидаты</h2>${seg('order', ['Самые похожие', 'Сомнительные'], huntOrder)}</div>
    <div id="rows">${huntRows()}</div>`;
}
function huntPanel() {
  const [[missed, below], [right_, wrong]] = hunt?.checked || [[0, 0], [0, 0]];
  const heard = right_ + wrong;
  const busy = library.status === 'running' || job.status === 'running' || !installed();
  return inspector('Проверка на слух', [], !run ? tip('Здесь появится, сколько ответов модели вы подтвердили.') :
    runSwitch() + warning() +
    (kinds.length ? box(esc(kinds[gsel]),
      kv('Модель ответила «Да»', (hunt?.matching ?? 0) + heard) +
      kv('Порог', measure(hunt?.threshold, 2)) + '<hr class="rule">' +
      kv('Вы проверили', heard) +
      kv('Подтвердили «Да»', `<b class="cyan" id="confirmed">${heard ? `${right_} · ${pct(right_ / heard)}` : '—'}</b>`) +
      kv('Пропущено моделью', missed + below ? `${missed} из ${missed + below}` : '—')) : '') +
    `<div class="muted-note">${tip(huntOrder
      ? 'Здесь модель сомневается. Ответы по этим трекам учат её лучше всего.'
      : 'Слушайте и ставьте «Да» или «Нет». Новые ответы войдут в следующее обучение.')}</div>`,
    btn('train', 'Обучить снова', 'ChartSpline', 'light full') +
    (run ? `<div class="hint"><button class="link" data-act="refreshHunt" ${busy ? 'disabled' : ''}>Обновить кандидатов</button></div>` : ''));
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
