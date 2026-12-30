import { Maximize2 } from 'lucide-react';
import { renderLinkedText } from '../Message';

export default function MiniChatPanel({
  isRecording = false,
  voicePending = false,
  compactLines = [],
  showCompactConversation = false,
  isStreaming = false,
  inputText = '',
  liveTranscript = '',
  inputRef,
  streamBoxRef,
  onExpand,
  onSubmit,
  onInputChange,
  onInputIntent,
  onInputBlur,
  onBeginCompose,
  onCancelComposeIfEmpty,
}) {
  return (
    <section className="mini-chat-panel no-drag" aria-label="Carvy chat">
      <header className="mini-chat-header">
        <button
          type="button"
          className="mini-control-btn expand-only"
          onClick={onExpand}
          title="Expand Chat HUD"
          aria-label="Expand Chat HUD"
        >
          <Maximize2 size={14} />
        </button>
      </header>

      <div className="mini-chat-body">
        {showCompactConversation ? (
          <div
            ref={streamBoxRef}
            className="orb-stream-box compact-stream-box compact-clickable mini-stream-box"
            onClick={onBeginCompose}
            onKeyDown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                onBeginCompose?.();
              }
            }}
            role="button"
            tabIndex={0}
            title="Click to write your next message"
          >
            {compactLines.map((line, index) => (
              <div
                key={`${line.role}-${index}`}
                className={`compact-stream-line ${
                  line.role === 'user' ? 'compact-user-line' : ''
                }`}
              >
                {renderLinkedText(line.text)}
              </div>
            ))}
            {isStreaming && <span className="typing-cursor" />}
          </div>
        ) : (
          <form className="compact-input-form mini-compose-form" onSubmit={onSubmit}>
            <div className="compact-compose-row">
              <input
                ref={inputRef}
                id="carvy-compact-input"
                name="compactPrompt"
                type="text"
                className="compact-text-input"
                aria-label="Message Carvy"
                placeholder={
                  isRecording
                    ? liveTranscript || 'Listening... speak now'
                    : voicePending
                      ? 'Transcribing your voice...'
                      : 'Message Carvy...'
                }
                value={inputText}
                onChange={onInputChange}
                onPointerDown={onInputIntent}
                onKeyDown={onInputIntent}
                onBlur={() => {
                  onCancelComposeIfEmpty?.();
                  onInputBlur?.();
                }}
                autoComplete="off"
              />
            </div>
          </form>
        )}
      </div>
    </section>
  );
}
