'use strict';

let clearingTracks = false;
const RESET_WORD = 'УДАЛИТЬ'; // The API expects this word in every language.
const cleanupLabels = {
  tracks: [tr('Треки'), tr('Вся коллекция, заметки и ссылки на файлы')],
  answers: [tr('Разметка'), tr('Сбросить ответы «Да» и «Нет» до «?»')],
  genres: [tr('Жанры'), tr('Все жанры, созданные в проекте')],
  trained: [tr('Обученные модели'), tr('Веса, отчёты и история обучения')],
  imported: [tr('Подключённые модели'), tr('Локальные копии моделей из ZIP')],
  cache: [tr('Кэш'), tr('Признаки, метаданные и формы волн')],
};
function cleanupSize(bytes) {
  let unit = 0;
  while (bytes >= 1024 && unit < 4) { bytes /= 1024; unit++; }
  return bytes.toLocaleString(lang, { maximumFractionDigits: 1 }) + ' ' + [tr('Б'), tr('КБ'), tr('МБ'), tr('ГБ'), tr('ТБ')][unit];
}
function cleanupBusy() {
  return importing || picking || analyzing || transfer || startingTraining || job.status === 'running' || library.status === 'running';
}
async function openCleanup() {
  if (cleanupBusy()) return notice(tr('Дождитесь завершения текущей операции'));
  const settingsPanel = $('overlay').firstElementChild;
  const opener = settingsPanel.querySelector('[data-act="cleanup"]');
  opener.disabled = true;
  let summary;
  try {
    await flush();
    summary = await api('cleanup');
  } finally {
    opener.disabled = false;
  }
  if (!settingsPanel.isConnected) return;
  if (summary.revision !== revision) {
    blocked = true;
    dismiss();
    throw new Error(tr('Проект изменился. Обновите страницу.'));
  }
  const counts = summary.counts;
  const extra = (counts.legacy || 0) + (counts.unfinished || 0) + (counts.orphaned || 0);
  const rows = Object.entries(cleanupLabels).map(([key, [title, hint]]) =>
    `<label class="cleanup-option"><input type="checkbox" value="${key}" ${counts[key] ? '' : 'disabled'}>
    <span>${title}<small>${hint}</small></span><b>${key === 'cache' ? cleanupSize(counts[key]) : counts[key].toLocaleString(lang)}</b></label>`,
  ).join('');
  settingsPanel.hidden = true;
  $('overlay').insertAdjacentHTML('beforeend', `<section class="modal cleanup" id="cleanupDialog" role="dialog"
      aria-modal="true" aria-labelledby="cleanupTitle" data-models="${summary.models}">
    <div class="spread"><h2 id="cleanupTitle">${tr`Удаление данных`}</h2>${sq('cleanupBack', 'X', tr('Закрыть'))}</div>
    <div id="cleanupOptions">
      ${summary.pending ? `<p>${tr`Не удалось удалить файлов — ${summary.pending}. Закройте их и повторите очистку.`}</p>${btn('cleanupRetry', tr('Повторить очистку'), '', 'sm')}` : ''}
      <label class="cleanup-all"><input type="checkbox" id="cleanupAll">${tr`Выбрать всё`}</label>
      ${rows}
      ${extra ? `<small id="cleanupExtra">${tr`Полный сброс также удалит остаточные данные (старый снимок базы, неиспользуемые ссылки или незавершённые запуски) — ${extra}.`}</small>` : ''}
      <small id="cleanupHint" role="status"></small>
      <p>${tr`Аудиофайлы на диске, базовая MAEST-519 и настройки проекта сохранятся.`}</p>
      <div class="cleanup-actions">${btn('cleanupBack', tr('Отмена'))}${btn('cleanupReview', tr('Продолжить'), '', 'danger')}</div>
    </div>
    <div id="cleanupReview" hidden></div>
  </section>`);
  const boxes = [...$('cleanupOptions').querySelectorAll('.cleanup-option input')];
  const all = $('cleanupAll');
  all.disabled = !extra && !boxes.some(box => !box.disabled);
  const selected = new Set();
  function update() {
    const tracks = selected.has('tracks'), genres = selected.has('genres');
    for (const box of boxes) {
      const dependent = (box.value === 'answers' && (tracks || genres)) || (box.value === 'cache' && tracks);
      box.disabled = !counts[box.value] || dependent;
      box.checked = !!counts[box.value] && (dependent || selected.has(box.value));
    }
    const any = boxes.some(box => box.checked);
    all.checked = (any || (extra && all.checked)) && boxes.every(box => !counts[box.value] || box.checked);
    all.indeterminate = any && !all.checked;
    $('cleanupHint').textContent = tracks ? tr('Вместе с треками удалятся их разметка и кэш.')
      : genres ? tr('Вместе с жанрами удалятся ответы по ним.') : '';
    $('cleanupOptions').querySelector('[data-act="cleanupReview"]').disabled = !any && !all.checked;
  }
  $('cleanupOptions').onchange = ({ target }) => {
    if (target === all) {
      selected.clear();
      if (all.checked) for (const box of boxes) if (counts[box.value]) selected.add(box.value);
    } else if (target.checked) selected.add(target.value);
    else selected.delete(target.value);
    update();
  };
  update();
  $('cleanupDialog').querySelector('button').focus();
}
function cleanupBack() {
  if (clearingTracks) return;
  if (!$('cleanupReview').hidden) {
    $('cleanupReview').hidden = true;
    $('cleanupOptions').hidden = false;
    $('cleanupTitle').textContent = tr('Удаление данных');
    $('cleanupOptions').querySelector('[data-act="cleanupReview"]').focus();
    return;
  }
  $('cleanupDialog').remove();
  $('overlay').firstElementChild.hidden = false;
  $('overlay').querySelector('[data-act="cleanup"]').focus();
}
function cleanupSelection() {
  return {
    categories: [...$('cleanupOptions').querySelectorAll('.cleanup-option input:checked')].map(box => box.value),
    models: $('cleanupDialog').dataset.models,
    confirmation: $('cleanupWord')?.value === tr('УДАЛИТЬ') ? RESET_WORD : '',
  };
}
function reviewCleanup() {
  const full = $('cleanupAll').checked;
  const rows = cleanupSelection().categories.map(key =>
    kv(cleanupLabels[key][0], $('cleanupOptions').querySelector(`input[value="${key}"]`).parentElement.lastElementChild.textContent),
  ).join('');
  $('cleanupOptions').hidden = true;
  $('cleanupTitle').textContent = tr('Подтвердите удаление');
  const review = $('cleanupReview');
  review.hidden = false;
  review.innerHTML = `<p>${tr`Будут удалены следующие данные проекта «${esc(headTitle)}».`}</p>${rows}
    ${full && $('cleanupExtra') ? '<small>' + esc($('cleanupExtra').textContent) + '</small>' : ''}
    <p>${tr`Отменить удаление будет невозможно.`}</p>
    ${full ? `<label>${tr`Для полного сброса введите`} <strong>${tr`УДАЛИТЬ`}</strong><span class="inputbox"><input id="cleanupWord" autocomplete="off" spellcheck="false"></span></label>` : ''}
    <div class="cleanup-actions">${btn('cleanupBack', tr('Назад'))}${btn('cleanupConfirm', tr('Удалить'), 'Trash2', 'danger')}</div>`;
  const confirm = review.querySelector('[data-act="cleanupConfirm"]');
  if (full) {
    confirm.disabled = true;
    $('cleanupWord').oninput = e => { confirm.disabled = e.target.value !== tr('УДАЛИТЬ'); };
    $('cleanupWord').focus();
  } else review.querySelector('button').focus();
}

async function removeData(options) {
  if (clearingTracks || cleanupBusy()) return notice(tr('Дождитесь завершения текущей операции'));
  if ($('cleanupAll')?.checked && !options.retry && options.confirmation !== RESET_WORD) return;
  clearingTracks = true;
  $('overlay').querySelectorAll('button,input').forEach(node => node.disabled = true);
  $('overlay').querySelector('[role="dialog"]:not([hidden])').insertAdjacentHTML('beforeend',
    `<p role="status">${tr`Удаление данных…`}</p>`);
  try {
    await flush();
    ++listRequest;
    ++statusCounter;
    clearTimeout(searchTimer);
    saveTask = jsonPost('cleanup', options).finally(() => (saveTask = null));
    const data = await saveTask;
    if (!options.retry) {
      revision = data.revision;
      stats = data.stats;
      kinds.splice(0, kinds.length, ...data.project.genres);
      if (!kinds.length) gsel = 0;
      if (options.categories.includes('tracks')) {
        positions.clear();
        selected = null;
        index = 0;
        currentKey = '';
        audio.removeAttribute('src');
        audio.load();
      } else if (selected && options.categories.some(k => k === 'answers' || k === 'genres')) {
        selected.marks = kinds.map(() => 'unknown');
      }
    }
    const status = options.retry ? await api('status') : data;
    runs = status.runs;
    job = status.job;
    if (run && !runs.some(item => item.id === run.id)) {
      run = null;
      baseOnly = true;
    }
    readiness = null;
    go('annotate');
    if (data.pending) {
      fail(new Error(tr`Не удалось удалить файлов — ${data.pending}. Закройте их и повторите очистку в настройках.`));
    } else {
      $('failure').hidden = true;
      notice(options.retry ? tr('Очистка завершена') : tr('Выбранные данные удалены'));
    }
  } catch (error) {
    if (error.code === 409) blocked = true;
    throw error;
  } finally {
    clearingTracks = false;
    $('cleanupDialog')?.remove();
    dismiss();
  }
}
