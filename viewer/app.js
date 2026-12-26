(() => {
  const EXPR_TAG_RE = /\[EXPR:([a-zA-Z0-9_-]+)\]/gi;
  const VALID_STATES = new Set(["idle", "listening", "thinking", "working", "speaking"]);

  const state = {
    systemState: "idle",
    expression: "idle",
    avatarMode: "pack",
    packs: [],
    activePack: null,
    live2dModels: [],
    live2dApp: null,
    live2dModel: null,
    fallbackFrame: 0,
    mouthOpen: 0,
    muted: new URLSearchParams(window.location.search).get("mute") === "1",
    wakeWordEnabled: false,
    playbackGen: 0,
    activeAudioSource: null,
    audioCtx: null,
    analyser: null,
    activeAudioEl: null,
    prefetchLog: [],
    selectedMicId: localStorage.getItem("leo_mic_device_id") || "",
    selectedOutputId: localStorage.getItem("leo_output_device_id") || "",
  };

  const els = {
    healthDot: document.getElementById("health-dot"),
    brainPill: document.getElementById("brain-pill"),
    pcPill: document.getElementById("pc-pill"),
    statePill: document.getElementById("state-pill"),
    exprPill: document.getElementById("expr-pill"),
    avatarModeSelect: document.getElementById("avatar-mode-select"),
    packSelect: document.getElementById("pack-select"),
    stateTestSelect: document.getElementById("state-test-select"),
    packRenderer: document.getElementById("pack-renderer"),
    packSprite: document.getElementById("pack-sprite"),
    live2dRenderer: document.getElementById("live2d-renderer"),
    live2dCanvas: document.getElementById("live2d-canvas"),
    live2dStatus: document.getElementById("live2d-status"),
    chatLog: document.getElementById("chat-log"),
    chatForm: document.getElementById("chat-form"),
    chatInput: document.getElementById("chat-input"),
    sendBtn: document.getElementById("send-btn"),
    openTraitsBtn: document.getElementById("open-traits-btn"),
    closeTraitsBtn: document.getElementById("close-traits-btn"),
    traitsDrawer: document.getElementById("traits-drawer"),
    slidersGrid: document.getElementById("sliders-grid"),
    themeSelect: document.getElementById("theme-select"),
    resetQuizBtn: document.getElementById("reset-quiz-btn"),
    openQuizBtn: document.getElementById("open-quiz-btn"),
    closeQuizBtn: document.getElementById("close-quiz-btn"),
    quizModal: document.getElementById("quiz-modal"),
    quizTitle: document.getElementById("quiz-title"),
    quizSubtitle: document.getElementById("quiz-subtitle"),
    quizQuestions: document.getElementById("quiz-questions"),
    quizPrevBtn: document.getElementById("quiz-prev-btn"),
    quizNextBtn: document.getElementById("quiz-next-btn"),
    quizProgress: document.getElementById("quiz-progress"),
    muteBtn: document.getElementById("mute-btn"),
    wakeBtn: document.getElementById("wake-btn"),
    stopAudioBtn: document.getElementById("stop-audio-btn"),
    pttBtn: document.getElementById("ptt-btn"),
    micDeviceSelect: document.getElementById("mic-device-select"),
    outputDeviceSelect: document.getElementById("output-device-select"),
    micMeterFill: document.getElementById("mic-meter-fill"),
    pttMeterFill: document.getElementById("ptt-meter-fill"),
    ttsEngineSelect: document.getElementById("tts-engine-select"),
    vsUrlInput: document.getElementById("vs-url-input"),
    vsTimeoutInput: document.getElementById("vs-timeout-input"),
    vsVoiceSelect: document.getElementById("vs-voice-select"),
    vsVoiceInput: document.getElementById("vs-voice-input"),
    vsRefreshBtn: document.getElementById("vs-refresh-btn"),
    vsSaveBtn: document.getElementById("vs-save-btn"),
    vsStatus: document.getElementById("vs-status"),
    brainModelSelect: document.getElementById("brain-model-select"),
    brainRefreshBtn: document.getElementById("brain-refresh-btn"),
    brainSaveBtn: document.getElementById("brain-save-btn"),
    brainStatus: document.getElementById("brain-status"),
    powerOffBtn: document.getElementById("power-off-btn"),
    shutdownModal: document.getElementById("shutdown-modal"),
    shutdownPcToggle: document.getElementById("shutdown-pc-toggle"),
    cancelShutdownBtn: document.getElementById("cancel-shutdown-btn"),
    cancelShutdownBtn2: document.getElementById("cancel-shutdown-btn-2"),
    confirmShutdownBtn: document.getElementById("confirm-shutdown-btn"),
    offlineOverlay: document.getElementById("offline-overlay"),
    offlineDetail: document.getElementById("offline-detail"),
  };

  const quizState = {
    questions: [],
    themes: {},
    answers: new Array(50).fill(null),
    round: 1,
    profile: null,
  };

  function parseAndStripExpression(rawText) {
    let lastExpr = null;
    const cleanText = String(rawText || "").replace(EXPR_TAG_RE, (_m, expr) => {
      lastExpr = String(expr).toLowerCase();
      return "";
    }).replace(/\s{2,}/g, " ").trim();
    return { cleanText, expression: lastExpr };
  }

  function setSystemState(nextState) {
    const normalized = VALID_STATES.has(nextState) ? nextState : "idle";
    state.systemState = normalized;
    document.body.dataset.state = normalized;
    els.statePill.textContent = normalized;
    if (els.stateTestSelect.value !== normalized) {
      els.stateTestSelect.value = normalized;
    }
    if (!["smug", "happy", "surprised"].includes(state.expression)) {
      applyExpression(normalized);
    }
  }

  function applyExpression(exprName) {
    const expr = (exprName || "idle").toLowerCase();
    state.expression = expr;
    els.exprPill.textContent = `expr: ${expr}`;
    els.packRenderer.dataset.expr = expr;

    if (state.activePack && state.activePack.expressions) {
      const file = state.activePack.expressions[expr]
        || state.activePack.expressions[state.systemState]
        || state.activePack.expressions.idle;
      if (file) {
        els.packSprite.src = `${state.activePack.base_url}/${file}`;
      }
    }

    if (state.live2dModel && typeof state.live2dModel.expression === "function") {
      try {
        state.live2dModel.expression(expr);
      } catch (_err) {
        // Ignore missing expression in rig.
      }
    }
  }

  function drawLive2DFallback() {
    if (state.avatarMode !== "live2d" || state.live2dModel) return;
    const canvas = els.live2dCanvas;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    state.fallbackFrame += 0.04;
    const w = canvas.width;
    const h = canvas.height;
    const bob = Math.sin(state.fallbackFrame) * (state.systemState === "speaking" ? 7 : 3);

    ctx.clearRect(0, 0, w, h);
    ctx.save();
    ctx.translate(w / 2, h / 2 + bob);

    // Aura ring
    ctx.beginPath();
    ctx.arc(0, -10, 120, 0, Math.PI * 2);
    ctx.fillStyle = "rgba(94, 234, 212, 0.08)";
    ctx.fill();
    ctx.lineWidth = 2;
    ctx.strokeStyle = state.expression === "smug" ? "#f59e0b" : "#5eead4";
    ctx.stroke();

    // Head
    ctx.beginPath();
    ctx.arc(0, -15, 72, 0, Math.PI * 2);
    ctx.fillStyle = "#192338";
    ctx.fill();
    ctx.strokeStyle = "#60a5fa";
    ctx.stroke();

    // Eyes
    ctx.fillStyle = "#e6edf7";
    if (state.expression === "smug") {
      ctx.fillRect(-36, -28, 22, 5);
      ctx.fillRect(14, -28, 22, 5);
    } else {
      ctx.beginPath();
      ctx.arc(-25, -24, 7, 0, Math.PI * 2);
      ctx.arc(25, -24, 7, 0, Math.PI * 2);
      ctx.fill();
    }

    // Mouth
    ctx.beginPath();
    ctx.strokeStyle = "#5eead4";
    ctx.lineWidth = 3;
    if (state.expression === "smug") {
      ctx.moveTo(-16, 12);
      ctx.quadraticCurveTo(6, 20, 22, 6);
    } else if (state.systemState === "speaking" || state.mouthOpen > 0.05) {
      const aperture = 4 + state.mouthOpen * 14;
      ctx.ellipse(0, 14, 12, aperture, 0, 0, Math.PI * 2);
    } else {
      ctx.moveTo(-14, 14);
      ctx.quadraticCurveTo(0, 22, 14, 14);
    }
    ctx.stroke();

    ctx.restore();
    requestAnimationFrame(drawLive2DFallback);
  }

  function loadLocalScript(src) {
    return new Promise((resolve, reject) => {
      const existing = document.querySelector(`script[src="${src}"]`);
      if (existing) {
        resolve();
        return;
      }
      const s = document.createElement("script");
      s.src = src;
      s.async = true;
      s.onload = () => resolve();
      s.onerror = () => reject(new Error(`Failed to load ${src}`));
      document.head.appendChild(s);
    });
  }

  async function initLive2DMode() {
    if (state.live2dModels.length > 0 && window.PIXI) {
      try {
        if (!window.Live2DCubismCore) {
          await loadLocalScript("/vendor/live2dcubismcore.min.js");
        }
        if (window.Live2DCubismCore && !window.PIXI.live2d) {
          await loadLocalScript("/vendor/pixi-live2d-display-cubism4.min.js");
        }
      } catch (_err) {
        els.live2dStatus.textContent = "Live2D Cubism Core missing under /vendor/ — safe fallback";
        requestAnimationFrame(drawLive2DFallback);
        return;
      }
    }

    if (state.live2dModels.length > 0 && window.PIXI && window.PIXI.live2d) {
      try {
        const modelInfo = state.live2dModels[0];
        if (!state.live2dApp) {
          state.live2dApp = new window.PIXI.Application({
            view: els.live2dCanvas,
            autoStart: true,
            backgroundAlpha: 0,
            width: 420,
            height: 480,
          });
        }
        state.live2dModel = await window.PIXI.live2d.Live2DModel.from(modelInfo.url);
        state.live2dApp.stage.removeChildren();
        state.live2dApp.stage.addChild(state.live2dModel);
        els.live2dStatus.textContent = `Live2D Rig: ${modelInfo.name}`;
        return;
      } catch (_err) {
        els.live2dStatus.textContent = "Live2D rig load failed — using safe canvas fallback";
      }
    } else {
      const pixiVer = window.PIXI ? `PIXI v${window.PIXI.VERSION}` : "Canvas";
      els.live2dStatus.textContent = `Live2D Loader Ready (${pixiVer}, no .model3.json rig — safe fallback)`;
    }
    requestAnimationFrame(drawLive2DFallback);
  }

  function setAvatarMode(mode) {
    state.avatarMode = mode === "live2d" ? "live2d" : "pack";
    const isLive2D = state.avatarMode === "live2d";
    els.packRenderer.hidden = isLive2D;
    els.live2dRenderer.hidden = !isLive2D;
    if (isLive2D) {
      initLive2DMode();
    }
  }

  function appendMessage(role, text, metaText) {
    const wrapper = document.createElement("div");
    wrapper.className = `msg ${role}`;

    const ts = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    const meta = document.createElement("div");
    meta.className = "msg-meta";
    const baseLabel = metaText || (role === "user" ? "You" : "LEO");
    meta.textContent = `${baseLabel} · ${ts}`;

    const body = document.createElement("div");
    body.className = "msg-body";
    body.textContent = text;

    wrapper.appendChild(meta);
    wrapper.appendChild(body);
    els.chatLog.appendChild(wrapper);
    els.chatLog.scrollTop = els.chatLog.scrollHeight;
  }

  function setMouthOpen(val) {
    const clamped = Math.max(0, Math.min(1, Number(val) || 0));
    state.mouthOpen = clamped;
    document.documentElement.style.setProperty("--mouth-open", clamped.toFixed(3));
    if (state.live2dModel && state.live2dModel.internalModel && state.live2dModel.internalModel.coreModel) {
      try {
        state.live2dModel.internalModel.coreModel.setParameterValueById("ParamMouthOpenY", clamped);
      } catch (_err) {}
    }
  }

  function stopPlayback() {
    state.playbackGen += 1;
    if (state.activeAudioEl) {
      try {
        state.activeAudioEl.pause();
        state.activeAudioEl.currentTime = 0;
      } catch (_err) {}
      state.activeAudioEl = null;
    }
    if (state.activeAudioSource) {
      try { state.activeAudioSource.stop(); } catch (_err) {}
      state.activeAudioSource = null;
    }
    if ("speechSynthesis" in window) {
      try { window.speechSynthesis.cancel(); } catch (_err) {}
    }
    setMouthOpen(0);
    if (state.systemState === "speaking") {
      setSystemState("idle");
    }
  }

  function chunkTextSentences(text, maxChars = 170) {
    const clean = String(text || "").replace(EXPR_TAG_RE, "").replace(/\s{2,}/g, " ").trim();
    if (!clean) return [];
    const sentences = clean.split(/(?<=[.!?])\s+/).filter(Boolean);
    const chunks = [];
    let current = "";
    for (const s of sentences) {
      if (!current) current = s;
      else if (current.length + 1 + s.length <= maxChars) current += " " + s;
      else { chunks.push(current); current = s; }
    }
    if (current) chunks.push(current);
    return chunks;
  }

  async function fetchTtsChunk(chunkText) {
    const resp = await fetch("/api/tts/chunk", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: chunkText }),
    });
    return resp.json();
  }

  // Single audio playback function enforcing ?mute=1 and driving Web Audio lip-sync
  async function playAudioChunk(chunkInfo, chunkText, gen) {
    if (state.muted || new URLSearchParams(window.location.search).get("mute") === "1") {
      return;
    }
    if (gen !== state.playbackGen) return;

    if (!chunkInfo || !chunkInfo.url || chunkInfo.engine === "web_speech") {
      if ("speechSynthesis" in window) {
        await new Promise((resolve) => {
          const utter = new SpeechSynthesisUtterance(chunkText);
          utter.onend = resolve;
          utter.onerror = resolve;
          window.speechSynthesis.speak(utter);
        });
      }
      return;
    }

    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return;
    if (!state.audioCtx) state.audioCtx = new AudioCtx();
    if (state.audioCtx.state === "suspended") await state.audioCtx.resume();

    // Route through HTMLAudioElement when output device selection (setSinkId) is available
    const audioEl = new Audio(chunkInfo.url);
    audioEl.crossOrigin = "anonymous";
    let usedSinkId = false;
    if (state.selectedOutputId && typeof audioEl.setSinkId === "function") {
      try {
        await audioEl.setSinkId(state.selectedOutputId);
        usedSinkId = true;
      } catch (err) {
        console.warn("[Audio] setSinkId failed, using default output:", err);
      }
    }

    if (usedSinkId) {
      state.activeAudioEl = audioEl;
      let playing = true;
      let analyser = null;
      try {
        const elSrc = state.audioCtx.createMediaElementSource(audioEl);
        analyser = state.audioCtx.createAnalyser();
        analyser.fftSize = 256;
        elSrc.connect(analyser);
        analyser.connect(state.audioCtx.destination);
      } catch (_err) {
        analyser = null;
      }
      const bins = analyser ? new Uint8Array(analyser.frequencyBinCount) : null;
      function tickElLipSync() {
        if (!playing || gen !== state.playbackGen) {
          setMouthOpen(0);
          return;
        }
        if (analyser && bins) {
          analyser.getByteTimeDomainData(bins);
          let sumSq = 0;
          for (let i = 0; i < bins.length; i++) {
            const norm = (bins[i] - 128) / 128;
            sumSq += norm * norm;
          }
          setMouthOpen(Math.min(1, Math.sqrt(sumSq / bins.length) * 4.5));
        } else {
          setMouthOpen(0.35 + Math.random() * 0.25);
        }
        requestAnimationFrame(tickElLipSync);
      }
      await new Promise((resolve) => {
        audioEl.onended = () => {
          playing = false;
          state.activeAudioEl = null;
          setMouthOpen(0);
          resolve();
        };
        audioEl.onerror = () => {
          playing = false;
          state.activeAudioEl = null;
          setMouthOpen(0);
          resolve();
        };
        audioEl.play().then(() => requestAnimationFrame(tickElLipSync)).catch(() => resolve());
      });
      return;
    }

    const resp = await fetch(chunkInfo.url);
    const arrayBuf = await resp.arrayBuffer();
    if (gen !== state.playbackGen) return;

    const audioBuf = await state.audioCtx.decodeAudioData(arrayBuf);
    if (gen !== state.playbackGen) return;

    const src = state.audioCtx.createBufferSource();
    src.buffer = audioBuf;
    const analyser = state.audioCtx.createAnalyser();
    analyser.fftSize = 256;
    src.connect(analyser);
    analyser.connect(state.audioCtx.destination);

    state.activeAudioSource = src;
    const bins = new Uint8Array(analyser.frequencyBinCount);
    let playing = true;

    function tickLipSync() {
      if (!playing || gen !== state.playbackGen) {
        setMouthOpen(0);
        return;
      }
      analyser.getByteTimeDomainData(bins);
      let sumSq = 0;
      for (let i = 0; i < bins.length; i++) {
        const norm = (bins[i] - 128) / 128;
        sumSq += norm * norm;
      }
      const rms = Math.sqrt(sumSq / bins.length);
      setMouthOpen(Math.min(1, rms * 4.5));
      requestAnimationFrame(tickLipSync);
    }

    await new Promise((resolve) => {
      src.onended = () => {
        playing = false;
        state.activeAudioSource = null;
        setMouthOpen(0);
        resolve();
      };
      src.start(0);
      requestAnimationFrame(tickLipSync);
    });
  }

  async function speakReply(cleanText) {
    if (state.muted || new URLSearchParams(window.location.search).get("mute") === "1") {
      return;
    }
    const chunks = chunkTextSentences(cleanText, 170);
    if (chunks.length === 0) return;

    const gen = ++state.playbackGen;
    state.prefetchLog = [];
    setSystemState("speaking");

    let nextPromise = fetchTtsChunk(chunks[0]);
    for (let i = 0; i < chunks.length; i++) {
      if (gen !== state.playbackGen) break;
      const currentInfo = await nextPromise;
      if (i + 1 < chunks.length) {
        state.prefetchLog.push(`prefetched:${i + 1}`);
        nextPromise = fetchTtsChunk(chunks[i + 1]);
      }
      await playAudioChunk(currentInfo, chunks[i], gen);
    }
    if (gen === state.playbackGen) {
      setSystemState("idle");
    }
  }

  function handleAssistantReply(rawReply, metaText) {
    const { cleanText, expression } = parseAndStripExpression(rawReply);
    if (expression) {
      applyExpression(expression);
    }
    const finalText = cleanText || rawReply;
    appendMessage("assistant", finalText, metaText);
    speakReply(finalText);
  }

  async function refreshHealth() {
    try {
      const resp = await fetch("/health");
      const data = await resp.json();
      els.brainPill.textContent = `brain: ${data.active_brain || "unknown"}`;
      if (els.pcPill) {
        const pcOnline = Boolean(data.pc_node && data.pc_node.online);
        els.pcPill.textContent = `pc: ${pcOnline ? "online" : "offline"}`;
      }
      els.healthDot.classList.toggle("online", Boolean(data.reachable));
    } catch (_err) {
      els.brainPill.textContent = "brain: offline";
      if (els.pcPill) els.pcPill.textContent = "pc: --";
      els.healthDot.classList.remove("online");
    }
  }

  async function loadAvatars() {
    try {
      const resp = await fetch("/api/avatars");
      const data = await resp.json();
      state.packs = data.packs || [];
      state.live2dModels = data.live2d_models || [];

      els.packSelect.innerHTML = "";
      for (const pack of state.packs) {
        const opt = document.createElement("option");
        opt.value = pack.id;
        opt.textContent = pack.name;
        els.packSelect.appendChild(opt);
      }

      if (state.packs.length > 0) {
        state.activePack = state.packs[0];
        applyExpression("idle");
      }
    } catch (_err) {
      // Keep default sprite if /api/avatars fails.
    }
  }

  els.avatarModeSelect.addEventListener("change", (e) => setAvatarMode(e.target.value));
  els.packSelect.addEventListener("change", (e) => {
    const found = state.packs.find((p) => p.id === e.target.value);
    if (found) {
      state.activePack = found;
      applyExpression(state.expression);
    }
  });
  els.stateTestSelect.addEventListener("change", (e) => setSystemState(e.target.value));

  els.chatForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const message = els.chatInput.value.trim();
    if (!message) return;

    els.chatInput.value = "";
    els.sendBtn.disabled = true;
    appendMessage("user", message, "You");
    setSystemState("thinking");

    try {
      const resp = await fetch("/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message }),
      });
      const data = await resp.json();
      if (!resp.ok) {
        appendMessage("assistant", data.error || "Request failed.", "System");
        setSystemState("idle");
        return;
      }

      setSystemState("speaking");
      handleAssistantReply(data.reply || "", `LEO · ${data.latency_s ?? "?"}s`);
      setTimeout(() => setSystemState("idle"), 1600);
    } catch (_err) {
      appendMessage("assistant", "Failed to reach Hub server.", "System");
      setSystemState("idle");
    } finally {
      els.sendBtn.disabled = false;
      els.chatInput.focus();
    }
  });

  let micStream = null;
  let micCtx = null;
  let micProcessor = null;
  let micWorkletUrl = null;
  let recordedPcm = [];
  let isRecording = false;
  let silenceTimer = null;
  let heardSpeech = false;
  let recordedPeak = 0;
  let recordedPeakRms = 0;
  let activeMicLabel = "";
  let voiceCfg = { silence_ms: 700, finish_ms: 900 };

  function setMicMeter(rms) {
    const pct = Math.min(100, Math.round(rms * 500));
    if (els.micMeterFill) els.micMeterFill.style.width = `${pct}%`;
    if (els.pttMeterFill) els.pttMeterFill.style.width = `${pct}%`;
  }

  async function refreshAudioDevices() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.enumerateDevices) return;
    try {
      const devices = await navigator.mediaDevices.enumerateDevices();
      const inputs = devices.filter((d) => d.kind === "audioinput");
      const outputs = devices.filter((d) => d.kind === "audiooutput");

      if (els.micDeviceSelect) {
        els.micDeviceSelect.innerHTML = '<option value="">System Default Microphone</option>';
        inputs.forEach((d, idx) => {
          const opt = document.createElement("option");
          opt.value = d.deviceId;
          opt.textContent = d.label || `Microphone ${idx + 1}`;
          els.micDeviceSelect.appendChild(opt);
        });
        els.micDeviceSelect.value = state.selectedMicId || "";
      }

      if (els.outputDeviceSelect) {
        els.outputDeviceSelect.innerHTML = '<option value="">System Default Output</option>';
        outputs.forEach((d, idx) => {
          const opt = document.createElement("option");
          opt.value = d.deviceId;
          opt.textContent = d.label || `Speaker / Output ${idx + 1}`;
          els.outputDeviceSelect.appendChild(opt);
        });
        els.outputDeviceSelect.value = state.selectedOutputId || "";
      }
    } catch (err) {
      console.warn("[Audio] enumerateDevices failed:", err);
    }
  }

  if (els.micDeviceSelect) {
    els.micDeviceSelect.addEventListener("change", (e) => {
      state.selectedMicId = e.target.value;
      localStorage.setItem("leo_mic_device_id", state.selectedMicId);
    });
  }
  if (els.outputDeviceSelect) {
    els.outputDeviceSelect.addEventListener("change", (e) => {
      state.selectedOutputId = e.target.value;
      localStorage.setItem("leo_output_device_id", state.selectedOutputId);
    });
  }
  if (navigator.mediaDevices && navigator.mediaDevices.addEventListener) {
    navigator.mediaDevices.addEventListener("devicechange", refreshAudioDevices);
  }
  refreshAudioDevices();

  function encodeWav16kMono(samples, sampleRate) {
    const ratio = sampleRate / 16000;
    const outLen = Math.max(1, Math.floor(samples.length / ratio));
    const buffer = new ArrayBuffer(44 + outLen * 2);
    const view = new DataView(buffer);
    const writeStr = (off, str) => { for (let i = 0; i < str.length; i++) view.setUint8(off + i, str.charCodeAt(i)); };
    writeStr(0, "RIFF");
    view.setUint32(4, 36 + outLen * 2, true);
    writeStr(8, "WAVE");
    writeStr(12, "fmt ");
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, 16000, true);
    view.setUint32(28, 32000, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    writeStr(36, "data");
    view.setUint32(40, outLen * 2, true);
    // Box-averaging resample to avoid aliasing when downsampling 48 kHz -> 16 kHz
    for (let i = 0; i < outLen; i++) {
      const start = Math.floor(i * ratio);
      const end = Math.min(samples.length, Math.max(start + 1, Math.floor((i + 1) * ratio)));
      let acc = 0;
      for (let j = start; j < end; j++) acc += samples[j] || 0;
      const s = Math.max(-1, Math.min(1, acc / (end - start)));
      view.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7FFF, true);
    }
    return new Blob([buffer], { type: "audio/wav" });
  }

  async function stopRecordingAndTranscribe() {
    if (!isRecording) return;
    isRecording = false;
    clearTimeout(silenceTimer);
    els.pttBtn.classList.remove("listening");
    setMicMeter(0);
    if (micProcessor) {
      try { micProcessor.disconnect(); } catch (_err) {}
      micProcessor = null;
    }
    if (micStream) {
      micStream.getTracks().forEach((t) => t.stop());
      micStream = null;
    }
    const sampleRate = micCtx ? micCtx.sampleRate : 48000;
    if (micCtx) {
      try { await micCtx.close(); } catch (_err) {}
      micCtx = null;
    }
    if (micWorkletUrl) {
      URL.revokeObjectURL(micWorkletUrl);
      micWorkletUrl = null;
    }

    const totalLen = recordedPcm.reduce((acc, a) => acc + a.length, 0);
    console.info(
      `[STT] Captured mic="${activeMicLabel}" sr=${sampleRate} samples=${totalLen} ` +
      `peak=${recordedPeak.toFixed(4)} peakRms=${recordedPeakRms.toFixed(4)} heardSpeech=${heardSpeech}`
    );

    if (totalLen === 0) {
      appendMessage("assistant", "Didn't catch any audio — check your mic and try again.", "System");
      setSystemState("idle");
      return;
    }
    const merged = new Float32Array(totalLen);
    let offset = 0;
    for (const chunk of recordedPcm) { merged.set(chunk, offset); offset += chunk.length; }
    recordedPcm = [];

    const wavBlob = encodeWav16kMono(merged, sampleRate);
    setSystemState("thinking");
    try {
      const resp = await fetch("/api/stt", { method: "POST", body: wavBlob });
      const data = await resp.json().catch(() => ({}));
      console.info("[STT] Server response:", data);
      if (!resp.ok) {
        appendMessage("assistant", data.error || `Voice transcription failed (HTTP ${resp.status}).`, "System");
        setSystemState("idle");
        return;
      }
      if (data.interrupt) {
        stopPlayback();
        appendMessage("assistant", "Playback interrupted.", "System");
        setSystemState("idle");
        return;
      }
      if (data.text) {
        if (state.wakeWordEnabled && !/\b(hey leo|leo)\b/i.test(data.text)) {
          setSystemState("idle");
          return;
        }
        els.chatInput.value = data.text.replace(/\b(hey leo|leo)\b/gi, "").trim();
        els.chatForm.dispatchEvent(new Event("submit"));
      } else {
        const dbg = data.debug ? ` (peak=${data.debug.peak}, dur=${data.debug.duration_s}s)` : "";
        appendMessage(
          "assistant",
          `Didn't catch anything${dbg} — check your selected Microphone Input in Settings or speak closer to the mic.`,
          "System"
        );
        setSystemState("idle");
      }
    } catch (_err) {
      appendMessage("assistant", "Voice transcription request failed — check that the Hub server is running.", "System");
      setSystemState("idle");
    }
  }

  function handleMicFrame(input) {
    if (!isRecording) return;
    recordedPcm.push(new Float32Array(input));
    let peak = 0;
    let sumSq = 0;
    for (let i = 0; i < input.length; i++) {
      const v = input[i];
      const av = Math.abs(v);
      if (av > peak) peak = av;
      sumSq += v * v;
    }
    const rms = Math.sqrt(sumSq / input.length);
    if (peak > recordedPeak) recordedPeak = peak;
    if (rms > recordedPeakRms) recordedPeakRms = rms;
    setMicMeter(rms);

    const pauseTimeoutMs = Math.max((voiceCfg.finish_ms || 900) + (voiceCfg.silence_ms || 700), 2200);
    if (peak > 0.015) {
      heardSpeech = true;
      clearTimeout(silenceTimer);
      silenceTimer = setTimeout(stopRecordingAndTranscribe, pauseTimeoutMs);
    }
  }

  async function startRecording() {
    if (isRecording) return;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      appendMessage("assistant", "Microphone API unavailable in this browser context.", "System");
      return;
    }
    stopPlayback();
    recordedPcm = [];
    heardSpeech = false;
    recordedPeak = 0;
    recordedPeakRms = 0;

    try {
      const constraint = state.selectedMicId
        ? { audio: { deviceId: { exact: state.selectedMicId } } }
        : { audio: true };
      micStream = await navigator.mediaDevices.getUserMedia(constraint);
    } catch (err) {
      if (state.selectedMicId) {
        console.warn("[Audio] Selected mic unavailable, falling back to default:", err);
        try {
          micStream = await navigator.mediaDevices.getUserMedia({ audio: true });
        } catch (_err2) {
          appendMessage("assistant", "Microphone unavailable or permission denied.", "System");
          setSystemState("idle");
          return;
        }
      } else {
        appendMessage("assistant", "Microphone unavailable or permission denied.", "System");
        setSystemState("idle");
        return;
      }
    }

    const track = micStream.getAudioTracks()[0];
    activeMicLabel = track ? track.label : "unknown";
    await refreshAudioDevices();

    isRecording = true;
    els.pttBtn.classList.add("listening");
    setSystemState("listening");

    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    micCtx = new AudioCtx();
    console.info(`[STT] Listening on mic="${activeMicLabel}" sampleRate=${micCtx.sampleRate}`);
    const src = micCtx.createMediaStreamSource(micStream);

    if (micCtx.audioWorklet && window.AudioWorkletNode) {
      const workletCode = `
        class LeoCaptureProcessor extends AudioWorkletProcessor {
          process(inputs) {
            const ch = inputs[0] && inputs[0][0];
            if (ch && ch.length) this.port.postMessage(ch);
            return true;
          }
        }
        registerProcessor("leo-capture-processor", LeoCaptureProcessor);
      `;
      micWorkletUrl = URL.createObjectURL(new Blob([workletCode], { type: "application/javascript" }));
      await micCtx.audioWorklet.addModule(micWorkletUrl);
      const node = new AudioWorkletNode(micCtx, "leo-capture-processor");
      node.port.onmessage = (ev) => handleMicFrame(ev.data);
      src.connect(node);
      node.connect(micCtx.destination);
      micProcessor = node;
    } else {
      const node = micCtx.createScriptProcessor(4096, 1, 1);
      node.onaudioprocess = (ev) => handleMicFrame(ev.inputBuffer.getChannelData(0));
      src.connect(node);
      node.connect(micCtx.destination);
      micProcessor = node;
    }

    // Generous initial window before cutting off if user hasn't started speaking yet
    silenceTimer = setTimeout(stopRecordingAndTranscribe, 4500);
  }

  els.muteBtn.textContent = `Mute: ${state.muted ? "On" : "Off"}`;
  els.muteBtn.classList.toggle("active", state.muted);
  els.muteBtn.addEventListener("click", () => {
    state.muted = !state.muted;
    els.muteBtn.textContent = `Mute: ${state.muted ? "On" : "Off"}`;
    els.muteBtn.classList.toggle("active", state.muted);
    if (state.muted) stopPlayback();
  });

  els.wakeBtn.addEventListener("click", () => {
    state.wakeWordEnabled = !state.wakeWordEnabled;
    els.wakeBtn.textContent = `Wake: ${state.wakeWordEnabled ? "On" : "Off"}`;
    els.wakeBtn.classList.toggle("active", state.wakeWordEnabled);
  });

  els.stopAudioBtn.addEventListener("click", stopPlayback);
  els.powerOffBtn.addEventListener("click", () => {
    els.shutdownModal.hidden = false;
  });
  const closeShutdownModal = () => { els.shutdownModal.hidden = true; };
  els.cancelShutdownBtn.addEventListener("click", closeShutdownModal);
  els.cancelShutdownBtn2.addEventListener("click", closeShutdownModal);
  els.confirmShutdownBtn.addEventListener("click", async () => {
    els.confirmShutdownBtn.disabled = true;
    stopPlayback();
    const stopPc = Boolean(els.shutdownPcToggle.checked);
    try {
      const resp = await fetch("/api/system/shutdown", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ shutdown_pc_node: stopPc }),
      });
      const data = await resp.json().catch(() => ({}));
      els.shutdownModal.hidden = true;
      els.offlineDetail.textContent = stopPc
        ? (data.pc_node && data.pc_node.ok
          ? "Hub server and PC node have stopped cleanly."
          : "Hub server stopped cleanly (PC node was offline or unchanged).")
        : "The Hub server has stopped cleanly. You can close this window.";
      els.offlineOverlay.hidden = false;
      els.healthDot.classList.remove("online");
      setTimeout(() => { try { window.close(); } catch (_err) {} }, 250);
    } catch (_err) {
      els.shutdownModal.hidden = true;
      els.offlineDetail.textContent = "Hub server stopped or unreachable.";
      els.offlineOverlay.hidden = false;
    }
  });
  els.pttBtn.addEventListener("click", () => {
    if (isRecording) stopRecordingAndTranscribe();
    else startRecording();
  });

  async function refreshVoiceProfiles(selectedId) {
    if (!els.vsVoiceSelect) return;
    try {
      const resp = await fetch("/api/tts/voices");
      const data = await resp.json();
      const voices = Array.isArray(data.voices) ? data.voices : [];
      els.vsVoiceSelect.innerHTML = "";

      if (!data.ok || voices.length === 0) {
        const opt = document.createElement("option");
        opt.value = selectedId || "";
        opt.textContent = selectedId ? `${selectedId} (offline — manual)` : "VoiceStudio offline (use manual ID)";
        els.vsVoiceSelect.appendChild(opt);
        if (els.vsStatus && !data.ok) {
          els.vsStatus.textContent = data.error || "VoiceStudio offline";
        }
        return;
      }

      // Show custom profiles first (e.g. Lia (d21fc5c1)), then OpenAI aliases
      const sorted = [...voices].sort((a, b) => {
        const pa = a.type === "profile" ? 0 : 1;
        const pb = b.type === "profile" ? 0 : 1;
        return pa - pb;
      });
      for (const v of sorted) {
        const vid = v.voice_id || v.id || "";
        if (!vid) continue;
        const opt = document.createElement("option");
        opt.value = vid;
        opt.textContent = v.name ? `${v.name} (${vid})` : vid;
        els.vsVoiceSelect.appendChild(opt);
      }
      if (selectedId) {
        const exists = Array.from(els.vsVoiceSelect.options).some((o) => o.value === selectedId);
        if (!exists) {
          const custom = document.createElement("option");
          custom.value = selectedId;
          custom.textContent = `${selectedId} (custom)`;
          els.vsVoiceSelect.prepend(custom);
        }
        els.vsVoiceSelect.value = selectedId;
      }
      if (els.vsStatus && data.voices.length > 0) {
        els.vsStatus.textContent = `${voices.length} voices loaded`;
      }
    } catch (_err) {
      if (els.vsStatus) els.vsStatus.textContent = "Failed to load voices";
    }
  }

  async function loadVoiceConfig() {
    try {
      const resp = await fetch("/api/voice/config");
      const c = await resp.json();
      voiceCfg = c;
      if (els.ttsEngineSelect && c.tts_engine) els.ttsEngineSelect.value = c.tts_engine;
      if (els.vsUrlInput && c.voicestudio_url) els.vsUrlInput.value = c.voicestudio_url;
      if (els.vsTimeoutInput && c.voicestudio_timeout_s) els.vsTimeoutInput.value = String(c.voicestudio_timeout_s);
      if (els.vsVoiceInput) els.vsVoiceInput.value = c.voicestudio_voice || "";
      if (els.vsStatus && c.last_fallback_reason) {
        els.vsStatus.textContent = `Fallback active: ${c.last_fallback_reason}`;
      }
      await refreshVoiceProfiles(c.voicestudio_voice || "");
    } catch (_err) {}
  }

  if (els.vsVoiceSelect) {
    els.vsVoiceSelect.addEventListener("change", (e) => {
      if (els.vsVoiceInput && e.target.value) {
        els.vsVoiceInput.value = e.target.value;
      }
    });
  }
  if (els.vsRefreshBtn) {
    els.vsRefreshBtn.addEventListener("click", () => {
      const cur = (els.vsVoiceInput && els.vsVoiceInput.value.trim()) || (els.vsVoiceSelect && els.vsVoiceSelect.value) || "";
      refreshVoiceProfiles(cur);
    });
  }
  if (els.vsSaveBtn) {
    els.vsSaveBtn.addEventListener("click", async () => {
      const voiceId = (els.vsVoiceInput && els.vsVoiceInput.value.trim()) || (els.vsVoiceSelect && els.vsVoiceSelect.value) || "default";
      const payload = {
        tts_engine: els.ttsEngineSelect ? els.ttsEngineSelect.value : "sapi_cpu",
        voicestudio_url: els.vsUrlInput ? els.vsUrlInput.value.trim() : "http://127.0.0.1:3900",
        voicestudio_voice: voiceId,
        voicestudio_timeout_s: els.vsTimeoutInput ? Number(els.vsTimeoutInput.value) || 30 : 30,
      };
      try {
        const resp = await fetch("/api/voice/config", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) {
          if (els.vsStatus) els.vsStatus.textContent = data.error || `Save failed (HTTP ${resp.status})`;
          return;
        }
        voiceCfg = { ...voiceCfg, ...data };
        if (els.vsStatus) {
          els.vsStatus.textContent = data.last_fallback_reason
            ? `Saved (fallback: ${data.last_fallback_reason})`
            : `Saved · ${data.tts_engine} (${data.voicestudio_voice})`;
        }
      } catch (_err) {
        if (els.vsStatus) els.vsStatus.textContent = "Save failed — server unreachable";
      }
    });
  }

  async function refreshBrainModels() {
    if (!els.brainModelSelect) return;
    try {
      const resp = await fetch("/api/brain/models");
      const data = await resp.json();
      const models = Array.isArray(data.models) ? data.models : [];
      const current = data.current_model || "";
      els.brainModelSelect.innerHTML = "";

      if (models.length === 0) {
        const opt = document.createElement("option");
        opt.value = current;
        opt.textContent = current || "No models found";
        els.brainModelSelect.appendChild(opt);
      } else {
        for (const m of models) {
          const opt = document.createElement("option");
          opt.value = m;
          opt.textContent = m;
          els.brainModelSelect.appendChild(opt);
        }
        if (current && !models.includes(current)) {
          const custom = document.createElement("option");
          custom.value = current;
          custom.textContent = `${current} (configured)`;
          els.brainModelSelect.prepend(custom);
        }
        if (current) els.brainModelSelect.value = current;
      }
      if (els.brainStatus) {
        els.brainStatus.textContent = data.ok
          ? `${models.length} model${models.length === 1 ? "" : "s"} · ${data.active_brain}`
          : (data.error || "Failed to list models");
      }
    } catch (_err) {
      if (els.brainStatus) els.brainStatus.textContent = "Failed to load models";
    }
  }

  if (els.brainRefreshBtn) {
    els.brainRefreshBtn.addEventListener("click", refreshBrainModels);
  }
  if (els.brainSaveBtn) {
    els.brainSaveBtn.addEventListener("click", async () => {
      const model = els.brainModelSelect ? els.brainModelSelect.value : "";
      if (!model) return;
      els.brainSaveBtn.disabled = true;
      try {
        const resp = await fetch("/api/brain/config", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ model }),
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) {
          if (els.brainStatus) els.brainStatus.textContent = data.error || `Save failed (HTTP ${resp.status})`;
          return;
        }
        if (els.brainStatus) {
          els.brainStatus.textContent = data.unloaded
            ? `Saved · ${data.model} (unloaded ${data.unloaded})`
            : `Saved · ${data.model}`;
        }
        refreshHealth();
      } catch (_err) {
        if (els.brainStatus) els.brainStatus.textContent = "Save failed — server unreachable";
      } finally {
        els.brainSaveBtn.disabled = false;
      }
    });
  }

  refreshBrainModels();
  loadVoiceConfig();

  // Expose deterministic hooks for verification and Stage 4+ wiring
  window.ProjectY = {
    setSystemState,
    applyExpression,
    setAvatarMode,
    parseAndStripExpression,
    handleAssistantReply,
    speakReply,
    stopPlayback,
    setMouthOpen,
    chunkTextSentences,
    getState: () => ({ ...state }),
  };

  function applyThemeTokens(tokens) {
    if (!tokens) return;
    if (tokens.accent) document.documentElement.style.setProperty("--accent", tokens.accent);
    if (tokens.accent2) document.documentElement.style.setProperty("--accent-2", tokens.accent2);
  }

  function renderSliders() {
    const traits = (quizState.profile && quizState.profile.traits) || {
      warmth: 50, playfulness: 50, directness: 50, curiosity: 50, energy: 50,
    };
    els.slidersGrid.innerHTML = "";
    for (const [key, val] of Object.entries(traits)) {
      const wrap = document.createElement("label");
      wrap.className = "slider-item";
      const head = document.createElement("span");
      head.textContent = `${key}: ${val}`;
      const input = document.createElement("input");
      input.type = "range";
      input.min = "0";
      input.max = "100";
      input.value = String(val);
      input.addEventListener("input", () => {
        head.textContent = `${key}: ${input.value}`;
      });
      input.addEventListener("change", async () => {
        await saveTraits({ [key]: Number(input.value) }, els.themeSelect.value);
      });
      wrap.appendChild(head);
      wrap.appendChild(input);
      els.slidersGrid.appendChild(wrap);
    }
  }

  async function saveTraits(traitsUpdate, themeId) {
    try {
      const resp = await fetch("/api/personality/traits", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ traits: traitsUpdate, theme: themeId }),
      });
      if (!resp.ok) return;
      const data = await resp.json();
      quizState.profile = data.profile;
      applyThemeTokens(data.profile.theme_tokens);
    } catch (_err) {}
  }

  function renderQuizRound() {
    const r = quizState.round;
    const roundQs = quizState.questions.filter((q) => q.round === r);
    const title = roundQs[0] ? roundQs[0].round_title : `Round ${r}`;
    els.quizTitle.textContent = `Round ${r}: ${title}`;
    els.quizSubtitle.textContent = `Round ${r} of 5 · 10 questions per round`;
    els.quizPrevBtn.disabled = r === 1;
    els.quizNextBtn.textContent = r === 5 ? "Finish & Compile" : "Next Round";

    const answeredCount = quizState.answers.filter((a) => a !== null).length;
    els.quizProgress.textContent = `${answeredCount} / 50 answered`;

    els.quizQuestions.innerHTML = "";
    for (const q of roundQs) {
      const card = document.createElement("div");
      card.className = "quiz-q";
      const qTitle = document.createElement("div");
      qTitle.className = "quiz-q-title";
      qTitle.textContent = `${q.id}. ${q.question}`;
      const opts = document.createElement("div");
      opts.className = "quiz-opts";
      q.options.forEach((optText, idx) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "quiz-opt" + (quizState.answers[q.id - 1] === idx ? " selected" : "");
        btn.textContent = optText;
        btn.addEventListener("click", () => {
          quizState.answers[q.id - 1] = idx;
          renderQuizRound();
        });
        opts.appendChild(btn);
      });
      card.appendChild(qTitle);
      card.appendChild(opts);
      els.quizQuestions.appendChild(card);
    }
  }

  async function submitQuiz() {
    const filled = quizState.answers.map((a) => (a === null ? 2 : a));
    const resp = await fetch("/api/personality/quiz", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ answers: filled }),
    });
    if (!resp.ok) return;
    const data = await resp.json();
    quizState.profile = data.profile;
    applyThemeTokens(data.profile.theme_tokens);
    if (data.profile.theme) els.themeSelect.value = data.profile.theme;
    renderSliders();
    els.quizModal.hidden = true;
    appendMessage("assistant", `Persona calibrated (${data.profile.prompt_word_count} words).`, "System");
  }

  async function loadPersonality() {
    try {
      const resp = await fetch("/api/personality");
      if (!resp.ok) return;
      const data = await resp.json();
      quizState.questions = data.questions || [];
      quizState.themes = data.themes || {};
      quizState.profile = data.profile || null;

      els.themeSelect.innerHTML = "";
      for (const [id, t] of Object.entries(quizState.themes)) {
        const opt = document.createElement("option");
        opt.value = id;
        opt.textContent = t.name;
        els.themeSelect.appendChild(opt);
      }

      if (quizState.profile) {
        if (quizState.profile.theme) els.themeSelect.value = quizState.profile.theme;
      } else {
        quizState.round = 1;
        renderQuizRound();
        els.quizModal.hidden = false;
      }
      renderSliders();
    } catch (_err) {}
  }

  els.openTraitsBtn.addEventListener("click", () => {
    els.traitsDrawer.hidden = !els.traitsDrawer.hidden;
  });
  els.closeTraitsBtn.addEventListener("click", () => {
    els.traitsDrawer.hidden = true;
  });
  els.themeSelect.addEventListener("change", () => saveTraits({}, els.themeSelect.value));
  els.openQuizBtn.addEventListener("click", () => {
    quizState.round = 1;
    renderQuizRound();
    els.quizModal.hidden = false;
  });
  els.closeQuizBtn.addEventListener("click", () => {
    els.quizModal.hidden = true;
  });
  els.quizPrevBtn.addEventListener("click", () => {
    if (quizState.round > 1) {
      quizState.round -= 1;
      renderQuizRound();
    }
  });
  els.quizNextBtn.addEventListener("click", () => {
    if (quizState.round < 5) {
      quizState.round += 1;
      renderQuizRound();
    } else {
      submitQuiz();
    }
  });
  els.resetQuizBtn.addEventListener("click", async () => {
    await fetch("/api/personality/reset", { method: "POST" });
    quizState.answers = new Array(50).fill(null);
    quizState.profile = null;
    quizState.round = 1;
    renderSliders();
    renderQuizRound();
    els.quizModal.hidden = false;
  });

  refreshHealth();
  loadAvatars();
  loadPersonality();
  setSystemState("idle");
})();
