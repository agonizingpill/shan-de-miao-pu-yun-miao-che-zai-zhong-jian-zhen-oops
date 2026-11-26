"""雨后振动停派的纯规则，不依赖数据库或 Web 框架。

服务层与端到端验证脚本共用本模块，确保阈值与连趟判定只有一份实现。
"""

RMS_EXCEED = 0.15
RUN_LENGTH = 3


def predicted_rms(advice, gross_kg):
    """签认模型（Theil–Sen）按苗盘毛重给出的振动预测值；缺截距则无法预测（断开）。"""
    if advice['intercept'] is None:
        return None
    return round(advice['intercept'] + advice['slope'] * gross_kg, 6)


def exceeds(row):
    """单趟是否构成超差；缺预测或缺实测返回 None（断开连续计数）。"""
    if row['predicted_rms'] is None or row['measured_rms'] is None:
        return None
    # 差值归整到 6 位小数，避免浮点表示把恰好 0.15 的边界误判为不足
    return round(row['measured_rms'] - row['predicted_rms'], 6) >= RMS_EXCEED


def first_trigger(rows, since_seq=0):
    """按出车顺序找首个连三超差窗口，返回触发的三张派车单号，否则返回 None。

    since_seq 为复测恢复趟次基线：只统计 trip_seq 大于该值的趟次，
    恢复前的旧趟次不参与新一轮连趟计数。
    """
    run = []
    for row in rows:
        if row['trip_seq'] <= since_seq:
            continue
        flag = exceeds(row)
        if flag is None:
            run = []
        elif flag:
            run.append(row['code'])
            if len(run) == RUN_LENGTH:
                return list(run)
        else:
            run = []
    return None
