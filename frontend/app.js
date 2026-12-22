'use strict';
// The API owns persisted state. No fake tracks, predictions, or model calls on startup.
let revision,
  saveTimer,
  pollTimer,
  saveTask,
  dirty = false,
  blocked = false,
  statusCounter = 0,
  loaded = false;
let currentKey = '',
  playingPCM = false;
const audio = $('player');
const desktopHost = !!window.chrome?.webview;
if (!desktopHost) document.body.append($('browserPickers').content);
$('browserPickers').remove();
async function api(path, opts = {}) {
  const r = await fetch('/api/' + path, opts);
  if (!r.ok) {
    const problem = await r.json().catch(() => ({}));
    const reason = typeof problem.detail === 'string' ? trServer(problem.detail) : tr`Ошибка запроса (${r.status})`;
    throw Object.assign(new Error(reason), { code: r.status });
  }
  if (path === 'state' && opts.method === 'PATCH') revision = r.headers.get('etag');
  return trReply(await r.json());
}
const jsonPost = (path, obj) =>
  api(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'If-Match': revision },
    body: JSON.stringify(obj),
  });
function fail(error) {
  const bar = $('failure');
  bar.hidden = false;
  bar.innerHTML = `<span>${esc(trServer(error.message || String(error)))}</span><div class="row">${blocked || dirty ? btn('backup', tr('Скачать разметку'), '', 'sm') : ''}${!loaded || blocked ? btn('reload', tr('Обновить'), '', 'sm') : dirty ? btn('retry', tr('Повторить'), '', 'sm') : ''}${sq('hideerror', 'X', tr('Закрыть'))}</div>`;
}
function setPhase(label) {
  phase = label;
  if ($('phase')) $('phase').textContent = phase;
}
function downloadJSON(value, name) {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([JSON.stringify(value, null, 2)], { type: 'application/json' }));
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}
function changed(delay = 70) {
  dirty = true;
  setPhase(tr('Сохраняю…'));
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => flush().catch(fail), delay);
}
function trackObject(key, name, info = {}) {
  const stem = name.replace(/\.[a-zA-Z0-9]{1,6}$/, '');
  const parts = stem.split(/\s+[-–—]\s+/);
  const artist = parts.length > 1 ? parts.shift() : '';
  const title = parts.join(' — ');
  return {
    key,
    name,
    artist,
    title,
    group: artist,
    pos: 0,
    duration: info.duration || 0,
    missing: !!info.missing,
    peaks: info.peaks,
    ext: info.format || '—',
    sr: info.rate ? tr`${info.rate / 1000} кГц` : '',
    depth: info.subtype?.startsWith('PCM_') ? tr`${info.subtype.slice(4)} бит` : info.subtype || '',
  };
}
async function syncStatus(id) {
  const seq = ++statusCounter;
  await flush();
  const [status, check] = await Promise.all([api('status'), page === 'train' ? api('ready?summary=true') : null]);
  if (seq !== statusCounter) return;
  ({ model, runs, job } = status);
  readiness = check;
  const selected = id || run?.id || runs[0]?.id;
  if (selected) {
    const r = await api('runs/' + selected);
    if (seq !== statusCounter) return;
    if (id) baseOnly = false;
    if (id || r.id !== run?.id) {
      currentEpoch = r.history?.length || 1;
      focusMetric = chartMode = tab = 0;
      result = null;
    }
    run = r;
  } else run = null;
  if (job.status === 'running') schedule();
  if (['train', 'analyze', 'export'].includes(page)) render();
  if (page === 'hunt') await reloadList({ pick: !hunt });
}
function schedule() {
  clearTimeout(pollTimer);
  pollTimer = setTimeout(async () => {
    try {
      job = await api('job');
      if (job.status === 'running') {
        if ($('jobtext')) $('jobtext').textContent = job.message;
        schedule();
      } else {
        await syncStatus(job.run);
        if (job.status === 'done') notice(tr('Голова обучена. Откройте «Кандидаты».'));
        if (job.status === 'error') fail(new Error(job.message));
      }
    } catch (e) {
      fail(e);
    }
  }, 1100);
}
let waveTask = null, transfer = null;
function cancelTask(task) {
  if (!task || task.cancelled) return;
  task.cancelled = true;
  if (task.cancel) return task.cancel();
  // A portion already submitted to SQLite finishes as one transaction.
  if (task === importing && importToken) return;
  api('cancel/' + task.id, { method: 'POST' }).catch(fail);
}
function stopWork() {
  cancelTask(importing);
  cancelTask(analyzing);
  cancelTask(waveTask);
  cancelTask(transfer);
  cancelTask(libraryTask);
}
async function attached(data) {
  result = null;
  await syncStatus(data.id);
  notice(tr('Голова подключена. Разметка проекта сохранена.'));
}
let picking = false;
async function chooseLocal(action) {
  if (picking) return;
  if (!desktopHost) return $({ import: 'files', folder: 'folderFiles', attach: 'headUpload' }[action]).click();
  picking = true;
  let data, scan;
  try {
    data = await window.pickLocal(action, (cancel) => {
      scan = { cancel, cancelled: false };
      importing = scan;
      mobileMenu = false;
      render();
    });
  } finally {
    picking = false;
    if (scan) {
      importing = false;
      if (scan.cancelled || !data?.length) render();
    }
  }
  if (scan?.cancelled) {
    if (data?.length) window.releaseLocal(data.selection ?? data[0].selection);
    return notice(tr('Импорт остановлен'));
  }
  if (!data) return;
  if (action === 'attach') return attached(data);
  if (!data.length) return notice(tr('В папке нет поддерживаемых аудиофайлов'));
  try {
    await addFiles(data);
  } finally {
    window.releaseLocal(data.selection ?? data[0].selection);
  }
}
async function addFiles(files) {
  if (!loaded || blocked || importing || !files.length) return;
  if (!window.linkAudio) throw new Error(tr('Для доступа к оригиналам откройте MAEST Head Lab.exe.'));
  const batch = { id: 'import', cancelled: false };
  importing = batch;
  mobileMenu = false;
  pause();
  render();
  let added = 0, seen = 0, errors = 0, lastUpdate = 0;
  const messages = [];
  try {
    for (let i = 0; i < files.length && !batch.cancelled;) {
      const count = Math.min(files.length - i, i === 0 ? 1 : files.selection ? 256 : 32);
      const part = files.selection ? { selection: files.selection, offset: i, count } : files.slice(i, i + count);
      setPhase(tr`Импорт ${i + 1}/${files.length}`);
      const results = await window.linkAudio(part);
      if (batch.cancelled) break;
      const records = [];
      for (const [j, { id, info, error, name = part[j]?.name }] of results.entries()) {
        if (error) {
          errors++;
          if (messages.length < 3) messages.push(name + ' · ' + trServer(error));
          continue;
        }
        const { key, group, duration } = trackObject(id, name, info);
        records.push({ key, name, group, duration });
      }
      i += count;
      if (!records.length) continue;
      while (saveTask || dirty) await flush();
      if (batch.cancelled) break;
      additions = records;
      importToken = results[0].batch ?? null;
      dirty = true;
      const result = await flush();
      added += result.added;
      seen += records.length - result.added;
      if (!batch.shown && result.first != null) {
        batch.shown = true;
        page = 'annotate';
        filter = step = tab = 0;
        query = '';
        right = true;
        await reloadList({ anchor: result.first, pick: true, reset: true });
        lastUpdate = performance.now();
      } else if (performance.now() - lastUpdate > 500 && !document.activeElement.matches('input,textarea,select')) {
        lastUpdate = performance.now();
        if (page === 'annotate' && items.length < pageSize) await reloadList();
        else {
          if (page === 'annotate' && !filter && !query) matches = state()[0];
          render();
        }
      }
    }
    if (!dirty && !blocked) await reloadList();
  } catch (error) {
    if (!batch.cancelled || dirty) throw error;
  } finally {
    importing = false;
    if (!dirty) setPhase(tr('Локально'));
    render();
  }
  notice(tr`${batch.cancelled ? `${tr`Импорт остановлен.`} ` : ''}Добавлено ${added} · повторов ${seen} · ошибок ${errors}`);
  if (errors) fail(new Error(messages.join(' / ')));
}
function pause() {
  audio.pause();
  playing = false;
}
function setVolume(value) {
  const wasMuted = !volume;
  volume = value;
  audio.volume = volume / 100;
  $('vol').value = volume;
  $('vol').style.setProperty('--vol', volume + '%');
  if (wasMuted !== !volume) {
    $('playerBar').querySelector('[data-act="mute"]').innerHTML = ico(volume ? 'Volume2' : 'VolumeX', 18);
  }
}
function updatePlay() {
  const node = document.querySelector('[data-act="play"]');
  if (node) node.innerHTML = ico(playing ? 'Pause' : 'Play', 17, 'fill');
  const row = document.querySelector(`[data-act="listen:${index}"]`);
  if (row) {
    row.innerHTML = ico(playing ? 'Pause' : 'Play', 13, 'fill');
    row.title = playing ? tr('Пауза') : tr('Воспроизвести');
    row.setAttribute('aria-label', row.title + ' · ' + row.closest('tr').cells[1].title);
  }
}
function syncAudio() {
  const t = chosen();
  if (waveTask && (waveTask.track !== t || !playerPages.includes(page))) {
    cancelTask(waveTask);
    waveTask = null;
  }
  if (!t || !playerPages.includes(page) || t.missing) {
    pause();
    return;
  }
  audio.volume = volume / 100;
  audio.loop = loop;
  if (currentKey !== t.key) {
    pause();
    currentKey = t.key;
    playingPCM = t.ext === 'AIFF';
    audio.src = '/api/audio/' + t.key + (playingPCM ? '?pcm=1' : '');
    if (t.pos > 0) audio.currentTime = t.pos;
    updatePlay();
  }
  if (!t.peaks && !waveTask && !t.skipWave) {
    const task = { id: crypto.randomUUID(), track: t };
    waveTask = task;
    api(`audio/${t.key}/info?task=${task.id}`)
      .then((info) => {
        if (task.cancelled) return;
        t.peaks = info.peaks;
        if (t === chosen() && $('loadingWave')) {
          $('loadingWave').outerHTML = waveform(t);
          refreshTime();
        }
      })
      .catch((err) => {
        if (t === chosen() && !task.cancelled) {
          t.skipWave = true;
          if ($('loadingWave')) $('loadingWave').outerHTML = waveform(t);
          fail(err);
        }
      })
      .finally(() => { if (waveTask === task) waveTask = null; });
  }
}
function rememberPosition(t, seconds) {
  t.pos = seconds;
  positions.delete(t.key);
  if (seconds > 0 && seconds < t.duration) positions.set(t.key, seconds);
  if (positions.size > 128) positions.delete(positions.keys().next().value);
}
function seek(sec) {
  const t = chosen();
  if (!t || !t.duration) return;
  rememberPosition(t, Math.max(0, Math.min(t.duration, sec)));
  audio.currentTime = t.pos;
  refreshTime();
}
async function play() {
  if (!chosen() || chosen().missing) return;
  manualSelection++;
  if (!audio.paused) {
    pause();
    return;
  }
  try {
    await audio.play();
  } catch (e) {
    if (e.name !== 'AbortError') notice(tr('Не удалось запустить плеер. Проверьте доступность файла.'));
  }
}
audio.addEventListener('timeupdate', () => {
  if (currentKey === chosen()?.key) {
    rememberPosition(chosen(), audio.currentTime);
    refreshTime();
  }
});
audio.addEventListener('play', () => {
  playing = true;
  updatePlay();
});
audio.addEventListener('pause', () => {
  playing = false;
  updatePlay();
});
audio.addEventListener('error', () => {
  if (currentKey !== chosen()?.key) return;
  if (!playingPCM) {
    playingPCM = true;
    audio.src = '/api/audio/' + currentKey + '?pcm=1';
    return;
  }
  fail(new Error(tr('Аудио не воспроизводится. Проверьте доступность файла и повторите импорт.')));
});
function saveGenre(fresh) {
  const el = $(fresh ? 'newgenre' : 'rename'),
    value = el.value.trim();
  const canonical = (s) => s.normalize('NFKC').toLowerCase().trim().replace(/\s+/g, ' ');
  if (
    !value ||
    value.length > 80 ||
    kinds.some((g, i) => (fresh || gsel !== i) && canonical(g) === canonical(value))
  ) {
    notice(tr('Введите уникальное название жанра'));
    el.focus();
    return;
  }
  if (fresh) {
    kinds.push(value);
    gsel = kinds.length - 1;
    for (const track of new Set([...items, selected])) track?.marks.push('unknown');
    stats.genres.push([0, 0]);
    stats.genre_ids.push(crypto.randomUUID());
    stats.counts[2] += stats.counts[3];
    stats.counts[3] = 0;
    showMark = 2;
  } else kinds[gsel] = value;
  changed(0);
  dismiss();
  go('genres');
}
async function prepareTransfer() {
  const button = $('overlay').querySelector('[data-act="transfer"]');
  const status = $('transferStatus');
  if (transfer) {
    cancelTask(transfer);
    return;
  }
  const task = { id: 'transfer', cancelled: false };
  const total = state()[0];
  transfer = task;
  button.textContent = tr('Остановить проверку');
  let offset = 0, missing = 0;
  try {
    await flush();
    while (!task.cancelled && offset < total) {
      status.textContent = tr`Проверено ${offset} из ${total}`;
      const batch = await api('prepare-transfer?offset=' + offset, { method: 'POST' });
      if (!batch.processed) break;
      offset += batch.processed;
      missing += batch.missing;
    }
    status.textContent = tr`Подготовлено ${offset - missing} из ${total}. Ошибок: ${missing}.`;
  } catch (error) {
    if (!task.cancelled) status.textContent = error.message;
  } finally {
    if (task.cancelled) status.textContent = tr('Проверка остановлена. Готовые результаты сохранены.');
    transfer = null;
    button.textContent = tr('Подготовить перенос');
  }
}
function settings() {
  const [, unmarked, review, done] = state();
  const [yes, no] = stats.genres.reduce(([y, n], [a, b]) => [y + a, n + b], [0, 0]);
  const seconds = stats.seconds;
  const duration = seconds < 3600 ? mm(seconds) : tr`${Math.floor(seconds / 3600)} ч ${fmt(Math.floor(seconds / 60) % 60)} мин`;
  popup(
    tr('Настройки проекта'),
    `<div class="simple-row">${tr`Название проекта`}<label class="inputbox"><input id="project" maxlength="70" value="${esc(headTitle)}" aria-label="${tr`Название проекта`}"></label>
 ${tr`Устройство для MAEST`}<label class="inputbox"><select id="device" aria-label="${tr`Устройство`}"><option>CPU</option><option ${modelDevice === 'CUDA' ? 'selected' : ''}>CUDA</option></select></label>
 ${tr`Язык интерфейса`}<label class="inputbox"><select id="language" aria-label="${tr`Язык интерфейса`}"><option value="ru">Русский</option><option value="en" ${lang === 'en' ? 'selected' : ''}>English</option></select></label>
 ${tr`Число эпох`}<label class="inputbox"><input id="nepochs" type="number" min="1" max="200" value="${epochCount}" aria-label="${tr`Число эпох`}" aria-describedby="epochError"></label>
 <span class="form-error" id="epochError" role="alert"></span></div>` +
      `<details class="more"><summary>${tr`Сводка проекта`}</summary>
      ${kv(tr('Всего треков'), state()[0])}${kv(tr('Длительность'), duration)}${kv(tr('Жанры'), kinds.length)}
      ${kv(tr('Без меток'), unmarked)}${kv(tr('На проверку'), review)}${kv(tr('Готово'), done)}
      ${kv(tr('Ответы «Да»'), yes)}${kv(tr('Ответы «Нет»'), no)}</details>
      <details class="more"><summary>${tr`Дополнительно`}</summary>
      ${kv(tr('Оптимизатор'), 'AdamW · ' + decimal(0.001))}
      <p>${tr`CUDA анализирует треки на видеокарте NVIDIA. На CPU то же самое идёт во много раз дольше. Результаты анализа хранятся для каждого устройства отдельно.`}</p>
      <h3>${tr`Данные проекта`}</h3><div class="path">${esc(model.data)}</div>
      ${state()[0] ? `<p>${tr`Перед переносом на другой диск проверьте файлы, пока доступны оригиналы. Первое чтение большой коллекции может занять время. Не закрывайте настройки до завершения.`}</p>
      ${btn('transfer', tr('Подготовить перенос'), 'HardDrive', 'full sm')}<div id="transferStatus" role="status"></div>` : ''}</details>`,
    'apply',
    tr('Сохранить'),
  );
  $('overlay').firstElementChild.insertAdjacentHTML('beforeend',
    `<div class="danger-zone"><strong>${ico('CircleAlert', 16)}${tr`Опасная зона`}</strong>
     ${btn('cleanup', tr('Удаление данных'), 'Trash2', 'danger sm')}</div>`);
}
async function switchLanguage(language) {
  if (importing || picking || job.status === 'running') return notice(tr('Дождитесь завершения текущей операции'));
  chosenLanguage = language;
  changed(0);
  await flush();
  // The page builds its texts once, while it loads.
  location.reload();
}
async function infer() {
  if (analyzing || !chosen() || chosen().missing || tooShort(chosen())) return;
  const key = chosen().key,
    runId = inferenceRun()?.id || '',
    device = modelDevice.toLowerCase();
  const task = { id: crypto.randomUUID() };
  analyzing = task;
  result = null;
  render();
  try {
    await flush();
    if (task.cancelled) return;
    const data = await jsonPost('infer?task=' + task.id, { track: key, run: runId, device });
    if (!task.cancelled && page === 'analyze' && chosen()?.key === key && (inferenceRun()?.id || '') === runId) result = data;
  } catch (error) {
    if (!task.cancelled || dirty) throw error;
  } finally {
    analyzing = false;
    render();
    if (task.cancelled) notice(tr('Распознавание отменено'));
  }
}
async function prepareTrain() {
  await syncStatus();
  if (page !== 'train') return;
  if (!readiness?.ready || !installed()) return notice(readiness?.message || modelText());
  popup(
    tr('Запустить обучение?'),
    `<p>${tr`В запуск войдут размеченные треки (${readiness.total}) и все жанры проекта (${kinds.length}). Базовые веса MAEST останутся без изменений.`}</p>` +
      distribution(readiness.counts) +
      kv(tr('Устройство MAEST'), esc(modelDevice)) +
      kv(tr('Эпохи'), epochCount) +
      `<p>${tr`Оставьте программу открытой до завершения обучения. Вы можете продолжать разметку.`}</p>`,
    'confirmtrain',
    tr('Запустить обучение'),
  );
}
let startingTraining = false;
async function startTraining() {
  if (startingTraining || job.status === 'running') return;
  dismiss();
  startingTraining = true;
  try {
    await flush();
    job = await jsonPost('train', { epochs: epochCount, device: modelDevice.toLowerCase() });
    ++statusCounter;
  } finally {
    startingTraining = false;
  }
  render();
  schedule();
}

function act(s) {
  const [cmd, num, answer] = s.split(':'),
    v = Number(num);
  if (Object.prototype.hasOwnProperty.call(names, cmd) || cmd === 'review') {
    go(cmd);
    return;
  }
  switch (cmd) {
    case 'rail':
      if (innerWidth <= 1180) mobileMenu = !mobileMenu;
      else left = !left;
      break;
    case 'close':
      right = false;
      break;
    case 'open':
      right = true;
      break;
    case 'tab':
      tab = v;
      if (page === 'genres') reloadList().catch(fail);
      break;
    case 'order':
      huntOrder = v;
      huntOffset = 0;
      return reloadList({ pick: true }).catch(fail);
    case 'huntPage':
      return huntPage(v).catch(fail);
    case 'startLibrary':
      return startAnalysis().catch(fail);
    case 'refreshHunt':
      return startAnalysis(true).catch(fail);
    case 'stopLibrary':
      cancelTask(libraryTask);
      $('libraryState').innerHTML = libraryState();
      return;
    case 'sample':
      showMark = v;
      step = 0;
      items = [];
      reloadList().catch(fail);
      break;
    case 'group':
      gsel = v;
      tab = step = exampleStep = showMark = 0;
      right = true;
      genreDetails = null;
      items = examples = [];
      reloadList().catch(fail);
      break;
    case 'focus':
      focusMetric = v;
      tab = 1;
      right = true;
      break;
    case 'score':
      chartMode = v;
      break;
    case 'track':
      return selectTrack(v);
    case 'listen':
      if (index !== v) selectTrack(v, true);
      return play();
    case 'show':
      return go('annotate', [...items, ...examples].find((track) => track.id === v));
    case 'next':
      return advance(1);
    case 'prev':
      return advance(-1);
    case 'back':
      return seek(chosen().pos - 10);
    case 'ahead':
      return seek(chosen().pos + 10);
    case 'play':
      return play();
    case 'loop': {
      loop = !loop;
      audio.loop = loop;
      const button = $('playerBar').querySelector('[data-act="loop"]');
      button.classList.toggle('on', loop);
      button.classList.toggle('cyan', loop);
      return;
    }
    case 'mute':
      if (volume) beforeVol = volume;
      return setVolume(volume ? 0 : beforeVol);
    case 'continue':
      return flush()
        .then(() => {
          advance(1);
          notice(tr('Разметка сохранена'));
        })
        .catch(fail);
    case 'decide':
      decide(chosen(), v, answer);
      break;
    case 'mark':
      decide(items.find((track) => track.id === v), gsel, answer);
      break;
    case 'filter':
      filter = v;
      step = 0;
      return reloadList({ pick: true }).catch(fail);
    case 'firstpage':
    case 'morepage':
      step = Math.max(0, step + (cmd === 'firstpage' ? -1 : 1));
      return reloadList().catch(fail);
    case 'examples':
      exampleStep = Math.max(0, exampleStep + v);
      return reloadList().catch(fail);
    case 'addgenre':
      return popup(
        tr('Добавить жанр'),
        `<p>${tr`Появится ещё один выход в общей голове. Для треков без разметки по этому жанру останется «?».`}</p><label class="inputbox"><input id="newgenre" maxlength="80" placeholder="${tr`Название жанра`}" aria-label="${tr`Название жанра`}"></label>`,
        'confirmgenre',
        tr('Добавить в проект'),
      );
    case 'confirmgenre':
      return saveGenre(true);
    case 'rename':
      return saveGenre(false);

    case 'unmarked':
      return findUnmarked().catch(fail);
    case 'attach':
      return chooseLocal('attach').catch(fail);
    case 'stopImport':
      cancelTask(importing);
      break;
    case 'stopAnalysis':
      cancelTask(analyzing);
      break;
    case 'stopWave':
      cancelTask(waveTask);
      waveTask = null;
      chosen().skipWave = true;
      $('waveSlot').innerHTML = waveform(chosen());
      return;
    case 'retryWave':
      chosen().skipWave = false;
      $('waveSlot').innerHTML = waveform(chosen());
      return syncAudio();
    case 'clearTracks':
      if (job.status === 'running' || startingTraining) return notice(tr('Дождитесь окончания обучения'));
      return popup(
        tr('Удалить все треки из проекта?'),
        `<p>${tr`Всего треков —`} <b>${state()[0]}</b>${tr`, включая скрытые фильтрами. Их разметка и заметки будут удалены без возможности отмены.`}</p>
        <p>${tr`Аудиофайлы на диске, список жанров и сохранённые модели останутся.`}</p>
        <div class="spread">${btn('cancel', tr('Отмена'))}${btn('confirmClear', tr('Удалить все'), 'Trash2')}</div>`,
      );
    case 'confirmClear':
      return removeData({ categories: ['tracks'] }).catch(fail);
    case 'cleanup':
      return openCleanup().catch(fail);
    case 'cleanupBack':
      return cleanupBack();
    case 'cleanupReview':
      return reviewCleanup();
    case 'cleanupConfirm':
      return removeData(cleanupSelection()).catch(fail);
    case 'cleanupRetry':
      return removeData({ categories: [], retry: true }).catch(fail);
    case 'backup':
      return backup().catch(fail);
    case 'transfer':
      return prepareTransfer().catch(fail);
    case 'cancel':
      dismiss();
      return;
    case 'model':
      return popup(
        'MAEST Discogs-519',
        `<p>${esc(modelText())}</p>${baseInfo()}<p>${tr`Путь к весам`}</p><div class="path">${esc(model.file)}</div><p>${tr`Ожидаемый SHA-256`}</p><div class="path">${esc(model.expected)}</div>`,
        'cancel',
        tr('Закрыть'),
      );
    case 'settings':
      return settings();
    case 'apply': {
      const n = Number($('nepochs').value);
      if (!Number.isInteger(n) || n < 1 || n > 200) {
        $('epochError').textContent = tr('Укажите целое число эпох от 1 до 200');
        $('nepochs').setAttribute('aria-invalid', 'true');
        return $('nepochs').focus();
      }
      headTitle = $('project').value.trim() || headTitle;
      modelDevice = $('device').value;
      epochCount = n;
      const language = $('language').value;
      dismiss();
      if (language !== lang) return switchLanguage(language).catch(fail);
      changed(0);
      break;
    }
    case 'help':
      return openHelp();
    case 'closeHelp':
      return $('helpDialog').close();
    case 'shortcuts':
      return popup(
        tr('Горячие клавиши'),
        kv(tr('Справка'), '<kbd>F1</kbd>') +
          kv(tr('Плеер'), `<kbd>${tr`Пробел`}</kbd>`) +
          kv(tr('Предыдущий и следующий трек'), '<kbd>←</kbd> <kbd>→</kbd>') +
          kv(tr('Сменить ответ по жанру'), '<kbd>1–9</kbd>') +
          kv(tr('Сохранить и дальше'), '<kbd>Enter</kbd>') +
          kv(tr('Закрыть окно'), '<kbd>Esc</kbd>') +
          `<p>${tr`Цифры переключают ответы по кругу «?» → «Да» → «Нет» → «?».`}</p>`,
        'cancel',
      );
    case 'prepare':
      return prepareTrain().catch(fail);
    case 'confirmtrain':
      return startTraining().catch(fail);
    case 'refresh':
      return syncStatus()
        .then(() => notice(readiness?.message || modelText()))
        .catch(fail);
    case 'infer':
      return infer().catch(fail);
    case 'downloadScores':
      return downloadJSON(result, 'MAEST-scores.json');
    case 'retry':
      return flush()
        .then(() => ($('failure').hidden = true))
        .catch(fail);
    case 'reload':
      return location.reload();
    case 'hideerror':
      $('failure').hidden = true;
      return;
  }
  render();
}
document.addEventListener('click', (e) => {
  if (e.target === $('overlay')) return dismiss();
  const b = e.target.closest('[data-act]');
  if (b?.dataset.act === 'import' || b?.dataset.act === 'folder') {
    if (!loaded || blocked || importing) return;
    // After cancellation, Space and Enter must not reopen the picker.
    b.blur();
    return chooseLocal(b.dataset.act).catch(fail);
  }
  // Mouse clicks leave Space and Enter to the player and annotation shortcuts.
  if (e.detail && b && (b.dataset.act === 'help' || b.closest('#root.annotate, #root.analyze, #root.hunt'))) b.blur();
  if (b) return act(b.dataset.act);
  const w = e.target.closest('#wave,#plot');
  if (!w) return;
  const r = w.getBoundingClientRect(),
    p = (e.clientX - r.left) / r.width;
  if (w.id === 'wave') seek(p * chosen().duration);
  else changeEpoch(Math.round(p * (run.history.length - 1)) + 1);
});
document.addEventListener('input', (e) => {
  const el = e.target;
  if (el.id === 'nepochs' && el.value && el.validity.valid) {
    $('epochError').textContent = '';
    el.removeAttribute('aria-invalid');
  }
  if (el.id === 'vol') setVolume(Number(el.value));
  if (el.id === 'search' || el.id === 'audioSearch') search(el.value);
  if (el.id === 'analyzeLimit') analyzeLimit = el.value;
  if (el.id === 'memo') {
    chosen().note = el.value;
    editTrack(chosen(), { note: el.value });
  }
});
document.addEventListener('change', (e) => {
  const el = e.target;
  if (el.id === 'headUpload' && el.files?.length) {
    const file = el.files[0];
    el.value = '';
    api('heads', { method: 'POST', body: file }).then(attached).catch(fail);
  }
  if (el.id === 'audioPick') selectTrack(Number(el.value));
  if (el.id === 'quickGenre') {
    gsel = Number(el.value);
    if (page === 'hunt') {
      huntOffset = 0;
      return reloadList({ pick: true }).catch(fail);
    }
    $('rows').innerHTML = dataRows();
    $('quickGenre').focus({ preventScroll: true });
  }
  if (el.id === 'runPick') {
    huntOffset = 0;
    if (el.value) return syncStatus(el.value).catch(fail);
    ++statusCounter;
    baseOnly = true;
    result = null;
    render();
  }
  if (el.id === 'files' || el.id === 'folderFiles') {
    let files = Array.from(el.files);
    el.value = '';
    if (el.id === 'folderFiles') {
      files = files.filter((file) => /\.(wav|flac|aiff?|ogg|mp3|m4a)$/i.test(file.name));
      if (!files.length) return notice(tr('В папке нет поддерживаемых аудиофайлов'));
    }
    addFiles(files).catch(fail);
  }
});
document.addEventListener('dragover', (e) => {
  e.preventDefault();
  if (e.dataTransfer) e.dataTransfer.dropEffect = 'none';
});
document.addEventListener('drop', (e) => e.preventDefault());
window.addEventListener('beforeunload', (e) => {
  if (dirty || saveTask) {
    e.preventDefault();
    e.returnValue = '';
  }
});

document.addEventListener('keydown', (e) => {
  if (e.altKey || e.ctrlKey || e.metaKey || e.isComposing) return;
  if (e.key === 'F1') {
    e.preventDefault();
    if (!e.repeat && !$('helpDialog').open && !$('overlay').firstChild) openHelp();
    return;
  }
  if ($('helpDialog').open) return;
  const el = e.target,
    k = e.key,
    id = el.id;
  if (k === 'Escape') {
    if ($('overlay').firstChild) dismiss();
    else if (mobileMenu) act('rail');
    return;
  }
  if (k === 'Enter' && ['newgenre', 'rename', 'project', 'nepochs'].includes(id))
    return act({ newgenre: 'confirmgenre', rename: 'rename', project: 'apply', nepochs: 'apply' }[id]);
  if ($('overlay').firstChild) {
    if (k === 'Tab') {
      const arr = Array.from($('overlay').querySelectorAll('button,input,select,summary')).filter(node => !node.disabled && node.getClientRects().length);
      if (!arr.length) return;
      e.preventDefault();
      arr[(arr.indexOf(el) + (e.shiftKey ? -1 : 1) + arr.length) % arr.length].focus();
    }
    return;
  }
  if (k === 'Enter' && id === 'analyzeLimit') return startAnalysis().catch(fail);
  if (/INPUT|SELECT|TEXTAREA|SUMMARY/.test(el.tagName)) return;
  if ((k === 'Enter' || k === ' ') && el.tagName === 'TR') {
    e.preventDefault();
    return act(el.dataset.act);
  }
  if ((k === 'Enter' || k === ' ') && el.tagName === 'BUTTON') return;
  if (id === 'plot' && ['ArrowLeft', 'ArrowRight'].includes(k)) {
    e.preventDefault();
    return changeEpoch(currentEpoch + (k === 'ArrowLeft' ? -1 : 1));
  }
  if (!chosen() || !playerPages.includes(page)) return;
  if (k === 'ArrowLeft' || k === 'ArrowRight') {
    e.preventDefault();
    return act(k === 'ArrowLeft' ? (id === 'wave' ? 'back' : 'prev') : id === 'wave' ? 'ahead' : 'next');
  }
  if (k === ' ' && !e.repeat) {
    e.preventDefault();
    return play();
  }
  if (page === 'annotate' && !mobileMenu) {
    if (k === 'Enter' && !e.repeat) {
      e.preventDefault();
      return act('continue');
    }
    if (/^[1-9]$/.test(k) && Number(k) <= kinds.length) {
      const n = Number(k) - 1;
      tab = 0;
      right = true;
      return act(`decide:${n}:` + { yes: 'no', no: 'unknown', unknown: 'yes' }[chosen().marks[n]]);
    }
  }
});
let resizeTimer,
  previousWidth = innerWidth;
window.addEventListener('resize', () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => {
    if (innerWidth === previousWidth && innerWidth <= 880) return;
    previousWidth = innerWidth;
    if (loaded) {
      render();
      // An in-flight selection will adapt its own page size, retaining the requested track.
      if (page === 'annotate' && pageSize !== numRows() && pickingPage !== listRequest)
        reloadList({ anchor: index }).catch(fail);
    }
  }, 100);
});

boot().catch(fail);
