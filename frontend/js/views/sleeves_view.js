window.SleevesView = {
  props: ["rows"],
  emits: ["refresh"],
  template: `
  <div>
  <div class="panel">
    <h3>策略纸面簿</h3>
    <table>
      <thead><tr><th>编码</th><th>名称</th><th>负责人</th><th>权益</th><th>敞口上限</th><th>状态</th><th>出金拒写</th><th>对账</th></tr></thead>
      <tbody>
        <tr v-for="r in rows" :key="r.id">
          <td>{{ r.code }}</td><td>{{ r.title }}</td><td>{{ r.owner }}</td>
          <td>{{ r.base_equity }}</td><td>{{ r.max_gross_exposure }}</td>
          <td><span class="tag" :class="r.status==='active'?'ok':(r.status==='frozen'?'warn':'')">{{ r.status }}</span></td>
          <td>{{ r.withdraw_refused_count ?? 0 }}</td>
          <td><span class="tag" :class="r.wallet_reconciled===false?'bad':'ok'">{{ r.wallet_reconciled===false?'不平':'余额权益可对账' }}</span></td>
        </tr>
      </tbody>
    </table>
    <p class="meta">本枪口径：超额出金整笔拒写，正式流水零增；拒写与审计痕同票。策略簿出金拒写计数与钱包账逐笔对账，权益零改。</p>
  </div>
  </div>`
};
