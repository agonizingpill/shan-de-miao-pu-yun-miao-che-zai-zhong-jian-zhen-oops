from sqlalchemy import Boolean, CheckConstraint, Column, Float, ForeignKey, Integer, JSON, String, Table, UniqueConstraint

from core.db import metadata


haul_dispatches = Table('haul_dispatches', metadata,
    Column('code', String(64), primary_key=True),
    Column('truck', String(160), ForeignKey('truck_racks.code'), nullable=False),
    Column('advisory', String(160), ForeignKey('load_advisories.code'), nullable=False),
    Column('lot', String(160), ForeignKey('plant_trays.code'), nullable=False, unique=True),
    Column('route', String(160), nullable=False),
    Column('rack_type', String(160), nullable=False),
    Column('trip_seq', Integer, nullable=False),
    Column('strap_snapshot', String(160), nullable=False),
    Column('predicted_rms', Float, nullable=True),
    Column('measured_rms', Float, nullable=True),
    Column('stage', String(160), nullable=False),
    Column('receipt', String(160), nullable=True, unique=True),
    CheckConstraint("stage IN ('已派车','卸苗回签')"),
    CheckConstraint('trip_seq >= 1'),
    CheckConstraint('predicted_rms IS NULL OR predicted_rms >= 0'),
    CheckConstraint('measured_rms IS NULL OR measured_rms >= 0'),
    UniqueConstraint('route', 'rack_type', 'trip_seq', name='uq_haul_group_trip'),
)

# 同路线同架型的停派台账；每个 (route, rack_type) 至多一条
haul_suspensions = Table('haul_suspensions', metadata,
    Column('route', String(160), primary_key=True),
    Column('rack_type', String(160), primary_key=True),
    Column('status', String(160), nullable=False),
    Column('trigger_codes', JSON, nullable=False),
    Column('baseline_seq', Integer, nullable=False, server_default='0'),
    Column('retest_ref', String(160), nullable=True),
    CheckConstraint("status IN ('停派中','已恢复')"),
    CheckConstraint('baseline_seq >= 0'),
)
