const gateData = [
  { name: 'Gate 01', status: 'open', queue: 18, progress: 68 },
  { name: 'Gate 02', status: 'busy', queue: 42, progress: 81 },
  { name: 'Gate 03', status: 'open', queue: 12, progress: 53 },
  { name: 'Gate 04', status: 'maintenance', queue: 0, progress: 22 }
];

const yardData = [
  { label: 'Yard A', value: 84 },
  { label: 'Yard B', value: 72 },
  { label: 'Yard C', value: 67 },
  { label: 'Yard D', value: 58 },
  { label: 'Yard E', value: 77 }
];

const vesselData = [
  { name: 'MV Oceania', berth: 'A-02', eta: '09:40', status: 'loading', load: '78%' },
  { name: 'MV Red Sea', berth: 'B-04', eta: '10:15', status: 'anchored', load: '64%' },
  { name: 'MV North Star', berth: 'C-01', eta: '11:00', status: 'inbound', load: '81%' },
  { name: 'MV Bayliner', berth: 'A-05', eta: '12:30', status: 'delayed', load: '52%' }
];

const alertData = [
  { title: 'Gate automation synced', detail: 'Lane 03 accepted 14 trucks without manual review.', type: 'success', time: '2 min ago' },
  { title: 'Crane 2 maintenance check', detail: 'Inspection scheduled for 14:30 local time.', type: 'warning', time: '8 min ago' },
  { title: 'Tidal high warning', detail: 'Berth C requires clearance window before 16:00.', type: 'info', time: '14 min ago' },
  { title: 'Truck queue near threshold', detail: 'Gate 02 queue reached 42 units. Dispatch advised.', type: 'danger', time: '25 min ago' }
];

const ocrData = [
  { name: 'Gate OCR-01', state: 'online', readRate: 97, plate: 'B 8975 USR', status: 'Match' },
  { name: 'Yard OCR-02', state: 'warning', readRate: 88, plate: 'CBKU 910', status: 'Review' },
  { name: 'Truck OCR-03', state: 'online', readRate: 94, plate: 'BK 3501 XT', status: 'Match' }
];

const droneData = [
  { name: 'Drone A-01', state: 'active', battery: '82%', altitude: '52 m', coverage: '94%' },
  { name: 'Drone B-02', state: 'warning', battery: '61%', altitude: '48 m', coverage: '76%' },
  { name: 'Drone C-03', state: 'idle', battery: '45%', altitude: '0 m', coverage: '0%' }
];

const rgtData = [
  { name: 'RTG-07', container: 'CRTU-119844', bay: 'A-12', position: 'Row 04 / Col 07', state: 'verified' },
  { name: 'RTG-09', container: 'CRTU-119901', bay: 'B-03', position: 'Row 03 / Col 09', state: 'flagged' },
  { name: 'RTG-12', container: 'CRTU-120212', bay: 'C-05', position: 'Row 05 / Col 11', state: 'pending' }
];

const agvData = [
  { name: 'AGV-01', status: 'moving', statusLabel: 'Berjalan', task: 'Transfer ekspor', container: 'MSCU1234567', vessel: 'MV Oceanic', route: 'Dermaga 1 → Yard B2', battery: 82, progress: 68, updated: '1 menit lalu' },
  { name: 'AGV-02', status: 'loading', statusLabel: 'Muat di dermaga', task: 'Pickup quay crane QC-02', container: 'TGHU4567890', vessel: 'MV Oceanic', route: 'QC-02 → Yard A1', battery: 74, progress: 24, updated: '2 menit lalu' },
  { name: 'AGV-03', status: 'unloading', statusLabel: 'Bongkar di yard', task: 'Handover ke RTG-07', container: 'MSKU9876543', vessel: 'MV North Star', route: 'Dermaga 3 → Yard C1', battery: 61, progress: 91, updated: 'Baru saja' },
  { name: 'AGV-04', status: 'waiting', statusLabel: 'Menunggu', task: 'Menunggu instruksi dispatch', container: 'Belum ditetapkan', vessel: 'Dermaga 1', route: 'Area staging → QC-01', battery: 48, progress: 0, updated: '3 menit lalu' },
  { name: 'AGV-05', status: 'alert', statusLabel: 'Perlu perhatian', task: 'Pemeriksaan jalur diperlukan', container: 'CRTU-119901', vessel: 'MV North Star', route: 'Yard B3 → Dermaga 3', battery: 24, progress: 37, updated: '1 menit lalu' }
];

let currentUserRole = '';
let currentCsrfToken = '';
let currentUserId = 0;
let selectedContainerId = '';

const pageRoles = {
  yard: ['administrator', 'supervisor', 'yard_operator'],
  gate: ['administrator', 'supervisor', 'gate_operator'],
  operations: ['administrator', 'supervisor', 'gate_operator'],
  devices: ['administrator', 'supervisor', 'maintainer'],
  ocr: ['administrator', 'supervisor', 'gate_operator'],
  drone: ['administrator', 'supervisor', 'yard_operator'],
  rtg: ['administrator', 'supervisor', 'yard_operator'],
  agv: ['administrator', 'supervisor', 'yard_operator'],
  admin: ['administrator']
};

function escapeHTML(value) {
  return String(value ?? '').replace(/[&<>"']/g, (character) => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;'
  })[character]);
}

function displayTime(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? 'Waktu tidak tersedia' : date.toLocaleString('id-ID', { dateStyle: 'short', timeStyle: 'short' });
}

function roleLabel(role) {
  return ({
    administrator: 'Administrator',
    supervisor: 'Supervisor',
    gate_operator: 'Operator Gate',
    yard_operator: 'Operator Yard',
    maintainer: 'Maintenance',
    operator: 'Operator'
  })[role] || role;
}

async function apiRequest(path, options = {}) {
  const response = await fetch(path, {
    credentials: 'same-origin',
    cache: 'no-store',
    ...options,
    headers: {
      ...(options.body ? { 'Content-Type': 'application/json' } : {}),
      ...(options.method === 'POST' ? { 'X-CSRF-Token': currentCsrfToken } : {}),
      ...options.headers
    }
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(result.error || `Permintaan gagal (${response.status})`);
  }
  return result;
}

function renderGateStatus() {
  const gateList = document.getElementById('gateList');

  gateList.innerHTML = gateData
    .map((gate) => {
      const statusText = gate.status === 'open' ? 'Open' : gate.status === 'busy' ? 'Busy' : 'Maintenance';
      return `
        <div class="lane-item">
          <div class="lane-top">
            <span class="lane-name">${gate.name}</span>
            <span class="lane-status ${gate.status}">${statusText}</span>
          </div>
          <div class="lane-meta">
            <span>Queue: ${gate.queue} trucks</span>
            <span>${gate.progress}%</span>
          </div>
          <div class="progress"><span style="width: ${gate.progress}%"></span></div>
        </div>
      `;
    })
    .join('');
}

function renderYardBars() {
  const yardBars = document.getElementById('yardBars');

  yardBars.innerHTML = yardData
    .map(
      (item) => `
        <div class="bar-row">
          <label>${item.label}</label>
          <div class="bar-track"><span style="width: ${item.value}%"></span></div>
          <strong>${item.value}%</strong>
        </div>
      `
    )
    .join('');
}

function renderVessels() {
  const vesselTable = document.getElementById('vesselTable');

  vesselTable.innerHTML = vesselData
    .map((vessel) => {
      const statusClass = vessel.status === 'loading' ? 'loading' : vessel.status === 'anchored' ? 'anchored' : vessel.status === 'inbound' ? 'inbound' : 'delayed';
      return `
        <tr>
          <td>${vessel.name}</td>
          <td>${vessel.berth}</td>
          <td>${vessel.eta}</td>
          <td><span class="status-badge ${statusClass}">${vessel.status}</span></td>
          <td>${vessel.load}</td>
        </tr>
      `;
    })
    .join('');
}

function renderAlerts(items = alertData) {
  const alertList = document.getElementById('alertList');

  alertList.innerHTML = items
    .map(
      (alert) => `
        <li class="alert-item">
          <span class="alert-dot ${alert.type || alert.severity || 'info'}"></span>
          <div>
            <strong>${escapeHTML(alert.title)}</strong>
            <small>${escapeHTML(alert.details || alert.detail)} · ${escapeHTML(alert.status || '')}</small>
          </div>
          <time>${alert.time || displayTime(alert.created_at)}</time>
        </li>
      `
    )
    .join('');
}

function eventSummary(event) {
  const payload = event.payload || {};
  const summaries = {
    'gate.truck_entered': `Truk ${payload.truck || 'tidak diketahui'} memasuki ${payload.gate || event.source}`,
    'ocr.read': `OCR membaca ${payload.container || 'container tidak dikenal'} · ${payload.plate || 'plat tidak terbaca'}`,
    'wim.weight_discrepancy': `Selisih timbang ${payload.difference_kg || 0} kg · ${payload.truck || event.source}`,
    'container.position_verified': `Lokasi ${payload.container || 'container'} terverifikasi · ${payload.location || ''}`,
    'container.position_mismatch': `Lokasi ${payload.container || 'container'} tidak sesuai target`,
    'rtg.container_moved': `RTG memindahkan ${payload.container || 'container'} · ${payload.from || ''} → ${payload.to || ''}`,
    'gate.validation_failed': `Validasi gate gagal · ${payload.reason || payload.truck || event.source}`,
    'device.heartbeat': `Heartbeat aktif · ${payload.location || event.source}`,
    'device.offline': `Perangkat offline · ${payload.location || event.source}`
  };
  return summaries[event.event_type] || `${event.event_type} · ${event.source}`;
}

function renderEventFeed(events) {
  const feed = document.getElementById('dashboardEventFeed');
  if (!feed) return;
  feed.innerHTML = events.slice(0, 7).map((event) => `
    <article class="feed-row">
      <span class="event-type-mark">${escapeHTML(event.source.split('-')[1] || 'EV')}</span>
      <div><strong>${escapeHTML(eventSummary(event))}</strong><small>${escapeHTML(event.source)} · DEMO</small></div>
      <time>${displayTime(event.occurred_at)}</time>
    </article>
  `).join('') || '<p class="empty-state">Belum ada event tercatat.</p>';

  const ocrHistory = document.getElementById('ocrEventHistory');
  if (ocrHistory) {
    const reads = events.filter((event) => event.event_type === 'ocr.read').slice(0, 5);
    ocrHistory.innerHTML = reads.map((event) => {
      const payload = event.payload || {};
      const confidence = Number(payload.confidence || 0);
      return `
        <article class="ocr-history-row">
          <time>${displayTime(event.occurred_at)}</time>
          <strong>${escapeHTML(payload.container || 'Unknown container')}</strong>
          <span>${escapeHTML(payload.plate || 'Unknown plate')}</span>
          <span class="device-state ${confidence >= 0.9 ? 'online' : 'stale'}">${(confidence * 100).toFixed(1)}%</span>
        </article>
      `;
    }).join('') || '<p class="empty-state">Belum ada hasil OCR.</p>';
  }
}

function renderDashboardMetrics(metrics) {
  const values = {
    kpiContainers: Number(metrics.containers_in_yard).toLocaleString('id-ID'),
    kpiExceptions: metrics.active_exceptions,
    kpiEquipment: `${metrics.equipment_availability}%`,
    kpiTurnaround: `${metrics.average_gate_turnaround_minutes} min`
  };
  Object.entries(values).forEach(([id, value]) => {
    const target = document.getElementById(id);
    if (target) target.textContent = value;
  });
}

function renderGateActivity() {
  const activity = document.getElementById('dashboardGateActivity');
  if (!activity) return;
  activity.innerHTML = gateData.map((gate) => `
    <article class="gate-activity-row">
      <span class="lane-status ${escapeHTML(gate.status)}">${gate.status === 'open' ? 'OPEN' : gate.status === 'busy' ? 'PROCESSING' : 'CLOSED'}</span>
      <div><strong>${escapeHTML(gate.name)} · ${gate.queue ? `${gate.queue} truk dalam antrean` : 'Lajur idle'}</strong><small>Throughput simulasi ${gate.progress}%</small></div>
      <time>Demo</time>
    </article>
  `).join('');
}

function renderDevices(devices) {
  const deviceList = document.getElementById('deviceHealthList');
  if (!deviceList) return;
  if (!devices.length) {
    deviceList.innerHTML = '<p class="empty-state">Belum ada perangkat terdaftar.</p>';
    return;
  }

  deviceList.innerHTML = devices.map((device) => `
    <article class="device-row">
      <div class="device-primary"><strong>${escapeHTML(device.code)}</strong><small>${escapeHTML(device.location)}</small></div>
      <span class="device-kind">${escapeHTML(device.device_type)}</span>
      <span class="device-state ${escapeHTML(device.status)}">${device.status === 'online' ? 'Online' : device.status === 'stale' ? 'Data terlambat' : 'Offline'}</span>
      <time class="device-last-seen">${displayTime(device.last_seen)}</time>
    </article>
  `).join('');
}

function renderExceptions(items) {
  const exceptionList = document.getElementById('exceptionList');
  if (exceptionList) {
    exceptionList.innerHTML = items.length ? items.map((item) => {
      const canHandle = ['administrator', 'supervisor', 'gate_operator', 'yard_operator'].includes(currentUserRole);
      const canResolve = ['administrator', 'supervisor'].includes(currentUserRole) || item.assigned_to === currentUserId;
      let actions = '';
      if (item.status === 'open') {
        actions = `<button class="small-action" type="button" data-exception-action="acknowledge" data-exception-id="${Number(item.id)}">Akui</button>`;
      } else if (item.status === 'acknowledged' && canHandle) {
        actions = `<button class="small-action" type="button" data-exception-action="start" data-exception-id="${Number(item.id)}">Mulai tangani</button>`;
      } else if (item.status === 'in_progress' && canResolve) {
        actions = `<input class="exception-resolution" data-exception-resolution="${Number(item.id)}" aria-label="Catatan penyelesaian ${Number(item.id)}" placeholder="Catatan penyelesaian" /><button class="small-action" type="button" data-exception-action="resolve" data-exception-id="${Number(item.id)}">Selesaikan</button>`;
      }
      return `
        <article class="exception-row">
          <div class="exception-copy">
            <strong>${escapeHTML(item.title)}</strong>
            <small>${escapeHTML(item.source)} · ${escapeHTML(item.details)} · ${displayTime(item.created_at)}${item.assigned_to_name ? ` · Ditangani ${escapeHTML(item.assigned_to_name)}` : ''}${item.simulated ? ' · SIMULASI' : ''}</small>
          </div>
          <div><span class="severity-label">${escapeHTML(item.severity)}</span><br /><span class="exception-state ${escapeHTML(item.status)}">${escapeHTML(item.status)}</span></div>
          ${actions}
        </article>
      `;
    }).join('') : '<p class="empty-state">Tidak ada exception aktif.</p>';
  }

  const active = items.filter((item) => item.status !== 'resolved');
  if (document.getElementById('alertList')) {
    renderAlerts(active.length ? active.slice(0, 5) : [{ title: 'Tidak ada exception aktif', detail: 'Semua event operasional sudah ditangani.', type: 'success', time: 'Saat ini' }]);
  }
}

function renderAdminUsers(users) {
  const list = document.getElementById('adminUserList');
  if (!list) return;
  const assignableRoles = ['operator', 'gate_operator', 'yard_operator', 'supervisor', 'maintainer'];
  list.innerHTML = users.map((user) => {
    const actions = user.status === 'pending'
      ? `<button class="small-action" type="button" data-user-action="approve" data-user-id="${Number(user.id)}">Setujui</button>`
      : `<select class="role-select" data-user-role="${Number(user.id)}" aria-label="Role ${escapeHTML(user.username)}">${assignableRoles.map((role) => `<option value="${role}" ${user.role === role ? 'selected' : ''}>${roleLabel(role)}</option>`).join('')}</select><button class="small-action" type="button" data-user-action="role" data-user-id="${Number(user.id)}">Simpan role</button>`;
    return `
      <article class="admin-user-row">
        <div class="admin-user-name"><strong>${escapeHTML(user.username)}</strong><small>Terdaftar ${displayTime(user.created_at)}</small></div>
        <span class="user-state ${escapeHTML(user.status)}">${escapeHTML(user.status)}</span>
        <div class="user-actions"><span class="device-kind">${roleLabel(user.role)}</span>${actions}</div>
      </article>
    `;
  }).join('') || '<p class="empty-state">Belum ada akun.</p>';
}

function renderAuditLogs(entries) {
  const list = document.getElementById('adminAuditList');
  if (!list) return;
  list.innerHTML = entries.map((entry) => `
    <article class="audit-row">
      <div class="audit-copy"><strong>${escapeHTML(entry.action)}</strong><small>${escapeHTML(entry.username || 'Sistem')} · ${escapeHTML(entry.entity_type)} ${escapeHTML(entry.entity_id)} ${escapeHTML(entry.details)}</small></div>
      <time>${displayTime(entry.created_at)}</time>
    </article>
  `).join('') || '<p class="empty-state">Belum ada aktivitas tercatat.</p>';
}

async function loadOperationsData() {
  try {
    const [exceptions, events, metrics] = await Promise.all([
      apiRequest('/api/exceptions'),
      apiRequest('/api/events'),
      apiRequest('/api/overview')
    ]);
    renderExceptions(exceptions);
    renderEventFeed(events);
    renderDashboardMetrics(metrics);
    renderGateActivity();
    if (['administrator', 'supervisor', 'maintainer'].includes(currentUserRole)) {
      const devices = await apiRequest('/api/devices');
      renderDevices(devices);
    }
  } catch (error) {
    const deviceList = document.getElementById('deviceHealthList');
    if (deviceList) deviceList.innerHTML = `<p class="empty-state">${escapeHTML(error.message)}</p>`;
  }
}

async function loadAdminData() {
  if (currentUserRole !== 'administrator') return;
  try {
    const [users, audit] = await Promise.all([
      apiRequest('/api/admin/users'),
      apiRequest('/api/admin/audit')
    ]);
    renderAdminUsers(users);
    renderAuditLogs(audit);
  } catch (error) {
    const list = document.getElementById('adminUserList');
    if (list) list.innerHTML = `<p class="empty-state">${escapeHTML(error.message)}</p>`;
  }
}

function renderOperations(data) {
  const transactionTable = document.getElementById('gateTransactionTable');
  const appointmentList = document.getElementById('appointmentList');
  const operationsTable = document.getElementById('operationsAppointmentTable');
  if (transactionTable) {
    transactionTable.innerHTML = data.transactions.map((transaction) => `
      <tr>
        <td>${displayTime(transaction.occurred_at)}</td>
        <td>${escapeHTML(transaction.gate_id)}</td>
        <td>${escapeHTML(transaction.truck_plate)}</td>
        <td>${escapeHTML(transaction.container_id)}</td>
        <td>${escapeHTML(transaction.rfid_result)}</td>
        <td>${escapeHTML(transaction.ocr_result)}</td>
        <td>${Number(transaction.weight_kg).toLocaleString('id-ID')} kg</td>
        <td><span class="transaction-decision ${escapeHTML(transaction.decision.toLowerCase())}">${escapeHTML(transaction.decision)}</span></td>
      </tr>
    `).join('') || '<tr><td colspan="8">Belum ada transaksi.</td></tr>';
  }
  if (appointmentList) {
    appointmentList.innerHTML = data.appointments.map((appointment) => `
      <article class="appointment-row">
        <time>${displayTime(appointment.appointment_at)}</time>
        <div><strong>${escapeHTML(appointment.truck_plate)} · ${escapeHTML(appointment.container_id)}</strong><small>${escapeHTML(appointment.appointment_code)} · ${escapeHTML(appointment.driver_name)}</small></div>
        <span class="appointment-status ${escapeHTML(appointment.status.toLowerCase())}">${escapeHTML(appointment.status)}</span>
      </article>
    `).join('') || '<p class="empty-state">Belum ada appointment.</p>';
  }
  if (operationsTable) {
    operationsTable.innerHTML = data.appointments.map((appointment) => `
      <tr><td>${escapeHTML(appointment.appointment_code)}</td><td>${escapeHTML(appointment.truck_plate)}</td><td>${escapeHTML(appointment.driver_name)}</td><td>${escapeHTML(appointment.container_id)}</td><td>${displayTime(appointment.appointment_at)}</td><td><span class="appointment-status ${escapeHTML(appointment.status.toLowerCase())}">${escapeHTML(appointment.status)}</span></td></tr>
    `).join('');
  }
  const appointmentCount = document.getElementById('appointmentCount');
  const truckCount = document.getElementById('truckCount');
  const transactionCount = document.getElementById('transactionCount');
  if (appointmentCount) appointmentCount.textContent = data.appointments.length;
  if (truckCount) truckCount.textContent = new Set(data.appointments.map((item) => item.truck_plate)).size;
  if (transactionCount) transactionCount.textContent = data.transactions.length;
}

async function loadOperationsPage() {
  if (!['administrator', 'supervisor', 'gate_operator'].includes(currentUserRole)) return;
  try {
    renderOperations(await apiRequest('/api/operations'));
  } catch (error) {
    const target = document.getElementById('gateTransactionTable');
    if (target) target.innerHTML = `<tr><td colspan="8">${escapeHTML(error.message)}</td></tr>`;
  }
}

function renderContainerDetail(container) {
  const detail = document.getElementById('containerDetail');
  if (!detail) return;
  const verified = container.verification_status === 'verified';
  detail.innerHTML = `
    <h3>${escapeHTML(container.container_id)} · ${escapeHTML(container.iso_type)}</h3>
    <div class="container-detail-grid">
      <div><small>Cargo status</small><strong>${escapeHTML(container.cargo_status)}</strong></div>
      <div><small>Verification</small><strong class="${verified ? 'verification-ok' : 'verification-mismatch'}">${verified ? 'VERIFIED' : 'MISMATCH'}</strong></div>
      <div><small>Planned location</small><strong>${escapeHTML(container.planned_location)}</strong></div>
      <div><small>Detected location</small><strong>${escapeHTML(container.actual_location)}</strong></div>
    </div>
    <form class="container-verification-form" data-container-verify="${escapeHTML(container.container_id)}">
      <label class="visually-hidden" for="actualLocation">Lokasi terdeteksi drone</label>
      <input id="actualLocation" name="actual_location" value="${escapeHTML(container.actual_location)}" required />
      <button class="small-action" type="submit">Verifikasi lokasi</button>
    </form>
    <p class="verification-result ${verified ? 'verified' : 'mismatch'}">${verified ? 'Lokasi sesuai dengan target.' : 'Lokasi berbeda dari rencana; verifikasi akan membuat exception.'}</p>
  `;
}

function renderContainers(items) {
  const list = document.getElementById('containerList');
  if (!list) return;
  list.innerHTML = items.map((container) => `
    <button class="container-choice ${selectedContainerId === container.container_id ? 'selected' : ''}" type="button" data-container-select="${escapeHTML(container.container_id)}">
      <strong>${escapeHTML(container.container_id)}</strong>
      <small>${escapeHTML(container.planned_location)} · ${container.verification_status === 'verified' ? 'Verified' : 'Mismatch'}</small>
    </button>
  `).join('') || '<p class="empty-state">Container tidak ditemukan.</p>';
  const selected = items.find((container) => container.container_id === selectedContainerId) || items[0];
  if (selected) {
    selectedContainerId = selected.container_id;
    renderContainerDetail(selected);
  }
}

async function loadContainers(search = '') {
  if (!['administrator', 'supervisor', 'yard_operator'].includes(currentUserRole)) return;
  try {
    const items = await apiRequest(`/api/containers${search ? `?search=${encodeURIComponent(search)}` : ''}`);
    renderContainers(items);
  } catch (error) {
    const list = document.getElementById('containerList');
    if (list) list.innerHTML = `<p class="empty-state">${escapeHTML(error.message)}</p>`;
  }
}

function renderVisionFeeds() {
  const ocrList = document.getElementById('ocrList');
  const droneList = document.getElementById('droneList');
  const rtgList = document.getElementById('rtgList');

  ocrList.innerHTML = ocrData
    .map(
      (camera) => `
        <div class="ocr-item">
          <div class="ocr-top">
            <span class="camera-name">${camera.name}</span>
            <span class="camera-state ${camera.state}">${camera.state === 'online' ? 'Online' : camera.state === 'warning' ? 'Review' : 'Offline'}</span>
          </div>
          <div class="ocr-meta">
            <span>Plate: ${camera.plate}</span>
            <span>${camera.status}</span>
          </div>
          <div class="progress"><span style="width: ${camera.readRate}%"></span></div>
        </div>
      `
    )
    .join('');

  droneList.innerHTML = droneData
    .map(
      (drone) => `
        <div class="drone-item">
          <div class="drone-top">
            <span class="drone-name">${drone.name}</span>
            <span class="drone-state ${drone.state}">${drone.state === 'active' ? 'Active' : drone.state === 'warning' ? 'Warning' : 'Idle'}</span>
          </div>
          <div class="drone-meta">
            <span>Battery: ${drone.battery}</span>
            <span>Altitude: ${drone.altitude}</span>
          </div>
          <div class="drone-metrics">
            <div class="metric-box">
              <strong>${drone.coverage}</strong>
              <span>Coverage</span>
            </div>
            <div class="metric-box">
              <strong>12</strong>
              <span>Container</span>
            </div>
            <div class="metric-box">
              <strong>1.4s</strong>
              <span>Scan</span>
            </div>
          </div>
        </div>
      `
    )
    .join('');

  rtgList.innerHTML = rgtData
    .map(
      (rtg) => `
        <div class="rtg-item">
          <div class="rtg-top">
            <span class="rtg-name">${rtg.name}</span>
            <span class="rtg-state ${rtg.state}">${rtg.state === 'verified' ? 'Verified' : rtg.state === 'flagged' ? 'Flagged' : 'Pending'}</span>
          </div>
          <strong>${rtg.container}</strong>
          <div class="rtg-meta">
            <span>${rtg.bay}</span>
            <span>${rtg.position}</span>
          </div>
        </div>
      `
    )
    .join('');
}

function renderAgvMonitor() {
  const tableBody = document.getElementById('agvTableBody');
  if (!tableBody) return;

  const searchTerm = document.getElementById('agvSearch').value.trim().toLowerCase();
  const selectedStatus = document.getElementById('agvStatusFilter').value;
  const visibleUnits = agvData.filter((unit) => {
    const matchesSearch = `${unit.name} ${unit.container} ${unit.task} ${unit.route}`.toLowerCase().includes(searchTerm);
    return matchesSearch && (selectedStatus === 'all' || unit.status === selectedStatus);
  });

  tableBody.innerHTML = visibleUnits.map((unit) => `
    <tr>
      <td><strong class="agv-unit-name">${escapeHTML(unit.name)}</strong><span class="agv-state ${escapeHTML(unit.status)}">${escapeHTML(unit.statusLabel)}</span></td>
      <td><strong>${escapeHTML(unit.task)}</strong><small>${escapeHTML(unit.container)} · ${escapeHTML(unit.vessel)}</small></td>
      <td>${escapeHTML(unit.route)}</td>
      <td><div class="agv-battery ${unit.battery <= 25 ? 'low' : ''}"><span>${unit.battery}%</span><i><b style="width: ${unit.battery}%"></b></i></div></td>
      <td><div class="agv-progress"><span>${unit.progress}%</span><i><b style="width: ${unit.progress}%"></b></i></div></td>
      <td>${escapeHTML(unit.updated)}</td>
    </tr>
  `).join('');
  document.getElementById('agvEmptyState').hidden = visibleUnits.length > 0;

  document.getElementById('agvFleetCount').textContent = agvData.length;
  document.getElementById('agvActiveCount').textContent = agvData.filter((unit) => ['moving', 'loading', 'unloading'].includes(unit.status)).length;
  document.getElementById('agvWaitingCount').textContent = agvData.filter((unit) => unit.status === 'waiting').length;
  document.getElementById('agvAlertCount').textContent = agvData.filter((unit) => unit.status === 'alert').length;
}

function updateClock() {
  const now = new Date();
  const time = now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  document.getElementById('portClock').textContent = time;
}

function updateLiveData() {
  const randomGate = gateData[Math.floor(Math.random() * gateData.length)];
  randomGate.queue = Math.max(6, Math.min(60, randomGate.queue + (Math.random() > 0.5 ? 4 : -3)));
  randomGate.progress = Math.max(25, Math.min(96, randomGate.progress + (Math.random() > 0.5 ? 5 : -4)));

  const randomVessel = vesselData[Math.floor(Math.random() * vesselData.length)];
  const loadValue = 45 + Math.floor(Math.random() * 45);
  randomVessel.load = `${loadValue}%`;

  renderGateStatus();
  renderVessels();
}

function selectPlanFeature(feature) {
  document.querySelectorAll('.map-select').forEach((item) => {
    const isSelected = item === feature;
    item.classList.toggle('selected', isSelected);
    item.setAttribute('aria-pressed', String(isSelected));
  });

  document.getElementById('inspector-title').textContent = feature.dataset.name;
  document.getElementById('inspector-status').textContent = feature.dataset.status;
  document.getElementById('inspector-description').textContent = feature.dataset.description;
}

function initializePlanInteractions() {
  const filters = document.querySelectorAll('[data-map-filter]');
  const zones = document.querySelectorAll('.map-zone');
  const features = document.querySelectorAll('.map-select');

  filters.forEach((filter) => {
    filter.addEventListener('click', () => {
      const selectedZone = filter.dataset.mapFilter;

      filters.forEach((item) => {
        const isActive = item === filter;
        item.classList.toggle('active', isActive);
        item.setAttribute('aria-pressed', String(isActive));
      });

      zones.forEach((zone) => {
        zone.hidden = selectedZone !== 'all' && zone.dataset.zone !== selectedZone;
      });

      const firstVisibleFeature = [...features].find((feature) => !feature.closest('[hidden]'));
      if (firstVisibleFeature) {
        selectPlanFeature(firstVisibleFeature);
      }
    });
  });

  features.forEach((feature) => {
    feature.setAttribute('aria-pressed', String(feature.classList.contains('selected')));
    feature.addEventListener('click', () => selectPlanFeature(feature));
  });
}

const pageDetails = {
  overview: {
    title: 'Dashboard',
    description: 'Ringkasan kondisi dan aktivitas terminal saat ini.'
  },
  berths: {
    title: 'Berths',
    description: 'Denah dermaga dan jadwal kapal yang sedang dilayani.'
  },
  yard: {
    title: 'Yard',
    description: 'Kapasitas blok, area penyimpanan, dan utilisasi peralatan.'
  },
  gate: {
    title: 'Gate Automation',
    description: 'Status lajur, antrean kendaraan, dan akses terminal.'
  },
  operations: {
    title: 'Operations / TMS',
    description: 'Truck, driver, booking, dan appointment simulasi.'
  },
  devices: {
    title: 'Device Health',
    description: 'Status perangkat dihitung dari waktu heartbeat terakhir.'
  },
  exceptions: {
    title: 'Exception Center',
    description: 'Tinjau, akui, dan selesaikan exception operasional.'
  },
  ocr: {
    title: 'OCR Cameras',
    description: 'Status kamera dan hasil pembacaan identitas kendaraan.'
  },
  drone: {
    title: 'Drone Monitoring',
    description: 'Pemindaian yard dan telemetry inspeksi udara.'
  },
  rtg: {
    title: 'RTG Verification',
    description: 'Pencocokan posisi kontainer saat proses pengangkatan.'
  },
  agv: {
    title: 'AGV Stevedoring Monitor',
    description: 'Pantau perpindahan kontainer dari quay crane ke yard crane.'
  },
  admin: {
    title: 'Administration',
    description: 'Persetujuan pengguna, pengaturan role, dan riwayat audit.'
  }
};

function applyMapZoneFilter(selectedZone) {
  document.querySelectorAll('[data-map-filter]').forEach((filter) => {
    const isActive = filter.dataset.mapFilter === selectedZone;
    filter.classList.toggle('active', isActive);
    filter.setAttribute('aria-pressed', String(isActive));
  });

  document.querySelectorAll('.map-zone').forEach((zone) => {
    zone.hidden = selectedZone !== 'all' && zone.dataset.zone !== selectedZone;
  });
}

function renderPage(shouldFocus = false) {
  const requestedPage = window.location.hash.slice(1);
  const requestedRoles = pageRoles[requestedPage];
  const pageAllowed = !requestedRoles || requestedRoles.includes(currentUserRole);
  const activePage = pageDetails[requestedPage] && pageAllowed ? requestedPage : 'overview';
  if (requestedPage && activePage !== requestedPage && currentUserRole) {
    window.history.replaceState(null, '', '#overview');
  }
  const page = pageDetails[activePage];
  const pageHeading = document.getElementById('page-heading');

  document.querySelectorAll('.dashboard [data-pages]').forEach((section) => {
    section.hidden = !section.dataset.pages.split(' ').includes(activePage);
  });

  document.querySelectorAll('.main-nav [data-page]').forEach((link) => {
    const allowedRoles = pageRoles[link.dataset.page];
    link.hidden = link.hasAttribute('data-admin-only')
      ? currentUserRole !== 'administrator'
      : Boolean(allowedRoles && (!currentUserRole || !allowedRoles.includes(currentUserRole)));
    const isActive = link.dataset.page === activePage;
    link.classList.toggle('active', isActive);
    if (isActive) {
      link.setAttribute('aria-current', 'page');
    } else {
      link.removeAttribute('aria-current');
    }
  });

  pageHeading.hidden = activePage === 'overview';
  document.getElementById('page-title').textContent = page.title;
  document.getElementById('page-description').textContent = page.description;
  document.title = `${page.title} | SmartPort Monitoring`;

  const zoneByPage = {
    berths: 'berth',
    yard: 'yard',
    gate: 'gate',
    rtg: 'yard'
  };
  applyMapZoneFilter(zoneByPage[activePage] || 'all');

  const visionGrid = document.getElementById('vision-monitoring');
  visionGrid.classList.toggle('single-view', activePage !== 'overview');
  document.querySelector('.table-grid').classList.toggle('single-view', activePage === 'berths');

  if (shouldFocus && !pageHeading.hidden) {
    pageHeading.setAttribute('tabindex', '-1');
    pageHeading.focus();
  }
}

async function loadAuthenticatedUser() {
  try {
    const response = await fetch('/api/me', { credentials: 'same-origin', cache: 'no-store' });
    if (!response.ok) return;

    const user = await response.json();
    currentUserId = user.id;
    currentUserRole = user.role;
    currentCsrfToken = user.csrfToken;
    document.getElementById('currentUsername').textContent = user.username;
    document.getElementById('logoutCsrf').value = user.csrfToken;
    const adminLink = document.querySelector('[data-admin-only]');
    adminLink.hidden = currentUserRole !== 'administrator';
    document.querySelector('.simulator-panel').hidden = !['administrator', 'supervisor'].includes(currentUserRole);
    renderPage();
    await Promise.all([loadOperationsData(), loadAdminData(), loadOperationsPage(), loadContainers()]);
  } catch {
    document.getElementById('currentUsername').textContent = 'Operator';
  }
}

async function submitDemoEvent() {
  const eventType = document.getElementById('eventSimulator').value;
  const sources = {
    'device.heartbeat': 'SIM-OCR-01',
    'device.offline': 'SIM-RFID-02',
    'gate.truck_entered': 'SIM-GATE-02',
    'container.position_mismatch': 'SIM-RTG-09',
    'gate.validation_failed': 'SIM-GATE-02',
    'wim.weight_discrepancy': 'SIM-WIM-02',
    'container.position_verified': 'SIM-DRONE-A1',
    'ocr.read': 'SIM-OCR-01',
    'rtg.container_moved': 'SIM-RTG-09'
  };
  const message = document.getElementById('eventSimulatorMessage');
  try {
    const result = await apiRequest('/api/events', {
      method: 'POST',
      body: JSON.stringify({
        source: sources[eventType],
        event_type: eventType,
        payload: {
          container: 'CRTU-119901',
          location: 'Yard B2',
          device_type: 'Simulated device',
          gate: 'G02',
          truck: 'B 1234 XYZ',
          rfid: 'PASS',
          ocr: '98.7%',
          weight_kg: 32450,
          from: 'A05-R12-B04-T03',
          to: 'A05-R13-B04-T03'
        }
      })
    });
    message.textContent = `Event #${result.event_id} tercatat sebagai simulasi.`;
    await loadOperationsData();
  } catch (error) {
    message.textContent = error.message;
  }
}

async function handleContainerSearch(event) {
  event.preventDefault();
  selectedContainerId = '';
  await loadContainers(document.getElementById('containerSearch').value.trim());
}

async function handleContainerVerification(event) {
  const form = event.target.closest('[data-container-verify]');
  if (!form) return;
  event.preventDefault();
  const containerId = form.dataset.containerVerify;
  const actualLocation = new FormData(form).get('actual_location');
  const submitButton = form.querySelector('button[type="submit"]');
  submitButton.disabled = true;
  try {
    const result = await apiRequest(`/api/containers/${encodeURIComponent(containerId)}/verify`, {
      method: 'POST',
      body: JSON.stringify({ actual_location: actualLocation })
    });
    selectedContainerId = containerId;
    await Promise.all([loadContainers(containerId), loadOperationsData()]);
    const message = document.querySelector('#containerDetail .verification-result');
    message.className = `verification-result ${result.status}`;
    message.textContent = result.status === 'verified'
      ? 'Lokasi sesuai dengan target.'
      : 'Mismatch disimpan sebagai exception simulasi.';
  } catch (error) {
    submitButton.disabled = false;
    submitButton.title = error.message;
  }
}

async function handleOperationAction(event) {
  const containerChoice = event.target.closest('[data-container-select]');
  if (containerChoice) {
    selectedContainerId = containerChoice.dataset.containerSelect;
    await loadContainers(selectedContainerId);
    return;
  }

  const actionButton = event.target.closest('[data-exception-action], [data-user-action]');
  if (!actionButton) return;

  actionButton.disabled = true;
  try {
    if (actionButton.dataset.exceptionAction) {
      const { exceptionId, exceptionAction } = {
        exceptionId: actionButton.dataset.exceptionId,
        exceptionAction: actionButton.dataset.exceptionAction
      };
      const resolutionField = document.querySelector(`[data-exception-resolution="${exceptionId}"]`);
      await apiRequest(`/api/exceptions/${exceptionId}/${exceptionAction}`, {
        method: 'POST',
        body: JSON.stringify({ resolution: resolutionField?.value || '' })
      });
      await loadOperationsData();
    } else {
      const userId = actionButton.dataset.userId;
      if (actionButton.dataset.userAction === 'approve') {
        await apiRequest(`/api/admin/users/${userId}/approve`, { method: 'POST', body: '{}' });
      } else {
        const role = document.querySelector(`[data-user-role="${userId}"]`).value;
        await apiRequest(`/api/admin/users/${userId}/role`, { method: 'POST', body: JSON.stringify({ role }) });
      }
      await loadAdminData();
    }
  } catch (error) {
    actionButton.disabled = false;
    actionButton.title = error.message;
  }
}

renderGateStatus();
renderYardBars();
renderVessels();
renderAlerts();
renderVisionFeeds();
renderAgvMonitor();
initializePlanInteractions();
document.getElementById('sendDemoEvent').addEventListener('click', submitDemoEvent);
document.getElementById('containerSearchForm').addEventListener('submit', handleContainerSearch);
document.getElementById('agvSearch').addEventListener('input', renderAgvMonitor);
document.getElementById('agvStatusFilter').addEventListener('change', renderAgvMonitor);
document.addEventListener('submit', handleContainerVerification);
document.addEventListener('click', handleOperationAction);
window.addEventListener('hashchange', () => renderPage(true));
renderPage();
loadAuthenticatedUser();
updateClock();
setInterval(updateClock, 1000 * 30);
setInterval(updateLiveData, 5000);
setInterval(loadOperationsData, 30000);
