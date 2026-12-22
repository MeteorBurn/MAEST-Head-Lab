'use strict';
// Only a page, the current track and pending local edits live in the window.
let stats = { counts: [0, 0, 0, 0], genres: [], genre_ids: [], seconds: 0 };
let items = [], selected = null, matches = 0, pageSize = 1, examples = [], exampleStep = 0;
let genreDetails, listRequest = 0, searchTimer;
let manualSelection = 0, pickingPage = null;
const positions = new Map();
const edits = new Map();
let additions = [], importToken = null;

let chosenLanguage = lang;
function projectSettings() {
  return { title: headTitle, genres: [...kinds], device: modelDevice.toLowerCase(), epochs: epochCount, language: chosenLanguage };
}

function editTrack(track, fields) {
  const prev = edits.get(track.key);
  if (fields.marks) fields.marks = { ...prev?.marks, ...fields.marks };
  edits.set(track.key, { ...prev, ...fields });
  changed(fields.marks ? 70 : 250);
}

function decide(track, genre, answer) {
  if (!track || !kinds[genre] || track.marks[genre] === answer) return;
  const counts = stats.genres[genre], old = track.marks[genre];
  stats.counts[what(track)]--;
  if (old !== 'unknown') counts[old === 'yes' ? 0 : 1]--;
  if (answer !== 'unknown') counts[answer === 'yes' ? 0 : 1]++;
  track.marks[genre] = answer;
  stats.counts[what(track)]++;
  editTrack(track, { marks: { [genre]: answer } });
  if (page === 'hunt' && hunt && Number.isFinite(track.score)) {
    // Keep the confirmed share current without reloading the list under the pointer.
    const row = hunt.checked[track.score >= hunt.threshold ? 1 : 0];
    if (old !== 'unknown') row[old === 'yes' ? 0 : 1]--;
    if (answer !== 'unknown') row[answer === 'yes' ? 0 : 1]++;
    if (track.score >= hunt.threshold) hunt.matching += (answer === 'unknown') - (old === 'unknown');
  }
  if (filter || query) reloadList().catch(fail);
}

function flush() {
  clearTimeout(saveTimer);
  if (blocked) return Promise.reject(new Error(tr('Есть конфликт изменений. Скачайте копию перед обновлением.')));
  if (saveTask) return saveTask.then(() => dirty ? flush() : undefined);
  if (!dirty) return Promise.resolve();
  const sent = new Map(edits), batch = additions;
  const body = JSON.stringify({ ...projectSettings(), edits: Object.fromEntries(sent), additions: batch, batch: importToken });
  dirty = false;
  saveTask = api('state', {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json', 'If-Match': revision },
    body,
  }).then((result) => {
    for (const [key, edit] of sent) if (edits.get(key) === edit) edits.delete(key);
    additions = [];
    importToken = null;
    if (!dirty) {
      stats = result;
      setPhase(tr('Сохранено'));
    } else {
      stats.genre_ids.splice(0, result.genre_ids.length, ...result.genre_ids);
      stats.counts[0] += result.added;
      stats.counts[1] += result.added;
      stats.seconds = result.seconds;
    }
    return result;
  }).catch((err) => {
    dirty = true;
    blocked = err.code === 409;
    setPhase(tr('Не сохранено'));
    throw err;
  }).finally(() => (saveTask = null));
  return saveTask;
}

async function backup() {
  // Snapshot the edits before any await. A failed write must never block export.
  const base = revision, settings = projectSettings();
  const ids = [...stats.genre_ids];
  const pending = Object.fromEntries([...edits].map(([key, edit]) => [key, {
    ...edit, marks: Object.fromEntries(Object.entries(edit.marks || {}).map(([i, value]) => [ids[i], value])),
  }]));
  const local = { base, ...settings, genre_ids: ids, edits: pending, additions };
  const name = 'MAEST-annotations.json';
  let saved;
  try {
    saved = await api('state?backup=true');
  } catch {
    downloadJSON({ partial: true, local_changes: local }, 'MAEST-changes.json');
    fail(new Error(tr('База недоступна. В копии только локальные правки. Сохраните её отдельно от полной копии.')));
    return;
  }
  const doc = saved.document;
  if (saved.revision !== base) {
    // Never assign a remote vote to a different local genre occupying the same slot.
    downloadJSON({ ...doc, genre_ids: saved.genre_ids, local_changes: local }, name);
    notice(tr('В копии версии разделены. Ваши правки находятся в local_changes.'));
    return;
  }
  const previous = new Map(saved.genre_ids.map((id, i) => [id, doc.genres[i]]));
  Object.assign(doc, settings);
  doc.names ??= {};
  doc.groups ??= {};
  doc.notes ??= {};
  for (const t of local.additions) {
    doc.names[t.key] ??= t.name;
    doc.groups[t.key] ??= t.group;
  }
  for (const key of Object.keys(doc.names)) {
    const edit = pending[key];
    doc.groups[key] = edit?.group ?? doc.groups[key] ?? '';
    doc.notes[key] = edit?.note ?? doc.notes[key] ?? '';
    const old = doc.annotations[key] || {};
    doc.annotations[key] = Object.fromEntries(settings.genres.map((genre, i) => {
      const id = ids[i];
      return [genre, edit?.marks[id] ?? (previous.has(id) ? old[previous.get(id)] : null) ?? 'unknown'];
    }));
  }
  downloadJSON(doc, name);
}

function unpack(row) {
  const t = trackObject(row.key, row.name, row.info);
  if (!t.missing) t.pos = Math.min(t.duration, positions.get(row.key) || 0);
  return { ...t, id: row.id, group: row.group ?? t.artist, note: row.note, marks: row.marks, score: row.score };
}

function fetchPage(params) {
  return api('tracks?' + new URLSearchParams(params));
}

function displayPage(data) {
  matches = data.total;
  step = data.page ?? 0;
  items = data.rows.map((row) => {
    if (selected?.key !== row.key) return unpack(row);
    selected.score = row.score;
    if (selected.missing !== !!row.info.missing) {
      currentKey = '';
      selected = unpack(row);
    }
    return selected;
  });
}

async function boot() {
  pageSize = numRows();
  const [data, status] = await Promise.all([fetchPage({ size: pageSize }), api('status')]);
  const doc = data.project;
  revision = data.revision;
  stats = data.stats;
  kinds.push(...doc.genres);
  headTitle = doc.title || tr('Мой проект');
  modelDevice = doc.device?.toUpperCase() || 'CPU';
  epochCount = doc.epochs || 30;
  displayPage(data);
  selected = items[0] || null;
  ({ model, runs, job, library } = status);
  loaded = true;
  setPhase(tr('Локально'));
  render(true);
  if (job.status === 'running') schedule();
  if (library.status === 'running') syncLibrary().catch(fail);
}

async function reloadList(options = {}) {
  const seq = ++listRequest;
  if (options.pick) pickingPage = seq;
  try {
    await loadPage(seq, options);
  } finally {
    if (pickingPage === seq) pickingPage = null;
  }
}

async function loadPage(seq, { anchor, move = 0, pick = false, reset = false }) {
  const selection = manualSelection;
  clearTimeout(searchTimer);
  if (![...playerPages, 'genres'].includes(page)) return;
  if (page === 'hunt' && (!run || !kinds.length)) return render(reset);
  await flush();
  if (seq !== listRequest) return;
  const requested = revision;
  const size = page === 'annotate' ? numRows() : 25;
  const params = { size, page: step };
  if (anchor != null) Object.assign(params, { anchor, move });
  let details = null, positives = null;
  if (page === 'genres') {
    if (!kinds.length) return;
    Object.assign(params, { genre: gsel, answer: ['yes', 'no', 'unknown'][showMark] });
    details = api('genres/' + gsel);
    if (tab === 1) positives = fetchPage({ size, page: exampleStep, genre: gsel });
  } else {
    Object.assign(params, { kind: filter, query });
  }
  const list = page === 'hunt' ? fetchHunt(size) : fetchPage(params);
  const [data, info, extra] = await Promise.all([list, details, positives]);
  if (seq !== listRequest) return;
  if (selection !== manualSelection) pick = false;
  // A local save can finish while a slow disk is returning the previous page.
  if (requested !== revision || dirty || saveTask || (page === 'annotate' && size !== numRows()))
    return reloadList({ anchor, move, pick, reset });
  if (data.revision !== revision) {
    blocked = true;
    throw new Error(tr('Проект изменён в другом окне. Обновите страницу.'));
  }
  pageSize = size;
  displayPage(data);
  if (page === 'hunt') {
    hunt = data;
    huntOffset = data.offset;
  }
  genreDetails = info;
  examples = extra?.rows.map(unpack) || [];
  exampleStep = extra?.page || 0;
  if ((pick || !selected) && items.length && page !== 'genres') {
    const t = items[data.target ?? 0];
    if (selected !== t) {
      pause();
      result = null;
      selected = t;
      index = t.id;
      tab = 0;
    }
  } else if (move && !items.length) notice(tr('В текущем списке нет треков'));
  render(reset);
}

function search(value) {
  query = value;
  step = 0;
  ++listRequest;
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => reloadList().catch(fail), 120);
}

async function findUnmarked() {
  if (!state()[0]) return go('annotate');
  const seq = ++listRequest;
  await flush();
  const data = await fetchPage({ size: 1, genre: gsel, answer: 'unknown' });
  if (seq !== listRequest) return;
  if (data.revision !== revision) throw new Error(tr('Проект изменился. Обновите страницу.'));
  if (!data.rows.length) return notice(tr('По этому жанру все треки размечены'));
  go('annotate', unpack(data.rows[0]));
}
