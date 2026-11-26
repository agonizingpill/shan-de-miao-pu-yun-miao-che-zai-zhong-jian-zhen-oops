        import {workspace} from '../workspace.js';
        import {request} from '../api.js';
        import {el, display} from '../dom.js';

        const page = {
  "title": "限载派车与卸苗回签",
  "module": "派车与卸苗回单",
  "caption": "派车与卸苗回单",
  "detail": "派车单按签认模型和苗盘毛重记录预测振动，卸苗回单填实测。同路线同架型连三趟实测高出预测至少 0.15 即停派，缺值断开；复核员复测合格后恢复。",
  "path": "/haul_dispatches",
  "columns": [
    {
      "name": "code",
      "label": "派车单号"
    },
    {
      "name": "route",
      "label": "场内路线"
    },
    {
      "name": "rack_type",
      "label": "架型"
    },
    {
      "name": "trip_seq",
      "label": "出车趟次"
    },
    {
      "name": "truck",
      "label": "车架"
    },
    {
      "name": "lot",
      "label": "苗盘批号"
    },
    {
      "name": "predicted_rms",
      "label": "预测振动 RMS"
    },
    {
      "name": "measured_rms",
      "label": "实测振动 RMS"
    },
    {
      "name": "strap_snapshot",
      "label": "派车时固定带凭证"
    },
    {
      "name": "stage",
      "label": "作业状态"
    },
    {
      "name": "receipt",
      "label": "对方签收号"
    }
  ],
  "layout": "stack",
  "view": "table",
  "actions": [
    {
      "name": "plan_dispatch",
      "label": "发出合作社派车单",
      "path": "/haul_dispatches/plan-dispatch",
      "fields": [
        {
          "name": "code",
          "label": "派车单号",
          "kind": "text",
          "initial": "RUN-QA"
        },
        {
          "name": "advisory",
          "label": "签认建议号",
          "kind": "text",
          "initial": "AD-QA"
        },
        {
          "name": "lot",
          "label": "苗盘批号",
          "kind": "text",
          "initial": "LOT-QA"
        },
        {
          "name": "truck",
          "label": "计划车架号",
          "kind": "text",
          "initial": "TRUCK-23"
        }
      ],
      "help": "派车前校验固定带与毛重上限；停派生效后该路线同架型发不出新单，预测振动按签认模型和苗盘毛重写入。",
      "roles": [
        "operator",
        "reviewer"
      ],
      "success": "已写入"
    },
    {
      "name": "sign_receipt",
      "label": "回收卸苗签收凭证",
      "path": "/haul_dispatches/sign-receipt",
      "fields": [
        {
          "name": "dispatch",
          "label": "派车单号",
          "kind": "text",
          "initial": "RUN-QA"
        },
        {
          "name": "receipt",
          "label": "卸苗签收号",
          "kind": "text",
          "initial": "UNLOAD-018"
        },
        {
          "name": "measured_rms",
          "label": "实测振动 RMS",
          "kind": "float",
          "initial": 0.86
        }
      ],
      "help": "回单补实测后按原趟次补判连三趟；停派前已出车的迟到回单只补实测，不改停派结论。",
      "roles": [
        "reviewer"
      ],
      "success": "已写入"
    },
    {
      "name": "resume_dispatch",
      "label": "复测合格恢复派车",
      "path": "/haul_dispatches/resume-dispatch",
      "fields": [
        {
          "name": "route",
          "label": "场内路线",
          "kind": "text",
          "initial": "EAST-REEF"
        },
        {
          "name": "rack_type",
          "label": "架型",
          "kind": "text",
          "initial": "横抽盘架"
        },
        {
          "name": "retest_ref",
          "label": "复测合格凭证",
          "kind": "text",
          "initial": "RETEST-01"
        }
      ],
      "help": "仅复核员可确认复测合格，恢复后该路线同架型重新计趟，停派前出车的迟到回单仍只补实测。",
      "roles": [
        "reviewer"
      ],
      "success": "已恢复"
    }
  ]
};

function drawSuspensions(panel, groups) {
  if (!groups.length) {
    panel.replaceChildren(el('h2', {}, '振动停派台账'),
      el('p', {class:'intro'}, '当前没有停派记录。'));
    return;
  }
  const cards = groups.map(group => el('article', {class:'record'},
    el('h3', {}, group.route + ' · ' + group.rack_type + '（' + group.status + '）'),
    el('dl', {},
      el('dt', {}, '复测凭证'), el('dd', {}, display(group.retest_ref)),
      el('dt', {}, '触发停派的三张单'),
      el('dd', {}, group.trigger_codes.map((code, index) =>
        el('span', {class:'chip'}, '第' + (group.trigger_dispatches[index]?.trip_seq ?? '—') + '趟 ' + code))))));
  panel.replaceChildren(el('h2', {}, '振动停派台账 · 触发停派的三张单'), cards);
}

function suspensionPanel(root) {
  const panel = el('section', {class:'suspensions', 'aria-label':'振动停派台账'});
  const refresh = () => request('/haul_dispatches/suspensions')
    .then(groups => drawSuspensions(panel, groups))
    .catch(error =>
      panel.replaceChildren(el('h2', {}, '振动停派台账'), el('p', {class:'status error'}, error.message)));
  root.querySelector('.ledger')?.before(panel);
  return refresh;
}

        export const {title} = page;
        export const key = "haul_dispatches";
        export async function render(root, role) {
          const refreshSuspensions = suspensionPanel(root);
          page.afterRefresh = refreshSuspensions;
          await workspace(root, role, page);
          await refreshSuspensions();

        }
