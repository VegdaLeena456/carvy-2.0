import { useState } from 'react';
import { AlarmClock, BellRing, Clock, X } from 'lucide-react';
import { apiFetch } from '../lib/api';

function formatDue(timestamp) {
  const date = new Date(Number(timestamp) || 0);
  if (Number.isNaN(date.getTime())) return '';
  return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

export default function ReminderAlerts({ alerts, onDismiss }) {
  const [busyKey, setBusyKey] = useState('');
  const [errors, setErrors] = useState({});

  if (!alerts || alerts.length === 0) return null;

  const snooze = async (alert) => {
    if (busyKey) return;
    setBusyKey(alert.alertKey);
    setErrors((prev) => ({ ...prev, [alert.alertKey]: '' }));
    try {
      await apiFetch(`/automation/reminders/${alert.id}/snooze`, {
        method: 'POST',
        body: { minutes: 5 },
      });
      onDismiss(alert.alertKey);
    } catch (err) {
      setErrors((prev) => ({
        ...prev,
        [alert.alertKey]: err.message || 'Could not snooze this reminder.',
      }));
    } finally {
      setBusyKey('');
    }
  };

  return (
    <div className="reminder-alert-stack no-drag">
      {alerts.map((alert) => {
        const isAlarm = alert.kind === 'alarm';
        return (
          <section
            key={alert.alertKey}
            className={`reminder-alert-card ${isAlarm ? 'alarm' : ''}`}
            role="alertdialog"
            aria-modal="false"
            aria-label={`${isAlarm ? 'Alarm' : 'Reminder'}: ${alert.title}`}
          >
            <div className="reminder-alert-head">
              <span className="reminder-alert-icon">
                {isAlarm ? <AlarmClock size={18} /> : <BellRing size={18} />}
              </span>
              <div>
                <span className="reminder-alert-kind">
                  {isAlarm ? 'ALARM' : 'REMINDER'}
                  {alert.recurrence && alert.recurrence !== 'none'
                    ? ` · ${alert.recurrence === 'weekdays' ? 'WEEKDAYS' : 'DAILY'}`
                    : ''}
                </span>
                <h3>{isAlarm && alert.title === 'Wake up' ? 'Wake up!' : alert.title}</h3>
                <div className="reminder-alert-time">
                  <Clock size={12} /> {formatDue(alert.at)}
                </div>
              </div>
              <button
                type="button"
                className="reminder-alert-dismiss-icon"
                onClick={() => onDismiss(alert.alertKey)}
                aria-label="Dismiss"
              >
                <X size={14} />
              </button>
            </div>
            {errors[alert.alertKey] && (
              <div className="reminder-alert-error">{errors[alert.alertKey]}</div>
            )}
            <div className="reminder-alert-actions">
              <button
                type="button"
                className="reminder-alert-snooze"
                onClick={() => snooze(alert)}
                disabled={busyKey === alert.alertKey || !alert.id}
              >
                {busyKey === alert.alertKey ? 'Snoozing...' : 'Snooze 5m'}
              </button>
              <button
                type="button"
                className="reminder-alert-dismiss"
                onClick={() => onDismiss(alert.alertKey)}
              >
                Dismiss
              </button>
            </div>
          </section>
        );
      })}
    </div>
  );
}
