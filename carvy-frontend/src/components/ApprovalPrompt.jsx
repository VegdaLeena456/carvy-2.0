import { ShieldAlert } from 'lucide-react';

export default function ApprovalPrompt({ approval, onDecision }) {
  if (!approval) return null;

  const hasArguments =
    approval.arguments &&
    typeof approval.arguments === 'object' &&
    Object.keys(approval.arguments).length > 0;

  return (
    <div className="approval-backdrop no-drag" role="presentation">
      <div
        className="approval-card"
        role="dialog"
        aria-modal="true"
        aria-labelledby="approval-title"
      >
        <div className="approval-head">
          <span className="approval-icon">
            <ShieldAlert size={18} />
          </span>
          <h2 id="approval-title">Approve this action?</h2>
        </div>

        <p className="approval-summary">{approval.summary}</p>

        <div className="approval-meta">
          <span>
            <span className="approval-label">Tool</span> {approval.tool}
          </span>
          <span>
            <span className="approval-label">Source</span> {approval.source}
          </span>
        </div>

        {hasArguments && (
          <details className="approval-details">
            <summary>View details</summary>
            <pre>{JSON.stringify(approval.arguments, null, 2)}</pre>
          </details>
        )}

        <p className="approval-note">
          Nothing happens unless you approve. The request expires automatically.
        </p>

        <div className="approval-actions">
          <button
            type="button"
            className="approval-deny"
            onClick={() => onDecision(approval.id, false)}
          >
            Deny
          </button>
          <button
            type="button"
            className="approval-approve"
            onClick={() => onDecision(approval.id, true)}
          >
            Approve
          </button>
        </div>
      </div>
    </div>
  );
}
