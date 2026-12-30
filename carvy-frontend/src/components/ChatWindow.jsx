import { useEffect, useRef } from 'react';
import { Sparkles, User } from 'lucide-react';
import Message from './Message';

const QUICK_PROMPTS = [
  'What can you help me with?',
  'Search the latest AI news',
  'List my GitHub repositories',
  'Explain quantum computing simply',
];

export default function ChatWindow({
  messages,
  status,
  isRecording,
  voicePending,
  liveTranscript,
  onQuickPrompt,
}) {
  const bottomRef = useRef(null);

  const lastMsg = messages[messages.length - 1];
  const showThinkingBubble =
    !isRecording &&
    !voicePending &&
    status === 'thinking' &&
    (!lastMsg || lastMsg.role !== 'assistant' || !lastMsg.streaming);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, showThinkingBubble, liveTranscript, isRecording, voicePending]);

  return (
    <div className="chat-scroll">
      {messages.length === 0 &&
      !showThinkingBubble &&
      !isRecording &&
      !voicePending ? (
        <div className="chat-empty">
          <h3>Carvy Neural Interface Ready</h3>
          <p>
            Tap the robot to speak, or type commands below. You can also use{' '}
            <strong>Ctrl+Space</strong> in overlay mode.
          </p>
          <div className="quick-prompts">
            {QUICK_PROMPTS.map((prompt) => (
              <button
                key={prompt}
                type="button"
                className="quick-chip"
                onClick={() => onQuickPrompt?.(prompt)}
              >
                {prompt}
              </button>
            ))}
          </div>
        </div>
      ) : (
        <>
          {messages.map((msg) => (
            <Message key={msg.id} message={msg} />
          ))}
          {isRecording && (
            <div className="msg-row user live-transcript-row" aria-live="polite">
              <div className="msg-avatar user">
                <User size={14} />
              </div>
              <div className="msg-bubble live-transcript-bubble">
                <div>
                  {liveTranscript || 'Listening... speak now'}
                  <span className="typing-cursor" />
                </div>
                <div className="live-transcript-label">
                  {liveTranscript ? 'Live transcript' : 'Listening now'}
                </div>
              </div>
            </div>
          )}
          {!isRecording && voicePending && (
            <div className="msg-row user voice-transcribing-row" aria-live="polite">
              <div className="msg-avatar user">
                <User size={14} />
              </div>
              <div className="msg-bubble live-transcript-bubble">
                <div>
                  Transcribing your voice
                  <span className="thinking-dots">
                    <span />
                    <span />
                    <span />
                  </span>
                </div>
                <div className="live-transcript-label">Voice captured</div>
              </div>
            </div>
          )}
          {showThinkingBubble && (
            <div className="msg-row assistant">
              <div className="msg-avatar assistant">
                <Sparkles size={14} />
              </div>
              <div className="msg-bubble thinking-bubble">
                <span>Thinking</span>
                <span className="thinking-dots">
                  <span />
                  <span />
                  <span />
                </span>
              </div>
            </div>
          )}
        </>
      )}
      <div ref={bottomRef} />
    </div>
  );
}
