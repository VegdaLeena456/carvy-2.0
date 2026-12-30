import { LoaderCircle } from 'lucide-react';

export default function CarvyStatus({ state, compact = false }) {
  const activity = state?.activity || 'idle';
  const mask = (state?.activityLabel || 'Standby').toLowerCase().replace(/\s+/g, '-');
  const showEmotion =
    state?.emotion &&
    state.emotion !== 'neutral' &&
    state.emotion !== 'listening' &&
    state.emotion !== 'thinking' &&
    state.emotion !== 'error' &&
    state.emotion !== 'waiting_for_approval' &&
    state.emotion !== state.activity;

  const caption = state?.caption || '';
  const showCaption =
    Boolean(caption) &&
    caption !== state?.activityLabel &&
    !(showEmotion && caption === state?.emotionLabel);

  return (
    <div className={`carvy-status ${compact ? 'compact' : ''} activity-${activity} ${mask}`}>
      <div className="carvy-status-top">
        <span className="carvy-status-dot" aria-hidden="true" />
        <span className="carvy-status-label">{state?.activityLabel || 'Standby'}</span>
        {showEmotion && (
          <span className="carvy-status-emotion">· {state.emotionLabel}</span>
        )}
        {state?.executing && (
          <span className="carvy-status-executing">
            <LoaderCircle size={11} className="carvy-spin" />
            Task
          </span>
        )}
      </div>
      {showCaption && <div className="carvy-status-caption">{caption}</div>}
      {(state?.approvalActive || state?.errorActive) && (
        <div className="carvy-status-tags">
          {state?.approvalActive && (
            <span className="carvy-approval-pill">Needs approval</span>
          )}
          {state?.errorActive && (
            <span className="carvy-error-pill" title={state.errorMessage}>
              Error
            </span>
          )}
        </div>
      )}
    </div>
  );
}
