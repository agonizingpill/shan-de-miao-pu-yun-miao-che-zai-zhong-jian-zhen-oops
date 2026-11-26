"""雨后振动停派规则的端到端验证（仅用 Python 标准库）。

本环境没有 FastAPI/SQLAlchemy，因此用 sqlite3 内存库复刻
haul_dispatches_service / haul_suspensions_service 的状态机，
连趟判定与预测公式直接导入生产代码 domain.haul_vibration_rules，
保证被测算法与线上实现是同一份。

运行：python3 tools/validate_vibration_rules.py
"""
import sqlite3
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / 'backend'
sys.path.insert(0, str(BACKEND))

from domain.haul_vibration_rules import RMS_EXCEED, RUN_LENGTH, first_trigger, predicted_rms  # noqa: E402

ROUTE = 'EAST-REEF'
RACK = '横抽盘架'


class Harness:
    def __init__(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.db.executescript(
            """
            CREATE TABLE haul_dispatches (
                code TEXT PRIMARY KEY, route TEXT, rack_type TEXT, trip_seq INTEGER,
                predicted_rms REAL, measured_rms REAL, stage TEXT, receipt TEXT);
            CREATE TABLE haul_suspensions (
                route TEXT, rack_type TEXT, status TEXT,
                trigger_codes TEXT, baseline_seq INTEGER DEFAULT 0, retest_ref TEXT);
            """)
        self.seq = {}

    # ---- 与 haul_dispatches_service 同构的状态机 ----
    def halted(self, route=ROUTE, rack=RACK):
        row = self.db.execute(
            'SELECT status FROM haul_suspensions WHERE route=? AND rack_type=?',
            (route, rack)).fetchone()
        return row is not None and row['status'] == '停派中'

    def plan(self, code, predicted, route=ROUTE, rack=RACK):
        if self.halted(route, rack):
            raise AssertionError('停派生效后不应能发出新派车单: ' + code)
        next_seq = self.seq.get((route, rack), 0) + 1
        self.seq[(route, rack)] = next_seq
        self.db.execute(
            'INSERT INTO haul_dispatches VALUES (?,?,?,?,?,?,?,?)',
            (code, route, rack, next_seq, predicted, None, '已派车', None))

    def rows(self, route=ROUTE, rack=RACK):
        return [dict(r) for r in self.db.execute(
            'SELECT * FROM haul_dispatches WHERE route=? AND rack_type=? ORDER BY trip_seq',
            (route, rack)).fetchall()]

    def evaluate(self, route=ROUTE, rack=RACK):
        import json
        # 停派中：冻结，迟到回单不再改结论
        if self.halted(route, rack):
            return self.suspension(route, rack)
        current = self.suspension(route, rack)
        baseline = current['baseline_seq'] if current else 0
        trigger = first_trigger(self.rows(route, rack), since_seq=baseline)
        if trigger is None:
            return current
        payload = (json.dumps(trigger, ensure_ascii=False),)
        if current is None:
            self.db.execute(
                'INSERT INTO haul_suspensions VALUES (?,?,?,?,?,?)',
                (route, rack, '停派中', *payload, 0, None))
        else:
            self.db.execute(
                'UPDATE haul_suspensions SET status=?, trigger_codes=?, retest_ref=NULL '
                'WHERE route=? AND rack_type=?', ('停派中', *payload, route, rack))
        return self.suspension(route, rack)

    def sign(self, code, measured, route=ROUTE, rack=RACK):
        row = self.db.execute(
            'SELECT * FROM haul_dispatches WHERE code=?', (code,)).fetchone()
        if row is None:
            raise AssertionError('派车单不存在: ' + code)
        if row['stage'] != '已派车':
            raise AssertionError('本派车已经签收: ' + code)
        # 已出车回签即使停派中也允许
        self.db.execute(
            'UPDATE haul_dispatches SET measured_rms=?, stage=?, receipt=? WHERE code=?',
            (measured, '卸苗回签', 'UNLOAD-' + code, code))
        if not self.halted(route, rack):
            self.evaluate(route, rack)

    def suspension(self, route=ROUTE, rack=RACK):
        import json
        row = self.db.execute(
            'SELECT * FROM haul_suspensions WHERE route=? AND rack_type=?',
            (route, rack)).fetchone()
        if row is None:
            return None
        data = dict(row)
        data['trigger_codes'] = json.loads(data['trigger_codes'])
        return data

    def resume(self, ref='RETEST-01', route=ROUTE, rack=RACK):
        current = self.suspension(route, rack)
        assert current and current['status'] == '停派中', '非停派状态不能恢复'
        assert ref.startswith('RETEST-')
        baseline = self.db.execute(
            'SELECT COALESCE(MAX(trip_seq),0) FROM haul_dispatches WHERE route=? AND rack_type=?',
            (route, rack)).fetchone()[0]
        self.db.execute(
            'UPDATE haul_suspensions SET status=?, baseline_seq=?, retest_ref=? '
            'WHERE route=? AND rack_type=?',
            ('已恢复', baseline, ref, route, rack))

    def overview(self):
        import json
        out = []
        for group in self.db.execute('SELECT * FROM haul_suspensions').fetchall():
            codes = json.loads(group['trigger_codes'])
            by_code = {r['code']: dict(r) for r in self.rows(group['route'], group['rack_type'])}
            out.append({'route': group['route'], 'rack_type': group['rack_type'],
                        'status': group['status'], 'trigger_codes': codes,
                        'trigger_dispatches': [by_code[c] for c in codes if c in by_code]})
        return out


PASS = 0


def check(name, condition, detail=''):
    global PASS
    assert condition, name + (' :: ' + detail if detail else '')
    PASS += 1
    print('  ok -', name)


def test_threshold_and_break():
    print('场景1 阈值边界与缺值断开')
    rows = [
        {'code': 'T1', 'trip_seq': 1, 'predicted_rms': 1.0, 'measured_rms': 1.0 + RMS_EXCEED},
        {'code': 'T2', 'trip_seq': 2, 'predicted_rms': 1.0, 'measured_rms': 1.0 + RMS_EXCEED - 0.001},
        {'code': 'T3', 'trip_seq': 3, 'predicted_rms': 1.0, 'measured_rms': 1.0 + RMS_EXCEED},
        {'code': 'T4', 'trip_seq': 4, 'predicted_rms': 1.0, 'measured_rms': 1.0 + RMS_EXCEED},
    ]
    check('恰为 0.15 算超差，差 0.001 不算', first_trigger(rows) is None)
    rows[1]['measured_rms'] = 1.0 + RMS_EXCEED
    check('三连续即触发并返回前三张单', first_trigger(rows) == ['T1', 'T2', 'T3'])
    rows[1]['measured_rms'] = None
    check('缺实测断开连续计数', first_trigger(rows) is None)
    rows[1]['predicted_rms'] = None
    rows[1]['measured_rms'] = 9.0
    check('缺预测同样断开', first_trigger(rows) is None)


def test_late_receipt_backfill():
    print('场景2 迟到回单按原趟次补判')
    h = Harness()
    for code, pred in [('R1', 1.0), ('R2', 1.0), ('R3', 1.0), ('R4', 1.0)]:
        h.plan(code, pred)
    # 先回第 2、3 趟（两连超差），第 1 趟迟到、第 4 趟不超差，均不触发
    h.sign('R2', 1.2)
    h.sign('R3', 1.2)
    h.sign('R4', 1.05)
    check('首趟未回签时只有两连，未停派', h.suspension() is None)
    # 迟到的第 1 趟回单补齐，按原趟次补判形成三连
    h.sign('R1', 1.2)
    suspension = h.suspension()
    check('迟到回单补判后停派', suspension and suspension['status'] == '停派中')
    check('触发单固定为按趟次的前三张', suspension and suspension['trigger_codes'] == ['R1', 'R2', 'R3'])


def test_halt_blocks_new_but_allows_receipt():
    print('场景3 停派拦新单、已出车可回签、迟到只补实测')
    h = Harness()
    for i in range(1, 5):
        h.plan('H%d' % i, 1.0)
    for i in range(1, 4):
        h.sign('H%d' % i, 1.2)
    check('三连超差停派', h.halted())
    try:
        h.plan('H-NEW', 1.0)
        raised = False
    except AssertionError:
        raised = True
    check('停派后发不出新单', raised)
    # 第 4 趟停派前已出车，回签仍成功；即使数值不超差也不改停派结论
    h.sign('H4', 0.9)
    row4 = [r for r in h.rows() if r['code'] == 'H4'][0]
    check('停派中已出车仍能回签并补实测', row4['stage'] == '卸苗回签' and row4['measured_rms'] == 0.9)
    import json
    check('迟到回单未改变触发三张单',
          h.suspension()['trigger_codes'] == ['H1', 'H2', 'H3'])


def test_resume_and_fresh_chain():
    print('场景4 复核员复测恢复后重新计趟')
    h = Harness()
    for i in range(1, 4):
        h.plan('C%d' % i, 1.0)
    for i in range(1, 4):
        h.sign('C%d' % i, 1.2)
    check('恢复前处于停派', h.halted())
    h.resume('RETEST-07')
    check('恢复后可发新单', not h.halted())
    check('复测凭证落账', h.suspension()['retest_ref'] == 'RETEST-07')
    check('恢复基线定格在恢复前最大趟次 3', h.suspension()['baseline_seq'] == 3)
    # 恢复后新趟次从 trip_seq=4 继续编号，超差计数重新开始
    h.plan('C4', 1.0)
    h.plan('C5', 1.0)
    h.sign('C4', 1.2)
    h.sign('C5', 1.2)
    check('恢复后两连不再次停派', not h.halted())
    h.plan('C6', 1.0)
    h.sign('C6', 1.2)
    check('恢复后新三连再次停派并刷新触发单',
          h.halted() and h.suspension()['trigger_codes'] == ['C4', 'C5', 'C6'])
    # 再次恢复
    h.resume('RETEST-08')
    check('二次恢复成功', h.suspension()['status'] == '已恢复')


def test_independent_groups_and_overview():
    print('场景5 同路线同架型分组隔离与触发单查询')
    h = Harness()
    other_rack = '双列苗框'
    for i in range(1, 4):
        h.plan('E%d' % i, 1.0, rack=RACK)
        h.plan('W%d' % i, 1.0, rack=other_rack)
    for i in range(1, 4):
        h.sign('E%d' % i, 1.2, rack=RACK)
        h.sign('W%d' % i, 1.05, rack=other_rack)  # 未达 0.15
    check('横抽盘架停派', h.halted(rack=RACK))
    check('另一架型不受影响', not h.halted(rack=other_rack))
    overview = h.overview()
    entry = [x for x in overview if x['rack_type'] == RACK][0]
    check('台账返回触发的三张单且带趟次详情',
          [d['code'] for d in entry['trigger_dispatches']] == ['E1', 'E2', 'E3']
          and [d['trip_seq'] for d in entry['trigger_dispatches']] == [1, 2, 3])
    check('另一架型不进停派台账',
          all(x['rack_type'] != other_rack for x in overview))


def test_prediction_formula():
    print('场景6 预测振动公式与缺截距断开')
    advice = {'slope': 0.0046, 'intercept': 0.39}
    check('预测=截距+斜率×毛重', predicted_rms(advice, 161) == round(0.39 + 0.0046 * 161, 6))
    check('缺截距无法预测（断开）', predicted_rms({'slope': 0.0046, 'intercept': None}, 100) is None)


def test_trip_sequence_ordering():
    print('场景7 出车顺序即趟次，乱序回签不影响判定基准')
    h = Harness()
    for i in range(1, 4):
        h.plan('S%d' % i, 1.0)
    h.sign('S3', 1.2)
    check('仅第三趟回签不触发', not h.halted())
    h.sign('S1', 0.9)  # 第一趟不超差，断开
    h.sign('S2', 1.2)
    check('第一趟不超差，后续不构成三连', not h.halted())
    seqs = [r['trip_seq'] for r in h.rows()]
    check('趟次按派车顺序连续编号', seqs == [1, 2, 3])


if __name__ == '__main__':
    test_threshold_and_break()
    test_late_receipt_backfill()
    test_halt_blocks_new_but_allows_receipt()
    test_resume_and_fresh_chain()
    test_independent_groups_and_overview()
    test_prediction_formula()
    test_trip_sequence_ordering()
    print('\n全部 %d 项断言通过，阈值常量 RMS_EXCEED=%s RUN_LENGTH=%s' % (PASS, RMS_EXCEED, RUN_LENGTH))
