"""同路线同架型振动停派规则。

连三趟规则：按出车顺序（trip_seq），实测振动高出模型预测至少 RMS_EXCEED 的趟次
连续出现三次即停派；任一趟缺预测或缺实测（含尚未回签）即断开连续计数。
迟到回单按原趟次位置重新补判；恢复前出车的迟到回单只补实测，不改变停派结论。
"""
from sqlalchemy import func, select

from core.records import need
from domain.haul_dispatches_model import haul_dispatches, haul_suspensions
from domain.haul_vibration_rules import first_trigger


def group_key(conn, route, rack_type, lock=False):
    query = select(haul_suspensions).where(
        haul_suspensions.c.route == route,
        haul_suspensions.c.rack_type == rack_type)
    if lock:
        query = query.with_for_update()
    row = conn.execute(query).mappings().first()
    return dict(row) if row is not None else None


def is_halted(conn, route, rack_type):
    row = group_key(conn, route, rack_type, lock=True)
    return row is not None and row['status'] == '停派中'


def group_dispatches(conn, route, rack_type, lock=False):
    query = select(haul_dispatches).where(
        haul_dispatches.c.route == route,
        haul_dispatches.c.rack_type == rack_type).order_by(haul_dispatches.c.trip_seq)
    if lock:
        query = query.with_for_update()
    return [dict(row) for row in conn.execute(query).mappings()]


def evaluate(conn, route, rack_type):
    """迟到回单补判：按原趟次重放本组趟次，必要时落停派。幂等。

    已恢复的组只统计恢复基线之后的新趟次，恢复前旧趟次不再参与连趟。
    """
    suspension = group_key(conn, route, rack_type, lock=True)
    if suspension is not None and suspension['status'] == '停派中':
        return suspension
    baseline = suspension['baseline_seq'] if suspension is not None else 0
    rows = group_dispatches(conn, route, rack_type, lock=True)
    trigger = first_trigger(rows, since_seq=baseline)
    if trigger is None:
        return suspension
    if suspension is None:
        conn.execute(haul_suspensions.insert().values(
            route=route, rack_type=rack_type, status='停派中',
            trigger_codes=trigger, baseline_seq=0, retest_ref=None))
    else:
        conn.execute(haul_suspensions.update().where(
            haul_suspensions.c.route == route,
            haul_suspensions.c.rack_type == rack_type).values(
            status='停派中', trigger_codes=trigger, retest_ref=None))
    return group_key(conn, route, rack_type)


def resume(conn, user, data):
    from domain.haul_rules import rack_family, route_name
    route, rack_type = route_name(data.route), rack_family(data.rack_type)
    suspension = group_key(conn, route, rack_type, lock=True)
    need(suspension is not None and suspension['status'] == '停派中',
         '该路线与架型当前不处于停派状态，无需复测恢复')
    need(data.retest_ref.startswith('RETEST-'), '复测合格凭证编号应以 RETEST- 开头')
    # 以恢复时本组最大出车趟次为基线，恢复后重新计趟
    baseline = conn.scalar(select(func.coalesce(func.max(haul_dispatches.c.trip_seq), 0)).where(
        haul_dispatches.c.route == route,
        haul_dispatches.c.rack_type == rack_type))
    conn.execute(haul_suspensions.update().where(
        haul_suspensions.c.route == route,
        haul_suspensions.c.rack_type == rack_type).values(
        status='已恢复', baseline_seq=int(baseline), retest_ref=data.retest_ref))
    return group_key(conn, route, rack_type)


def suspension_overview(conn):
    """派车页面用：停派台账及触发停派的三张单详情。"""
    groups = [dict(row) for row in conn.execute(
        select(haul_suspensions).order_by(
            haul_suspensions.c.rack_type, haul_suspensions.c.route)).mappings()]
    output = []
    for group in groups:
        rows = group_dispatches(conn, group['route'], group['rack_type'])
        by_code = {row['code']: row for row in rows}
        output.append({
            'route': group['route'],
            'rack_type': group['rack_type'],
            'status': group['status'],
            'baseline_seq': group['baseline_seq'],
            'retest_ref': group['retest_ref'],
            'trigger_codes': list(group['trigger_codes']),
            'trigger_dispatches': [by_code[code] for code in group['trigger_codes']
                                   if code in by_code],
        })
    return output
