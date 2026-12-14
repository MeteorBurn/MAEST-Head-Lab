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
async function api(path, opts = {}) {
  const r = await fetch('/api/' + path, opts);
  if (!r.ok) {
    const problem = await r.json().catch(() => ({}));
    const reason = typeof problem.detail === 'string' ? problem.detail : `Ошибка запроса (${r.status})`;
    throw Object.assign(new Error(reason), { code: r.status });
  }
  if (path === 'state') revision = r.headers.get('etag');
  return r.json();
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
  bar.innerHTML = `<span>${esc(error.message || error)}</span><div class="row">${blocked ? btn('backup', 'Скачать разметку', '', 'sm') : ''}${!loaded || blocked ? btn('reload', 'Обновить', '', 'sm') : dirty ? btn('retry', 'Повторить', '', 'sm') : ''}${sq('hideerror', 'X', 'Закрыть')}</div>`;
}
function setPhase(label) {
  phase = label;
  if ($('phase')) $('phase').textContent = phase;
}
function snapshot() {
  const map = (fn) => Object.fromEntries(items.map((t) => [t.key, fn(t)]));
  return {
    title: headTitle,
    genres: kinds,
    device: modelDevice.toLowerCase(),
    epochs: epochCount,
    annotations: map((t) => Object.fromEntries(kinds.map((k, i) => [k, t.marks[i]]))),
    names: map((t) => t.name),
    groups: map((t) => t.group),
    notes: map((t) => t.note),
  };
}
function downloadJSON(value, name) {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([JSON.stringify(value, null, 2)], { type: 'application/json' }));
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}
function flush() {
  clearTimeout(saveTimer);
  if (blocked) return Promise.reject(new Error('Есть конфликт изменений. Скачайте копию перед обновлением.'));
  if (saveTask) return saveTask.then(() => (dirty ? flush() : undefined));
  if (!dirty) return Promise.resolve();
  const body = JSON.stringify(snapshot());
  dirty = false;
  saveTask = api('state', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json', 'If-Match': revision },
    body,
  })
    .then(() => {
      if (!dirty) setPhase('Сохранено');
    })
    .catch((err) => {
      dirty = true;
      blocked = err.code === 409;
      setPhase('Не сохранено');
      throw err;
    })
    .finally(() => (saveTask = null));
  return saveTask;
}
function changed(delay = 70) {
  dirty = true;
  setPhase('Сохраняю…');
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => flush().catch(fail), delay);
}
function trackObject(key, name, info = {}, doc = {}) {
  const stem = name.replace(/\.[a-zA-Z0-9]{1,6}$/, '');
  const parts = stem.split(/\s+[-–—]\s+/);
  const artist = parts.length > 1 ? parts.shift() : '';
  const title = parts.join(' — ');
  return {
    key,
    name,
    artist,
    title,
    id: items.length,
    group: doc.groups?.[key] ?? artist,
    note: doc.notes?.[key] || '',
    marks: kinds.map((k) => {
      const v = doc.annotations?.[key]?.[k];
      return ['yes', 'no'].includes(v) ? v : 'unknown';
    }),
    pos: 0,
    duration: info.duration || 0,
    missing: !!info.missing,
    peaks: info.peaks,
    ext: info.format || '—',
    sr: info.rate ? `${info.rate / 1000} кГц` : '',
    depth: info.subtype?.startsWith('PCM_') ? info.subtype.slice(4) + ' бит' : info.subtype || '',
  };
}
async function refreshGroups() {
  await flush();
  const revisionAtRequest = revision;
  const counts = await api('groups');
  if (page !== 'genres' || revision !== revisionAtRequest) return;
  positiveGroups = counts;
  if ($('yesGroups')) $('yesGroups').textContent = counts[kinds[gsel]];
}
async function boot() {
  const [doc, status, info] = await Promise.all([api('state'), api('status'), api('catalog')]);
  kinds.push(...doc.genres);
  headTitle = doc.title || 'Мой проект';
  modelDevice = doc.device?.toUpperCase() || 'CPU';
  epochCount = doc.epochs || 30;
  Object.entries(doc.names || {}).forEach(([k, n]) => items.push(trackObject(k, n, info[k], doc)));
  ({ model, runs, job } = status);
  loaded = true;
  setPhase('Локально');
  render(true);
  if (job.status === 'running') schedule();
}
async function syncStatus(id) {
  const seq = ++statusCounter;
  await flush();
  const [status, check] = await Promise.all([api('status'), page === 'train' ? api('ready') : null]);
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
        if (job.status === 'done') notice('Голова обучена. Отчёт доступен в разделе «Обучение».');
        if (job.status === 'error') fail(new Error(job.message));
      }
    } catch (e) {
      fail(e);
    }
  }, 1100);
}
async function addFiles(files) {
  if (!loaded || blocked || importing || !files.length) return;
  importing = true;
  pause();
  render();
  let added = 0,
    seen = 0,
    first,
    errors = [];
  try {
    for (const [i, f] of files.entries()) {
      setPhase(`Импорт ${i + 1}/${files.length}`);
      try {
        const { id, info } = await api('audio', { method: 'PUT', body: f });
        const prior = items.find((t) => t.key === id);
        if (prior) {
          if (prior.missing) {
            const t = trackObject(id, prior.name, info, snapshot());
            t.id = prior.id;
            items[prior.id] = t;
            currentKey = '';
            first ??= t.id;
          }
          seen++;
          continue;
        }
        const track = trackObject(id, f.name, info);
        first ??= track.id;
        delete track.peaks;
        items.push(track);
        added++;
        dirty = true;
      } catch (err) {
        errors.push(f.name + ' · ' + err.message);
      }
      if ((i + 1) % 10 === 0) await flush();
    }
    await flush();
  } finally {
    importing = false;
    if (!dirty) setPhase('Локально');
    render();
  }
  if (first != null) {
    index = first;
    go('annotate');
  }
  notice(`Добавлено ${added} · повторов ${seen} · ошибок ${errors.length}`);
  if (errors.length) fail(new Error(errors.slice(0, 3).join(' / ')));
}
function pause() {
  audio.pause();
  playing = false;
}
function updatePlay() {
  const node = document.querySelector('[data-act="play"]');
  if (node) node.innerHTML = ico(playing ? 'Pause' : 'Play', 17, 'fill');
}
function syncAudio() {
  const t = chosen();
  if (!t || !['annotate', 'analyze'].includes(page) || t.missing) {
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
  if (!t.peaks && !t.loading) {
    t.loading = true;
    api(`audio/${t.key}/info`)
      .then((info) => {
        t.peaks = info.peaks;
        if (t === chosen() && $('loadingWave')) {
          $('loadingWave').outerHTML = waveform(t);
          refreshTime();
        }
      })
      .catch((err) => {
        if (t === chosen()) fail(err);
      })
      .finally(() => (t.loading = false));
  }
}
function seek(sec) {
  const t = chosen();
  if (!t || !t.duration) return;
  t.pos = Math.max(0, Math.min(t.duration, sec));
  audio.currentTime = t.pos;
  refreshTime();
}
async function play() {
  if (!chosen() || chosen().missing) return;
  if (!audio.paused) {
    pause();
    return;
  }
  try {
    await audio.play();
  } catch (e) {
    if (e.name !== 'AbortError') notice('Не удалось запустить плеер. Проверьте доступность файла.');
  }
}
audio.addEventListener('timeupdate', () => {
  if (currentKey === chosen()?.key) {
    chosen().pos = audio.currentTime;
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
  fail(new Error('Аудио не воспроизводится. Проверьте доступность файла и повторите импорт.'));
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
    notice('Введите уникальное название жанра');
    el.focus();
    return;
  }
  if (fresh) {
    kinds.push(value);
    gsel = kinds.length - 1;
    items.forEach((t) => t.marks.push('unknown'));
    showMark = 2;
  } else kinds[gsel] = value;
  changed(0);
  dismiss();
  go('genres');
}
function settings() {
  popup(
    'Настройки проекта',
    `<div class="simple-row">Название проекта<label class="inputbox"><input id="project" maxlength="70" value="${esc(headTitle)}" aria-label="Название проекта"></label>
 Устройство для MAEST<label class="inputbox"><select id="device" aria-label="Устройство"><option>CPU</option><option ${modelDevice === 'CUDA' ? 'selected' : ''}>CUDA</option></select></label>
 Число эпох<label class="inputbox"><input id="nepochs" type="number" min="1" max="200" value="${epochCount}" aria-label="Число эпох"></label></div>` +
      tip('Переносимая сборка работает на CPU. Для CUDA нужна отдельная установка PyTorch из исходного проекта.') +
      `<p>Данные проекта</p><div class="path">${esc(model.data)}</div>`,
    'apply',
    'Сохранить',
  );
}
async function infer() {
  if (analyzing || !chosen() || tooShort(chosen())) return;
  await flush();
  const key = chosen().key,
    runId = inferenceRun()?.id || '',
    device = modelDevice.toLowerCase();
  analyzing = true;
  result = null;
  render();
  try {
    const data = await jsonPost('infer', { track: key, run: runId, device });
    if (page === 'analyze' && chosen()?.key === key && (inferenceRun()?.id || '') === runId) result = data;
  } finally {
    analyzing = false;
    render();
  }
}
async function prepareTrain() {
  await syncStatus();
  if (page !== 'train') return;
  if (!readiness?.ready || !installed()) return notice(readiness?.message || modelText());
  popup(
    'Запустить обучение?',
    `<p>В запуск войдут размеченные треки (${readiness.total}) и все жанры проекта (${kinds.length}). Базовые веса MAEST останутся без изменений.</p>` +
      distribution(readiness.counts) +
      kv('Устройство MAEST', esc(modelDevice)) +
      kv('Эпохи', epochCount) +
      '<p>Оставьте программу открытой до завершения обучения. Вы можете продолжать разметку.</p>',
    'confirmtrain',
    'Запустить обучение',
  );
}
async function startTraining() {
  dismiss();
  await flush();
  job = await jsonPost('train', { epochs: epochCount, device: modelDevice.toLowerCase() });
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
      break;
    case 'sample':
      showMark = v;
      break;
    case 'group':
      gsel = v;
      tab = 0;
      right = true;
      showMark = 0;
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
    case 'show':
      index = v;
      return go('annotate');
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
    case 'loop':
      loop = !loop;
      break;
    case 'mute':
      if (volume) {
        beforeVol = volume;
        volume = 0;
      } else volume = beforeVol;
      break;
    case 'continue':
      return flush()
        .then(() => {
          advance(1);
          notice('Разметка сохранена');
        })
        .catch(fail);
    case 'decide':
      if (!chosen()) return;
      chosen().marks[v] = answer;
      changed();
      break;
    case 'filter':
      filter = v;
      step = 0;
      if (filtered().length && !filtered().includes(chosen())) return selectTrack(filtered()[0].id);
      break;
    case 'firstpage':
      step = Math.max(0, step - 1);
      break;
    case 'morepage':
      step++;
      break;
    case 'addgenre':
      return popup(
        'Добавить жанр',
        '<p>Появится ещё один выход в общей голове. Для треков без разметки по этому жанру останется «?».</p><label class="inputbox"><input id="newgenre" maxlength="80" placeholder="Название жанра" aria-label="Название жанра"></label>',
        'confirmgenre',
        'Добавить в проект',
      );
    case 'confirmgenre':
      return saveGenre(true);
    case 'rename':
      return saveGenre(false);

    case 'unmarked': {
      if (!items.length) return go('annotate');
      const track = items.find((t) => t.marks[gsel] === 'unknown');
      if (!track) return notice('По этому жанру все треки размечены');
      index = track.id;
      go('annotate');
      return;
    }
    case 'attach':
      return $('headUpload').click();
    case 'backup':
      return downloadJSON(snapshot(), 'MAEST-annotations.json');
    case 'cancel':
      dismiss();
      return;
    case 'model':
      return popup(
        'MAEST Discogs-519',
        `<p>${esc(modelText())}</p>${baseInfo()}<p>Путь к весам</p><div class="path">${esc(model.file)}</div><p>Ожидаемый SHA-256</p><div class="path">${esc(model.expected)}</div>`,
        'cancel',
        'Закрыть',
      );
    case 'settings':
      return settings();
    case 'apply': {
      const n = Number($('nepochs').value);
      if (!Number.isInteger(n) || n < 1 || n > 200) return notice('Укажите целое число эпох от 1 до 200');
      headTitle = $('project').value.trim() || headTitle;
      modelDevice = $('device').value;
      epochCount = n;
      dismiss();
      changed(0);
      break;
    }
    case 'help':
      return openHelp();
    case 'closeHelp':
      return $('helpDialog').close();
    case 'shortcuts':
      return popup(
        'Горячие клавиши',
        kv('Справка', '<kbd>F1</kbd>') +
          kv('Плеер', '<kbd>Пробел</kbd>') +
          kv('Предыдущий и следующий трек', '<kbd>←</kbd> <kbd>→</kbd>') +
          kv('Сменить ответ по жанру', '<kbd>1–9</kbd>') +
          kv('Сохранить и дальше', '<kbd>Enter</kbd>') +
          kv('Закрыть окно', '<kbd>Esc</kbd>') +
          '<p>Цифры переключают ответы по кругу «?» → «Да» → «Нет» → «?».</p>',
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
  if (b?.dataset.act === 'import') {
    if (!loaded || blocked || importing) return;
    // After cancellation, Space and Enter must not reopen the picker.
    b.blur();
    return $('files').click();
  }
  // Mouse clicks leave Space and Enter to the player and annotation shortcuts.
  if (e.detail && b && (b.dataset.act === 'help' || b.closest('#root.annotate, #root.analyze'))) b.blur();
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
  if (el.id === 'vol') {
    volume = Number(el.value);
    audio.volume = volume / 100;
    el.style.setProperty('--vol', volume + '%');
  }
  if (el.id === 'search') {
    query = el.value;
    step = 0;
    $('rows').innerHTML = dataRows();
  }
  if (el.id === 'group') {
    chosen().group = el.value;
    changed(250);
  }
  if (el.id === 'memo') {
    chosen().note = el.value;
    changed(250);
  }
});
document.addEventListener('change', (e) => {
  const el = e.target;
  if (el.id === 'headUpload' && el.files?.length) {
    const file = el.files[0];
    el.value = '';
    api('heads', { method: 'POST', body: file })
      .then(async (data) => {
        result = null;
        await syncStatus(data.id);
        notice('Голова подключена. Разметка проекта сохранена.');
      })
      .catch(fail);
  }
  if (el.id === 'audioPick') selectTrack(Number(el.value));
  if (el.id === 'runPick') {
    if (el.value) return syncStatus(el.value).catch(fail);
    ++statusCounter;
    baseOnly = true;
    result = null;
    render();
  }
  if (el.id === 'files') {
    const files = Array.from(el.files);
    el.value = '';
    addFiles(files).catch(fail);
  }
});
document.addEventListener('dragover', (e) => {
  e.preventDefault();
  if (e.dataTransfer) e.dataTransfer.dropEffect = 'none';
});
document.addEventListener('drop', (e) => e.preventDefault());
window.addEventListener('beforeunload', (e) => {
  if (dirty || saveTask || importing) {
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
      const arr = Array.from($('overlay').querySelectorAll('button,input,select'));
      e.preventDefault();
      arr[(arr.indexOf(el) + (e.shiftKey ? -1 : 1) + arr.length) % arr.length].focus();
    }
    return;
  }
  if (/INPUT|SELECT|TEXTAREA/.test(el.tagName)) return;
  if ((k === 'Enter' || k === ' ') && el.tagName === 'TR') {
    e.preventDefault();
    return act(el.dataset.act);
  }
  if ((k === 'Enter' || k === ' ') && el.tagName === 'BUTTON') return;
  if (id === 'plot' && ['ArrowLeft', 'ArrowRight'].includes(k)) {
    e.preventDefault();
    return changeEpoch(currentEpoch + (k === 'ArrowLeft' ? -1 : 1));
  }
  if (!chosen() || !['annotate', 'analyze'].includes(page)) return;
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
    if (loaded) render();
  }, 100);
});

boot().catch(fail);
