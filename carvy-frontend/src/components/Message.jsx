import { Sparkles, User } from 'lucide-react';

const LINK_TOKEN = /\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)|(https?:\/\/[^\s<>"']+|www\.[^\s<>"']+)/gi;

function friendlyLinkLabel(url, fallbackLabel = '') {
  const cleanLabel = fallbackLabel.trim();
  if (
    cleanLabel &&
    !/^https?:\/\//i.test(cleanLabel) &&
    !/^www\./i.test(cleanLabel) &&
    cleanLabel.toLowerCase() !== 'link'
  ) {
    return cleanLabel;
  }
  try {
    const normalized = /^www\./i.test(url) ? `https://${url}` : url;
    const host = new URL(normalized).hostname.replace(/^www\./i, '').toLowerCase();
    if (host === 'youtu.be' || host.endsWith('youtube.com')) return 'YouTube link';
    if (host.endsWith('github.com')) return 'GitHub link';
    if (host.endsWith('linkedin.com')) return 'LinkedIn link';
    if (host.endsWith('notion.so') || host.endsWith('notion.site')) return 'Notion link';
    if (host.endsWith('google.com')) return 'Google link';
    return `${host} link`;
  } catch {
    return 'Open link';
  }
}

export function renderLinkedText(content) {
  const text = String(content ?? '');
  const nodes = [];
  let lastIndex = 0;
  let match;
  let key = 0;
  LINK_TOKEN.lastIndex = 0;

  while ((match = LINK_TOKEN.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index));
    }

    if (match[2]) {
      const href = match[2];
      nodes.push(
        <a
          key={`link-${key}`}
          className="msg-link"
          href={href}
          target="_blank"
          rel="noopener noreferrer"
          title={href}
        >
          {friendlyLinkLabel(href, match[1])}
        </a>
      );
    } else {
      const rawUrl = (match[3] || '').replace(/[.,;:!?)\]]+$/, '');
      const trailing = (match[3] || '').slice(rawUrl.length);
      const href = /^www\./i.test(rawUrl) ? `https://${rawUrl}` : rawUrl;
      nodes.push(
        <a
          key={`link-${key}`}
          className="msg-link"
          href={href}
          target="_blank"
          rel="noopener noreferrer"
          title={href}
        >
          {friendlyLinkLabel(href)}
        </a>
      );
      if (trailing) nodes.push(trailing);
    }

    key += 1;
    lastIndex = match.index + match[0].length;
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex));
  }
  return nodes;
}

export default function Message({ message }) {
  const isUser = message.role === 'user';

  return (
    <div className={`msg-row ${isUser ? 'user' : 'assistant'}`}>
      <div className={`msg-avatar ${isUser ? 'user' : 'assistant'}`}>
        {isUser ? <User size={14} /> : <Sparkles size={14} />}
      </div>

      <div className={`msg-bubble ${message.isError ? 'error' : ''}`}>
        <div>
          {renderLinkedText(message.content)}
          {message.streaming && <span className="typing-cursor" />}
        </div>
        {message.timestamp && (
          <div className="msg-meta">{message.timestamp}</div>
        )}
      </div>
    </div>
  );
}
