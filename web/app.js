// FH6 Dashboard — frontend.
// Opens a WebSocket to /ws, applies auto-reconnect, and renders
// incoming snapshots into the DOM with requestAnimationFrame coalescing.

(() => {
    'use strict';

    // ---- state ----
    let latest = null;          // most recent snapshot from server
    let pendingRender = false;  // set true when a render is queued
    let frames = 0;             // packet count over the last second
    let lastRateTs = performance.now();
    let lastPongTs = Date.now();
    let backoff = 500;
    const BACKOFF_MAX = 10_000;

    // ---- DOM refs ----
    const $ = (id) => document.getElementById(id);
    const els = {
        statusDot:    $('status-dot'),
        statusText:   $('status-text'),
        packetRate:   $('packet-rate'),
        age:          $('age'),
        clients:      $('clients'),
        speed:        $('speed'),
        gear:         $('gear'),
        lapTime:      $('lap-time'),
        timeGain:     $('time-gain'),
        lapNum:       $('lap-num'),
        position:     $('position'),
        fuelLevel:    $('fuel-level'),
        fuelFill:     $('fuel-fill'),
        fuelLap:      $('fuel-lap'),
        power:        $('power'),
        torque:       $('torque'),
        throttleFill: $('throttle-fill'),
        brakeFill:    $('brake-fill'),
        clutchFill:   $('clutch-fill'),
        tachFill:     $('tach-fill'),
        tachRedline:  $('tach-redline'),
        tachMax:      $('tach-max'),
        tachNow:      $('tach-now'),
    };
    // Per-tire elements
    for (const corner of ['FL', 'FR', 'RL', 'RR']) {
        els[`tire-${corner}`]       = $(`tire-${corner}`);
        els[`tire-${corner}-fill`]  = $(`tire-${corner}-fill`);
    }

    // ---- helpers ----
    function setStatus(state, text) {
        els.statusDot.className = 'dot dot-' + state;
        els.statusText.textContent = text;
    }

    function clamp(v, lo, hi) {
        return v < lo ? lo : v > hi ? hi : v;
    }

    // ---- render ----
    function render() {
        pendingRender = false;
        const s = latest;
        if (!s || !s.active) {
            // No active data — leave values as they are but show "—"
            return;
        }

        // Counters
        frames++;

        // Top-line readouts
        els.speed.textContent  = s.speed_mph ?? 0;
        els.gear.textContent   = s.gear ?? 'N';
        els.lapTime.textContent = s.lap_time ?? '00:00:00';
        els.timeGain.textContent = s.time_gain?.value ?? '+0.0';
        els.timeGain.style.color = s.time_gain?.color ?? '#ffff00';
        els.lapNum.textContent   = s.lap_num ?? 0;
        els.position.textContent = s.race_position ?? 0;

        // Fuel
        const fuelPct = clamp(s.fuel_pct ?? 0, 0, 100);
        els.fuelLevel.textContent = fuelPct + '%';
        els.fuelFill.style.width = fuelPct + '%';
        els.fuelLap.textContent = s.fuel_pct_per_lap ?? '—';

        // Power / torque
        els.power.textContent  = (s.power_hp  ?? 0) + ' hp';
        els.torque.textContent = (s.torque_ftlb ?? 0) + ' ft-lb';

        // Pedals
        els.throttleFill.style.width = clamp(s.throttle_pct ?? 0, 0, 100) + '%';
        els.brakeFill.style.width    = clamp(s.brake_pct    ?? 0, 0, 100) + '%';
        els.clutchFill.style.width   = clamp(s.clutch_pct   ?? 0, 0, 100) + '%';

        // Tachometer (horizontal bar)
        const rpmMax = s.rpm_max || 1;
        const ratio = clamp((s.rpm ?? 0) / rpmMax, 0, 1);
        els.tachFill.setAttribute('width', (400 * ratio).toFixed(1));
        // Redline at 90% of max
        const redlineX = 400 * 0.9;
        els.tachRedline.setAttribute('x1', redlineX);
        els.tachRedline.setAttribute('x2', redlineX);
        els.tachMax.textContent = Math.round(rpmMax) + ' RPM';
        els.tachNow.textContent = Math.round(s.rpm ?? 0) + ' RPM';

        // Tires — color + fill height
        if (s.tire_temp) {
            for (const corner of ['FL', 'FR', 'RL', 'RR']) {
                const t = s.tire_temp[corner];
                if (!t) continue;
                const f = t.f ?? 0;
                const [r, g, b] = t.rgb ?? [0, 208, 255];
                const color = `rgb(${r},${g},${b})`;
                els[`tire-${corner}-fill`].style.height =
                    clamp((f - 100) / 250 * 100, 0, 100) + '%';
                els[`tire-${corner}-fill`].style.setProperty('--tire-color', color);
                els[`tire-${corner}`].style.color = color;
                els[`tire-${corner}`].textContent = Math.round(f);
            }
        }
    }

    function scheduleRender() {
        if (pendingRender) return;
        pendingRender = true;
        requestAnimationFrame(render);
    }

    // ---- websocket ----
    function connect() {
        const proto = location.protocol === 'https:' ? 'wss' : 'ws';
        const url = `${proto}://${location.host}/ws`;
        setStatus('wait', 'Connecting…');
        let ws;
        try {
            ws = new WebSocket(url);
        } catch (e) {
            setStatus('down', 'WS error');
            scheduleReconnect();
            return;
        }
        window._ws = ws;

        ws.onopen = () => {
            setStatus('wait', 'Awaiting data…');
            backoff = 500;
        };

        ws.onmessage = (ev) => {
            lastPongTs = Date.now();
            let msg;
            try { msg = JSON.parse(ev.data); }
            catch { return; }
            if (msg.type === 'ping') return;
            if (msg.snapshot) {
                latest = msg.snapshot;
                if (latest && latest.active) {
                    setStatus('live', 'Live');
                }
                scheduleRender();
            }
        };

        ws.onclose = () => {
            setStatus('down', 'Disconnected — reconnecting…');
            scheduleReconnect();
        };

        ws.onerror = () => {
            // onclose will fire after this; let it handle reconnect.
        };
    }

    function scheduleReconnect() {
        setTimeout(connect, backoff);
        backoff = Math.min(backoff * 2, BACKOFF_MAX);
    }

    // ---- /healthz poller (1 Hz) for age + client count ----
    async function pollHealth() {
        try {
            const r = await fetch('/healthz', { cache: 'no-store' });
            if (!r.ok) return;
            const h = await r.json();
            const age = h.last_packet_age_ms;
            els.age.textContent = (age === null || age === undefined) ? '— ms' : `${age} ms`;
            els.clients.textContent = `${h.ws_clients} client${h.ws_clients === 1 ? '' : 's'}`;
            // If we haven't seen a packet in 3s and we think we're live, downgrade.
            if (age !== null && age > 3000) {
                setStatus('wait', 'No recent data…');
            }
        } catch { /* ignore */ }
    }
    setInterval(pollHealth, 1000);

    // ---- packet-rate meter ----
    function updateRate() {
        const now = performance.now();
        const elapsed = (now - lastRateTs) / 1000;
        if (elapsed >= 1) {
            const hz = frames / elapsed;
            els.packetRate.textContent = `${hz.toFixed(0)} Hz`;
            frames = 0;
            lastRateTs = now;
        }
        requestAnimationFrame(updateRate);
    }
    requestAnimationFrame(updateRate);

    // ---- go ----
    connect();
})();
