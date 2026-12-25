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
  };

  const els = {
    healthDot: document.getElementById("health-dot"),
    brainPill: document.getElementById("brain-pill"),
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
    els.statePill.textContent = `state: ${normalized}`;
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
    } else if (state.systemState === "speaking") {
      ctx.ellipse(0, 14, 12, 7 + Math.abs(Math.sin(state.fallbackFrame * 3)) * 5, 0, 0, Math.PI * 2);
    } else {
      ctx.moveTo(-14, 14);
      ctx.quadraticCurveTo(0, 22, 14, 14);
    }
    ctx.stroke();

    ctx.restore();
    requestAnimationFrame(drawLive2DFallback);
  }

  async function initLive2DMode() {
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
      els.live2dStatus.textContent = "Live2D Loader Ready (no .model3.json rig — safe fallback)";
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

    const meta = document.createElement("div");
    meta.className = "msg-meta";
    meta.textContent = metaText || (role === "user" ? "You" : "Project Y");

    const body = document.createElement("div");
    body.className = "msg-body";
    body.textContent = text;

    wrapper.appendChild(meta);
    wrapper.appendChild(body);
    els.chatLog.appendChild(wrapper);
    els.chatLog.scrollTop = els.chatLog.scrollHeight;
  }

  function handleAssistantReply(rawReply, metaText) {
    const { cleanText, expression } = parseAndStripExpression(rawReply);
    if (expression) {
      applyExpression(expression);
    }
    appendMessage("assistant", cleanText || rawReply, metaText);
  }

  async function refreshHealth() {
    try {
      const resp = await fetch("/health");
      const data = await resp.json();
      els.brainPill.textContent = `brain: ${data.active_brain || "unknown"}`;
      els.healthDot.classList.toggle("online", Boolean(data.reachable));
    } catch (_err) {
      els.brainPill.textContent = "brain: offline";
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
      handleAssistantReply(data.reply || "", `Project Y · ${data.latency_s ?? "?"}s`);
      setTimeout(() => setSystemState("idle"), 1600);
    } catch (_err) {
      appendMessage("assistant", "Failed to reach Hub server.", "System");
      setSystemState("idle");
    } finally {
      els.sendBtn.disabled = false;
      els.chatInput.focus();
    }
  });

  // Expose deterministic hooks for verification and Stage 4+ wiring
  window.ProjectY = {
    setSystemState,
    applyExpression,
    setAvatarMode,
    parseAndStripExpression,
    handleAssistantReply,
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
        applyThemeTokens(quizState.profile.theme_tokens);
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
