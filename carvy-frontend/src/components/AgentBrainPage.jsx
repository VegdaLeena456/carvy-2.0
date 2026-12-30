import { useMemo, useState } from 'react';
import {
  ArrowLeft,
  BrainCircuit,
  Clock,
  MousePointer2,
  Move3d,
  Radio,
  RotateCcw,
  Sparkles,
  Wifi,
  WifiOff,
  ZoomIn,
} from 'lucide-react';
import AgentBrainCanvas from './AgentBrainCanvas';
import { REGIONS, REGION_MAP, formatClock, timeAgo } from '../lib/mission';

function RegionSignals({ events, selectedRegion }) {
  const [showAll, setShowAll] = useState(false);
  const matching = useMemo(() => {
    const rows = showAll
      ? events || []
      : (events || []).filter((event) => event.region === selectedRegion);
    return [...rows].sort(
      (a, b) => (b.createdAt || 0) - (a.createdAt || 0) || (b.id || 0) - (a.id || 0)
    );
  }, [events, selectedRegion, showAll]);

  const regionInfo = REGION_MAP[selectedRegion];

  return (
    <section className="mission-panel side-panel brain-feed-panel">
      <div className="panel-heading">
        <div>
          <span className="panel-eyebrow">Signal Feed</span>
          <h2>{showAll ? 'All regions' : regionInfo.label}</h2>
        </div>
        <button
          type="button"
          className="mission-btn ghost small"
          onClick={() => setShowAll((prev) => !prev)}
        >
          {showAll ? 'Selected region' : 'Show all'}
        </button>
      </div>
      {matching.length === 0 ? (
        <div className="mission-empty compact">
          <span className="mission-empty-icon">
            <Radio size={18} />
          </span>
          <strong>No signals yet</strong>
          <p>Run a mission and real backend activity will flow into this region.</p>
        </div>
      ) : (
        <div className="brain-feed-list">
          {matching.slice(0, 10).map((event) => {
            const region = REGION_MAP[event.region] || REGION_MAP.reasoning;
            return (
              <div className="brain-feed-item" key={event.id}>
                <span
                  className="brain-feed-dot"
                  style={{ background: region.color, boxShadow: `0 0 10px ${region.color}` }}
                />
                <div className="brain-feed-body">
                  <div className="brain-feed-head">
                    <span className="brain-feed-type">
                      {(event.type || 'event').replace(/_/g, ' ')}
                    </span>
                    <span className="brain-feed-time">{formatClock(event.createdAt)}</span>
                  </div>
                  <p>{event.message || (event.type || 'event').replace(/_/g, ' ')}</p>
                  <div className="brain-feed-meta">
                    <span style={{ color: region.color }}>{region.label}</span>
                    <span>{timeAgo(event.createdAt)}</span>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}

export default function AgentBrainPage({ mission, onNavigate }) {
  const { connectionState, events, stats } = mission;
  const [selectedRegion, setSelectedRegion] = useState('reasoning');
  const connected = connectionState === 'connected';
  const regionInfo = REGION_MAP[selectedRegion];

  const regionStats = useMemo(() => {
    const nowSeconds = Date.now() / 1000;
    const base = Object.fromEntries(
      REGIONS.map((region) => [region.key, { count: 0, last: 0 }])
    );
    (events || []).forEach((event) => {
      const key = REGION_MAP[event.region] ? event.region : 'reasoning';
      if (nowSeconds - (event.createdAt || 0) <= 120) {
        base[key].count += 1;
      }
      if ((event.createdAt || 0) > base[key].last) {
        base[key].last = event.createdAt || 0;
      }
    });
    return base;
  }, [events]);

  const totalSignals = REGIONS.reduce(
    (sum, region) => sum + regionStats[region.key].count,
    0
  );
  const latestSignal = useMemo(() => {
    let latest = 0;
    (events || []).forEach((event) => {
      if ((event.createdAt || 0) > latest) latest = event.createdAt || 0;
    });
    return latest;
  }, [events]);
  const maxCount = Math.max(1, ...REGIONS.map((region) => regionStats[region.key].count));

  return (
    <div className="brain-page">
      <section className="brain-header">
        <div className="brain-header-copy">
          <button
            type="button"
            className="mission-btn ghost small back-btn"
            onClick={() => onNavigate?.('mission')}
          >
            <ArrowLeft size={13} /> Mission Control
          </button>
          <div className="mission-eyebrow">
            <BrainCircuit size={13} /> LIVE NEURAL GRAPH
          </div>
          <h1>Agent Brain</h1>
          <p>
            An abstract view of Carvy&apos;s five intelligence regions. Activity is driven by
            real backend mission events — now showing {stats.activeTasks || 0} active mission
            {stats.activeTasks === 1 ? '' : 's'}.
          </p>
        </div>
        <div className="brain-header-meta">
          <span className={`mission-live-pill ${connected ? 'connected' : 'offline'}`}>
            {connected ? <Wifi size={13} /> : <WifiOff size={13} />}
            {connected ? 'Live event stream' : 'Event stream offline'}
          </span>
          <div className="brain-meta-chips">
            <span className="brain-meta-chip">
              <Sparkles size={12} /> {totalSignals} signals / 2m
            </span>
            <span className="brain-meta-chip">
              <Clock size={12} /> {latestSignal ? timeAgo(latestSignal) : 'no activity yet'}
            </span>
          </div>
        </div>
      </section>

      <div className="brain-layout">
        <section className="brain-stage-panel">
          <div className="brain-stage">
            <AgentBrainCanvas
              events={events}
              selectedRegion={selectedRegion}
              onSelectRegion={setSelectedRegion}
            />
            <div className="brain-stage-top">
              <span className="brain-stage-tag">
                <span
                  className="brain-live-dot"
                  style={{
                    background: connected ? '#34d399' : '#64748b',
                    boxShadow: connected ? '0 0 12px #34d399' : 'none',
                  }}
                />
                {connected ? 'LIVE SIGNAL VISUALIZATION' : 'IDLE VISUALIZATION'}
              </span>
              {regionInfo && (
                <span
                  className="brain-stage-selected"
                  style={{ '--region-color': regionInfo.color }}
                >
                  <span className="brain-stage-selected-dot" />
                  {regionInfo.label}
                </span>
              )}
            </div>
            <div className="brain-stage-hints">
              <span>
                <Move3d size={12} /> Drag to rotate
              </span>
              <span>
                <Move3d size={12} /> Shift/right-drag to pan
              </span>
              <span>
                <ZoomIn size={12} /> Scroll to zoom
              </span>
              <span>
                <MousePointer2 size={12} /> Click a region
              </span>
              <span>
                <RotateCcw size={12} /> Double-click to reset
              </span>
            </div>
          </div>
        </section>

        <aside className="brain-side">
          <section className="mission-panel side-panel brain-region-panel">
            <div className="panel-heading">
              <div>
                <span className="panel-eyebrow">Intelligence Regions</span>
                <h2>Select a cluster</h2>
              </div>
              <span className="count-pill">{REGIONS.length}</span>
            </div>
            <div className="brain-region-list">
              {REGIONS.map((region) => {
                const info = regionStats[region.key];
                const active = selectedRegion === region.key;
                const width = info.count
                  ? Math.max(8, Math.round((info.count / maxCount) * 100))
                  : 0;
                return (
                  <button
                    key={region.key}
                    type="button"
                    className={`brain-region-row ${active ? 'active' : ''}`}
                    style={{ '--region-color': region.color }}
                    onClick={() => setSelectedRegion(region.key)}
                    aria-pressed={active}
                  >
                    <span className="brain-region-row-top">
                      <span className="brain-region-name">
                        <span
                          className="brain-region-dot"
                          style={{ background: region.color, boxShadow: `0 0 10px ${region.color}` }}
                        />
                        {region.label}
                      </span>
                      <span className="brain-region-count">{info.count} / 2m</span>
                    </span>
                    <span className="brain-region-track">
                      <span
                        className="brain-region-fill"
                        style={{ width: `${width}%`, background: region.color }}
                      />
                    </span>
                  </button>
                );
              })}
            </div>

            <div
              className="brain-region-detail"
              style={{ '--region-color': regionInfo.color }}
            >
              <div className="brain-region-detail-head">
                <span className="brain-region-detail-mark" />
                <h3>{regionInfo.label}</h3>
              </div>
              <p>{regionInfo.description}</p>
              <div className="brain-region-detail-meta">
                {regionStats[selectedRegion].last
                  ? `Last signal ${timeAgo(regionStats[selectedRegion].last)}`
                  : 'No signals recorded yet'}
              </div>
            </div>
          </section>

          <RegionSignals events={events} selectedRegion={selectedRegion} />
        </aside>
      </div>
    </div>
  );
}
