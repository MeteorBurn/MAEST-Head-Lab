'use strict';
const installed = () => model?.ml && model?.checkpoint;
function modelText() {
  if (!model?.ml) return tr('Установите зависимости для MAEST из README.md.');
  if (!model.checkpoint)
    return tr('Для распознавания и обучения запустите GET-MODEL.cmd. Импорт и разметка уже доступны.');
  return tr('Веса найдены. Контрольная сумма проверяется перед загрузкой.');
}
function welcome(type) {
  const genre = type === 'genres';
  return `<section class="panel start">
    <div class="welcome-icon middle">${ico(genre ? 'Tags' : 'AudioLines', 32)}</div>
    <h2>${genre ? tr('Добавьте первый жанр') : tr('Добавьте треки для разметки')}</h2>
    <p>${genre ? tr('Начните с жанра, который хорошо знаете.') : tr('Треки останутся в своих папках. Программа сохранит только ссылки и разметку.')}</p>
    ${genre ? btn('addgenre', tr('Создать жанр'), 'Plus', 'light') : btn('import', importing ? tr('Импорт…') : tr('Выбрать файлы'), 'FileAudio', 'light')}
    <div class="sub s13">${genre ? tr('Например, Microhouse или Dub Techno') : 'WAV · FLAC · AIFF · MP3 · OGG · M4A'}</div>
  </section>`;
}
function intro() {
  const steps = [
    ['import', tr('Добавьте треки'), state()[0]],
    ['addgenre', tr('Задайте жанры'), kinds.length],
    ['annotate', tr('Разметьте примеры'), state()[3]],
  ];
  return inspector(
    tr('Начало работы'),
    [],
    `<div class="guide">${steps.map(([code, label, n], i) =>
      `<button class="navbtn" data-act="${code}" ${code === 'annotate' && (!state()[0] || !kinds.length) ? 'disabled' : ''}>${n ? ico('CircleCheck', 21, 'cyan') : `<b>${i + 1}</b>`}<span>${label}</span><i>${n || ico('ChevronRight', 16)}</i></button>`,
    ).join('')}</div>
    <p class="intro-tip">${tr`Послушайте трек и выберите «Да» или «Нет» для каждого жанра. Если сомневаетесь, оставьте «?».`}</p>`,
    btn(kinds.length ? 'import' : 'addgenre', kinds.length ? tr('Добавить треки') : tr('Добавить жанр'), 'Plus', state()[0] ? 'light full' : 'full'),
  );
}
function runSwitch() {
  if (!runs.length) return '';
  const inference = page === 'analyze';
  const selected = inference ? inferenceRun() : run;
  const base = inference ? `<option value="" ${!selected ? 'selected' : ''}>${tr`Только MAEST · 519 классов`}</option>` : '';
  const options = runs.map((r) => {
    const date = r.created ? new Date(r.created).toLocaleString(lang === 'ru' ? 'ru-RU' : 'en-GB') : 'v0.6';
    return `<option value="${esc(r.id)}" ${selected?.id === r.id ? 'selected' : ''}>${inference ? `${tr`Голова ·`} ` : ''}${esc(date)} · ${esc(r.id.slice(0, 8))}</option>`;
  });
  return `<label class="inputbox runpick"><select aria-label="${inference ? tr('Модель распознавания') : tr('Сохранённая голова')}" id="runPick">${base}${options.join('')}</select></label>`;
}
const warning = (entry = run) =>
  entry?.stale
    ? `<div class="alert-note">${tip(tr('Эта голова собрана по предыдущей версии данных. В отчёте сохранены её исходные жанры.'))}</div>`
    : '';
const measure = (v, d = 3) => (Number.isFinite(v) ? decimal(v, d) : '—');
const average = (values) => {
  const ok = values.filter(Number.isFinite);
  return ok.length ? ok.reduce((a, b) => a + b, 0) / ok.length : null;
};
function lossChart() {
  const h = run.history;
  if (!h?.length) return `<div class="panel">${tip(tr('Для этой версии головы нет истории по эпохам.'))}</div>`;
  const n = h.length,
    i = Math.max(0, Math.min(n - 1, currentEpoch - 1));
  const maximum = Math.max(0.1, Math.ceil(Math.max(...h.map((v) => Math.max(v.train, v.validation))) * 10) / 10);
  const x = (j) => (n === 1 ? 0.5 : j / (n - 1)),
    y = (v) => 1 - v / maximum;
  const line = (k) => h.map((v, j) => `${j ? 'L' : 'M'}${x(j) * 1000} ${y(v[k]) * 200}`).join(' ');
  return `<div class="panel learning">${panelTitle(tr('Динамика ошибки'), `${tr`Эпоха`} <span class="white">${i + 1}</span> ${tr`· ${measure(h[i].train)} на обучении ·`} <span class="cyan">${measure(h[i].validation)}</span> ${tr`на проверке`}`, legend(key(tr('Обучение'), 'silver') + key(tr('Проверка'), 'teal')))}
    <div class="plot" tabindex="0" role="slider" id="plot" aria-valuemin="1" aria-valuemax="${n}" aria-valuenow="${i + 1}" aria-label="${tr`Эпоха`}">
    ${[0, 1, 2, 3, 4].map((v) => `<span class="hline" style="top:${v * 25}%"><span>${measure(maximum * (1 - v / 4), 2)}</span></span>`).join('')}
    <svg class="loss" viewBox="0 0 1000 200" preserveAspectRatio="none" aria-hidden="true">
    <defs><linearGradient id="shade" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#eeeeee" stop-opacity=".5"/><stop offset="1" stop-color="#cdd9dc" stop-opacity=".02"/></linearGradient></defs>
    ${n > 1 ? `<path d="${line('train')}V200H0Z" fill="url(#shade)"/>` : ''}
    <path d="${line('train')}" fill="none" stroke="#ddd" stroke-width="1.7" vector-effect="non-scaling-stroke"/>
    <path d="${line('validation')}" fill="none" stroke="#75dbe4" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>
    <span class="vline" style="left:${pctExact(x(i))}"></span>
    ${['train', 'validation'].map((k) => `<i class="dot ${k === 'train' ? 'white' : 'cyan'}" style="top:${pctExact(y(h[i][k]))};left:${pctExact(x(i))}"></i>`).join('')}
    ${[...new Set(Array.from({ length: 6 }, (_, j) => Math.round(((n - 1) * j) / 5)))].map((j) => `<span class="axislabel" style="left:${pctExact(x(j))}">${j + 1}</span>`).join('')}</div></div>`;
}
function changeEpoch(n) {
  if (!run?.history?.length) return;
  currentEpoch = Math.min(Math.max(1, n), run.history.length);
  const focused = document.activeElement === $('plot');
  $('chart').innerHTML = lossChart();
  if (focused) $('plot').focus({ preventScroll: true });
}
function training() {
  const progress =
    job.status === 'running' || job.status === 'error'
      ? `<div class="panel pad-panel"><h2>${job.status === 'running' ? tr('Обучение идёт') : tr('Запуск остановлен')}</h2><p class="sub" id="jobtext">${esc(job.message)}</p></div>`
      : '';
  if (run?.imported)
    return (
      progress +
      `<div class="panel">${panelTitle(tr('Подключённая голова'), tr('В архиве есть веса и описание жанров. История обучения хранится на компьютере, где создавалась голова.'))}${btn('analyze', tr('Проверить на треке'), 'ScanSearch')}</div>`
    );
  if (!run) {
    return `${progress}<div class="panel checkup">${panelTitle(tr('Готовность к обучению'))}
   ${[
     [tr('Собственные жанры'), kinds.length, `${kinds.length}`],
     [tr('Треки с метками'), state()[2] + state()[3], String(state()[2] + state()[3])],
     [tr('Ответы «Да» и «Нет»'), readiness?.ready, readiness?.ready ? tr('Хватает') : tr('Проверить')],
     [tr('Веса MAEST-519'), installed(), installed() ? tr('Файл найден') : tr('Не подключены')],
   ]
     .map(
       ([s, b, v]) =>
         `<div class="spread checkline"><span class="row">${ico(b ? 'CircleCheck' : 'CircleDashed', 18, b ? 'cyan' : 'dim')}<span>${s}</span></span><span class="sub">${v}</span></div>`,
     )
     .join('')}
   <div class="note">${tip(esc(readiness?.message || tr('После завершения здесь появятся график ошибки и результаты на тестовой выборке.')))}</div>
   ${!installed() ? `<div class="note">${tip(esc(modelText()))}</div>` : ''}
   </div><details class="panel more"><summary>${tr`Как проходит обучение`}</summary><p class="sub alt">${tr`Для каждого жанра программа учится по ответам «Да» и «Нет». Метки «?» пропускаются. Сначала около 30% меток откладывается, чтобы оценить качество. Затем итоговая голова обучается на всех метках. Исходные 519 классов MAEST сохраняются.`}</p></details>`;
  }
  const labels = run.labels,
    reference = !!(chartMode && run.baseline),
    metrics = reference ? run.baseline : run.evaluation;
  const records = labels.map((g) => metrics?.[g] || {});
  return `${progress}${warning()}<div class="stats">
 ${metric(tr('Эпохи'), run.epochs || '—', 'Layers3', '')}
 ${metric('mAP', measure(average(records.map((r) => r.ap))), 'ChartColumn', tr('Тестовая выборка'))}
 ${metric(tr('Макро-F1'), measure(average(records.map((r) => r.f1))), 'Activity', tr('Тестовая выборка'))}
 ${metric(tr('Свои жанры'), labels.length, 'Tags', tr('Одна голова'))}</div>
 <div id="chart">${lossChart()}</div>
 <div class="spread sample-heading"><h2>${tr`Качество по жанрам`}</h2>${run.baseline ? seg('score', [tr('Голова'), tr('Базовый метод')], chartMode) : ''}</div>
 <div class="gridlist results"><table class="tbl metric-table"><thead><tr><th>${tr`Жанр`}</th><th class="kpi">AP</th><th class="kpi">F1</th><th class="kpi">${tr`Порог`}</th><th class="bar-cell">${tr`F1 по жанрам`}</th></tr></thead><tbody>
 ${labels.map((g, i) => `<tr tabindex="0" data-act="focus:${i}" class="${i === focusMetric ? 'current' : ''}"><td title="${esc(g)}">${esc(g)}</td><td class="kpi">${measure(records[i].ap)}</td><td class="kpi">${measure(records[i].f1)}</td><td class="kpi">${measure(reference ? records[i].threshold : run.thresholds[i], 2)}</td><td class="bar-cell">${meter(records[i].f1 || 0)}</td></tr>`).join('')}</tbody></table></div>
 <div class="metric-note">${tip(reference ? tr('Базовый метод использует логистическую регрессию на среднем векторе трека. График выше относится к голове.') : tr('Пороги и метрики рассчитаны на отложенных треках. Итоговая голова обучена на всех метках. Проверьте её на слух в «Кандидатах».'))}</div>`;
}
function distribution(counts) {
  if (!counts) return '';
  const arr = ['train', 'validation', 'test'];
  return box(
    tr('Разделение треков'),
    `<div class="stack split">${arr.map((s, i) => `<i class="${['teal', 'silver', 'ash'][i]}" style="flex:${Number(counts[s])}"></i>`).join('')}</div>` +
      kv(tr('Обучение'), Number(counts.train)) +
      kv(tr('Проверка'), Number(counts.validation)) +
      kv(tr('Тест'), Number(counts.test)) +
      `<hr class="rule"><p class="sub">${tr`Так считается качество. Итоговая голова учится на всех метках.`}</p>`,
  );
}
function learnPanel() {
  const cfg = box(
    tr('Следующий запуск'),
    kv(tr('Устройство MAEST'), esc(modelDevice)) +
      kv(tr('Эпохи'), epochCount) +
      '<hr class="rule">' +
      btn('settings', tr('Настроить'), 'Settings', 'full sm'),
  );
  let content = runSwitch();
  if (run && readiness?.message) content += `<div class="alert-note">${tip(esc(readiness.message))}</div>`;
  if (run?.imported) {
    content += cfg + distribution(readiness?.counts);
  } else if (run && tab === 1) {
    const label = run.labels[focusMetric],
      score = run.evaluation?.[label],
      base = run.baseline?.[label];
    content += box(
      esc(label),
      kv(tr('AP головы'), measure(score?.ap)) +
        kv(tr('F1 головы'), measure(score?.f1)) +
        kv(tr('Порог головы'), measure(run.thresholds[focusMetric], 2)) +
        (base
          ? '<hr class="rule">' +
            kv(tr('AP базового метода'), measure(base.ap)) +
            kv(tr('F1 базового метода'), measure(base.f1))
          : ''),
    );
  } else if (run && tab === 2) content += downloads();
  else if (run)
    content +=
      box(
        tr('Сохранённый запуск'),
        kv(tr('Устройство MAEST'), esc(run.device?.toUpperCase() || '—')) +
          kv(tr('Эпохи'), run.epochs || '—') +
          kv(tr('Оптимизатор'), 'AdamW · ' + decimal(0.001)),
      ) +
      distribution(run.counts);
  else
    content +=
      cfg +
      distribution(readiness?.counts) +
      `<div class="muted-note">${tip(tr('Для каждого жанра нужны минимум три ответа «Да» и три «Нет».'))}</div>`;
  const blocked = !installed() || !readiness?.ready || job.status === 'running' || library.status === 'running' || analyzing;
  const launch = btn(
    'prepare',
    job.status === 'running' ? tr('Обучение идёт') : run ? tr('Новый запуск') : tr('Обучить голову'),
    'ChartSpline',
    'light full',
  ).replace('<button ', `<button ${blocked ? 'disabled' : ''} `);
  return inspector(
    run && !run.imported ? tr('Отчёт об обучении') : tr('Параметры'),
    run && !run.imported ? [tr('Параметры'), tr('Метрики'), tr('Файлы')] : [],
    content,
    launch +
      `<div class="hint">${run ? `<button class="link" data-act="hunt">${tr`Искать кандидатов`}</button> · ` : ''}<button class="link" data-act="refresh">${tr`Проверить готовность`}</button></div>`,
  );
}
function analyze() {
  if (!chosen()) return welcome('tracks');
  const head = inferenceRun();
  let hint = head
    ? tr('Сравните результаты своей головы с базовыми классами MAEST.')
    : tr('Будут рассчитаны только 519 базовых оценок MAEST.');
  if (!installed()) hint = modelText();
  if (tooShort(chosen())) hint = tr('Для распознавания выберите трек длительностью от 0,5 секунды.');
  if (analyzing) hint = tr('Первый запуск на CPU может занять время.');
  const original = result?.original
    .slice()
    .sort((a, b) => b[1] - a[1])
    .slice(0, 10);
  return (
    warning(head) +
    (result
      ? `${result.custom.length
            ? `<section class="panel">${panelTitle(tr('Свои жанры'), tr('Подсвечены жанры, достигшие своего порога.'))}${scores(
                result.custom.map((a) => a.score),
                result.custom.map((a) => a.label),
                result.custom.map((a) => a.threshold),
              )}</section>`
            : ''}
 <section class="panel">${panelTitle(tr('Базовая модель'), tr`10 из ${result.original.length} классов · блоков в треке ${result.blocks}`)}${scores(
   original.map((a) => a[1]),
   original.map((a) => a[0].replace('---', ' / ')),
 )}</section>`
      : `<section class="panel">${panelTitle(analyzing ? tr('Анализирую трек…') : tr('Распознавание жанров'))}<p class="sub alt">${esc(hint)}</p></section>`)
  );
}
function comparePanel() {
  if (!chosen()) return intro();
  const custom = result?.custom || [];
  return inspector(
    tr('Распознавание'),
    [],
    runSwitch() +
      box(
        tr('Выбранный трек'),
        `<label class="inputbox"><input type="search" id="audioSearch" maxlength="1024" value="${esc(query)}" placeholder="${tr`Поиск треков`}" aria-label="${tr`Поиск трека для распознавания`}"></label>
        <label class="inputbox"><select aria-label="${tr`Трек`}" id="audioPick">${(items.includes(chosen()) ? items : [chosen(), ...items]).map((t) => `<option value="${t.id}" ${index === t.id ? 'selected' : ''}>${fullname(t)}</option>`).join('')}</select></label>${pager()}`,
      ) +
      (custom.length
        ? box(
            tr('Достигли порога'),
            custom
              .filter((a) => a.positive)
              .map((a) => kv(esc(a.label), genrePct(a.score)))
              .join('') || `<p class="sub">${tr`Нет подходящих жанров.`}</p>`,
          )
        : '') +
      (kinds.length
        ? box(
            tr('Ваши метки'),
            kinds.map((g, i) => kv(esc(g), { yes: tr('Да'), no: tr('Нет'), unknown: '?' }[chosen().marks[i]])).join(''),
          )
        : '') +
      (result ? btn('downloadScores', tr('Скачать все оценки'), 'Download', 'full') : ''),
    btn('infer', analyzing ? tr('Выполняется анализ…') : tr('Распознать жанры'), 'ScanSearch', 'light full').replace(
      '<button ',
      `<button ${!installed() || analyzing || chosen().missing || tooShort(chosen()) || job.status === 'running' || library.status === 'running' ? 'disabled' : ''} `,
    ) + `<div class="hint"><button class="link" data-act="refresh">${tr`Обновить состояние`}</button></div>`,
  );
}
const download = (name, text) =>
  `<a class="btn full${name === 'head.zip' && page === 'export' ? ' light' : ''}" href="/api/export/${run.id}/${name}" download>${ico('Download', 17)}<span>${esc(text)}</span></a>`;
function downloads() {
  return (
    box(tr('Подключаемая голова'), download('head.zip', tr('Скачать оба файла в ZIP'))) +
    (run.imported
      ? ''
      : box(
          tr('Отчёты'),
          download('evaluation.json', tr('Метрики головы')) +
            (run.baseline ? download('baseline.json', tr('Базовый метод')) : '') +
            (run.history ? download('history.json', tr('История обучения')) : ''),
        ))
  );
}
function exported() {
  if (!run)
    return `<section class="panel start"><div class="welcome-icon middle">${ico('PackageOpen', 30)}</div><h2>${tr`Голова ещё не обучена`}</h2><p>${tr`Обучите свою голову или подключите готовую кнопкой «Подключить ZIP».`}</p>${btn('train', tr('Проверить готовность'), 'ChartSpline', 'light')}</section>`;
  return `${warning()}<div class="panel">${panelTitle(tr('Жанры в архиве'), tr('Порядок жанров и пороги распознавания'))}
    ${run.labels.map((s, i) => kv(`${fmt(i + 1)}　${esc(s)}`, tr`Порог ${measure(run.thresholds[i], 2)}`)).join('')}</div>
    <details class="panel more"><summary>${tr`Скачать файлы по отдельности`}</summary>
    ${fileRow('Binary', 'custom-head.safetensors', tr('Веса всех жанров')) + download('custom-head.safetensors', tr('Скачать веса')) + fileRow('FileJson2', 'custom-head.json', tr('Описание жанров и пороги')) + download('custom-head.json', tr('Скачать описание'))}</details>`;
}
function exportPanel() {
  return inspector(
    run ? tr('Версия головы') : tr('Готовая голова'),
    [],
    run ? runSwitch() + downloads() + `<div class="muted-note">${tip(tr('Треки и разметка в ZIP не входят.'))}</div>`
        : `<p class="intro-tip">${tr`Если у вас есть ZIP из MAEST Head Lab, нажмите «Подключить ZIP». Текущая разметка сохранится.`}</p>`,

    btn('backup', tr('Скачать разметку'), 'Download', 'full'),
  );
}
