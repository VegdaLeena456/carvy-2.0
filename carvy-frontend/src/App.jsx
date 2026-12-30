import { useCallback, useEffect, useRef, useState } from 'react';
import { Send } from 'lucide-react';
import CarvyRobot from './components/carvy/CarvyRobot';
import CarvyStatus from './components/carvy/CarvyStatus';
import MiniChatPanel from './components/carvy/MiniChatPanel';
import { useEmotionController } from './components/carvy/EmotionController';
import StatusBar from './components/StatusBar';
import ChatWindow from './components/ChatWindow';
import SettingsPanel from './components/SettingsPanel';
import ApprovalPrompt from './components/ApprovalPrompt';
import AppNav from './components/AppNav';
import MissionControl from './components/MissionControl';
import AgentBrainPage from './components/AgentBrainPage';
import MemoryCenter from './components/MemoryCenter';
import SystemControl from './components/SystemControl';
import AutomationCenter from './components/AutomationCenter';
import ReminderAlerts from './components/ReminderAlerts';
import { useWebSocket } from './hooks/useWebSocket';
import { useMissionControl } from './hooks/useMissionControl';
import {
  SLEEP_TIMEOUT_EVENT,
  getSleepTimeoutMinutes,
  saveSleepTimeoutMinutes,
} from './lib/sleepSettings';
import {
  WAKE_WORD_EVENT,
  getWakeWordEnabled,
  saveWakeWordEnabled,
} from './lib/wakeSettings';

const SPEECH_RMS_MIN = 0.035;
const AUTO_SPEECH_FRAMES = 4;
const AUTO_SILENCE_MS = 900;
const AUTO_MIN_MS = 350;
const AUTO_MAX_MS = 20000;

function encodeWavBlob(chunks, sampleRate) {
  let sampleCount = 0;
  for (const chunk of chunks) sampleCount += chunk.length;
  if (!sampleCount) return null;

  const buffer = new ArrayBuffer(44 + sampleCount * 2);
  const view = new DataView(buffer);
  const writeString = (offset, text) => {
    for (let i = 0; i < text.length; i += 1) {
      view.setUint8(offset + i, text.charCodeAt(i));
    }
  };

  writeString(0, 'RIFF');
  view.setUint32(4, 36 + sampleCount * 2, true);
  writeString(8, 'WAVE');
  writeString(12, 'fmt ');
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeString(36, 'data');
  view.setUint32(40, sampleCount * 2, true);

  let offset = 44;
  for (const chunk of chunks) {
    for (let i = 0; i < chunk.length; i += 1) {
      const sample = Math.max(-1, Math.min(1, chunk[i]));
      view.setInt16(offset, sample < 0 ? sample * 0x8000 : sample * 0x7fff, true);
      offset += 2;
    }
  }
  return new Blob([buffer], { type: 'audio/wav' });
}

export default function App() {
  const audioLevelRef = useRef(0);
  const bandsRef = useRef([0, 0, 0, 0]);

  const {
    connectionState,
    status,
    setStatus,
    messages,
    sendText,
    sendAudio,
    clearMessages,
    stopAudioPlayback,
    permissions,
    updatePermissions,
    contextPreview,
    requestContextPreview,
    approval,
    respondApproval,
    emotionMeta,
    lastError,
    computerCursor,
    stopComputerControl,
    stopEverything,
    reminderAlerts,
    dismissReminderAlert,
  } = useWebSocket({ audioLevelRef, bandsRef });
  const computerControlling = Boolean(computerCursor?.visible);

  const isElectronOverlay = typeof window !== 'undefined' && Boolean(window.carvyOverlay);
  const mission = useMissionControl();

  const [inputText, setInputText] = useState('');
  const [liveTranscript, setLiveTranscript] = useState('');
  const [voicePending, setVoicePending] = useState(false);
  const [isRecording, setIsRecording] = useState(false);
  const [isSleeping, setIsSleeping] = useState(false);
  const [listeningEnabled, setListeningEnabled] = useState(true);
  const [sleepMinutes, setSleepMinutes] = useState(getSleepTimeoutMinutes);
  const [wakeWordEnabled, setWakeWordEnabled] = useState(getWakeWordEnabled);
  // Electron overlay opens as the compact companion; the browser opens as a full workspace.
  const [compactMode, setCompactMode] = useState(isElectronOverlay);
  // Compact mode uses one box: show the conversation, or click it to compose
  // the next message (which hides the previous answer).
  const [compactComposing, setCompactComposing] = useState(true);
  const [showSettings, setShowSettings] = useState(false);
  const [activeView, setActiveView] = useState(isElectronOverlay ? 'assistant' : 'mission');

  const robotState = useEmotionController({
    status,
    emotionMeta,
    approval,
    lastError,
    isSleeping,
    isRecording,
    voicePending,
    computerControlling,
  });

  const streamRef = useRef(null);
  const micCtxRef = useRef(null);
  const micRafRef = useRef(null);
  const micSourceRef = useRef(null);
  const micProcessorRef = useRef(null);
  const micMuteGainRef = useRef(null);
  const micSampleRateRef = useRef(16000);
  const micInitPromiseRef = useRef(null);
  const micGenerationRef = useRef(0);
  const pcmChunksRef = useRef([]);
  const capturingRef = useRef(false);
  const recordingModeRef = useRef(null);
  const recordingStartedAtRef = useRef(0);
  const lastVoiceAtRef = useRef(0);
  const speechFramesRef = useRef(0);
  const noiseFloorRef = useRef(0.012);
  const typingRef = useRef(false);
  const inputTextRef = useRef('');
  const autoListenRef = useRef(true);
  const statusRef = useRef(status);
  const voicePendingRef = useRef(false);
  const listeningEnabledRef = useRef(true);
  const isSleepingRef = useRef(false);
  const beginCaptureRef = useRef(null);
  const finishCaptureRef = useRef(null);
  const recognitionRef = useRef(null);
  const liveFinalRef = useRef('');
  const messagesRef = useRef(messages);
  messagesRef.current = messages;
  statusRef.current = status;
  voicePendingRef.current = voicePending;
  listeningEnabledRef.current = listeningEnabled;
  isSleepingRef.current = isSleeping;
  inputTextRef.current = inputText;
  const voiceStopMessageCountRef = useRef(0);
  const inputRef = useRef(null);
  const shellRef = useRef(null);
  const backdropRef = useRef(null);
  const streamBoxRef = useRef(null);

  const dragStateRef = useRef({
    active: false,
    moved: false,
    startX: 0,
    startY: 0,
  });

  const wakeCarvy = useCallback(() => {
    isSleepingRef.current = false;
    setIsSleeping(false);
  }, []);

  const wakeWordEnabledRef = useRef(false);
  wakeWordEnabledRef.current = wakeWordEnabled;
  const startRecordingRef = useRef(null);
  const wakeWordRecRef = useRef(null);

  const handleSleepMinutesChange = useCallback((minutes) => {
    setSleepMinutes(saveSleepTimeoutMinutes(minutes));
  }, []);

  const handleWakeWordChange = useCallback((enabled) => {
    setWakeWordEnabled(saveWakeWordEnabled(enabled));
  }, []);

  useEffect(() => {
    const sync = () => setSleepMinutes(getSleepTimeoutMinutes());
    window.addEventListener(SLEEP_TIMEOUT_EVENT, sync);
    window.addEventListener('storage', sync);
    return () => {
      window.removeEventListener(SLEEP_TIMEOUT_EVENT, sync);
      window.removeEventListener('storage', sync);
    };
  }, []);

  useEffect(() => {
    const syncWake = (event) => {
      if (typeof event?.detail === 'boolean') setWakeWordEnabled(event.detail);
      else setWakeWordEnabled(getWakeWordEnabled());
    };
    window.addEventListener(WAKE_WORD_EVENT, syncWake);
    window.addEventListener('storage', syncWake);
    return () => {
      window.removeEventListener(WAKE_WORD_EVENT, syncWake);
      window.removeEventListener('storage', syncWake);
    };
  }, []);

  useEffect(() => {
    if (!isSleeping) return;
    if (status !== 'idle' || isRecording || voicePending || inputText.trim()) {
      wakeCarvy();
    }
  }, [isSleeping, status, isRecording, voicePending, inputText, wakeCarvy]);

  useEffect(() => {
    if (isSleeping) return undefined;
    if (
      status !== 'idle' ||
      isRecording ||
      voicePending ||
      approval ||
      computerControlling ||
      inputText.trim()
    ) {
      return undefined;
    }
    const timer = window.setTimeout(() => {
      if (
        statusRef.current === 'idle' &&
        !capturingRef.current &&
        !voicePendingRef.current &&
        !typingRef.current &&
        !inputTextRef.current.trim()
      ) {
        isSleepingRef.current = true;
        speechFramesRef.current = 0;
        setIsSleeping(true);
      }
    }, sleepMinutes * 60 * 1000);
    return () => window.clearTimeout(timer);
  }, [
    isSleeping,
    sleepMinutes,
    status,
    isRecording,
    voicePending,
    approval,
    computerControlling,
    inputText,
    messages,
    listeningEnabled,
  ]);

  useEffect(() => {
    window.carvyOverlay?.setMode?.(compactMode);
  }, [compactMode]);

  const reportInteractiveRegions = useCallback(() => {
    if (!isElectronOverlay || !window.carvyOverlay?.setInteractiveRegions) return;
    const regions = [];
    const add = (el, pad = 0) => {
      if (!el) return;
      const rect = el.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) return;
      regions.push({
        x: Math.floor(rect.left - pad),
        y: Math.floor(rect.top - pad),
        width: Math.ceil(rect.width + pad * 2),
        height: Math.ceil(rect.height + pad * 2),
      });
    };

    add(shellRef.current, 2);
    const root = backdropRef.current;
    if (root) {
      root
        .querySelectorAll('.computer-control-banner, .approval-card')
        .forEach((el) => add(el, 2));
    }
    window.carvyOverlay.setInteractiveRegions(regions);
  }, [isElectronOverlay]);

  useEffect(() => {
    if (!isElectronOverlay || !compactMode) return undefined;
    const node = shellRef.current;
    if (!node || typeof ResizeObserver === 'undefined') return undefined;
    let frame = 0;
    let disposed = false;
    const fitWindow = () => {
      if (disposed) return;
      const shell = shellRef.current;
      if (!shell) return;
      const backdrop = shell.parentElement;
      const backdropStyle = backdrop ? window.getComputedStyle(backdrop) : null;
      const padX = backdropStyle
        ? (parseFloat(backdropStyle.paddingLeft) || 0) +
          (parseFloat(backdropStyle.paddingRight) || 0)
        : 0;
      const padY = backdropStyle
        ? (parseFloat(backdropStyle.paddingTop) || 0) +
          (parseFloat(backdropStyle.paddingBottom) || 0)
        : 0;
      const rect = shell.getBoundingClientRect();
      window.carvyOverlay?.resizeOverlay?.({
        width: Math.ceil(rect.width + padX),
        height: Math.ceil(rect.height + padY),
      });
    };
    const scheduleFit = () => {
      if (disposed) return;
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(fitWindow);
    };
    const observer = new ResizeObserver(scheduleFit);
    observer.observe(node);
    scheduleFit();
    const timers = [80, 250, 600, 1200].map((ms) =>
      window.setTimeout(scheduleFit, ms)
    );
    const onLoad = () => scheduleFit();
    window.addEventListener('load', onLoad);
    document.fonts?.ready?.then?.(scheduleFit)?.catch?.(() => {});
    return () => {
      disposed = true;
      cancelAnimationFrame(frame);
      timers.forEach((timer) => window.clearTimeout(timer));
      window.removeEventListener('load', onLoad);
      observer.disconnect();
    };
  }, [compactMode, isElectronOverlay]);

  useEffect(() => {
    if (!isElectronOverlay) return undefined;
    let frame = 0;
    const scheduleReport = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(reportInteractiveRegions);
    };
    const observer =
      typeof ResizeObserver !== 'undefined' ? new ResizeObserver(scheduleReport) : null;
    if (observer && shellRef.current) observer.observe(shellRef.current);
    window.addEventListener('resize', scheduleReport);
    scheduleReport();
    const timers = [120, 450].map((ms) => window.setTimeout(scheduleReport, ms));
    return () => {
      cancelAnimationFrame(frame);
      timers.forEach((timer) => window.clearTimeout(timer));
      window.removeEventListener('resize', scheduleReport);
      observer?.disconnect();
    };
  }, [isElectronOverlay, reportInteractiveRegions]);

  useEffect(() => {
    reportInteractiveRegions();
  });

  const navigateTo = useCallback(
    (view) => {
      setShowSettings(false);
      if (isElectronOverlay && view !== 'assistant') {
        setCompactMode(false);
      }
      setActiveView(view);
    },
    [isElectronOverlay]
  );

  const handleShellPointerDown = (e) => {
    if (!isElectronOverlay) return;
    if (e.button !== 0) return;
    if (e.target.closest('button, input, textarea, a, select, label, .drag-region, .compact-side, .mini-chat-panel')) return;

    dragStateRef.current = {
      active: true,
      moved: false,
      startX: e.screenX,
      startY: e.screenY,
    };

    window.carvyOverlay.startDrag?.();

    const onMove = (moveEvt) => {
      if (!dragStateRef.current.active) return;
      if (
        Math.abs(moveEvt.screenX - dragStateRef.current.startX) > 4 ||
        Math.abs(moveEvt.screenY - dragStateRef.current.startY) > 4
      ) {
        dragStateRef.current.moved = true;
      }
    };

    const onUp = () => {
      if (!dragStateRef.current.active) return;
      dragStateRef.current.active = false;
      window.carvyOverlay.endDrag?.();
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      window.removeEventListener('pointercancel', onUp);
      window.removeEventListener('blur', onUp);
    };

    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
    window.addEventListener('pointercancel', onUp);
    window.addEventListener('blur', onUp);
  };

  const shutdownMic = useCallback(() => {
    micGenerationRef.current += 1;
    micInitPromiseRef.current = null;
    if (micRafRef.current) {
      cancelAnimationFrame(micRafRef.current);
      micRafRef.current = null;
    }
    capturingRef.current = false;
    recordingModeRef.current = null;
    pcmChunksRef.current = [];
    speechFramesRef.current = 0;
    lastVoiceAtRef.current = 0;
    if (micProcessorRef.current) {
      micProcessorRef.current.onaudioprocess = null;
      try {
        micProcessorRef.current.disconnect();
      } catch {
        // Already disconnected.
      }
      micProcessorRef.current = null;
    }
    if (micMuteGainRef.current) {
      try {
        micMuteGainRef.current.disconnect();
      } catch {
        // Already disconnected.
      }
      micMuteGainRef.current = null;
    }
    if (micSourceRef.current) {
      try {
        micSourceRef.current.disconnect();
      } catch {
        // Already disconnected.
      }
      micSourceRef.current = null;
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    if (micCtxRef.current) {
      micCtxRef.current.close().catch(() => {});
      micCtxRef.current = null;
    }
    audioLevelRef.current = 0;
    bandsRef.current = [0, 0, 0, 0];
  }, []);

  const stopLiveSpeech = useCallback((clear = true) => {
    const recognition = recognitionRef.current;
    recognitionRef.current = null;
    if (recognition) {
      recognition.onend = null;
      try {
        recognition.stop();
      } catch {
        // Recognition may already be stopped.
      }
    }
    if (clear) {
      liveFinalRef.current = '';
      setLiveTranscript('');
    }
  }, []);

  const startLiveSpeech = useCallback(() => {
    const SpeechRecognition =
      window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition || recognitionRef.current) return;

    liveFinalRef.current = '';
    setLiveTranscript('');

    const recognition = new SpeechRecognition();
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.lang = 'en-GB';
    recognition.maxAlternatives = 1;

    recognition.onresult = (event) => {
      let finalText = '';
      let interimText = '';
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const result = event.results[i];
        const transcript = result[0]?.transcript || '';
        if (result.isFinal) finalText += `${transcript} `;
        else interimText += transcript;
      }
      if (finalText) {
        liveFinalRef.current = `${liveFinalRef.current} ${finalText}`.trim();
      }
      const next = `${liveFinalRef.current} ${interimText}`.trim();
      if (next) setLiveTranscript(next);
    };

    recognition.onerror = (event) => {
      if (event.error === 'not-allowed' || event.error === 'service-not-allowed') {
        recognitionRef.current = null;
        setLiveTranscript('');
      }
    };

    recognition.onend = () => {
      if (recognitionRef.current !== recognition) return;
      if (capturingRef.current) {
        try {
          recognition.start();
        } catch {
          recognitionRef.current = null;
        }
      } else {
        recognitionRef.current = null;
      }
    };

    recognitionRef.current = recognition;
    try {
      recognition.start();
    } catch {
      recognitionRef.current = null;
    }
  }, []);

  const sendCapturedAudio = useCallback(
    (chunks, sampleRate, transcript = '') => {
      const blob = encodeWavBlob(chunks, sampleRate);
      if (!blob || blob.size <= 44) {
        voicePendingRef.current = false;
        setVoicePending(false);
        setStatus('idle');
        return;
      }
      const reader = new FileReader();
      reader.onloadend = () => {
        const result = reader.result;
        if (typeof result === 'string') {
          const base64 = result.split(',')[1];
          if (base64) {
            setCompactComposing(false);
            sendAudio(base64, 'audio/wav', transcript);
            return;
          }
        }
        voicePendingRef.current = false;
        setVoicePending(false);
        setStatus('idle');
      };
      reader.onerror = () => {
        voicePendingRef.current = false;
        setVoicePending(false);
        setStatus('idle');
      };
      reader.readAsDataURL(blob);
    },
    [sendAudio, setStatus]
  );

  const beginCapture = useCallback(
    (mode) => {
      if (capturingRef.current) return;
      wakeCarvy();
      if (mode === 'manual') {
        stopAudioPlayback();
        typingRef.current = false;
        inputTextRef.current = '';
        setInputText('');
      }
      setVoicePending(false);
      voicePendingRef.current = false;
      pcmChunksRef.current = [];
      capturingRef.current = true;
      recordingModeRef.current = mode;
      recordingStartedAtRef.current = performance.now();
      lastVoiceAtRef.current = 0;
      speechFramesRef.current = 0;
      setIsRecording(true);
      setStatus('listening');
      startLiveSpeech();
    },
    [setStatus, startLiveSpeech, stopAudioPlayback, wakeCarvy]
  );
  beginCaptureRef.current = beginCapture;

  const finishCapture = useCallback(
    (shouldSend = true) => {
      if (!capturingRef.current && !recordingModeRef.current) return;
      const mode = recordingModeRef.current;
      const startedAt = recordingStartedAtRef.current;
      const chunks = pcmChunksRef.current;
      const sampleRate = micSampleRateRef.current;

      capturingRef.current = false;
      recordingModeRef.current = null;
      pcmChunksRef.current = [];
      speechFramesRef.current = 0;
      lastVoiceAtRef.current = 0;
      setIsRecording(false);
      stopLiveSpeech(false);

      if (!shouldSend || chunks.length === 0 || performance.now() - startedAt < 120) {
        if (mode === 'auto' || !voicePendingRef.current) setStatus('idle');
        return;
      }

      voiceStopMessageCountRef.current = messagesRef.current.length;
      voicePendingRef.current = true;
      setVoicePending(true);
      sendCapturedAudio(chunks, sampleRate, liveFinalRef.current);
    },
    [sendCapturedAudio, setStatus, stopLiveSpeech]
  );
  finishCaptureRef.current = finishCapture;

  const cancelVoiceForTyping = useCallback(() => {
    typingRef.current = true;
    wakeCarvy();
    if (capturingRef.current) finishCapture(false);
    if (voicePendingRef.current) {
      voicePendingRef.current = false;
      setVoicePending(false);
      setStatus('idle');
      stopLiveSpeech(true);
      stopEverything();
    }
  }, [finishCapture, setStatus, stopEverything, stopLiveSpeech, wakeCarvy]);

  const handleManualInputIntent = useCallback(() => {
    typingRef.current = true;
    wakeCarvy();
    if (capturingRef.current || voicePendingRef.current) {
      cancelVoiceForTyping();
    }
  }, [cancelVoiceForTyping, wakeCarvy]);

  const handleManualInputChange = useCallback(
    (event) => {
      typingRef.current = true;
      wakeCarvy();
      inputTextRef.current = event.target.value;
      setInputText(event.target.value);
      if (capturingRef.current || voicePendingRef.current) {
        cancelVoiceForTyping();
      }
    },
    [cancelVoiceForTyping, wakeCarvy]
  );

  const handleManualInputBlur = useCallback(() => {
    typingRef.current = Boolean(inputTextRef.current.trim());
  }, []);

  const ensureMic = useCallback(async () => {
    const existingStream = streamRef.current;
    if (existingStream && micCtxRef.current) {
      if (micCtxRef.current.state === 'suspended') {
        micCtxRef.current.resume().catch(() => {});
      }
      return;
    }
    if (micInitPromiseRef.current) return micInitPromiseRef.current;

    const generation = micGenerationRef.current;
    const setup = (async () => {
      if (!navigator.mediaDevices?.getUserMedia) {
        throw new Error('Microphone API unavailable');
      }
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      if (generation !== micGenerationRef.current) {
        stream.getTracks().forEach((track) => track.stop());
        throw new Error('Microphone setup cancelled');
      }

      const AudioContextClass = window.AudioContext || window.webkitAudioContext;
      if (!AudioContextClass) {
        stream.getTracks().forEach((track) => track.stop());
        throw new Error('Audio context unavailable');
      }
      let ctx;
      try {
        ctx = new AudioContextClass({ sampleRate: 16000 });
      } catch {
        ctx = new AudioContextClass();
      }
      micSampleRateRef.current = ctx.sampleRate || 16000;
      streamRef.current = stream;
      micCtxRef.current = ctx;
      if (ctx.state === 'suspended') {
        ctx.resume().catch(() => {});
      }

      const source = ctx.createMediaStreamSource(stream);
      micSourceRef.current = source;
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 512;
      analyser.smoothingTimeConstant = 0.72;
      source.connect(analyser);

      const processor = ctx.createScriptProcessor(4096, 1, 1);
      const muteGain = ctx.createGain();
      muteGain.gain.value = 0;
      processor.onaudioprocess = (event) => {
        if (!capturingRef.current) return;
        const input = event.inputBuffer.getChannelData(0);
        if (input?.length) pcmChunksRef.current.push(new Float32Array(input));
      };
      source.connect(processor);
      processor.connect(muteGain);
      muteGain.connect(ctx.destination);
      micProcessorRef.current = processor;
      micMuteGainRef.current = muteGain;

      const timeData = new Uint8Array(analyser.fftSize);
      const freqData = new Uint8Array(analyser.frequencyBinCount);
      const pump = () => {
        analyser.getByteTimeDomainData(timeData);
        let sumSq = 0;
        for (let i = 0; i < timeData.length; i += 1) {
          const value = (timeData[i] - 128) / 128;
          sumSq += value * value;
        }
        const rms = Math.sqrt(sumSq / timeData.length);

        analyser.getByteFrequencyData(freqData);
        let sum = 0;
        for (let i = 0; i < freqData.length; i += 1) sum += freqData[i];
        const avg = sum / (freqData.length * 255);
        audioLevelRef.current = Math.min(1, avg * (capturingRef.current ? 2.8 : 1.4));

        const slice = Math.floor(freqData.length / 4);
        bandsRef.current = [0, 1, 2, 3].map((b) => {
          let bSum = 0;
          for (let j = b * slice; j < (b + 1) * slice; j += 1) {
            bSum += freqData[j];
          }
          return Math.min(1, (bSum / (slice * 255)) * 3.0);
        });

        const threshold = Math.max(SPEECH_RMS_MIN, noiseFloorRef.current * 3.2);
        const now = performance.now();
        const listeningActive =
          autoListenRef.current &&
          listeningEnabledRef.current &&
          !wakeWordEnabledRef.current &&
          !isSleepingRef.current &&
          !document.hidden;
        if (!capturingRef.current && statusRef.current === 'idle' && !listeningActive) {
          audioLevelRef.current = 0;
          bandsRef.current = [0, 0, 0, 0];
        }
        if (!capturingRef.current) {
          if (listeningActive && statusRef.current === 'idle' && !voicePendingRef.current && !typingRef.current && !inputTextRef.current.trim()) {
            if (rms > threshold) {
              speechFramesRef.current += 1;
              if (speechFramesRef.current >= AUTO_SPEECH_FRAMES) {
                speechFramesRef.current = 0;
                beginCaptureRef.current?.('auto');
              }
            } else {
              speechFramesRef.current = Math.max(0, speechFramesRef.current - 1);
              if (rms > 0) {
                noiseFloorRef.current = Math.min(
                  0.04,
                  noiseFloorRef.current * 0.995 + rms * 0.005
                );
              }
            }
          } else {
            speechFramesRef.current = 0;
          }
        } else if (recordingModeRef.current === 'auto') {
          if (rms > threshold) lastVoiceAtRef.current = now;
          const elapsed = now - recordingStartedAtRef.current;
          if (lastVoiceAtRef.current && now - lastVoiceAtRef.current > AUTO_SILENCE_MS) {
            finishCaptureRef.current?.(elapsed >= AUTO_MIN_MS);
          } else if (elapsed > AUTO_MAX_MS) {
            finishCaptureRef.current?.(true);
          }
        }

        micRafRef.current = requestAnimationFrame(pump);
      };
      pump();
    })();

    micInitPromiseRef.current = setup;
    try {
      await setup;
    } finally {
      if (micInitPromiseRef.current === setup) micInitPromiseRef.current = null;
    }
  }, []);

  const stopAll = useCallback(() => {
    if (capturingRef.current) {
      finishCapture(false);
    }
    setIsRecording(false);
    setVoicePending(false);
    voicePendingRef.current = false;
    stopLiveSpeech(true);
    stopEverything();
    setStatus('idle');
  }, [finishCapture, stopEverything, setStatus, stopLiveSpeech]);

  const startRecording = useCallback(
    async (mode = 'manual') => {
      if (capturingRef.current) return;
      wakeCarvy();
      try {
        await ensureMic();
        if (capturingRef.current) return;
        beginCapture(mode);
      } catch (err) {
        console.warn('Microphone access denied or unavailable:', err);
        setIsRecording(false);
        shutdownMic();
        setStatus('idle');
        inputRef.current?.focus();
      }
    },
    [beginCapture, ensureMic, setStatus, shutdownMic, wakeCarvy]
  );

  startRecordingRef.current = startRecording;

  useEffect(() => {
    if (
      !wakeWordEnabled ||
      !listeningEnabled ||
      isSleeping ||
      isRecording ||
      voicePending ||
      approval ||
      computerControlling ||
      status !== 'idle' ||
      document.hidden
    ) {
      return undefined;
    }
    const SpeechRecognition =
      window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) return undefined;

    let disposed = false;
    let triggered = false;
    let restartTimer = null;
    let recognition = null;

    const handleTranscript = (event) => {
      if (disposed || triggered) return;
      let text = '';
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        text += ` ${event.results[i][0]?.transcript || ''}`;
      }
      const cleaned = text.replace(/\s+/g, ' ').trim();
      if (!cleaned) return;
      const match = cleaned.match(/\b(?:hey|hi|ok|okay)\s+carv(?:y|ey|ie)\b/i);
      if (!match) return;
      triggered = true;
      const command = cleaned
        .slice(match.index + match[0].length)
        .replace(/^[\s,.:;!?-]+/, '')
        .trim();
      try {
        recognition?.abort();
      } catch {
        // ignore
      }
      wakeCarvy();
      if (command) {
        setCompactComposing(false);
        sendText(command);
      } else {
        startRecordingRef.current?.('manual');
      }
    };

    const start = () => {
      if (disposed || triggered) return;
      try {
        recognition = new SpeechRecognition();
      } catch {
        disposed = true;
        return;
      }
      recognition.continuous = true;
      recognition.interimResults = true;
      recognition.lang = 'en-US';
      recognition.onresult = handleTranscript;
      recognition.onerror = (event) => {
        if (
          event?.error === 'not-allowed' ||
          event?.error === 'service-not-allowed' ||
          event?.error === 'audio-capture'
        ) {
          disposed = true;
        }
      };
      recognition.onend = () => {
        if (wakeWordRecRef.current === recognition) {
          wakeWordRecRef.current = null;
        }
        if (!disposed && !triggered) {
          restartTimer = window.setTimeout(start, 800);
        }
      };
      wakeWordRecRef.current = recognition;
      try {
        recognition.start();
      } catch {
        wakeWordRecRef.current = null;
        if (!disposed && !triggered) {
          restartTimer = window.setTimeout(start, 1200);
        }
      }
    };

    start();
    return () => {
      disposed = true;
      if (restartTimer) window.clearTimeout(restartTimer);
      if (recognition) {
        try {
          recognition.abort();
        } catch {
          // ignore
        }
        if (wakeWordRecRef.current === recognition) {
          wakeWordRecRef.current = null;
        }
      }
    };
  }, [
    wakeWordEnabled,
    listeningEnabled,
    isSleeping,
    isRecording,
    voicePending,
    approval,
    computerControlling,
    status,
    sendText,
    wakeCarvy,
  ]);

  const toggleRecording = useCallback(() => {
    wakeCarvy();
    if (capturingRef.current) {
      finishCapture(true);
    } else if (status === 'speaking' || status === 'thinking') {
      stopAll();
    } else {
      startRecording('manual');
    }
  }, [finishCapture, status, startRecording, stopAll, wakeCarvy]);

  const toggleListening = useCallback(() => {
    if (isSleeping) {
      wakeCarvy();
      setListeningEnabled(true);
      ensureMic().catch((err) => console.warn('Microphone access denied or unavailable:', err));
      return;
    }
    if (listeningEnabled) {
      setListeningEnabled(false);
      if (capturingRef.current) {
        finishCapture(false);
        setStatus('idle');
      } else if (voicePendingRef.current) {
        voicePendingRef.current = false;
        setVoicePending(false);
        setIsRecording(false);
        stopLiveSpeech(true);
        stopEverything();
        setStatus('idle');
      } else if (status === 'speaking' || status === 'thinking') {
        stopAll();
      }
      return;
    }
    wakeCarvy();
    setListeningEnabled(true);
    ensureMic().catch((err) => console.warn('Microphone access denied or unavailable:', err));
  }, [
    isSleeping,
    listeningEnabled,
    ensureMic,
    finishCapture,
    setStatus,
    stopLiveSpeech,
    stopEverything,
    status,
    stopAll,
    wakeCarvy,
  ]);

  const handleOrbClick = useCallback(() => {
    if (dragStateRef.current.moved) {
      dragStateRef.current.moved = false;
      return;
    }
    toggleListening();
  }, [toggleListening]);

  useEffect(() => {
    const handleKeyDown = (e) => {
      // Ctrl+Space (or Cmd+Space) or Alt+J toggles voice ON/OFF
      if (((e.ctrlKey || e.metaKey) && e.code === 'Space') || (e.altKey && e.key.toLowerCase() === 'j')) {
        e.preventDefault();
        toggleRecording();
      } else if (e.key === 'Escape') {
        e.preventDefault();
        stopAll();
      }
    };
    window.addEventListener('keydown', handleKeyDown);

    let cleanupOverlay = null;
    if (window.carvyOverlay?.onActivate) {
      cleanupOverlay = window.carvyOverlay.onActivate(() => {
        wakeCarvy();
        inputRef.current?.focus();
      });
    }

    let cleanupToggleVoice = null;
    if (window.carvyOverlay?.onToggleVoice) {
      cleanupToggleVoice = window.carvyOverlay.onToggleVoice(() => {
        toggleRecording();
      });
    }

    let cleanupStop = null;
    if (window.carvyOverlay?.onStop) {
      cleanupStop = window.carvyOverlay.onStop(() => {
        stopAll();
      });
    }

    let cleanupEmergencyStop = null;
    if (window.carvyOverlay?.onEmergencyStop) {
      cleanupEmergencyStop = window.carvyOverlay.onEmergencyStop(() => {
        stopAll();
      });
    }

    return () => {
      window.removeEventListener('keydown', handleKeyDown);
      cleanupOverlay?.();
      cleanupToggleVoice?.();
      cleanupStop?.();
      cleanupEmergencyStop?.();
    };
  }, [toggleRecording, stopAll, wakeCarvy]);

  useEffect(() => {
    if (status !== 'listening' && liveTranscript) {
      setLiveTranscript('');
    }
  }, [status, liveTranscript]);

  useEffect(() => {
    if (!voicePending) return;
    const hasNewUserMessage = messages
      .slice(voiceStopMessageCountRef.current)
      .some((message) => message.role === 'user');
    if (hasNewUserMessage || status === 'idle') {
      setVoicePending(false);
    }
  }, [messages, status, voicePending]);

  useEffect(() => {
    let cancelled = false;
    const resumeAudio = () => {
      micCtxRef.current?.resume?.().catch(() => {});
    };
    const handleVisibility = () => {
      if (
        document.hidden &&
        capturingRef.current &&
        recordingModeRef.current === 'auto'
      ) {
        finishCaptureRef.current?.(false);
      }
    };
    window.addEventListener('pointerdown', resumeAudio, { passive: true });
    window.addEventListener('keydown', resumeAudio);
    document.addEventListener('visibilitychange', handleVisibility);

    const boot = async () => {
      try {
        await ensureMic();
        if (cancelled) shutdownMic();
      } catch (err) {
        if (!cancelled) {
          console.warn('Always-on listening unavailable; click the robot to retry:', err);
        }
      }
    };
    boot();

    return () => {
      cancelled = true;
      window.removeEventListener('pointerdown', resumeAudio);
      window.removeEventListener('keydown', resumeAudio);
      document.removeEventListener('visibilitychange', handleVisibility);
      stopLiveSpeech(true);
      shutdownMic();
      window.carvyOverlay?.endDrag?.();
    };
  }, [ensureMic, shutdownMic, stopLiveSpeech]);

  const lastMessage = messages[messages.length - 1];
  const lastUserMsg = [...messages].reverse().find((m) => m.role === 'user');
  const lastAssistantMsg = [...messages].reverse().find((m) => m.role === 'assistant');

  // Compact mode shows the latest exchange beside the robot: the user's line
  // first, then Carvy's streaming/final answer.
  const awaitingAnswer = status === 'thinking' && lastMessage?.role === 'user';
  const showLiveTranscript = status === 'listening' && Boolean(liveTranscript);
  const showVoiceStatus = isRecording || voicePending || showLiveTranscript;
  const compactLines = [];
  if (compactMode && showVoiceStatus) {
    const voiceLine = voicePending && !isRecording
      ? 'Transcribing your voice...'
      : liveTranscript
        ? `You: "${liveTranscript}"`
        : 'Listening... speak now';
    compactLines.push({ role: 'user', text: voiceLine });
  } else if (compactMode && lastUserMsg) {
    compactLines.push({ role: 'user', text: `You: "${lastUserMsg.content}"` });
  }
  if (
    compactMode &&
    !showVoiceStatus &&
    !awaitingAnswer &&
    lastAssistantMsg?.content
  ) {
    compactLines.push({ role: 'assistant', text: lastAssistantMsg.content });
  }
  const streamText = compactLines.map((line) => line.text).join('\n');
  const isStreaming =
    Boolean(lastAssistantMsg?.streaming) ||
    status === 'listening' ||
    status === 'thinking' ||
    isRecording ||
    voicePending;
  // One box only: the latest exchange stays visible after Carvy answers.
  // Clicking the box switches it to an input (hiding the old answer) so the
  // user can write the next message; submitting shows the new "You:" line,
  // then the new answer streams in as usual.
  const showCompactConversation =
    compactMode && compactLines.length > 0 && !compactComposing;

  useEffect(() => {
    if (
      compactMode &&
      showVoiceStatus &&
      compactComposing &&
      !typingRef.current &&
      !inputTextRef.current.trim()
    ) {
      setCompactComposing(false);
    }
  }, [compactMode, showVoiceStatus, compactComposing]);

  useEffect(() => {
    if (!voicePending) return undefined;
    const timer = window.setTimeout(() => {
      if (voicePendingRef.current) {
        voicePendingRef.current = false;
        setVoicePending(false);
        setStatus('idle');
      }
    }, 45000);
    return () => window.clearTimeout(timer);
  }, [voicePending, setStatus]);

  useEffect(() => {
    if (streamBoxRef.current) {
      streamBoxRef.current.scrollTop = streamBoxRef.current.scrollHeight;
    }
  }, [streamText, showCompactConversation, isStreaming]);

  const beginCompactCompose = () => {
    wakeCarvy();
    cancelVoiceForTyping();
    setCompactComposing(true);
    requestAnimationFrame(() => inputRef.current?.focus());
  };

  const cancelCompactComposeIfEmpty = () => {
    if (!inputText.trim() && compactLines.length > 0) {
      setCompactComposing(false);
    }
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    if (!inputText.trim()) return;
    wakeCarvy();
    const hadPendingVoice = voicePendingRef.current;
    if (capturingRef.current) finishCapture(false);
    if (hadPendingVoice) stopEverything();
    typingRef.current = false;
    inputTextRef.current = '';
    setIsRecording(false);
    setVoicePending(false);
    voicePendingRef.current = false;
    stopLiveSpeech(true);
    sendText(inputText);
    setInputText('');
    setCompactComposing(false);
  };

  const handleClearChat = useCallback(() => {
    wakeCarvy();
    if (capturingRef.current) finishCapture(false);
    typingRef.current = false;
    inputTextRef.current = '';
    setIsRecording(false);
    setVoicePending(false);
    voicePendingRef.current = false;
    stopLiveSpeech(true);
    clearMessages();
    setCompactComposing(true);
  }, [finishCapture, stopLiveSpeech, clearMessages, wakeCarvy]);

  return (
    <div
      ref={backdropRef}
      className={`app-backdrop ${isElectronOverlay ? 'overlay-transparent' : ''}`}
    >
      <div
        ref={shellRef}
        className={`hud-shell ${compactMode ? 'compact-mode' : ''} ${
          !compactMode && activeView !== 'assistant' ? 'workspace-mode' : ''
        }`}
        onPointerDown={handleShellPointerDown}
      >
        {!compactMode && (
          <AppNav
            activeView={activeView}
            onNavigate={navigateTo}
            connectionState={connectionState}
            missionConnectionState={mission.connectionState}
            stats={mission.stats}
          />
        )}

        {!compactMode && activeView === 'assistant' && (
          <StatusBar
            status={status}
            voicePending={voicePending}
            connectionState={connectionState}
            compactMode={compactMode}
            showSettings={showSettings}
            onToggleSettings={() => setShowSettings((prev) => !prev)}
            onToggleCompact={() => {
              setShowSettings(false);
              setActiveView('assistant');
              setCompactMode((prev) => !prev);
            }}
            onClearChat={handleClearChat}
          />
        )}

        {compactMode ? (
          <main className="hud-body compact-body">
            <section className="orb-stage">
              <div className="orb-anchor">
                <CarvyRobot
                  emotion={robotState.emotion}
                  activity={robotState.activity}
                  intensity={robotState.intensity}
                  listeningEnabled={listeningEnabled}
                  audioLevelRef={audioLevelRef}
                  bandsRef={bandsRef}
                  onClick={handleOrbClick}
                  size={150}
                />
              </div>

              <MiniChatPanel
                isRecording={isRecording}
                voicePending={voicePending}
                compactLines={compactLines}
                showCompactConversation={showCompactConversation}
                isStreaming={isStreaming}
                inputText={inputText}
                liveTranscript={liveTranscript}
                inputRef={inputRef}
                streamBoxRef={streamBoxRef}
                onExpand={() => {
                  setActiveView('assistant');
                  setCompactMode(false);
                }}
                onSubmit={handleSubmit}
                onInputChange={handleManualInputChange}
                onInputIntent={handleManualInputIntent}
                onInputBlur={handleManualInputBlur}
                onBeginCompose={beginCompactCompose}
                onCancelComposeIfEmpty={cancelCompactComposeIfEmpty}
              />
            </section>
          </main>
        ) : activeView === 'mission' ? (
          <div className="workspace-scroll view-mission">
            <MissionControl mission={mission} onNavigate={navigateTo} />
          </div>
        ) : activeView === 'brain' ? (
          <div className="workspace-scroll view-brain">
            <AgentBrainPage mission={mission} onNavigate={navigateTo} />
          </div>
        ) : activeView === 'memory' ? (
          <div className="workspace-scroll view-memory">
            <MemoryCenter />
          </div>
        ) : activeView === 'system' ? (
          <div className="workspace-scroll view-system">
            <SystemControl />
          </div>
        ) : activeView === 'automation' ? (
          <div className="workspace-scroll view-automation">
            <AutomationCenter />
          </div>
        ) : (
          <>
            <main className="hud-body">
              <section className="orb-stage">
                <div className="orb-anchor">
                  <CarvyRobot
                    emotion={robotState.emotion}
                    activity={robotState.activity}
                    intensity={robotState.intensity}
                    listeningEnabled={listeningEnabled}
                    audioLevelRef={audioLevelRef}
                    bandsRef={bandsRef}
                    onClick={handleOrbClick}
                    size={184}
                  />
                </div>
                <div className="orb-caption">
                  <CarvyStatus state={robotState} />
                </div>
              </section>

              <section className="chat-panel">
                {showSettings ? (
                  <SettingsPanel
                    permissions={permissions}
                    onUpdatePermissions={updatePermissions}
                    contextPreview={contextPreview}
                    onRequestPreview={requestContextPreview}
                    sleepMinutes={sleepMinutes}
                    onSleepMinutesChange={handleSleepMinutesChange}
                    wakeWordEnabled={wakeWordEnabled}
                    onWakeWordChange={handleWakeWordChange}
                    onClose={() => setShowSettings(false)}
                  />
                ) : (
                  <ChatWindow
                    messages={messages}
                    status={status}
                    isRecording={isRecording}
                    voicePending={voicePending}
                    liveTranscript={liveTranscript}
                    onQuickPrompt={sendText}
                  />
                )}
              </section>
            </main>

            <form className="input-dock no-drag" onSubmit={handleSubmit}>
              <div className="text-input-wrap">
                <input
                  ref={inputRef}
                  id="carvy-chat-input"
                  name="chatPrompt"
                  type="text"
                  className="text-input"
                  placeholder={
                    isRecording
                      ? liveTranscript || 'Listening...'
                      : voicePending
                        ? 'Transcribing your voice...'
                        : 'Ask Carvy anything...'
                  }
                  value={inputText}
                  onChange={handleManualInputChange}
                  onPointerDown={handleManualInputIntent}
                  onKeyDown={handleManualInputIntent}
                  onBlur={handleManualInputBlur}
                />
                <button
                  type="submit"
                  className="send-btn"
                  disabled={!inputText.trim()}
                  title="Send message"
                >
                  <Send size={15} />
                </button>
              </div>
            </form>
          </>
        )}
      </div>

      {computerControlling && (
        <div className="computer-control-banner no-drag" role="alert">
          <span className="computer-control-dot" aria-hidden="true" />
          <span className="computer-control-text">
            Carvy is controlling your desktop with its virtual cursor.
          </span>
          <button
            type="button"
            className="computer-stop-btn"
            onClick={stopComputerControl}
            title="Stop desktop control now (Ctrl+Alt+Esc)"
          >
            STOP
          </button>
        </div>
      )}

      <ApprovalPrompt approval={approval} onDecision={respondApproval} />

      <ReminderAlerts
        alerts={reminderAlerts}
        onDismiss={dismissReminderAlert}
      />
    </div>
  );
}
