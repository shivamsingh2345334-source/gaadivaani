/* ==========================================================================
 * GaadiVaani Frontend Engine (Vanilla JS — Zero Build Step)
 * - Layer 1 Client: Web Audio API AnalyserNode RMS Gate + Noise Guard (<0.75)
 * - Dual Mic Flows: Driver Stitching Mode + Fleet Owner Retrieval Q&A
 * - Highway Offline Queue (localStorage) + Auto Q1/Q2 Sync
 * - Real-Time SSE Terminal Stream (/api/logs/stream) + Web Audio Chime + TTS
 * ========================================================================== */

(function () {
  "use strict";

  const OFFLINE_STORAGE_KEY = "gaadivaani_offline_queue_v1";
  const CONFIDENCE_FLOOR = 0.75;
  const RMS_SPEECH_FLOOR = 0.014; // Suppresses silent/ultra-low ambient drift

  const ASSET_ICONS = {
    petrol: "⛽",
    diesel: "🛢️",
    toll: "🛣️",
    puncture: "🛞",
    repair: "🔧",
    palledari: "📦",
    challan: "🧾",
    dhaba_food: "🍛",
    detention: "⏱️",
    delivery: "✅",
    expense: "💰",
  };

  // Application State
  const state = {
    engineMode: "Zero-Key Local Mode",
    groqSttEnabled: false,
    activeTab: "driver",
    isOffline: false,
    isListening: false,
    listenTarget: "driver", // 'driver' | 'owner'
    lastOwnerAnswer: "",
    ledgerEntries: [],
    ledgerKpis: {
      total_expense_inr: 0,
      total_expense_formatted: "₹0",
      total_detention_hours: 0,
      deliveries_completed: 0,
    },
    activeDraft: null,
    draftPromptText: "",
    contextSnapshot: { status: "IDLE", active_draft: null },
    totalLogsCount: 0,
    maxUtteranceRms: 0,
  };

  // DOM Elements
  const el = {
    langSelect: document.getElementById("langSelect"),
    engineBadge: document.getElementById("engineBadge"),
    engineBadgeText: document.getElementById("engineBadgeText"),
    tabDriverBtn: document.getElementById("tabDriverBtn"),
    tabOwnerBtn: document.getElementById("tabOwnerBtn"),
    panelDriver: document.getElementById("panelDriver"),
    panelOwner: document.getElementById("panelOwner"),

    highwayBar: document.querySelector(".highway-bar"),
    offlineToggle: document.getElementById("offlineToggle"),
    networkStatusTitle: document.getElementById("networkStatusTitle"),
    networkStatusSub: document.getElementById("networkStatusSub"),
    offlineQueueBadge: document.getElementById("offlineQueueBadge"),
    flushOfflineBtn: document.getElementById("flushOfflineBtn"),

    micPulseRing: document.getElementById("micPulseRing"),
    driverMicBtn: document.getElementById("driverMicBtn"),
    micBtnLabel: document.getElementById("micBtnLabel"),
    micBtnSub: document.getElementById("micBtnSub"),
    waveformCanvas: document.getElementById("waveformCanvas"),
    rmsDbLabel: document.getElementById("rmsDbLabel"),
    rmsFill: document.getElementById("rmsFill"),
    noiseGuardBadge: document.getElementById("noiseGuardBadge"),
    liveTranscriptText: document.getElementById("liveTranscriptText"),
    confBadge: document.getElementById("confBadge"),

    alertBanner: document.getElementById("alertBanner"),
    alertBannerIcon: document.getElementById("alertBannerIcon"),
    alertBannerText: document.getElementById("alertBannerText"),

    draftCard: document.getElementById("draftCard"),
    draftStateBadge: document.getElementById("draftStateBadge"),
    draftTtlBadge: document.getElementById("draftTtlBadge"),
    draftCardBody: document.getElementById("draftCardBody"),
    draftActionRow: document.getElementById("draftActionRow"),
    confirmSaveBtn: document.getElementById("confirmSaveBtn"),
    editResetBtn: document.getElementById("editResetBtn"),

    recentCountLabel: document.getElementById("recentCountLabel"),
    driverRecentList: document.getElementById("driverRecentList"),

    kpiExpense: document.getElementById("kpiExpense"),
    kpiDetention: document.getElementById("kpiDetention"),
    kpiDeliveries: document.getElementById("kpiDeliveries"),
    ownerMicBtn: document.getElementById("ownerMicBtn"),
    ownerAnswerBox: document.getElementById("ownerAnswerBox"),
    ownerAnswerIntent: document.getElementById("ownerAnswerIntent"),
    ownerAnswerText: document.getElementById("ownerAnswerText"),
    replayOwnerTtsBtn: document.getElementById("replayOwnerTtsBtn"),
    whatsappCopyBtn: document.getElementById("whatsappCopyBtn"),
    resetSeedBtn: document.getElementById("resetSeedBtn"),
    clearLedgerBtn: document.getElementById("clearLedgerBtn"),
    ownerLedgerBody: document.getElementById("ownerLedgerBody"),

    terminalDrawer: document.getElementById("terminalDrawer"),
    sseStatusBadge: document.getElementById("sseStatusBadge"),
    q1Badge: document.getElementById("q1Badge"),
    q2Badge: document.getElementById("q2Badge"),
    q1Depth: document.getElementById("q1Depth"),
    q2Depth: document.getElementById("q2Depth"),
    q1Total: document.getElementById("q1Total"),
    q2Total: document.getElementById("q2Total"),
    burstBtn: document.getElementById("burstBtn"),
    clearLogsBtn: document.getElementById("clearLogsBtn"),
    closeDrawerBtn: document.getElementById("closeDrawerBtn"),
    contextStatusPill: document.getElementById("contextStatusPill"),
    contextJsonView: document.getElementById("contextJsonView"),
    terminalLogViewport: document.getElementById("terminalLogViewport"),
    mobileTerminalFab: document.getElementById("mobileTerminalFab"),
    fabLogCount: document.getElementById("fabLogCount"),
    toast: document.getElementById("toastNotification"),
  };

  // Web Audio & Speech Instances
  let audioCtx = null;
  let analyserNode = null;
  let micMediaStream = null;
  let mediaRecorder = null;
  let recordedChunks = [];
  let recognition = null;
  let idleWaveFrame = 0;
  let alertTimer = null;

  /* ======================================================================== */
  /* FORMATTING & SOUND HELPERS                                               */
  /* ======================================================================== */
  function formatInr(num) {
    if (num === null || num === undefined || isNaN(num)) return "—";
    const n = Math.round(Number(num));
    return "₹" + n.toLocaleString("en-IN");
  }

  function formatTimeShort(isoStr) {
    if (!isoStr) return "—";
    const d = new Date(isoStr);
    if (isNaN(d.getTime())) return isoStr;
    return d.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" });
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function showToast(msg) {
    el.toast.textContent = msg;
    el.toast.classList.remove("hidden");
    setTimeout(() => el.toast.classList.add("hidden"), 2800);
  }

  function showAlertBanner(message, isNoise = false) {
    if (alertTimer) clearTimeout(alertTimer);
    el.alertBanner.classList.remove("hidden", "noise");
    if (isNoise) el.alertBanner.classList.add("noise");
    el.alertBannerIcon.textContent = isNoise ? "🔊" : "🚫";
    el.alertBannerText.textContent = message;
    alertTimer = setTimeout(() => {
      el.alertBanner.classList.add("hidden");
    }, 5200);
  }

  function playSuccessChime() {
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return;
      const ctx = audioCtx || new Ctx();
      if (ctx.state === "suspended") ctx.resume();
      const notes = [523.25, 659.25, 783.99]; // C5 - E5 - G5 major triad
      notes.forEach((freq, idx) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = "triangle";
        osc.frequency.value = freq;
        const start = ctx.currentTime + idx * 0.09;
        gain.gain.setValueAtTime(0.001, start);
        gain.gain.exponentialRampToValueAtTime(0.18, start + 0.03);
        gain.gain.exponentialRampToValueAtTime(0.0001, start + 0.28);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(start);
        osc.stop(start + 0.3);
      });
    } catch (_) {
      // Ignore audio policy restrictions
    }
  }

  function speakHindi(text) {
    if (!text || !("speechSynthesis" in window)) return;
    try {
      window.speechSynthesis.cancel();
      const utter = new SpeechSynthesisUtterance(text);
      const voices = window.speechSynthesis.getVoices() || [];
      const preferred =
        voices.find((v) => v.lang && v.lang.toLowerCase().startsWith("hi")) ||
        voices.find((v) => v.lang && v.lang.toLowerCase().includes("in")) ||
        null;
      if (preferred) utter.voice = preferred;
      utter.lang = preferred ? preferred.lang : "hi-IN";
      utter.rate = 1.02;
      utter.pitch = 1.0;
      window.speechSynthesis.speak(utter);
    } catch (_) {
      // Browser TTS unavailable
    }
  }

  if ("speechSynthesis" in window) {
    window.speechSynthesis.onvoiceschanged = () => window.speechSynthesis.getVoices();
  }

  /* ======================================================================== */
  /* LAYER 1 CLIENT: WEB AUDIO API ANALYSER WAVEFORM + RMS NOISE GATE         */
  /* ======================================================================== */
  async function startWebAudioAnalyser() {
    try {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) return null;
      micMediaStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (!audioCtx) audioCtx = new Ctx();
      if (audioCtx.state === "suspended") await audioCtx.resume();

      const source = audioCtx.createMediaStreamSource(micMediaStream);
      analyserNode = audioCtx.createAnalyser();
      analyserNode.fftSize = 256;
      analyserNode.smoothingTimeConstant = 0.78;
      source.connect(analyserNode);
      state.maxUtteranceRms = 0;

      // Optional parallel MediaRecorder if Groq Whisper STT is active
      if (state.groqSttEnabled && typeof MediaRecorder !== "undefined") {
        recordedChunks = [];
        mediaRecorder = new MediaRecorder(micMediaStream);
        mediaRecorder.ondataavailable = (e) => {
          if (e.data && e.data.size > 0) recordedChunks.push(e.data);
        };
        mediaRecorder.start();
      }
      return micMediaStream;
    } catch (_) {
      return null;
    }
  }

  function stopWebAudioAnalyser() {
    if (mediaRecorder && mediaRecorder.state !== "inactive") {
      try {
        mediaRecorder.stop();
      } catch (_) {}
    }
    if (micMediaStream) {
      micMediaStream.getTracks().forEach((t) => t.stop());
      micMediaStream = null;
    }
    analyserNode = null;
  }

  function renderWaveformLoop() {
    const canvas = el.waveformCanvas;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    const w = canvas.width;
    const h = canvas.height;
    ctx.clearRect(0, 0, w, h);

    const bars = 36;
    const gap = 3;
    const barW = (w - gap * (bars - 1)) / bars;

    if (analyserNode && state.isListening) {
      const timeData = new Uint8Array(analyserNode.fftSize);
      const freqData = new Uint8Array(analyserNode.frequencyBinCount);
      analyserNode.getByteTimeDomainData(timeData);
      analyserNode.getByteFrequencyData(freqData);

      // Compute true RMS amplitude (0.0 -> 1.0)
      let sumSq = 0;
      for (let i = 0; i < timeData.length; i++) {
        const centered = (timeData[i] - 128) / 128;
        sumSq += centered * centered;
      }
      const rms = Math.sqrt(sumSq / timeData.length);
      if (rms > state.maxUtteranceRms) state.maxUtteranceRms = rms;

      const db = Math.max(-60, Math.round(20 * Math.log10(Math.max(rms, 0.001))));
      const pct = Math.min(100, Math.max(4, Math.round(((db + 60) / 60) * 100)));
      el.rmsDbLabel.textContent = `${db} dB`;
      el.rmsFill.style.width = `${pct}%`;

      for (let b = 0; b < bars; b++) {
        const val = freqData[b * 2] || 0;
        const barH = Math.max(4, (val / 255) * (h - 4));
        const x = b * (barW + gap);
        const y = (h - barH) / 2;
        ctx.fillStyle = rms >= RMS_SPEECH_FLOOR ? "#10b981" : "#f59e0b";
        ctx.beginPath();
        ctx.roundRect(x, y, barW, barH, 3);
        ctx.fill();
      }
    } else {
      idleWaveFrame += 0.06;
      for (let b = 0; b < bars; b++) {
        const wave = Math.sin(idleWaveFrame + b * 0.35) * 0.5 + 0.5;
        const barH = 4 + wave * 7;
        const x = b * (barW + gap);
        const y = (h - barH) / 2;
        ctx.fillStyle = "rgba(148, 163, 184, 0.28)";
        ctx.beginPath();
        ctx.roundRect(x, y, barW, barH, 2);
        ctx.fill();
      }
    }
    requestAnimationFrame(renderWaveformLoop);
  }

  /* ======================================================================== */
  /* BROWSER WEB SPEECH API + CLIENT NOISE GUARD                              */
  /* ======================================================================== */
  function setMicVisualState(listening, target = "driver") {
    state.isListening = listening;
    state.listenTarget = target;
    if (listening && target === "driver") {
      el.driverMicBtn.classList.add("listening");
      el.micPulseRing.classList.add("listening");
      el.micBtnLabel.textContent = "सुन रहा हूँ...";
      el.micBtnSub.textContent = "Speak clearly • Tap to stop";
    } else {
      el.driverMicBtn.classList.remove("listening");
      el.micPulseRing.classList.remove("listening");
      el.micBtnLabel.textContent = "बोलने के लिए दबाएँ";
      el.micBtnSub.textContent = "Tap & Speak in Hindi / Hinglish";
    }

    if (listening && target === "owner") {
      el.ownerMicBtn.classList.add("listening");
      el.ownerMicBtn.textContent = "🛑 सुन रहा हूँ...";
    } else {
      el.ownerMicBtn.classList.remove("listening");
      el.ownerMicBtn.textContent = "🎙️ पूछें (Ask)";
    }
  }

  async function toggleSpeechCapture(target) {
    if (state.isListening) {
      if (recognition) {
        try {
          recognition.stop();
        } catch (_) {}
      }
      stopWebAudioAnalyser();
      setMicVisualState(false);
      return;
    }

    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRec) {
      showAlertBanner(
        "Browser Web Speech API requires Chrome/Edge. Use the Quick Voice Test Chips below!",
        true
      );
      return;
    }

    await startWebAudioAnalyser();
    recognition = new SpeechRec();
    recognition.lang = el.langSelect.value || "hi-IN";
    recognition.interimResults = true;
    recognition.maxAlternatives = 1;
    recognition.continuous = false;

    let finalTranscript = "";
    let rawConfidence = 0.92;

    recognition.onstart = () => {
      setMicVisualState(true, target);
      if (target === "driver") {
        el.liveTranscriptText.classList.remove("placeholder");
        el.liveTranscriptText.textContent = "🎙️ बोलिए... (Listening)";
        el.confBadge.textContent = "Live";
      }
    };

    recognition.onresult = (event) => {
      let interim = "";
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const res = event.results[i];
        if (res.isFinal) {
          finalTranscript += res[0].transcript + " ";
          const reportedConf = res[0].confidence;
          // Normalize Chrome's occasional 0-confidence quirk using live RMS SNR
          if (typeof reportedConf === "number" && reportedConf > 0) {
            rawConfidence = reportedConf;
          } else {
            rawConfidence = state.maxUtteranceRms >= RMS_SPEECH_FLOOR ? 0.93 : 0.62;
          }
        } else {
          interim += res[0].transcript;
        }
      }
      const displayStr = (finalTranscript + interim).trim();
      if (displayStr && target === "driver") {
        el.liveTranscriptText.classList.remove("placeholder");
        el.liveTranscriptText.textContent = `"${displayStr}"`;
      }
    };

    recognition.onerror = (ev) => {
      stopWebAudioAnalyser();
      setMicVisualState(false);
      if (ev.error !== "no-speech" && ev.error !== "aborted") {
        showAlertBanner(`Mic Notice (${ev.error}): Quick Voice Chips ready below.`, true);
      }
    };

    recognition.onend = async () => {
      const peakRms = state.maxUtteranceRms;
      stopWebAudioAnalyser();
      setMicVisualState(false);

      const cleaned = finalTranscript.trim();
      if (!cleaned) {
        // Suppress silent drift cleanly via RMS Gate
        if (peakRms > 0 && peakRms < RMS_SPEECH_FLOOR) {
          postClientTelemetry(
            "EDGE_GATE",
            `Client Web Audio RMS Gate suppressed ultra-low ambient drift (peak RMS=${peakRms.toFixed(4)}).`,
            "WARN"
          );
        }
        return;
      }

      if (target === "owner") {
        await runOwnerRetrieval(cleaned);
      } else {
        await handleDriverUtterance(cleaned, rawConfidence, "web_speech");
      }
    };

    recognition.start();
  }

  /* ======================================================================== */
  /* HIGHWAY OFFLINE QUEUE (localStorage) + BACKEND INGESTION                 */
  /* ======================================================================== */
  function getOfflineQueue() {
    try {
      const raw = localStorage.getItem(OFFLINE_STORAGE_KEY);
      return raw ? JSON.parse(raw) : [];
    } catch (_) {
      return [];
    }
  }

  function saveOfflineQueue(items) {
    localStorage.setItem(OFFLINE_STORAGE_KEY, JSON.stringify(items));
    renderOfflineStatus();
  }

  function renderOfflineStatus() {
    const q = getOfflineQueue();
    el.offlineQueueBadge.textContent = `${q.length} Queued`;
    if (state.isOffline) {
      el.highwayBar.classList.add("offline-active");
      el.networkStatusTitle.textContent = "Highway Offline Mode";
      el.networkStatusSub.textContent = "Saving in localStorage buffer";
      el.flushOfflineBtn.classList.add("hidden");
    } else {
      el.highwayBar.classList.remove("offline-active");
      el.networkStatusTitle.textContent = "Highway Online";
      el.networkStatusSub.textContent = "Live Q1/Q2 Cloud-Ready Sync";
      el.flushOfflineBtn.classList.toggle("hidden", q.length === 0);
    }
  }

  async function flushOfflineQueue() {
    const queue = getOfflineQueue();
    if (!queue.length || state.isOffline) return;

    showToast(`Syncing ${queue.length} offline highway entries via Q1/Q2...`);
    saveOfflineQueue([]);

    for (const item of queue) {
      await sendUtteranceToBackend(item.transcript, item.confidence || 0.95, "offline_sync", true);
    }
    await refreshLedger();
    showToast("✅ Offline highway entries synced to Ledger!");
  }

  async function handleDriverUtterance(transcript, confidence = 0.95, source = "web_speech") {
    el.liveTranscriptText.classList.remove("placeholder");
    el.liveTranscriptText.textContent = `"${transcript}"`;
    el.confBadge.textContent = `Conf ${Math.round(confidence * 100)}%`;

    // Client-side Noise Guard check (< 0.75 confidence)
    if (confidence > 0 && confidence < CONFIDENCE_FLOOR) {
      const msg = "Shor zyada hai, mic paas karke sirf rakam aur kaam dobara boliye.";
      showAlertBanner(`Noise Guard (${Math.round(confidence * 100)}% < 75%): ${msg}`, true);
      // Also send to backend so Python stdout & SSE log the exact Noise Guard block
      await sendUtteranceToBackend(transcript, confidence, source, false);
      return;
    }

    // Highway Offline Mode check
    if (state.isOffline) {
      const q = getOfflineQueue();
      q.push({
        transcript,
        confidence,
        captured_at: new Date().toISOString(),
      });
      saveOfflineQueue(q);

      const offlineTts =
        "Network kam hai, recording save kar li hai, signal aate hi update ho jayega";
      speakHindi(offlineTts);
      showAlertBanner(`Offline Saved (#${q.length}): "${transcript}"`, true);
      appendLocalTerminalRow(
        "EDGE_GATE",
        `[HIGHWAY OFFLINE] Buffered in localStorage (${q.length} queued): '${transcript}'`,
        1
      );
      return;
    }

    await sendUtteranceToBackend(transcript, confidence, source, false);
  }

  async function sendUtteranceToBackend(transcript, confidence, source, silentTts) {
    try {
      const resp = await fetch("/api/voice/ingest", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          transcript,
          confidence,
          source,
          session_id: "default",
        }),
      });
      const data = await resp.json();

      if (data.queue_stats) updateQueueBadges(data.queue_stats);
      if (data.context_snapshot) updateContextInspector(data.context_snapshot);

      // Noise Guard or Short Junk Drop
      if (!data.accepted) {
        if (data.is_noise_reject) {
          showAlertBanner(data.tts_hindi || "High noise detected.", true);
        } else if (data.status === "SHORT_JUNK_DROP") {
          showAlertBanner(`Dropped short fragment: "${transcript}"`, false);
        }
        if (data.tts_hindi && !silentTts) speakHindi(data.tts_hindi);
        return;
      }

      // Layer 3 Irrelevant Chatter Reject (Preserves active draft!)
      if (data.status === "REJECTED_CHATTER") {
        showAlertBanner(
          `Ignored irrelevant chatter: "${transcript}" (Active draft safe!)`,
          false
        );
        return;
      }

      // Update Draft Card
      state.activeDraft = data.draft || null;
      state.draftPromptText = data.tts_hindi || "";
      renderDraftCard();

      if (data.play_chime) playSuccessChime();
      if (data.tts_hindi && !silentTts) speakHindi(data.tts_hindi);

      if (data.ledger) {
        applyLedgerPayload(data.ledger);
      } else if (data.status === "CONFIRMED_SAVED") {
        await refreshLedger();
      }
    } catch (err) {
      showAlertBanner(`Network error reaching local engine: ${err.message}`, true);
    }
  }

  /* ======================================================================== */
  /* STATEFUL DRAFT CARD & LEDGER RENDERING                                   */
  /* ======================================================================== */
  function renderDraftCard() {
    const d = state.activeDraft;
    el.draftCard.classList.remove("idle", "incomplete", "confirm");

    if (!d) {
      el.draftCard.classList.add("idle");
      el.draftStateBadge.textContent = "READY FOR VOICE";
      el.draftTtlBadge.classList.add("hidden");
      el.draftActionRow.classList.add("hidden");
      el.draftCardBody.innerHTML = `
        <p class="draft-idle-hint">
          पंप या लोडिंग गेट पर रुक-रुक कर भी बोल सकते हैं — GaadiVaani अधूरे वाक्यों को अपने-आप जोड़ लेता है।
        </p>`;
      return;
    }

    const icon = ASSET_ICONS[d.asset] || "🚛";
    const isComplete = d.status === "AWAITING_CONFIRM";
    el.draftCard.classList.add(isComplete ? "confirm" : "incomplete");

    const stitchLabel = d.stitched ? " • 🔗 STITCHED" : "";
    el.draftStateBadge.textContent = isComplete
      ? `READY TO SAVE — HAAN / BADLO${stitchLabel}`
      : `WAITING FOR MISSING DETAIL${stitchLabel}`;

    el.draftTtlBadge.classList.remove("hidden");
    el.draftTtlBadge.textContent = `${Math.ceil(d.ttl_remaining_sec || 15)}s TTL`;

    const subDetails = [];
    if (d.warehouse) subDetails.push(`📍 ${escapeHtml(d.warehouse)}`);
    if (d.detention_hours !== null && d.detention_hours !== undefined) {
      subDetails.push(`⏱️ ${escapeHtml(d.detention_hours)}h Detention`);
    }
    if (d.delivery_status) subDetails.push(`📦 ${escapeHtml(d.delivery_status)}`);

    const priceHtml =
      d.price !== null && d.price !== undefined
        ? `<div class="draft-price-big">${formatInr(d.price)}</div>`
        : d.missing_fields && d.missing_fields.includes("price")
        ? `<div class="draft-price-big missing">₹ ? Missing</div>`
        : `<div class="draft-price-big">—</div>`;

    el.draftCardBody.innerHTML = `
      <div class="draft-summary-grid">
        <div class="draft-hero-left">
          <div class="draft-icon-box">${icon}</div>
          <div>
            <div class="draft-asset-title">${escapeHtml(d.asset || " Expense ?")}</div>
            <div class="draft-sub-meta">${subDetails.join(" · ") || "Highway Trip Entry"}</div>
          </div>
        </div>
        ${priceHtml}
      </div>
      ${
        state.draftPromptText
          ? `<p class="draft-prompt-line">🗣️ "${escapeHtml(state.draftPromptText)}"</p>`
          : ""
      }
    `;

    el.draftActionRow.classList.toggle("hidden", !isComplete);
  }

  function applyLedgerPayload(data) {
    if (!data) return;
    state.ledgerEntries = data.entries || [];
    state.ledgerKpis = data.kpis || state.ledgerKpis;

    // Update KPIs
    el.kpiExpense.textContent = state.ledgerKpis.total_expense_formatted || "₹0";
    el.kpiDetention.textContent = `${state.ledgerKpis.total_detention_hours ?? 0} hrs`;
    el.kpiDeliveries.textContent = String(state.ledgerKpis.deliveries_completed ?? 0);
    el.recentCountLabel.textContent = `${state.ledgerEntries.length} total`;

    // Render Top 5 Recent on Driver Tab
    const top5 = state.ledgerEntries.slice(0, 5);
    if (!top5.length) {
      el.driverRecentList.innerHTML = `<div class="recent-item"><span class="recent-meta-sub">No entries yet — speak or tap a chip above!</span></div>`;
    } else {
      el.driverRecentList.innerHTML = top5
        .map((row) => {
          const icon = ASSET_ICONS[row.asset] || "💰";
          const loc = row.warehouse ? ` · ${escapeHtml(row.warehouse)}` : "";
          const det = row.detention_hours ? ` · ${row.detention_hours}h wait` : "";
          return `
            <div class="recent-item">
              <div class="recent-left">
                <span>${icon}</span>
                <div>
                  <strong>${escapeHtml((row.asset || "").toUpperCase())}${loc}</strong>
                  <div class="recent-meta-sub">${formatTimeShort(row.created_at)}${det} · ${escapeHtml(row.delivery_status || "Logged")}</div>
                </div>
              </div>
              <span class="recent-amt">${row.price !== null ? formatInr(row.price) : "—"}</span>
            </div>
          `;
        })
        .join("");
    }

    // Render Full Owner Table
    if (!state.ledgerEntries.length) {
      el.ownerLedgerBody.innerHTML = `<tr><td colspan="6" style="text-align:center;color:#94a3b8;">Ledger empty. Record a driver voice entry!</td></tr>`;
    } else {
      el.ownerLedgerBody.innerHTML = state.ledgerEntries
        .map((row) => {
          const tags = (row.keyword || [])
            .map((k) => `<span class="tag-chip">${escapeHtml(k)}</span>`)
            .join("");
          return `
            <tr>
              <td>${formatTimeShort(row.created_at)}</td>
              <td><strong>${escapeHtml(row.warehouse || "—")}</strong></td>
              <td>${ASSET_ICONS[row.asset] || ""} ${escapeHtml(row.asset)}</td>
              <td style="font-family:var(--font-mono);font-weight:700;color:#6ee7b7;">${
                row.price !== null ? formatInr(row.price) : "—"
              }</td>
              <td>${row.detention_hours ? `${row.detention_hours} hrs` : "0h"}</td>
              <td>
                <div><strong>${escapeHtml(row.delivery_status || "Logged")}</strong></div>
                <div>${tags}</div>
              </td>
            </tr>
          `;
        })
        .join("");
    }
  }

  async function refreshLedger() {
    try {
      const resp = await fetch("/api/ledger");
      const data = await resp.json();
      applyLedgerPayload(data);
    } catch (_) {}
  }

  /* ======================================================================== */
  /* FLEET OWNER RETRIEVAL Q&A & WHATSAPP BILLING SUMMARY                     */
  /* ======================================================================== */
  async function runOwnerRetrieval(queryText) {
    if (!queryText) return;
    try {
      const resp = await fetch("/api/retrieve", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: queryText }),
      });
      const data = await resp.json();
      state.lastOwnerAnswer = data.answer_hindi || "";
      el.ownerAnswerBox.classList.remove("hidden");
      el.ownerAnswerIntent.textContent = `${data.intent || "RETRIEVAL"} (${data.latency_ms || 1}ms)`;
      el.ownerAnswerText.textContent = data.answer_hindi;
      speakHindi(data.answer_hindi);
    } catch (err) {
      showToast("Error running voice retrieval");
    }
  }

  function copyWhatsAppBillingSummary() {
    const kpis = state.ledgerKpis;
    const lines = [
      "*🚛 GaadiVaani — Fleet Trip & Detention Summary*",
      `📅 Date: ${new Date().toLocaleDateString("en-IN")}`,
      "────────────────────────",
      `💰 *Kul Kharcha (Total Expense):* ${kpis.total_expense_formatted || "₹0"}`,
      `⏱️ *Total Detention:* ${kpis.total_detention_hours ?? 0} hrs`,
      `✅ *Deliveries Completed:* ${kpis.deliveries_completed ?? 0}`,
      "────────────────────────",
      "*Recent Verified Entries:*",
    ];
    state.ledgerEntries.slice(0, 8).forEach((r, idx) => {
      const loc = r.warehouse ? ` [${r.warehouse}]` : "";
      const amt = r.price !== null ? formatInr(r.price) : "₹0";
      const det = r.detention_hours ? ` | Wait: ${r.detention_hours}h` : "";
      const st = r.delivery_status ? ` | ${r.delivery_status}` : "";
      lines.push(`${idx + 1}. ${r.asset.toUpperCase()}${loc}: *${amt}*${det}${st}`);
    });
    lines.push("────────────────────────");
    lines.push("_Logged hands-free via GaadiVaani Voice AI_");

    const text = lines.join("\n");
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(() => {
        showToast("📲 WhatsApp Billing Summary copied to clipboard!");
      });
    } else {
      const ta = document.createElement("textarea");
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      document.body.removeChild(ta);
      showToast("📲 WhatsApp Billing Summary copied!");
    }
  }

  /* ======================================================================== */
  /* REAL-TIME SSE TERMINAL STREAM (/api/logs/stream) & BURST SIMULATOR       */
  /* ======================================================================== */
  function updateQueueBadges(stats) {
    if (!stats) return;
    el.q1Depth.textContent = String(stats.q1_depth ?? 0);
    el.q2Depth.textContent = String(stats.q2_depth ?? 0);
    el.q1Total.textContent = String(stats.q1_processed ?? 0);
    el.q2Total.textContent = String(stats.q2_processed ?? 0);
    el.q1Badge.classList.toggle("busy", (stats.q1_depth || 0) > 0);
    el.q2Badge.classList.toggle("busy", (stats.q2_depth || 0) > 0);
  }

  function updateContextInspector(ctxSnap) {
    if (!ctxSnap) return;
    state.contextSnapshot = ctxSnap;
    const st = ctxSnap.status || "IDLE";
    el.contextStatusPill.textContent = st;
    el.contextStatusPill.classList.remove("idle", "incomplete", "confirm");
    if (st === "INCOMPLETE") el.contextStatusPill.classList.add("incomplete");
    else if (st === "AWAITING_CONFIRM") el.contextStatusPill.classList.add("confirm");
    else el.contextStatusPill.classList.add("idle");

    el.contextJsonView.textContent = JSON.stringify(ctxSnap, null, 2);

    // Keep left card synchronized if draft expired cleanly
    if (ctxSnap.session_id === "default" && !ctxSnap.active_draft && state.activeDraft) {
      state.activeDraft = null;
      state.draftPromptText = "";
      renderDraftCard();
    }
  }

  function appendTerminalEvent(ev) {
    if (!ev) return;
    if (ev.meta && ev.meta._snapshot) {
      if (ev.meta._snapshot.queues) updateQueueBadges(ev.meta._snapshot.queues);
      if (ev.meta._snapshot.context) updateContextInspector(ev.meta._snapshot.context);
    }

    const row = document.createElement("div");
    const isReject = ev.stage === "REJECT_FILTER" || ev.level === "ERROR";
    row.className = "log-row" + (isReject ? " reject-row" : "");

    const latHtml =
      ev.latency_ms !== null && ev.latency_ms !== undefined
        ? `<span class="log-lat">(${ev.latency_ms}ms)</span>`
        : "";

    row.innerHTML = `
      <span class="log-ts">[${escapeHtml(ev.timestamp || "")}]</span>
      <span class="stage-pill stage-${escapeHtml(ev.stage || "SYSTEM")}">${escapeHtml(
        ev.stage || "SYSTEM"
      )}</span>
      ${latHtml}
      <span class="log-msg">${escapeHtml(ev.message || "")}</span>
    `;

    el.terminalLogViewport.appendChild(row);
    while (el.terminalLogViewport.children.length > 180) {
      el.terminalLogViewport.removeChild(el.terminalLogViewport.firstChild);
    }
    el.terminalLogViewport.scrollTop = el.terminalLogViewport.scrollHeight;

    state.totalLogsCount += 1;
    el.fabLogCount.textContent = String(state.totalLogsCount);
  }

  function appendLocalTerminalRow(stage, message, latencyMs) {
    const now = new Date();
    const ts =
      now.toTimeString().slice(0, 8) + "." + String(now.getMilliseconds()).padStart(3, "0");
    appendTerminalEvent({
      timestamp: ts,
      stage,
      level: "WARN",
      latency_ms: latencyMs,
      message,
    });
  }

  async function postClientTelemetry(stage, message, level = "INFO") {
    try {
      await fetch("/api/client-log", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ stage, message, level, latency_ms: 1 }),
      });
    } catch (_) {}
  }

  function connectSseStream() {
    const source = new EventSource("/api/logs/stream");

    source.addEventListener("open", () => {
      el.sseStatusBadge.textContent = "● SSE LIVE CONNECTED";
      el.sseStatusBadge.classList.remove("connecting");
    });

    source.addEventListener("init", (e) => {
      try {
        const data = JSON.parse(e.data);
        el.terminalLogViewport.innerHTML = "";
        state.totalLogsCount = 0;
        (data.logs || []).forEach((ev) => appendTerminalEvent(ev));
        if (data.snapshot) {
          updateQueueBadges(data.snapshot.queues);
          updateContextInspector(data.snapshot.context);
        }
      } catch (_) {}
    });

    source.addEventListener("log", (e) => {
      try {
        const ev = JSON.parse(e.data);
        appendTerminalEvent(ev);
      } catch (_) {}
    });

    source.addEventListener("heartbeat", (e) => {
      try {
        const hb = JSON.parse(e.data);
        if (hb.snapshot) {
          updateQueueBadges(hb.snapshot.queues);
          updateContextInspector(hb.snapshot.context);
        }
      } catch (_) {}
    });

    source.onerror = () => {
      el.sseStatusBadge.textContent = "↻ Reconnecting SSE...";
      el.sseStatusBadge.classList.add("connecting");
    };
  }

  /* Live 1s countdown ticker for 15s Rolling Context Window */
  setInterval(() => {
    if (state.activeDraft && typeof state.activeDraft.ttl_remaining_sec === "number") {
      state.activeDraft.ttl_remaining_sec = Math.max(
        0,
        Number((state.activeDraft.ttl_remaining_sec - 1).toFixed(1))
      );
      if (state.activeDraft.ttl_remaining_sec <= 0) {
        state.activeDraft = null;
        state.draftPromptText = "";
        renderDraftCard();
        updateContextInspector({
          session_id: "default",
          status: "EXPIRED_IDLE",
          rolling_ttl_seconds: 15,
          active_draft: null,
        });
      } else {
        el.draftTtlBadge.textContent = `${Math.ceil(state.activeDraft.ttl_remaining_sec)}s TTL`;
        if (state.contextSnapshot && state.contextSnapshot.active_draft) {
          state.contextSnapshot.active_draft.ttl_remaining_sec =
            state.activeDraft.ttl_remaining_sec;
          el.contextJsonView.textContent = JSON.stringify(state.contextSnapshot, null, 2);
        }
      }
    }
  }, 1000);

  /* ======================================================================== */
  /* EVENT LISTENERS & INITIALIZATION                                         */
  /* ======================================================================== */
  function switchTab(tab) {
    state.activeTab = tab;
    const isDriver = tab === "driver";
    el.tabDriverBtn.classList.toggle("active", isDriver);
    el.tabDriverBtn.setAttribute("aria-selected", String(isDriver));
    el.tabOwnerBtn.classList.toggle("active", !isDriver);
    el.tabOwnerBtn.setAttribute("aria-selected", String(!isDriver));
    el.panelDriver.classList.toggle("active", isDriver);
    el.panelOwner.classList.toggle("active", !isDriver);
  }

  el.tabDriverBtn.addEventListener("click", () => switchTab("driver"));
  el.tabOwnerBtn.addEventListener("click", () => {
    switchTab("owner");
    refreshLedger();
  });

  el.driverMicBtn.addEventListener("click", () => toggleSpeechCapture("driver"));
  el.ownerMicBtn.addEventListener("click", () => toggleSpeechCapture("owner"));

  el.confirmSaveBtn.addEventListener("click", () =>
    handleDriverUtterance("Haan", 0.99, "confirm_button")
  );
  el.editResetBtn.addEventListener("click", () =>
    handleDriverUtterance("Badlo", 0.99, "edit_button")
  );

  // Quick Voice Test Chips
  document.querySelectorAll(".voice-chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      const utter = btn.getAttribute("data-utterance") || "";
      const conf = parseFloat(btn.getAttribute("data-conf") || "0.95");
      handleDriverUtterance(utter, conf, "test_chip");
    });
  });

  // Owner Quick Voice Retrieval Chips
  document.querySelectorAll(".owner-q-chip").forEach((btn) => {
    btn.addEventListener("click", () => {
      const q = btn.getAttribute("data-query") || "";
      runOwnerRetrieval(q);
    });
  });

  el.replayOwnerTtsBtn.addEventListener("click", () => {
    if (state.lastOwnerAnswer) speakHindi(state.lastOwnerAnswer);
  });

  el.whatsappCopyBtn.addEventListener("click", copyWhatsAppBillingSummary);

  el.resetSeedBtn.addEventListener("click", async () => {
    const resp = await fetch("/api/ledger/reset", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reseed: true }),
    });
    const data = await resp.json();
    state.activeDraft = null;
    renderDraftCard();
    applyLedgerPayload(data);
    showToast("Demo seed entries restored!");
  });

  el.clearLedgerBtn.addEventListener("click", async () => {
    const resp = await fetch("/api/ledger/reset", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reseed: false }),
    });
    const data = await resp.json();
    state.activeDraft = null;
    renderDraftCard();
    applyLedgerPayload(data);
    showToast("Ledger cleared.");
  });

  // Highway Offline Mode Toggle
  el.offlineToggle.addEventListener("change", () => {
    state.isOffline = el.offlineToggle.checked;
    renderOfflineStatus();
    if (!state.isOffline) {
      flushOfflineQueue();
    } else {
      showToast("Highway Offline Mode ON — voice entries will queue locally.");
    }
  });

  el.flushOfflineBtn.addEventListener("click", flushOfflineQueue);

  // 5-Driver Concurrent Burst Button
  el.burstBtn.addEventListener("click", async () => {
    el.burstBtn.disabled = true;
    el.burstBtn.textContent = "⚡ Running Q1+Q2 Burst...";
    try {
      const resp = await fetch("/api/burst", { method: "POST" });
      const data = await resp.json();
      if (data.queue_stats) updateQueueBadges(data.queue_stats);
      if (data.ledger) applyLedgerPayload(data.ledger);
      showToast(
        `⚡ Burst Complete (${data.total_latency_ms}ms): Q1=${data.q1_handled}, Q2=${data.q2_handled}`
      );
    } catch (_) {
      showToast("Burst simulation failed");
    } finally {
      el.burstBtn.disabled = false;
      el.burstBtn.textContent = "⚡ Simulate 5-Driver Burst (Q1+Q2)";
    }
  });

  el.clearLogsBtn.addEventListener("click", async () => {
    el.terminalLogViewport.innerHTML = "";
    state.totalLogsCount = 0;
    el.fabLogCount.textContent = "0";
    await fetch("/api/logs/clear", { method: "POST" });
  });

  // Mobile Terminal Drawer Toggles
  el.mobileTerminalFab.addEventListener("click", () => {
    el.terminalDrawer.classList.add("open");
  });
  el.closeDrawerBtn.addEventListener("click", () => {
    el.terminalDrawer.classList.remove("open");
  });

  async function bootstrap() {
    renderOfflineStatus();
    renderWaveformLoop();
    connectSseStream();

    try {
      const cfgResp = await fetch("/api/config");
      const cfg = await cfgResp.json();
      state.engineMode = cfg.engine_mode || "Zero-Key Local Mode";
      state.groqSttEnabled = Boolean(cfg.groq_stt_enabled);
      el.engineBadgeText.textContent = state.engineMode;
      el.engineBadge.classList.toggle("turbo", state.engineMode !== "Zero-Key Local Mode");

      if (cfg.snapshot) {
        updateQueueBadges(cfg.snapshot.queues);
        updateContextInspector(cfg.snapshot.context);
        if (cfg.snapshot.context && cfg.snapshot.context.active_draft) {
          state.activeDraft = cfg.snapshot.context.active_draft;
          renderDraftCard();
        }
      }
    } catch (_) {}

    await refreshLedger();
  }

  bootstrap();
})();
