const CorkApi = {
  token: localStorage.getItem('corkfloat_token') || '',
  setToken(t) {
    this.token = t || '';
    if (t) localStorage.setItem('corkfloat_token', t);
    else localStorage.removeItem('corkfloat_token');
  },
  headers() {
    return this.token ? { 'X-Token': this.token } : {};
  },
  async json(path, opts = {}) {
    const res = await fetch(path, {
      ...opts,
      headers: { 'Content-Type': 'application/json', ...this.headers(), ...(opts.headers || {}) },
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const msg = data.error || data.detail || res.statusText;
      throw new Error(msg);
    }
    return data;
  },
  login(username, password) {
    return this.json('/api/login', { method: 'POST', body: JSON.stringify({ username, password }) });
  },
  dashboard() { return this.json('/api/dashboard'); },
  blanks() { return this.json('/api/blanks'); },
  registerBlank(body) { return this.json('/api/blanks', { method: 'POST', body: JSON.stringify(body) }); },
  readyBlank(id) { return this.json(`/api/blanks/${id}/ready`, { method: 'POST' }); },
  tanks() { return this.json('/api/tanks'); },
  floatRun(body) { return this.json('/api/float/runs', { method: 'POST', body: JSON.stringify(body) }); },
  sealDraft(body) { return this.json('/api/float/seals', { method: 'POST', body: JSON.stringify(body) }); },
  sealFinal(id) { return this.json(`/api/float/seals/${id}/finalize`, { method: 'POST' }); },
  picks(blankId) {
    const q = blankId ? `?blank_id=${blankId}` : '';
    return this.json('/api/aperture/picks' + q);
  },
  pickDraft(body) { return this.json('/api/aperture/picks', { method: 'POST', body: JSON.stringify(body) }); },
  pickFormal(id) { return this.json(`/api/aperture/picks/${id}/formal`, { method: 'POST' }); },
  steamOpen(body) { return this.json('/api/steam/batches', { method: 'POST', body: JSON.stringify(body) }); },
  steamClose(id) { return this.json(`/api/steam/batches/${id}/close`, { method: 'POST' }); },
  stacks() { return this.json('/api/stacks'); },
  stackPlace(body) { return this.json('/api/stacks', { method: 'POST', body: JSON.stringify(body) }); },
  ship(body) { return this.json('/api/ship/orders', { method: 'POST', body: JSON.stringify(body) }); },
  ships() { return this.json('/api/ship/orders'); },
  stubs() { return Promise.all([this.json('/api/stubs/density'), this.json('/api/stubs/optic')]); },
  handbook() { return this.json('/api/handbook'); },
  blankDetail(id) { return this.json(`/api/blanks/${id}`); },
  levelGauges(tankId) {
    const q = tankId ? `?tank_id=${tankId}` : '';
    return this.json('/api/level/gauges' + q);
  },
  levelGaugeView(id) { return this.json(`/api/level/gauges/${id}/view`); },
  levelReceipts(id) { return this.json(`/api/level/gauges/${id}/receipts`); },
  levelConnect(body) { return this.json('/api/level/gauges/connect', { method: 'POST', body: JSON.stringify(body) }); },
  levelDisconnect(body) { return this.json('/api/level/gauges/disconnect', { method: 'POST', body: JSON.stringify(body) }); },
  levelChecks(gaugeId) {
    const q = gaugeId ? `?gauge_id=${gaugeId}` : '';
    return this.json('/api/level/checks' + q);
  },
  levelCheck(body) { return this.json('/api/level/checks', { method: 'POST', body: JSON.stringify(body) }); },
  levelRuns(blankId) {
    const q = blankId ? `?blank_id=${blankId}` : '';
    return this.json('/api/float/runs' + q);
  },
  levelEye(body) { return this.json('/api/level/eye', { method: 'POST', body: JSON.stringify(body) }); },
  levelPour(body) { return this.json('/api/level/formal/pour', { method: 'POST', body: JSON.stringify(body) }); },
  levelFormals(runId) {
    const q = runId ? `?run_id=${runId}` : '';
    return this.json('/api/level/formals' + q);
  },
  levelShadows(runId) {
    const q = runId ? `?run_id=${runId}` : '';
    return this.json('/api/level/shadows' + q);
  },
  levelSeal(body) { return this.json('/api/level/seals', { method: 'POST', body: JSON.stringify(body) }); },
  levelSeals(runId) {
    const q = runId ? `?run_id=${runId}` : '';
    return this.json('/api/level/seals' + q);
  },
  levelRunState(runId) { return this.json(`/api/level/runs/${runId}`); },
  levelStub(gaugeCode) {
    const q = gaugeCode ? `?gauge_code=${gaugeCode}` : '';
    return this.json('/api/stubs/level' + q);
  },
  levelProbe(gaugeCode) {
    const q = gaugeCode ? `?gauge_code=${gaugeCode}` : '';
    return this.json('/api/stubs/level/probe' + q, { method: 'POST' });
  },
};
