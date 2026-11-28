window.HistoryView = {
  props: ["events"],
  template: `
  <div class="panel">
    <h3>业务时间线</h3>
    <p class="meta">wallet_refusal = 超额出金整笔拒写（甲路径），正式流水零增，审计「withdraw_refused」同票；勿与限价越价混述。</p>
    <table>
      <thead><tr><th>类型</th><th>编码</th><th>状态</th><th>时间</th></tr></thead>
      <tbody>
        <tr v-for="(r,i) in events" :key="i">
          <td>
            <span class="tag" :class="r.kind==='wallet_refusal'?'bad':''">{{ r.kind }}</span>
          </td>
          <td>{{ r.code }}</td><td>{{ r.status }}</td>
          <td>{{ r.created_at }}</td>
        </tr>
      </tbody>
    </table>
  </div>`
};
