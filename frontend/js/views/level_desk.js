const ViewLevelDesk = {
  props: ["canWrite"],
  data() {
    return {
      runs: [],
      gauges: [],
      shadows: [],
      formals: [],
      seals: [],
      state: null,
      selectedRun: null,
      err: "",
      msg: "",
      eye: { shadow_code: "", run_id: null, gauge_id: null, value_mm: 1800 },
      pour: { level_code: "", run_id: null, gauge_id: null, check_code: "" },
      seal: { seal_code: "", run_id: null, note: "" },
    };
  },
  async mounted() {
    await this.reload();
  },
  methods: {
    async reload() {
      try {
        const [r, g] = await Promise.all([CorkApi.levelRuns(), CorkApi.levelGauges()]);
        this.runs = r.items || [];
        this.gauges = g.items || [];
        if (!this.selectedRun && this.runs.length) {
          this.selectRun(this.runs[0].id);
        } else if (this.selectedRun) {
          await this.loadState(this.selectedRun);
        }
        this.err = "";
      } catch (e) {
        this.err = e.message;
      }
    },
    gaugeForTank(tankId) {
      return this.gauges.find((x) => x.tank_id === tankId) || null;
    },
    async selectRun(runId) {
      this.selectedRun = runId;
      const run = this.runs.find((x) => x.id === runId);
      const gauge = run ? this.gaugeForTank(run.tank_id) : null;
      this.eye.run_id = runId;
      this.pour.run_id = runId;
      this.seal.run_id = runId;
      if (gauge) {
        this.eye.gauge_id = gauge.id;
        this.pour.gauge_id = gauge.id;
      }
      await this.loadState(runId);
    },
    async loadState(runId) {
      try {
        const [s, sh, fm, sl] = await Promise.all([
          CorkApi.levelRunState(runId),
          CorkApi.levelShadows(runId),
          CorkApi.levelFormals(runId),
          CorkApi.levelSeals(runId),
        ]);
        this.state = s.data || s;
        this.shadows = sh.items || [];
        this.formals = fm.items || [];
        this.seals = sl.items || [];
      } catch (e) {
        this.state = null;
        this.err = e.message;
      }
    },
    async doEye() {
      if (!this.canWrite) return;
      try {
        await CorkApi.levelEye(this.eye);
        this.msg = "目测值已进影子袋（不抬正式点）";
        this.eye.shadow_code = "";
        await this.loadState(this.selectedRun);
      } catch (e) {
        this.err = e.message;
      }
    },
    async doPour() {
      if (!this.canWrite) return;
      try {
        await CorkApi.levelPour(this.pour);
        this.msg = "接通回执核对通过，正式液位已原子灌入";
        this.pour.level_code = "";
        await this.loadState(this.selectedRun);
      } catch (e) {
        this.err = e.message;
      }
    },
    async doSeal() {
      if (!this.canWrite) return;
      try {
        await CorkApi.levelSeal(this.seal);
        this.msg = "液位已封存";
        this.seal.seal_code = "";
        await this.loadState(this.selectedRun);
      } catch (e) {
        this.err = e.message;
      }
    },
  },
  computed: {
    formalBlank() {
      return this.state ? this.state.formal_blank : true;
    },
    formalDisplay() {
      if (!this.state || !this.state.formal) return "空白（未接通）";
      return `${this.state.formal.value_mm} mm`;
    },
  },
  template: `
  <div>
    <div class="panel">
      <h2>液位页 · 运行 {{selectedRun || '—'}}</h2>
      <div class="form-row"><label>浮选运行</label>
        <select v-model.number="selectedRun" :disabled="!runs.length" @change="selectRun(selectedRun)">
          <option v-for="r in runs" :key="r.id" :value="r.id">{{r.run_code}} · 槽{{r.tank_id}} · {{r.status}}</option>
        </select>
      </div>
      <div class="stat"><span>正式液位点</span><strong :style="{color: formalBlank ? '#a33' : '#1f6b5c'}">{{formalDisplay}}</strong></div>
      <p style="font-size:.82rem;color:#5a6b60;margin-top:.3rem">
        正式点只在接通回执核验通过后由影子袋原子灌入；未通时保持空白，目测不顶正式。
      </p>
    </div>
    <div class="cols-2">
      <div class="panel">
        <h2>目测（影子袋）</h2>
        <p style="font-size:.85rem;color:#5a6b60;margin-bottom:.6rem">目测值只落影子袋，绝不直接抬正式点。</p>
        <div class="form-row"><label>影子单号</label><input v-model="eye.shadow_code" :disabled="!canWrite" placeholder="SH-..." /></div>
        <div class="form-row"><label>仪表 id</label><input type="number" v-model.number="eye.gauge_id" :disabled="!canWrite" /></div>
        <div class="form-row"><label>目测值 mm</label><input type="number" step="1" v-model.number="eye.value_mm" :disabled="!canWrite" /></div>
        <button class="btn ghost" :disabled="!canWrite" @click="doEye">记目测进影子袋</button>
        <table class="data" style="margin-top:.8rem">
          <thead><tr><th>影子单</th><th>值 mm</th><th>来源</th><th>已灌</th></tr></thead>
          <tbody>
            <tr v-for="s in shadows" :key="s.id">
              <td>{{s.shadow_code}}</td><td>{{s.value_mm}}</td><td>{{s.source}}</td>
              <td><span class="badge">{{s.poured ? '已灌' : '未灌'}}</span></td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="panel">
        <h2>正式液位灌入</h2>
        <p style="font-size:.85rem;color:#5a6b60;margin-bottom:.6rem">需唯一接通回执 + 联检通过 + 影子袋有条目；双灌只成一个。</p>
        <div class="form-row"><label>正式单号</label><input v-model="pour.level_code" :disabled="!canWrite" placeholder="LVF-..." /></div>
        <div class="form-row"><label>仪表 id</label><input type="number" v-model.number="pour.gauge_id" :disabled="!canWrite" /></div>
        <div class="form-row"><label>联检单号</label><input v-model="pour.check_code" :disabled="!canWrite" /></div>
        <button class="btn" :disabled="!canWrite" @click="doPour">灌入正式液位</button>
        <div class="form-row" style="margin-top:.8rem"><label>液位封存单号</label><input v-model="seal.seal_code" :disabled="!canWrite" /></div>
        <button class="btn ghost" :disabled="!canWrite" @click="doSeal">记液位封存</button>
        <table class="data" style="margin-top:.8rem">
          <thead><tr><th>正式单</th><th>值 mm</th><th>回执</th></tr></thead>
          <tbody>
            <tr v-for="f in formals" :key="f.id">
              <td>{{f.level_code}}</td><td>{{f.value_mm}}</td><td>{{f.receipt_id}}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
    <div class="panel">
      <h2>液位封存单</h2>
      <table class="data">
        <thead><tr><th>封存单</th><th>运行</th><th>正式点</th><th>封存时间</th></tr></thead>
        <tbody>
          <tr v-for="s in seals" :key="s.id">
            <td>{{s.seal_code}}</td><td>{{s.run_id}}</td><td>{{s.formal_id}}</td><td>{{s.sealed_at}}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-if="msg" style="color:#1f6b5c">{{msg}}</p>
    <p v-if="err" class="err">{{err}}</p>
  </div>
  `,
};
