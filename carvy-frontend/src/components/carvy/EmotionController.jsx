import { useMemo } from 'react';
import {
  EMOTION_LABELS,
  ACTIVITY_LABELS,
  clampIntensity,
  normalizeActivity,
  normalizeEmotion,
} from '../../lib/carvyEmotion';

/**
 * Centralized Carvy visual state controller.
 *
 * Priority (highest first):
 *   1. backend error / pending approval (must not be hidden)
 *   2. explicit sleep state (only while idle)
 *   3. live audio/voice activity: listening, speaking, thinking, executing
 *   4. backend-supplied emotion metadata (preserved while speaking)
 *   5. neutral
 *
 * Speaking and emotion are separate dimensions: the backend metadata keeps
 * the underlying emotion while the live audio pipeline drives `speaking`.
 */
export function useEmotionController({
  status = 'idle',
  emotionMeta = null,
  approval = null,
  lastError = null,
  isSleeping = false,
  isRecording = false,
  voicePending = false,
  computerControlling = false,
}) {
  return useMemo(() => {
    const metaEmotion = emotionMeta ? normalizeEmotion(emotionMeta.emotion) : null;
    const metaIntensity = emotionMeta ? clampIntensity(emotionMeta.intensity) : 0.5;
    const metaActivity = emotionMeta ? normalizeActivity(emotionMeta.activity) : null;

    const activeWork =
      status !== 'idle' ||
      isRecording ||
      voicePending ||
      Boolean(approval) ||
      Boolean(computerControlling);

    const sleeping = Boolean(isSleeping) && !activeWork && !lastError;
    const errorActive = Boolean(lastError);
    const approvalActive = Boolean(approval);

    let activity = 'idle';
    let emotion = 'neutral';
    let intensity = 0.5;

    if (errorActive) {
      activity = 'error';
      emotion = 'error';
      intensity = Math.max(metaEmotion === 'error' ? metaIntensity : 0.9, 0.85);
    } else if (approvalActive) {
      activity = 'waiting_for_approval';
      emotion = 'waiting_for_approval';
      intensity = Math.max(metaIntensity, 0.75);
    } else if (sleeping) {
      activity = 'sleeping';
      emotion = 'sleeping';
      intensity = 0.3;
    } else if (isRecording || (status === 'listening' && !voicePending)) {
      activity = 'listening';
      emotion = 'listening';
      intensity = 0.7;
    } else if (status === 'speaking') {
      activity = 'speaking';
      const speakingEmotion =
        metaEmotion &&
        (metaActivity === 'speaking' || metaActivity === 'idle')
          ? metaEmotion
          : null;
      emotion = speakingEmotion || 'neutral';
      intensity = speakingEmotion ? metaIntensity : 0.5;
    } else if (computerControlling) {
      activity = 'executing';
      emotion = metaEmotion && metaEmotion !== 'neutral' ? metaEmotion : 'thinking';
      intensity = metaEmotion ? metaIntensity : 0.7;
    } else if (status === 'thinking' || voicePending) {
      activity = 'thinking';
      if (metaEmotion && metaActivity === 'thinking') {
        emotion = metaEmotion;
        intensity = Math.max(metaIntensity, 0.6);
      } else {
        emotion = 'thinking';
        intensity = 0.7;
      }
    } else if (metaEmotion) {
      activity = 'idle';
      if (
        metaEmotion === 'thinking' ||
        metaEmotion === 'sleeping' ||
        metaEmotion === 'listening' ||
        metaEmotion === 'waiting_for_approval'
      ) {
        emotion = 'neutral';
        intensity = 0.5;
      } else {
        emotion = metaEmotion;
        intensity = metaIntensity;
      }
    }

    const executing = Boolean(computerControlling) || activity === 'executing';
    const speaking = activity === 'speaking';

    let caption = EMOTION_LABELS[emotion] || 'Ready';
    if (activity === 'listening') {
      caption = isRecording ? 'Listening... speak now' : 'Listening...';
    } else if (activity === 'thinking') {
      caption = voicePending ? 'Transcribing your voice...' : 'Thinking...';
    } else if (activity === 'speaking') {
      caption = 'Speaking...';
    } else if (activity === 'sleeping') {
      caption = 'Sleeping... click to wake';
    } else if (activity === 'waiting_for_approval') {
      caption = 'Waiting for your approval...';
    } else if (activity === 'executing') {
      caption = 'Executing task...';
    } else if (activity === 'error') {
      caption = 'Something went wrong';
    }

    return {
      emotion,
      intensity,
      activity,
      sleeping,
      executing,
      speaking,
      errorActive,
      approvalActive,
      emotionLabel: EMOTION_LABELS[emotion] || 'Ready',
      activityLabel: ACTIVITY_LABELS[activity] || 'Standby',
      caption,
      errorMessage: lastError?.message || '',
      meta: emotionMeta,
    };
  }, [
    status,
    emotionMeta,
    approval,
    lastError,
    isSleeping,
    isRecording,
    voicePending,
    computerControlling,
  ]);
}

export default useEmotionController;
