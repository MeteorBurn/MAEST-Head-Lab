'use strict';

// English text of the guide. Topics and links match helpTopicsRu in help.js.
const helpTopicsEn = [
  {
    id: 'start',
    label: 'Getting started',
    icon: 'ListChecks',
    body: `
      <h3>How to add your own genre</h3>
      <p>Say you are collecting Dub Techno for a set. Show the app which tracks fit your selection and which do not. It learns from your examples and scores new recordings.</p>
      <ol class="help-steps">
        <li><strong>Create a genre.</strong> Open Genres, press “Add genre”, type Dub Techno and press “Add to project”.</li>
        <li><strong>Add tracks.</strong> Press “Add tracks” and choose several recordings you know by different artists. Include some that clearly do not fit.</li>
        <li><strong>Label the first track.</strong> In Labelling, listen to it and answer “Yes”, “No” or “?”. Press “Save and continue”.</li>
        <li><strong>Check that you have enough examples.</strong> In Training press “Check readiness”. When everything is ready, press “Train head” and confirm.</li>
        <li><strong>Find similar tracks.</strong> In Candidates, listen to what the model picked and mark its mistakes. Then train it again.</li>
      </ol>
      <p class="help-note">In this app a <strong>head</strong> is an addition to MAEST. It holds all the genres you have taught the app. The original 519 classes stay unchanged.</p>
      <div class="help-links">
        <button data-topic="candidates">How to find similar tracks</button>
        <button data-topic="infer">How to check a track without training</button>
        <button data-topic="export">I already have a ZIP</button>
      </div>`,
  },
  {
    id: 'tracks',
    label: 'Genres and tracks',
    icon: 'Tags',
    body: `
      <h3>Which tracks should I start with?</h3>
      <p>Start with a genre you know well. Pick a few typical tracks, then find similar ones that you would still file under another genre. Such pairs help draw the line more precisely.</p>
      <p>Your files are all you need for labelling. This step needs neither the internet nor the MAEST weights. You will need the weights to train a head or recognise a track.</p>
      <h4>How to add music</h4>
      <p>Press “Add tracks” in the menu, “Choose files” on the empty screen or “Add tracks” in the “Getting started” panel. In the Windows dialog select files with Ctrl or Shift and press “Open”. To add a folder with its subfolders, press “Add folder”, open the folder and press “Select folder”. Drag and drop is disabled.</p>
      <p>WAV, FLAC, AIFF, OGG, MP3 and M4A files up to 512 MiB each are supported. Training and recognition need at least 0.5 seconds of audio. Use separate tracks, so that each has its own labels.</p>
      <p>The app remembers the path to a track. It neither copies nor changes the audio. Do not move the originals or disconnect the drive while you work.</p>
      <p>You can start labelling at once. The waveform is drawn only for the selected track. If you press “Cancel import” or close the window, tracks added so far stay in the project.</p>
      <h4>How to change the list of genres</h4>
      <p>In Genres press “Add genre”. Existing tracks get “?” for it. To correct a name, select the genre, edit the field in Properties and press the pencil. Existing answers are kept.</p>
      <p class="help-note">Training covers all genres of the project. A new genre without examples holds back the next run. One genre is enough for a first attempt.</p>`,
  },
  {
    id: 'labels',
    label: 'Labelling',
    icon: 'ListMusic',
    body: `
      <h3>When to answer “No” and when “?”</h3>
      <p>Choose a genre in the header of the last column of the track list. “Yes”, “No” or “?” in a row now changes only this genre for the track in that row. Other answers are kept. To label one track for all genres, click its title and open the Genres tab.</p>
      <p>The button to the left of the title plays the track. The player stays at the bottom of the window. You can label other rows without interrupting playback.</p>
      <p>Play the track in Labelling. If the intro says little, click the waveform and listen to the main part. For each genre decide whether you would put this track in your selection.</p>
      <dl class="help-answers">
        <div><dt>Yes</dt><dd>The track fits. If it also fits another genre, answer “Yes” in both rows.</dd></div>
        <div><dt>No</dt><dd>You are sure the track does not fit. For example, the rhythm is similar, but you would not put it in a Dub Techno selection.</dd></div>
        <div><dt>?</dt><dd>You are unsure or have not listened yet. Training skips this answer. The other answers for the track still count.</dd></div>
      </dl>
      <h4>How to return to disputed tracks</h4>
      <p>Search covers all pages. Type part of a title, an artist or a genre answered “Yes”. To see the full list again, clear the search and choose “All”.</p>
      <p>The top bar shows how many tracks are done. In Settings open “Project summary” to see the total duration and the number of “Yes” and “No” answers across all genres.</p>
      <p>Use Notes to write down what to listen to again, for example “Check the bass after the second break”. The “Unlabelled” filter shows tracks with “?” everywhere. “To review” lists tracks where you answered only some genres. “Done” means you answered all of them.</p>
      <p>To find the first gap, select a genre in Genres and press “Label tracks”. The first track without an answer for that genre opens. “Save and continue” then moves to the next track of the whole collection, even if you have labelled it already.</p>
      <h4>How to label with the keyboard</h4>
      <p>After you click an answer, <kbd>Space</kbd> plays or pauses. <kbd>←</kbd> and <kbd>→</kbd> switch tracks. When the waveform is selected, the arrows move by 10 seconds.</p>
      <p>Digits <kbd>1</kbd> to <kbd>9</kbd> cycle the answer in the matching row through “?”, “Yes” and “No”. <kbd>Enter</kbd> saves the answers and opens the next track. Changes are also saved automatically.</p>
      <p>While you type or after you select a button with <kbd>Tab</kbd>, the keys act on that element. Click an empty area to return to labelling.</p>`,
  },
  {
    id: 'train',
    label: 'Training',
    icon: 'ChartSpline',
    body: `
      <h3>When can I start training?</h3>
      <p>Open Training and press <strong>“Check readiness”</strong>. This button only checks the project. If something is missing, read the message on the screen and return to the genre it names.</p>
      <h4>Why there are three sets</h4>
      <p>The app learns from the first set of tracks. It uses the second to choose a threshold for each genre and the third to compute the metrics. Tracks are split at random, roughly 70, 15 and 15 per cent. After this check the final head is trained afresh on all your answers.</p>
      <p>Each genre needs at least three “Yes” and three “No” answers. This is the minimum to start. The more varied the examples, the more accurate the model.</p>
      <h4>The first run</h4>
      <ol class="help-steps">
        <li>To begin with, keep <strong>30 epochs</strong> in Settings. In one epoch the app goes through all training examples. If you have an NVIDIA GPU, choose the <strong>CUDA</strong> device.</li>
        <li>Press “Train head” or “New run”. Check the number of tracks and genres. If everything is right, press “Start training”.</li>
        <li>Keep the app window open. MAEST processes the audio first, then the head is trained. When it is finished, Training shows a report and Candidates shows a list of tracks.</li>
      </ol>
      <p class="help-note">You can go on labelling. The current run uses the answers you had when it started. New edits go into the next run.</p>`,
  },
  {
    id: 'candidates',
    label: 'Candidates',
    icon: 'Sparkles',
    body: `
      <h3>How to find similar tracks in your collection</h3>
      <p>A trained head scores the tracks you have not labelled and shows the most similar ones. You listen, correct its mistakes and train it again. Each round adds more labels.</p>
      <ol class="help-steps">
        <li><strong>Analyse tracks.</strong> In Candidates enter a number or leave the field empty to take all of them. Press “Analyse”. Labelled tracks go first, then random ones from the rest.</li>
        <li><strong>Train a head.</strong> When training is finished, the analysed tracks receive a score.</li>
        <li><strong>Listen and answer.</strong> Choose a genre in the table header and answer “Yes” or “No” right in the row. The next page no longer includes these tracks.</li>
        <li><strong>Train again.</strong> New answers go into the next run. No new analysis is needed.</li>
      </ol>
      <h4>Which list to use</h4>
      <p>“Most similar” helps you find music quickly. “Uncertain” shows tracks scored near the threshold. Answers on these teach the model the most.</p>
      <h4>How far to trust the model</h4>
      <p>The panel on the right shows how many “Yes” answers you confirmed. For example, “40 · 80%” means that 40 of 50 checked answers were right. “Missed by the model” shows how many tracks below the threshold you still marked “Yes”.</p>
      <p class="help-note">Each track is analysed once. You can stop or close the window, finished results are saved. A GPU is many times faster than a CPU. Choose the device in Settings.</p>`,
  },
  {
    id: 'report',
    label: 'Report',
    icon: 'ChartColumn',
    body: `
      <h3>Did the head learn the genre?</h3>
      <p>In Training choose a saved run and click the genre in the table. Start with its row. A project average can hide a weak result for one genre.</p>
      <h4>How to read the numbers</h4>
      <p><strong>AP</strong> shows how well the model ranks fitting tracks above the others. It matters if you plan to listen to the highest scores.</p>
      <p><strong>F1</strong> counts both false hits and missed tracks at the chosen threshold. For AP and F1, closer to one is better. <strong>mAP</strong> and <strong>Macro F1</strong> average these values across genres.</p>
      <p>The <strong>threshold</strong> is the score at which a genre counts. The app chooses it by F1 on the validation set. AP and F1 are computed on held-out tracks. These may include other works by the same artists, so results on new music are usually lower.</p>
      <h4>What to compare it with</h4>
      <p>Press “Baseline”. It scores genres from the averaged features of a whole track, while the head scores separate fragments first. The Metrics tab compares both results for one genre.</p>
      <p>Click an epoch on the chart to see its loss. If training loss falls while validation loss rises, the model may have memorised the examples. Try fewer epochs and add more varied recordings.</p>
      <p class="help-note">On a small test set a single track can change the result noticeably. Before you trust it, listen to Candidates and see how many answers you confirm.</p>`,
  },
  {
    id: 'infer',
    label: 'Recognition',
    icon: 'ScanSearch',
    body: `
      <h3>How to check a new track</h3>
      <ol class="help-steps">
        <li>Add the track and open Recognition. Choose it in the “Selected track” list. It does not need labels.</li>
        <li>If you have saved heads, choose a run. To check only the base model, choose “MAEST only · 519 classes”. Without heads the app uses the base model by itself.</li>
        <li>If the track is not on the current page, type part of its title in the search field above the list and choose it from the results. Searching alone does not change the current track.</li>
        <li>Press <strong>“Recognise genres”</strong>. To stop, press “Cancel analysis” or close the window. After you change the track or head, run recognition again.</li>
      </ol>
      <div class="help-example">
        <h4>An example for Dub Techno</h4>
        <p>With a threshold of 0.60, a score of 59.9% is below it, while 60.0% and 60.1% fit. An exact match with the threshold counts.</p>
        <p>The app compares the full score with the threshold and rounds it to tenths of a per cent on the screen. For example, 59.96% looks like 60.0% but stays below the threshold. Rely on the “Reached the threshold” list.</p>
      </div>
      <p>Each genre is scored on its own. A track can pass the threshold for several genres or for none. The percentages need not add up to 100%.</p>
      <p>Compare “Reached the threshold” with “Your labels”. If you disagree with the result, return to Labelling and give your own answer. Recognition itself never changes labels.</p>
      <p>The screen shows the ten highest base scores. Press “Download all scores” for a JSON file with all 519 classes and the results of the attached head.</p>`,
  },
  {
    id: 'export',
    label: 'Export and copies',
    icon: 'Package',
    body: `
      <h3>What to save and where to move it</h3>
      <h4>I want to recognise my genres on another computer</h4>
      <p>Open “Head export”, choose a run, check the list of genres and press <strong>“Download both files as ZIP”</strong>. The archive holds the weights and the genre descriptions with thresholds. Tracks, labels and training history stay on this computer.</p>
      <p>On the other computer open “Head export”, press “Attach ZIP” and choose the whole archive. Then choose the attached head in Recognition. It also needs the base MAEST-519 weights.</p>
      <h4>I want to save answers or results</h4>
      <p>“Download labels” creates a JSON file with track names, notes and answers. A project cannot be loaded back from this file. Metrics and training history can be saved separately under “Reports” of your run.</p>
      <h4>I want to continue where I left off</h4>
      <p>While the originals are available, choose Settings → Advanced → “Prepare transfer”. Wait for the check to finish. If there are errors, connect the drive with the originals and repeat. The app stores checksums to recognise unchanged files on another drive. The music itself stays in place.</p>
      <p>“Project data” shows the path to the database. Close the app and copy <strong>the whole <code>data</code> folder</strong>. Move the audio files separately. Open the moved project and add the folder with the originals again to refresh the links. Do not re-encode recordings or change tags before the check.</p>
      <p class="help-note">Use a separate copy of the app for a transfer. Put the saved <code>data</code> folder into it before the first start, so that you do not overwrite another project.</p>`,
  },
  {
    id: 'faq',
    label: 'Common questions',
    icon: 'CircleHelp',
    body: `
      <h3>What if something does not work?</h3>
      <h4>Why is the training button disabled?</h4>
      <p>In Training press “Check readiness”. In Genres see where “Yes” or “No” answers are missing. A new genre needs examples too.</p>
      <h4>The app cannot find the MAEST weights</h4>
      <p>Press “MAEST” at the bottom of the menu to see the expected path. If the file is missing, run <code>GET-MODEL.cmd</code> from the app folder. The download needs the internet. Then run <code>CHECK.cmd</code> and press “Refresh status” in Recognition. You can label tracks without the weights.</p>
      <h4>A track did not appear in the list</h4>
      <p>Check the search field and the “All” filter. The app skips duplicates. If a track is unavailable, check the drive and return the original to its previous path. If the file is in a new folder, import it again. If the format cannot be read, try WAV or FLAC.</p>
      <h4>Candidates is empty</h4>
      <p>Train a head and analyse tracks first. If you added tracks after training, press “Analyse”. If the genre was added or renamed later, train a new head. Results for CPU and CUDA are stored separately.</p>
      <h4>How do I clear the project?</h4>
      <p>The bin next to the “Done” counter removes the whole collection, including tracks hidden by search, with their labels and notes. Audio files, genres and models are kept.</p>
      <p>For a selective cleanup open Settings → Danger zone → “Delete data”. To keep tracks and notes, select only “Labelling”. For a full reset type “DELETE”. Save the labels and models you need before you confirm. Original audio files, ZIP files on disk, MAEST-519 and project settings are kept.</p>
      <h4>Where did the menu and labels go?</h4>
      <p>In a narrow window press the panel icon to the left of the section title. If you hid the right panel, bring it back with the icon at the top right. Labelling needs at least one genre and one track.</p>
      <h4>Why is my new genre missing from the results?</h4>
      <p>Each head has its own list of genres, fixed when it was trained. Check the selected run and the “MAEST only” mode. If you added the genre later, label examples and train a new head.</p>
      <h4>It says “Not saved”</h4>
      <p>Press “Download labels”. If saving failed but the database can be read, the copy also includes your edits. After a version conflict, saved answers and local changes are kept apart. The <code>local_changes</code> section holds your edits. Match genres by their <code>genre_ids</code>.</p>
      <p>If the database cannot be read, <code>MAEST-changes.json</code> holds only local edits. Keep it apart from a full copy. After a temporary error press “Retry”. After a conflict open the current version with “Reload” and compare your latest answers with the copy.</p>`,
  },
];
