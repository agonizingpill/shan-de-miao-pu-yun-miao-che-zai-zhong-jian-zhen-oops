from sqlalchemy import func, select

from core.records import get, insert, need, update
from domain.truck_racks_model import truck_racks
from domain.plant_trays_model import plant_trays
from domain.load_advisories_model import load_advisories
from domain.haul_dispatches_model import haul_dispatches
from domain.haul_vibration_rules import predicted_rms
from domain import haul_suspensions_service as suspensions


def next_trip_seq(conn, route, rack_type):
    value = conn.scalar(select(func.coalesce(func.max(haul_dispatches.c.trip_seq), 0)).where(
        haul_dispatches.c.route == route,
        haul_dispatches.c.rack_type == rack_type))
    return int(value) + 1


def plan_dispatch(conn, user, data):
    truck = get(conn, truck_racks, data.truck, lock=True)
    group = get(conn, plant_trays, data.lot, lock=True)
    advice = get(conn, load_advisories, data.advisory)
    need(advice['truck'] == data.truck, '选择的载重建议属于另一辆车')
    need(group['stage'] == '待装车', '本批苗盘已被其他派车锁定')
    need(group['rack_type'] == truck['rack_type'], '苗盘与车架类型不相容')
    need(truck['inspection'] == '有效' and truck['strap_cycle'] == advice['cycle'],
         '本车架本班次的固定带未复检，苗盘保持待装车')
    need(group['trays'] <= truck['bay_count'], '当前车架没有足够的苗盘槽位')
    need(group['gross_kg'] <= min(advice['ceiling_kg'],truck['workshop_kg']),
         '苗盘毛重超出已签认的场内装载建议')
    need(not suspensions.is_halted(conn, advice['route'], truck['rack_type']),
         '该路线同架型已触发连三趟振动停派，复核员复测合格前不能发出新派车单')
    trip_seq = next_trip_seq(conn, advice['route'], truck['rack_type'])
    row = insert(conn, haul_dispatches,
        code=data.code, truck=data.truck, advisory=data.advisory, lot=data.lot,
        route=advice['route'], rack_type=truck['rack_type'], trip_seq=trip_seq,
        strap_snapshot=truck['strap_mark'],
        predicted_rms=predicted_rms(advice, group['gross_kg']),
        measured_rms=None, stage='已派车', receipt=None)
    update(conn, plant_trays, data.lot, stage='已装车')
    return row


def sign_receipt(conn, user, data):
    row = get(conn, haul_dispatches, data.dispatch, lock=True)
    need(row['stage'] == '已派车', '本派车已经签收')
    need(data.receipt.startswith('UNLOAD-'), '缺少下游卸苗人提供的签收号')
    need(0 <= data.measured_rms <= 3, '实测振动 RMS 超出台架量纲范围')
    get(conn, plant_trays, row['lot'], lock=True)
    update(conn, plant_trays, row['lot'], stage='已交接')
    update(conn, haul_dispatches, data.dispatch, receipt=data.receipt,
        measured_rms=data.measured_rms, stage='卸苗回签')
    # 停派生效前出车的迟到回单只补实测；其余按原趟次补判连三趟规则。
    # evaluate 内部会锁定停派台账并在“停派中”时直接返回，天然满足冻结语义。
    suspensions.evaluate(conn, row['route'], row['rack_type'])
    return get(conn, haul_dispatches, data.dispatch)
