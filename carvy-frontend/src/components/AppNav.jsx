import {
  Activity,
  BellRing,
  BrainCircuit,
  Database,
  LayoutDashboard,
  MessageSquare,
  Radio,
  Settings2,
  ShieldAlert,
  Wifi,
  WifiOff,
} from 'lucide-react';

const NAV_ITEMS = [
  { id: 'assistant', label: 'AI Conversation', icon: MessageSquare },
  { id: 'mission', label: 'Mission Control', icon: LayoutDashboard },
  { id: 'automation', label: 'Automation', icon: BellRing },
  { id: 'brain', label: 'Agent Brain', icon: BrainCircuit },
  { id: 'memory', label: 'Memory Center', icon: Database },
  { id: 'system', label: 'System Control', icon: Settings2 },
];

export default function AppNav({
  activeView,
  onNavigate,
  connectionState,
  missionConnectionState,
  stats,
}) {
  const chatLive = connectionState === 'connected';
  const missionLive = missionConnectionState === 'connected';
  const activeCount = stats?.activeTasks || 0;
  const pendingCount = stats?.pendingApprovals || 0;

  return (
    <header className="app-nav drag-region">
      <button
        type="button"
        className="app-brand no-drag"
        onClick={() => onNavigate('mission')}
        aria-label="Carvy Mission Control home"
      >
        <span className="app-brand-mark">
          <Activity size={18} />
        </span>
        <span className="app-brand-copy">
          <span className="app-brand-name">CARVY</span>
          <span className="app-brand-sub">Autonomous Operations</span>
        </span>
      </button>

      <nav className="app-nav-tabs no-drag" aria-label="Primary">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const active = activeView === item.id;
          const badge =
            item.id === 'mission' && activeCount > 0
              ? activeCount
              : item.id === 'mission' && pendingCount > 0
                ? pendingCount
                : null;
          return (
            <button
              key={item.id}
              type="button"
              className={`app-nav-tab ${active ? 'active' : ''}`}
              onClick={() => onNavigate(item.id)}
              aria-current={active ? 'page' : undefined}
            >
              <Icon size={15} />
              <span>{item.label}</span>
              {badge !== null && (
                <span className={`app-nav-badge ${item.id === 'mission' && activeCount > 0 ? 'live' : 'warn'}`}>
                  {badge}
                </span>
              )}
            </button>
          );
        })}
      </nav>

      <div className="app-nav-status no-drag">
        {pendingCount > 0 && (
          <button
            type="button"
            className="nav-alert-chip"
            onClick={() => onNavigate('mission')}
            title="Pending approvals"
          >
            <ShieldAlert size={13} />
            <span>{pendingCount} pending</span>
          </button>
        )}
        <span
          className={`nav-link-chip ${missionLive ? 'connected' : 'offline'}`}
          title={missionLive ? 'Mission event stream connected' : 'Mission event stream offline'}
        >
          {missionLive ? <Radio size={12} /> : <WifiOff size={12} />}
          <span>Mission</span>
        </span>
        <span
          className={`nav-link-chip ${chatLive ? 'connected' : 'offline'}`}
          title={chatLive ? 'Assistant WebSocket connected' : 'Assistant WebSocket offline'}
        >
          {chatLive ? <Wifi size={12} /> : <WifiOff size={12} />}
          <span>Assistant</span>
        </span>
      </div>
    </header>
  );
}
