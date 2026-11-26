/**
 * 派车页面停派面板的零依赖冒烟测试（node 内置 test runner + 最小 DOM 桩）。
 * 运行：node --test tools/haul_page.smoke.test.mjs
 */
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {dirname, join} from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const pageSrc = readFileSync(join(here, '../frontend/src/pages/haul_dispatches.js'), 'utf8');

// 最小 DOM 桩，只实现页面用到的 API
class Node {
  constructor(tag) { this.tag = tag; this.attrs = {}; this.children = []; this.listeners = {}; this.textContent = ''; }
  append(...kids) { for (const k of kids.flat().filter(Boolean)) this.children.push(k); }
  replaceChildren(...kids) { this.children = kids.flat().filter(Boolean); }
  addEventListener(type, fn) { this.listeners[type] = fn; }
  setAttribute(k, v) { this.attrs[k] = v; }
  // 页面只查询 .ledger；_ledger 是挂在 root 上的台账节点
  querySelector(sel) {
    if (sel === '.ledger' && this._ledger) return this._ledger;
    for (const child of this.children) {
      const hit = child.querySelector?.(sel);
      if (hit) return hit;
    }
    return null;
  }
  before(node) {
    const parent = this._parent;
    if (parent) parent.children.unshift(node);
  }
  appendChildNode(node) { node._parent = this; this.children.push(node); }
  get className() { return this.attrs.class ?? ''; }
  set className(v) { this.attrs.class = v; }
  get innerText() {
    const kids = this.children.map(c => (c instanceof Node ? c.innerText : String(c))).join(' ');
    return (this.textContent + ' ' + kids).trim();
  }
}
const document = { createElement: tag => new Node(tag) };

// 页面是 ESM，测试里剥离 import/export 后在受控作用域求值，注入桩依赖
const moduleSrc = pageSrc
  .replace(/^\s*import[^\n]*\n/gm, '')
  .replace(/export\s+(const|async function|function)/g, '$1');
const factory = new Function('document', 'workspace', 'request', 'el', 'display',
  moduleSrc + '\nreturn {render, page};');

// workspace 桩：把数据视图挂到 ledger，refresh 由页面动作触发
const workspace = async (root, role, page) => {
  const ledger = root._ledger;
  const rows = await request(page.path);
  ledger.replaceChildren({innerText: rows.map(r => r.code).join(' ')});
};
const el = (tag, props = {}, ...children) => {
  const node = new Node(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === 'class') node.className = v;
    else if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v);
  }
  for (const child of children.flat().filter(Boolean)) {
    if (child instanceof Node) child._parent = node;
    node.append(child);
  }
  return node;
};
const display = value => (value === null || value === undefined || value === '') ? '—'
  : Array.isArray(value) ? value.map(display).join(' ') : String(value);

const suspensionPayload = [{
  route: 'EAST-REEF', rack_type: '横抽盘架', status: '停派中', baseline_seq: 3,
  retest_ref: null, trigger_codes: ['H1', 'H2', 'H3'],
  trigger_dispatches: [
    {code: 'H1', trip_seq: 1, predicted_rms: 1.0, measured_rms: 1.2},
    {code: 'H2', trip_seq: 2, predicted_rms: 1.0, measured_rms: 1.2},
    {code: 'H3', trip_seq: 3, predicted_rms: 1.0, measured_rms: 1.2},
  ],
}];
const dispatchRows = [
  {code: 'H1', route: 'EAST-REEF', rack_type: '横抽盘架', trip_seq: 1, truck: 'TRUCK-23',
   lot: 'LOT-1', predicted_rms: 1.0, measured_rms: 1.2, strap_snapshot: 'STRAP-1',
   stage: '卸苗回签', receipt: 'UNLOAD-1'},
];
const request = async path =>
  path.endsWith('/suspensions') ? suspensionPayload : dispatchRows;

const build = () => factory(document, workspace, request, el, display);

test('页面定义包含预测/实测列与三个动作', () => {
  const {page} = build();
  const names = page.columns.map(c => c.name);
  assert.ok(names.includes('predicted_rms') && names.includes('measured_rms') && names.includes('trip_seq'));
  const actionPaths = page.actions.map(a => a.path);
  assert.deepEqual(actionPaths.sort(),
    ['/haul_dispatches/plan-dispatch', '/haul_dispatches/resume-dispatch', '/haul_dispatches/sign-receipt'].sort());
  const resume = page.actions.find(a => a.name === 'resume_dispatch');
  assert.deepEqual(resume.roles, ['reviewer']);
  const sign = page.actions.find(a => a.name === 'sign_receipt');
  assert.ok(sign.fields.some(f => f.name === 'measured_rms' && f.kind === 'float'));
});

test('render 后停派面板展示触发的三张单和趟次', async () => {
  const {render} = build();
  const root = new Node('main');
  root._ledger = new Node('section');
  root._ledger._parent = root;
  await render(root, 'reviewer');
  const text = root.innerText;
  assert.ok(text.includes('振动停派台账'));
  assert.ok(text.includes('H1') && text.includes('H2') && text.includes('H3'));
  assert.ok(text.includes('第1趟') && text.includes('第3趟'));
  assert.ok(text.includes('停派中'));
});

test('无停派记录时面板给出空态提示', async () => {
  const localFactory = new Function('document', 'workspace', 'request', 'el', 'display',
    moduleSrc + '\nreturn {render, page};');
  const {render} = localFactory(document, workspace, async () => [], el, display);
  const root = new Node('main');
  root._ledger = new Node('section');
  root._ledger._parent = root;
  await render(root, 'operator');
  assert.ok(root.innerText.includes('当前没有停派记录'));
});
