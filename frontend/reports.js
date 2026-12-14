'use strict';
const installed = () => model?.ml && model?.checkpoint;
function modelText() {
  if (!model?.ml) return 'Установите зависимости для MAEST из README.md.';
  if (!model.checkpoint)
    return 'Для распознавания и обучения запустите GET-MODEL.cmd. Импорт и разметка уже доступны.';
  return 'Веса найдены. Контрольная сумма проверяется перед загрузкой.';
}
function welcome(type) {
  const genresPage = type === 'genres';
  return `<section class="panel start">
   <div class="welcome-icon middle">${ico(genresPage ? 'Tags' : 'AudioLines', 32)}</div>
   <h2>${genresPage ? 'Какие жанры Вы хотите распознавать?' : 'Добавьте треки для разметки'}</h2>
   <p>${genresPage ? 'У каждого жанра будет собственная оценка. Все жанры сохранятся в одной подключаемой голове.' : 'Выберите один или несколько аудиофайлов. Приложение сохранит локальные копии и пропустит дубликаты.'}</p>
   ${genresPage ? btn('addgenre', 'Создать жанр', 'Plus', 'light') : btn('import', importing ? 'Импорт…' : 'Выбрать файлы', 'FolderPlus', 'light')}
   <div class="sub s13">${genresPage ? 'Например, RoMinimal, Microhouse или Dub Techno' : 'WAV · FLAC · AIFF · MP3 · OGG'}</div></section>`;
}
function intro() {
  const setup =
    box(
      'Начало работы',
      `<div class="guide">
    ${[
      ['import', 'Добавьте треки', items.length],
      ['addgenre', 'Задайте жанры', kinds.length],
      ['annotate', 'Разметьте примеры', state()[3]],
    ]
      .map(
        ([code, label, n]) =>
          `<button class="navbtn" data-act="${code}">${ico(n ? 'CircleCheck' : 'CircleDashed', 17, n ? 'cyan' : 'dim')}<span>${label}</span><i>${n || ''}</i></button>`,
      )
      .join('')}
    </div>`,
    ) +
    box(
      'Как размечать',
      `<p class="sub">Для каждого жанра выберите «Да» или «Нет». Оставьте «?», если сомневаетесь. У трека может быть несколько жанров.</p>`,
    ) +
    box('Локальный проект', `<p class="sub">Треки и метки остаются на этом компьютере. ${esc(modelText())}</p>`);
  return inspector(
    'Проект',
    [],
    setup,
    btn(
      kinds.length ? 'import' : 'addgenre',
      kinds.length ? 'Добавить треки' : 'Добавить жанр',
      'Plus',
      'light full',
    ),
  );
}
function runSwitch() {
  if (!runs.length) return '';
  const inference = page === 'analyze';
  const selected = inference ? inferenceRun() : run;
  const base = inference ? `<option value="" ${!selected ? 'selected' : ''}>Только MAEST · 519 классов</option>` : '';
  const options = runs.map((r) => {
    const date = r.created ? new Date(r.created).toLocaleString('ru-RU') : 'v0.6';
    return `<option value="${esc(r.id)}" ${selected?.id === r.id ? 'selected' : ''}>${inference ? 'Голова · ' : ''}${esc(date)} · ${esc(r.id.slice(0, 8))}</option>`;
  });
  return `<label class="inputbox runpick"><select aria-label="${inference ? 'Модель распознавания' : 'Сохранённая голова'}" id="runPick">${base}${options.join('')}</select></label>`;
}
const warning = (entry = run) =>
  entry?.stale
    ? `<div class="alert-note">${tip('Эта голова собрана по предыдущей версии данных. В отчёте сохранены её исходные жанры.')}</div>`
    : '';
const measure = (v, d = 3) => (Number.isFinite(v) ? decimal(v, d) : '—');
const average = (values) => {
  const ok = values.filter(Number.isFinite);
  return ok.length ? ok.reduce((a, b) => a + b, 0) / ok.length : null;
};
function lossChart() {
  const h = run.history;
  if (!h?.length) return `<div class="panel">${tip('Для этой версии головы нет истории по эпохам.')}</div>`;
  const n = h.length,
    i = Math.max(0, Math.min(n - 1, currentEpoch - 1));
  const maximum = Math.max(0.1, Math.ceil(Math.max(...h.map((v) => Math.max(v.train, v.validation))) * 10) / 10);
  const x = (j) => (n === 1 ? 0.5 : j / (n - 1)),
    y = (v) => 1 - v / maximum;
  const line = (k) => h.map((v, j) => `${j ? 'L' : 'M'}${x(j) * 1000} ${y(v[k]) * 200}`).join(' ');
  return `<div class="panel learning">${panelTitle('Динамика ошибки', `Эпоха <span class="white">${i + 1}</span> · ${measure(h[i].train)} на обучении · <span class="cyan">${measure(h[i].validation)}</span> на проверке`, legend(key('Обучение', 'silver') + key('Проверка', 'teal')))}
    <div class="plot" tabindex="0" role="slider" id="plot" aria-valuemin="1" aria-valuemax="${n}" aria-valuenow="${i + 1}" aria-label="Эпоха">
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
      ? `<div class="panel pad-panel"><h2>${job.status === 'running' ? 'Обучение идёт' : 'Запуск остановлен'}</h2><p class="sub" id="jobtext">${esc(job.message)}</p></div>`
      : '';
  if (run?.imported)
    return (
      totals() +
      progress +
      `<div class="panel">${panelTitle('Подключённая голова', 'В архиве есть веса и описание жанров. История обучения хранится на компьютере, где создавалась голова.')}${btn('analyze', 'Проверить на треке', 'ScanSearch')}</div>`
    );
  if (!run) {
    return `${totals()}${progress}<div class="panel checkup">${panelTitle('Готовность к обучению', 'Исходные 519 классов MAEST сохраняются.')}
   ${[
     ['Собственные жанры', kinds.length, `${kinds.length}`],
     ['Треки с метками', items.some((t) => what(t) !== 1), String(state()[2] + state()[3])],
     ['Разделение групп', readiness?.ready, readiness?.ready ? 'Готово' : 'Проверить'],
     ['Веса MAEST-519', installed(), installed() ? 'Файл найден' : 'Не подключены'],
   ]
     .map(
       ([s, b, v]) =>
         `<div class="spread checkline"><span class="row">${ico(b ? 'CircleCheck' : 'CircleDashed', 18, b ? 'cyan' : 'dim')}<span>${s}</span></span><span class="sub">${v}</span></div>`,
     )
     .join('')}
   <div class="note">${tip(esc(readiness?.message || 'После завершения здесь появятся график ошибки и результаты на тестовой выборке.'))}</div>
   ${!installed() ? `<div class="note">${tip(esc(modelText()))}</div>` : ''}
   </div><div class="panel">${panelTitle('Что будет обучаться')}<p class="sub alt">Для каждого жанра создаётся отдельный выход на 768 признаках MAEST. Примеры с «?» пропускаются. Для сравнения на тех же треках обучается логистическая регрессия.</p></div>`;
  }
  const labels = run.labels,
    reference = !!(chartMode && run.baseline),
    metrics = reference ? run.baseline : run.evaluation;
  const records = labels.map((g) => metrics?.[g] || {});
  return `${progress}${warning()}<div class="stats">
 ${metric('Эпохи', run.epochs || '—', 'Layers3', 'Завершено')}
 ${metric('mAP', measure(average(records.map((r) => r.ap))), 'ChartColumn', 'Тестовая выборка')}
 ${metric('Макро-F1', measure(average(records.map((r) => r.f1))), 'Activity', 'Тестовая выборка')}
 ${metric('Свои жанры', labels.length, 'Tags', 'Одна голова')}</div>
 <div id="chart">${lossChart()}</div>
 <div class="spread sample-heading"><h2>Качество по жанрам</h2>${run.baseline ? seg('score', ['Голова', 'Базовый метод'], chartMode) : ''}</div>
 <div class="gridlist results"><table class="tbl metric-table"><thead><tr><th>Жанр</th><th class="kpi">AP</th><th class="kpi">F1</th><th class="kpi">Порог</th><th class="bar-cell">F1 по жанрам</th></tr></thead><tbody>
 ${labels.map((g, i) => `<tr tabindex="0" data-act="focus:${i}" class="${i === focusMetric ? 'current' : ''}"><td title="${esc(g)}">${esc(g)}</td><td class="kpi">${measure(records[i].ap)}</td><td class="kpi">${measure(records[i].f1)}</td><td class="kpi">${measure(reference ? records[i].threshold : run.thresholds[i], 2)}</td><td class="bar-cell">${meter(records[i].f1 || 0)}</td></tr>`).join('')}</tbody></table></div>
 <div class="metric-note">${tip(reference ? 'Базовый метод использует логистическую регрессию на среднем векторе трека. График выше относится к голове.' : 'Пороги подобраны на проверочной выборке. AP и F1 вычислены на тестовой выборке.')}</div>`;
}
function distribution(counts) {
  if (!counts) return '';
  const arr = ['train', 'validation', 'test'];
  return box(
    'Разделение треков',
    `<div class="stack split">${arr.map((s, i) => `<i class="${['teal', 'silver', 'ash'][i]}" style="flex:${Number(counts[s])}"></i>`).join('')}</div>` +
      kv('Обучение', Number(counts.train)) +
      kv('Проверка', Number(counts.validation)) +
      kv('Тест', Number(counts.test)) +
      '<hr class="rule"><p class="sub">Треки одной группы остаются в одной выборке.</p>',
  );
}
function learnPanel() {
  const cfg = box(
    'Следующий запуск',
    kv('Устройство MAEST', esc(modelDevice)) +
      kv('Эпохи', epochCount) +
      kv('Оптимизатор', 'AdamW · 0,001') +
      '<hr class="rule">' +
      btn('settings', 'Настроить', 'Settings', 'full sm'),
  );
  let content = runSwitch();
  if (run && readiness?.message) content += `<div class="alert-note">${tip(esc(readiness.message))}</div>`;
  if (run?.imported) {
    content += baseInfo() + cfg + distribution(readiness?.counts);
  } else if (run && tab === 1) {
    const label = run.labels[focusMetric],
      score = run.evaluation?.[label],
      base = run.baseline?.[label];
    content += box(
      esc(label),
      kv('AP головы', measure(score?.ap)) +
        kv('F1 головы', measure(score?.f1)) +
        kv('Порог головы', measure(run.thresholds[focusMetric], 2)) +
        (base
          ? '<hr class="rule">' +
            kv('AP базового метода', measure(base.ap)) +
            kv('F1 базового метода', measure(base.f1))
          : ''),
    );
  } else if (run && tab === 2) content += downloads();
  else if (run)
    content +=
      baseInfo() +
      box(
        'Сохранённый запуск',
        kv('Устройство MAEST', esc(run.device?.toUpperCase() || '—')) +
          kv('Эпохи', run.epochs || '—') +
          kv('Оптимизатор', 'AdamW · 0,001'),
      ) +
      distribution(run.counts);
  else
    content +=
      baseInfo() +
      cfg +
      distribution(readiness?.counts) +
      `<div class="muted-note">${tip('Для каждого жанра нужны ответы «Да» и «Нет» в каждой из трёх выборок.')}</div>`;
  const blocked = !installed() || !readiness?.ready || job.status === 'running' || analyzing;
  const launch = btn(
    'prepare',
    job.status === 'running' ? 'Обучение идёт' : run ? 'Новый запуск' : 'Обучить голову',
    'ChartSpline',
    'light full',
  ).replace('<button ', `<button ${blocked ? 'disabled' : ''} `);
  return inspector(
    run && !run.imported ? 'Отчёт об обучении' : 'Параметры',
    run && !run.imported ? ['Параметры', 'Метрики', 'Файлы'] : [],
    content,
    launch +
      `<div class="hint">${run ? `<button class="link" data-act="analyze">Проверить на треке</button> · ` : ''}<button class="link" data-act="refresh">Проверить готовность</button></div>`,
  );
}
function analyze() {
  if (!items.length) return welcome('tracks');
  const head = inferenceRun();
  let hint = head
    ? 'Сравните результаты своей головы с базовыми классами MAEST.'
    : 'Будут рассчитаны только 519 базовых оценок MAEST.';
  if (!installed()) hint = modelText();
  if (tooShort(chosen())) hint = 'Для распознавания выберите трек длительностью от 0,5 секунды.';
  if (analyzing) hint = 'Первый запуск на CPU может занять время.';
  const original = result?.original
    .slice()
    .sort((a, b) => b[1] - a[1])
    .slice(0, 10);
  return (
    player(chosen()) +
    warning(head) +
    (result
      ? `${
          result.custom.length
            ? `<section class="panel">${panelTitle('Свои жанры', 'Подсвечены жанры, достигшие своего порога.')}${scores(
                result.custom.map((a) => a.score),
                result.custom.map((a) => a.label),
                result.custom.map((a) => a.threshold),
              )}</section>`
            : ''
        }
 <section class="panel">${panelTitle('Базовая модель', `10 из ${result.original.length} классов · блоков в треке ${result.blocks}`)}${scores(
   original.map((a) => a[1]),
   original.map((a) => a[0].replace('---', ' / ')),
 )}</section>`
      : `<section class="panel">${panelTitle(analyzing ? 'Анализирую трек…' : 'Распознавание жанров')}<p class="sub alt">${esc(hint)}</p></section>`)
  );
}
function comparePanel() {
  if (!items.length) return intro();
  const custom = result?.custom || [];
  return inspector(
    'Распознавание',
    [],
    runSwitch() +
      box(
        'Выбранный трек',
        `<label class="inputbox"><select aria-label="Трек" id="audioPick">${items.map((t) => `<option value="${t.id}" ${index === t.id ? 'selected' : ''}>${fullname(t)}</option>`).join('')}</select></label>`,
      ) +
      (custom.length
        ? box(
            'Достигли порога',
            custom
              .filter((a) => a.positive)
              .map((a) => kv(esc(a.label), genrePct(a.score)))
              .join('') || '<p class="sub">Нет подходящих жанров.</p>',
          )
        : '') +
      (kinds.length
        ? box(
            'Ваши метки',
            kinds.map((g, i) => kv(esc(g), { yes: 'Да', no: 'Нет', unknown: '?' }[chosen().marks[i]])).join(''),
          )
        : '') +
      (result ? btn('downloadScores', 'Скачать все оценки', 'Download', 'full') : ''),
    btn('infer', analyzing ? 'Выполняется анализ…' : 'Распознать жанры', 'ScanSearch', 'light full').replace(
      '<button ',
      `<button ${!installed() || analyzing || chosen().missing || tooShort(chosen()) || job.status === 'running' ? 'disabled' : ''} `,
    ) + `<div class="hint"><button class="link" data-act="refresh">Обновить состояние</button></div>`,
  );
}
const download = (name, text) =>
  `<a class="btn full" href="/api/export/${run.id}/${name}" download>${ico('Download', 17)}<span>${esc(text)}</span></a>`;
function downloads() {
  return (
    box('Подключаемая голова', download('head.zip', 'Скачать оба файла в ZIP')) +
    (run.imported
      ? ''
      : box(
          'Отчёты',
          download('evaluation.json', 'Метрики головы') +
            (run.baseline ? download('baseline.json', 'Базовый метод') : '') +
            (run.history ? download('history.json', 'История обучения') : ''),
        ))
  );
}
function exported() {
  if (!run)
    return `<section class="panel start"><div class="welcome-icon middle">${ico('PackageOpen', 30)}</div><h2>Голова ещё не обучена</h2><p>Обучите свою голову или подключите готовую кнопкой «Подключить ZIP».</p>${btn('train', 'Проверить готовность', 'ChartSpline', 'light')}</section>`;
  return `${warning()}<div class="stats">${metric('Свои жанры', run.labels.length, 'Tags', 'Одна голова')}${metric('Базовые классы', 519, 'LockKeyhole', 'Без изменений')}${metric('Признаки', 768, 'Layers3', 'На каждый блок')}${metric('Файлы головы', 2, 'Package', 'Для подключения')}</div>
 <div class="panel">${panelTitle('Файлы для подключения', 'Выбирайте оба файла из одного запуска.')}
 ${fileRow('Binary', 'custom-head.safetensors', 'Веса и смещения всех дополнительных выходов') + download('custom-head.safetensors', 'Скачать веса') + fileRow('FileJson2', 'custom-head.json', 'Порядок жанров, пороги и параметры MAEST') + download('custom-head.json', 'Скачать описание')}</div>
 <div class="panel">${panelTitle('Порядок выходов')}${run.labels.map((s, i) => kv(`${fmt(i + 1)}　${esc(s)}`, `Порог ${measure(run.thresholds[i], 2)}`)).join('')}</div>`;
}
function exportPanel() {
  return inspector(
    'Версия головы',
    [],
    runSwitch() +
      (run ? downloads() : baseInfo()) +
      `<div class="muted-note">${tip('При подключении к MAEST нужны только два файла. Аудио и группы в ZIP не входят.')}</div>`,
    btn('backup', 'Скачать разметку', 'Download', 'light full'),
  );
}
