const ViewLevelCheckDesk = {
  props: ["canWrite"],
  data() {
    return {
      gauges: [],
      tanks: [],
      checks: [],
      receipts: [],
      active: null,
      err: "",
      msg: "",
      connect: { gauge_id: null, receipt_code: "", ticket_code: "", note: "" },
      check: { check_code: "", gauge_id: null, run_id: null, verdict: "未通过", note: "" },
    };
  },
  async mounted() {
    await this.reload();
  },
  methods: {
    async reload() {
      try {
        const [g, t] = await Promise.all([CorkApi.levelGauges(), CorkApi.tanks()]);
        this.gauges = g.items || [];
        this.tanks = t.items || [];
        if (!this.connect.gauge_id && this.gauges.length) {
          this.pick(this.gauges[0].id);
        } else if (this.active) {
          await this.loadDetail(this.active.gauge.id);
        }
        this.err = "";
      } catch (e) {
        this.err = e.message;
      }
    },
    async pick(id) {
      this.connect.gauge_id = id;
      this.check.gauge_id = id;
      await this.loadDetail(id);
    },
    async loadDetail(id) {
      try {
        const [v, c, r] = await Promise.all([
          CorkApi.levelGaugeView(id),
          CorkApi.levelChecks(id),
          CorkApi.levelReceipts(id),
        ]);
        this.active = v.data || v;
        this.checks = c.items || [];
        this.receipts = r.items || [];
      } catch (e) {
        this.active = null;
        this.err = e.message;
      }
    },
    tankLabel(id) {
      const t = this.tanks.find((x) => x.id === id);
      return t ? `${t.tank_code} · 目标${t.target_density}` : `槽 ${id}`;
    },
    async doConnect() {
      if (!this.canWrite) return;
      try {
        await CorkApi.levelConnect(this.connect);
        this.msg = "接通回执已登记（唯一）";
        await this.loadDetail(this.connect.gauge_id);
        await this.reload();
      } catch (e) {
        this.err = e.message;
      }
    },
    async doDisconnect(gaugeId) {
      if (!this.canWrite) return;
      try {
        await CorkApi.levelDisconnect({ gauge_id: gaugeId, reason: "联检断开" });
        this.msg = "仪表已断开，回执作废";
        await this.loadDetail(gaugeId);
        await this.reload();
      } catch (e) {
        this.err = e.message;
      }
    },
    async doCheck(verdict) {
      if (!this.canWrite) return;
      try {
        this.check.verdict = verdict;
        await CorkApi.levelCheck(this.check);
        this.msg = `联检结论：${verdict}`;
        this.check.check_code = "";
        await this.loadDetail(this.check.gauge_id);
        await this.reload();
      } catch (e) {
        this.err = e.message;
      }
    },
  },
  computed: {
    activeConnected() {
      return !!(this.active && this.active.connected);
    },
    activeRecordable() {
      return !!(this.active && this.active.recordable);
    },
  },
  template: `
  <div>
    <div class="cols-2">
      <div class="panel">
        <h2>液位计接通</h2>
        <p style="font-size:.85rem;color:#5a6b60;margin-bottom:.6rem">接通回执全台唯一；未通则不得记正式液位。</p>
        <div class="form-row"><label>仪表</label>
          <select v-model.number="connect.gauge_id" :disabled="!canWrite" @change="pick(connect.gauge_id)">
            <option v-for="g in gauges" :key="g.id" :value="g.id">{{g.gauge_code}} · {{tankLabel(g.tank_id)}}</option>
          </select>
        </div>
        <div class="form-row"><label>回执号</label><input v-model="connect.receipt_code" :disabled="!canWrite" placeholder="RC-...." /></div>
        <div class="form-row"><label>票号（须等于仪表编码）</label><input v-model="connect.ticket_code" :disabled="!canWrite" placeholder="LV-A1" /></div>
        <button class="btn" :disabled="!canWrite || activeConnected" @click="doConnect">登记接通回执</button>
        <button class="btn ghost" style="margin-left:.4rem" :disabled="!canWrite || !activeConnected" @click="doDisconnect(connect.gauge_id)">断开仪表</button>
        <table class="data" style="margin-top:.8rem">
          <thead><tr><th>仪表</th><th>槽</th><th>接线</th><th>接通</th><th>可记</th></tr></thead>
          <tbody>
            <tr v-for="g in gauges" :key="g.id" @click="pick(g.id)" style="cursor:pointer">
              <td>{{g.gauge_code}}</td><td>{{tankLabel(g.tank_id)}}</td>
              <td>{{g.wired ? '已接线' : '未接线'}}</td>
              <td><span class="badge">{{g.wired ? '已接通' : '未接通'}}</span></td>
              <td>—</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="panel" v-if="active">
        <h2>联检：{{active.gauge.gauge_code}}</h2>
        <div class="stat"><span>接通态</span><strong>{{activeConnected ? '已接通' : '未接通'}}</strong></div>
        <div class="stat"><span>可记态</span><strong>{{activeRecordable ? '可记' : '不可记'}}</strong></div>
        <div class="stat"><span>当前回执</span><span>{{active.receipt ? active.receipt.receipt_code : '无'}}</span></div>
        <p v-if="active.receipt_error" class="err">{{active.receipt_error}}</p>
        <p v-if="active.last_check" style="font-size:.85rem;color:#5a6b60;margin:.4rem 0">
          最近联检：{{active.last_check.check_code}} · {{active.last_check.verdict}}
        </p>
        <div class="form-row"><label>联检单号</label><input v-model="check.check_code" :disabled="!canWrite" /></div>
        <div class="form-row"><label>关联运行 id（可空）</label><input type="number" v-model.number="check.run_id" :disabled="!canWrite" /></div>
        <button class="btn" :disabled="!canWrite" @click="doCheck('通过')">判通过</button>
        <button class="btn ghost" style="margin-left:.4rem" :disabled="!canWrite" @click="doCheck('未通过')">判未通过</button>
        <p style="font-size:.82rem;color:#5a6b60;margin-top:.5rem">「判通过」须有当前唯一回执且票号匹配，否则被拒。</p>
      </div>
    </div>
    <div class="panel">
      <h2>联检台账</h2>
      <table class="data">
        <thead><tr><th>单号</th><th>仪表</th><th>运行</th><th>结论</th><th>时间</th></tr></thead>
        <tbody>
          <tr v-for="c in checks" :key="c.id">
            <td>{{c.check_code}}</td><td>{{c.gauge_id}}</td><td>{{c.run_id}}</td>
            <td><span class="badge">{{c.verdict}}</span></td><td>{{c.checked_at}}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <p v-if="msg" style="color:#1f6b5c">{{msg}}</p>
    <p v-if="err" class="err">{{err}}</p>
  </div>
  `,
};
