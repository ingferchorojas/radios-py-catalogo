'use strict';

const filters = document.querySelector('#filters');
const normalize = value => value.toLowerCase().normalize('NFD').replace(/\p{Diacritic}/gu, '');

if (filters) {
  const search = document.querySelector('#search');
  const department = document.querySelector('#department-filter');
  const band = document.querySelector('#band-filter');
  const results = document.querySelector('#result-count');
  const noResults = document.querySelector('#no-results');
  const directory = filters.closest('[data-live-department]');
  let list = document.querySelector('#station-list');
  let cards;
  const indexCards = () => {
    cards = [...list.querySelectorAll('[data-card]')].map(element => ({
      element, text: normalize(element.dataset.terms)
    }));
  };
  indexCards();

  function filter() {
    const words = normalize(search.value).trim().split(/\s+/);
    let count = 0;
    for (const { element, text } of cards) {
      const match = words.every(word => text.includes(word)) &&
        (!department?.value || element.dataset.department === department.value) &&
        (!band.value || element.dataset.band === band.value);
      element.hidden = !match;
      count += Number(match);
    }
    results.textContent = count === 1 ? '1 emisora' : `${count} emisoras`;
    noResults.hidden = count !== 0;
  }

  filters.hidden = false;
  filters.addEventListener('input', filter);
  filters.addEventListener('submit', event => event.preventDefault());
  filters.addEventListener('reset', () => requestAnimationFrame(() => {
    filter();
    search.focus();
  }));
  if (directory) {
    async function refreshCatalog() {
      try {
        const response = await fetch('/api/catalogo', { cache: 'no-cache', signal: AbortSignal.timeout(7000) });
        if (!response.ok) return;
        const { html, departments } = await response.json();
        if (typeof html !== 'string' || !Array.isArray(departments) || list.contains(document.activeElement)) return;
        const next = new DOMParser().parseFromString(html, 'text/html').querySelector('#station-list');
        if (!next) return;
        const scope = directory.dataset.liveDepartment;
        if (scope) {
          next.querySelectorAll('[data-card]').forEach(card => {
            if (card.dataset.department !== scope) card.remove();
          });
        }
        next.querySelectorAll('[data-play]').forEach(button => { button.hidden = false; });
        list.replaceWith(next);
        list = next;
        if (department) {
          const selected = department.value;
          department.replaceChildren(new Option('Todos', ''), ...departments.map(name => new Option(name, name)));
          if (departments.includes(selected)) department.value = selected;
        }
        indexCards();
        filter();
      } catch {
        // The published directory remains available if the live service cannot respond.
      }
    }
    void refreshCatalog();
  }
}

document.addEventListener('error', event => {
  if (event.target.matches?.('.station-logo img')) event.target.hidden = true;
}, true);
document.querySelectorAll('.station-logo img').forEach(img => {
  if (img.complete && !img.naturalWidth) img.hidden = true;
});

const player = document.querySelector('#player');
const audio = document.querySelector('#audio');
const stationLabel = document.querySelector('#playing-name');
const status = document.querySelector('#playing-status');
const stationLogo = document.querySelector('#playing-logo');
const stationInitial = document.querySelector('#playing-initial');
const togglePlay = document.querySelector('#toggle-play');
const toggleMute = document.querySelector('#toggle-mute');
const volume = document.querySelector('#volume');
let controller, hls, opener, hlsScript;
let current = 0;
let isLoading = false;
let hasSource = false;

function updateControls() {
  const isPlaying = !audio.paused && !audio.ended;
  togglePlay.dataset.state = isLoading ? 'loading' : isPlaying ? 'playing' : 'paused';
  togglePlay.setAttribute('aria-label', isLoading ? 'Conectando con la emisora' : isPlaying ? 'Pausar' : 'Reproducir');
  togglePlay.setAttribute('aria-disabled', String(isLoading));
  player.dataset.playing = String(isPlaying && !isLoading);
  toggleMute.setAttribute('aria-pressed', String(audio.muted || audio.volume === 0));
  volume.value = Math.round(audio.volume * 100);
}

function showStation(button) {
  stationLabel.textContent = button.dataset.name;
  stationInitial.textContent = button.dataset.name.slice(0, 1).toUpperCase();
  stationLogo.hidden = true;
  stationLogo.removeAttribute('src');
  if (button.dataset.logo) stationLogo.src = button.dataset.logo;
}

stationLogo.addEventListener('load', () => { stationLogo.hidden = false; });
stationLogo.addEventListener('error', () => { stationLogo.hidden = true; });
audio.volume = Number(volume.value) / 100;

function report(message) {
  if (status.textContent !== message) status.textContent = message;
}

function resetAudio() {
  hls?.destroy();
  hls = undefined;
  audio.pause();
  audio.removeAttribute('src');
  audio.load();
}

function getHls() {
  if (window.Hls) return Promise.resolve(window.Hls);
  if (!hlsScript) {
    hlsScript = new Promise((resolve, reject) => {
      const element = document.createElement('script');
      element.src = '/assets/hls-1.6.16.min.js';
      element.onload = () => resolve(window.Hls);
      element.onerror = () => {
        hlsScript = undefined;
        element.remove();
        reject(new Error('No se pudo cargar HLS'));
      };
      document.head.append(element);
    });
  }
  return hlsScript;
}

async function loadAudio(url, format, signal) {
  if (format === 'hls' && !audio.canPlayType('application/vnd.apple.mpegurl')) {
    const Hls = await getHls();
    signal.throwIfAborted();
    if (!Hls?.isSupported()) throw new Error('Audio HLS incompatible');
    hls = new Hls({ enableWorker: false, maxBufferLength: 18, backBufferLength: 12 });
    hls.loadSource(url);
    hls.attachMedia(audio);
  } else {
    audio.src = url;
  }

  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => finish(new Error('Tiempo de espera agotado')), 12500);
    const failed = () => finish(new Error('La señal no responde'));
    const canceled = () => finish(signal.reason);
    const ready = () => finish(null, true);
    const hlsError = (_, data) => { if (data.fatal) failed(); };
    const instance = hls;

    function finish(error, playing) {
      clearTimeout(timer);
      audio.removeEventListener('playing', ready);
      audio.removeEventListener('error', failed);
      signal.removeEventListener('abort', canceled);
      instance?.off(window.Hls.Events.ERROR, hlsError);
      if (error) reject(error);
      else resolve(playing);
    }

    audio.addEventListener('playing', ready, { once: true });
    audio.addEventListener('error', failed, { once: true });
    signal.addEventListener('abort', canceled, { once: true });
    instance?.on(window.Hls.Events.ERROR, hlsError);
    audio.play().catch(error => {
      if (error.name === 'NotAllowedError') {
        finish(null, false);
      } else {
        finish(error);
      }
    });
  });
}

async function start(button) {
  controller?.abort();
  controller = new AbortController();
  const { signal } = controller;
  const request = ++current;
  isLoading = true;
  hasSource = false;
  resetAudio();
  opener = button;
  showStation(button);
  player.hidden = false;
  updateControls();
  report('Conectando…');
  togglePlay.focus({ preventScroll: true });
  try {
    const response = await fetch('/api/emisora/' + encodeURIComponent(button.dataset.play), {
      signal: AbortSignal.any([signal, AbortSignal.timeout(9000)])
    });
    if (!response.ok) throw new Error('No se encontraron enlaces');
    const { streams } = await response.json();
    for (const stream of streams) {
      signal.throwIfAborted();
      try {
        let url = stream.url;
        if (stream.resolve) {
          const resolved = await fetch(stream.resolve, {
            signal: AbortSignal.any([signal, AbortSignal.timeout(9500)])
          });
          if (!resolved.ok) continue;
          ({ url } = await resolved.json());
        }
        signal.throwIfAborted();
        const playing = await loadAudio(url, stream.format, signal);
        if (request === current) {
          isLoading = false;
          hasSource = true;
          updateControls();
          report(playing ? 'En vivo' : 'Presioná Reproducir para escuchar.');
        }
        return;
      } catch {
        if (request !== current) return;
        resetAudio();
      }
    }
    throw new Error('Sin señal');
  } catch {
    if (request !== current) return;
    isLoading = false;
    updateControls();
    report('La señal no está disponible en este momento.');
  }
}

document.querySelectorAll('[data-play]').forEach(button => { button.hidden = false; });
document.addEventListener('click', event => {
  const button = event.target.closest('[data-play]');
  if (button) void start(button);
});

togglePlay.addEventListener('click', async () => {
  if (!opener || isLoading) return;
  if (!hasSource || audio.error) {
    await start(opener);
  } else if (audio.paused) {
    try {
      await audio.play();
    } catch {
      await start(opener);
    }
  } else {
    audio.pause();
    updateControls();
    report('En pausa');
  }
});

toggleMute.addEventListener('click', () => {
  if (!audio.muted && audio.volume === 0) audio.volume = 0.8;
  else audio.muted = !audio.muted;
  updateControls();
});
volume.addEventListener('input', () => {
  audio.volume = Number(volume.value) / 100;
  if (audio.volume > 0) audio.muted = false;
  updateControls();
});
audio.addEventListener('volumechange', updateControls);
audio.addEventListener('playing', () => {
  if (!player.hidden) {
    updateControls();
    report('En vivo');
  }
});
audio.addEventListener('pause', () => {
  if (!player.hidden && !isLoading && hasSource) {
    updateControls();
    report('En pausa');
  }
});
audio.addEventListener('error', () => {
  if (!player.hidden && !isLoading && hasSource) {
    hasSource = false;
    updateControls();
    report('Se interrumpió la señal. Volvé a intentar.');
  }
});
audio.addEventListener('ended', () => {
  if (!player.hidden && hasSource) {
    hasSource = false;
    updateControls();
    report('La señal terminó. Podés volver a reproducirla.');
  }
});

document.querySelector('#close-player').addEventListener('click', () => {
  ++current;
  controller?.abort();
  isLoading = false;
  hasSource = false;
  player.hidden = true;
  resetAudio();
  report('');
  const returnTo = opener?.isConnected ? opener : [...document.querySelectorAll('[data-play]')]
    .find(button => button.dataset.play === opener?.dataset.play);
  if (returnTo && !returnTo.closest('[hidden]')) returnTo.focus();
  else if (filters) document.querySelector('#search').focus();
});
