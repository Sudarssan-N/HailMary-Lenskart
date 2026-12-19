// The selected date is tab-specific. A new upload affects the entire workspace.
let salesDigest = '';
const cutoffKey = 'sales-cutoff';
function changeCutoff(value, reset = false) {
  remember(cutoffKey, value);
  if (reset || !location.hash.startsWith('#orders?search='))
    history.replaceState(null, '', '#leadership');
  location.reload();
}

function importArchive() {
  const box = modal('Import order close');
  add(
    box,
    'p',
    'Choose the complete July–December 2026 Lenskart sales pack. Leave the ZIP intact.',
  );
  const target = add(box, 'label', '', 'drop');
  target.append(icon('file-up'));
  const label = add(target, 'b', 'Drop the sales ZIP here or browse files');
  add(target, 'small', 'One ZIP · Up to 256 MiB');
  const input = add(target, 'input', '');
  input.type = 'file';
  input.accept = '.zip,application/zip';
  const progress = add(box, 'progress', '', 'zipProgress');
  progress.hidden = true;
  progress.setAttribute('aria-label', 'Archive upload and processing');
  const feedback = add(box, 'p', '');
  feedback.setAttribute('role', 'status');
  add(
    box,
    'small',
    'The server checks both evidence dates before switching the sales workspace for everyone. Reviews stay with their original data. The server discards the ZIP after processing.',
  );
  let file, checksum;
  const submit = button(box, 'Import ZIP', send, 'primary full', 'upload');
  submit.disabled = true;
  let selection = 0;
  async function choose(files) {
    if (reading) return;
    const current = ++selection;
    file = files[0];
    checksum = '';
    submit.textContent = 'Import ZIP';
    submit.onclick = send;
    const valid =
      files.length === 1 && /\.zip$/i.test(file.name) && file.size && file.size <= 256 * 1024 ** 2;
    label.textContent = file
      ? file.name + ' · ' + (file.size / 1024 ** 2).toFixed(1) + ' MiB'
      : 'Choose the sales ZIP';
    feedback.textContent = valid ? '' : 'Choose one non-empty ZIP up to 256 MiB.';
    feedback.className = valid ? '' : 'error';
    progress.hidden = true;
    submit.disabled = !valid;
    if (!valid || !crypto.subtle) return;
    submit.disabled = true;
    feedback.textContent = 'Checking for an identical archive…';
    try {
      const bytes = await file.arrayBuffer();
      const digest = await crypto.subtle.digest('SHA-256', bytes);
      if (current !== selection || reading) return;
      const key = Array.from(new Uint8Array(digest), (v) => v.toString(16).padStart(2, '0')).join(
        '',
      );
      checksum = key;
      if (key === salesDigest) {
        feedback.textContent =
          'This exact ZIP is already loaded. All orders and reviews are available.';
        submit.textContent = 'Open verified close';
        submit.onclick = () => changeCutoff('', true);
        submit.disabled = false;
        return;
      }
    } catch {
      // An unavailable browser digest never bypasses server verification.
    }
    if (current !== selection || reading) return;
    submit.textContent = 'Import ZIP';
    submit.onclick = send;
    submit.disabled = false;
    feedback.textContent = '';
    if (checksum) {
      try {
        const state = await api('archive');
        if (
          current !== selection ||
          reading ||
          state.state !== 'partial' ||
          state.digest !== checksum
        )
          return;
        const n = state.parts.length,
          parts = Math.ceil(file.size / partSize);
        submit.textContent = 'Resume ZIP';
        feedback.textContent =
          n + ' of ' + parts + ' parts already received. Choose Resume ZIP to continue.';
      } catch {
        // Check again immediately before uploading.
      }
    }
  }
  input.onchange = () => choose(input.files);
  target.ondragover = (e) => {
    e.preventDefault();
    target.classList.add('over');
  };
  target.ondragleave = () => target.classList.remove('over');
  target.ondrop = (e) => {
    e.preventDefault();
    target.classList.remove('over');
    choose(e.dataTransfer.files);
  };
  function busy(active) {
    reading = input.disabled = submit.disabled = get('dismiss').disabled = active;
    progress.hidden = !active;
  }
  function fail(message) {
    busy(false);
    submit.disabled = !file;
    feedback.className = 'error';
    feedback.textContent = message;
  }
  async function watch(state) {
    if (state.state === 'ready') return changeCutoff('', true);
    if (state.state === 'failed') return fail(state.error);
    if (state.state === 'idle') return fail('Import interrupted. Please retry.');
    feedback.textContent = state.stage || 'Receiving archive…';
    progress.removeAttribute('value');
    await new Promise((resolve) => setTimeout(resolve, 1800));
    try {
      return watch(await api('archive'));
    } catch {
      fail('Could not check progress. Reopen Import ZIP to reconnect.');
    }
  }
  const partSize = 2 * 1024 ** 2;
  async function send() {
    if (reading || !file) return;
    busy(true);
    progress.value = 0;
    feedback.className = '';
    feedback.textContent = 'Starting upload…';
    const active = new Set();
    let cancelled = false;
    const split = checksum && file.size > partSize;
    const count = split ? Math.ceil(file.size / partSize) : 1;
    const loaded = Array(count).fill(0);
    const part = (i) => (split ? file.slice(i * partSize, (i + 1) * partSize) : file);
    function update() {
      progress.value = loaded.reduce((a, b) => a + b, 0) / file.size;
      feedback.textContent = 'Uploading · ' + Math.floor(100 * progress.value) + '%';
    }
    function transfer(i) {
      return new Promise((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        active.add(xhr);
        xhr.open('POST', '/api/archive');
        xhr.setRequestHeader('Content-Type', 'application/zip');
        xhr.setRequestHeader('X-Filename', encodeURIComponent(file.name));
        if (split) {
          xhr.setRequestHeader('X-Archive-SHA256', checksum);
          xhr.setRequestHeader('X-Archive-Size', file.size);
          xhr.setRequestHeader('X-Part', i);
          xhr.timeout = 120000;
        }
        xhr.responseType = 'json';
        xhr.upload.onprogress = (e) => {
          loaded[i] = e.loaded;
          update();
        };
        xhr.onloadend = () => active.delete(xhr);
        xhr.onerror = xhr.ontimeout = xhr.onabort = () => reject(Error('Upload interrupted.'));
        xhr.onload = () => {
          if (xhr.status === 202) resolve(xhr.response);
          else
            reject(
              Object.assign(Error(xhr.response?.error || 'Could not upload the ZIP.'), {
                permanent: xhr.status >= 400 && xhr.status < 500 && xhr.status !== 429,
              }),
            );
        };
        xhr.send(part(i));
      });
    }
    try {
      let state = await api('archive');
      if (state.state === 'processing' || state.state === 'uploading') return watch(state);
      const saved = new Set(
        split && state.state === 'partial' && state.digest === checksum ? state.parts : [],
      );
      const queue = [];
      for (let i = 0; i < count; i++) {
        if (saved.has(i)) loaded[i] = part(i).size;
        else queue.push(i);
      }
      update();
      async function upload(i) {
        for (let attempt = 0; !cancelled; attempt++) {
          try {
            const result = await transfer(i);
            if (result.state !== 'partial') state = result;
            loaded[i] = part(i).size;
            update();
            return;
          } catch (e) {
            if (cancelled || e.permanent || attempt >= 3 || !split) throw e;
            feedback.textContent = 'Retrying part ' + (i + 1) + ' of ' + count + '…';
            await new Promise((resolve) => setTimeout(resolve, 1500 * (attempt + 1)));
          }
        }
      }
      if (split && state.state === 'partial' && state.digest !== checksum)
        await upload(queue.shift());
      await Promise.all(
        Array.from({ length: 4 }, async () => {
          while (!cancelled && queue.length) await upload(queue.shift());
        }),
      );
      if (!['processing', 'ready', 'failed'].includes(state.state)) state = await api('archive');
      if (state.state === 'partial') throw Error('Upload incomplete.');
      return watch(state);
    } catch (e) {
      cancelled = true;
      for (const xhr of active) xhr.abort();
      fail(e.message + (split ? ' Retry with the same ZIP to resume.' : ' Please retry.'));
    }
  }
  api('archive')
    .then((state) => {
      if (target.isConnected && !reading && ['uploading', 'processing'].includes(state.state)) {
        busy(true);
        watch(state);
      }
    })
    .catch(() => {
      if (!reading) fail('Could not reach the import service.');
    });
}
get('importZip').onclick = importArchive;
