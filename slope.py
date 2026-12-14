"""Optional NC-only G01 slope inspection; physical Z/r millimetres."""
import math
from core import Record
from thresholds import Thresholds,number

# Floating arithmetic guard only, not a machining allowance/angle tolerance.
ROUNDING = 1e-10


def inspect_slopes(program, cancel=lambda: False,angle_min=None, angle_max=None, height_limit=0.):
    Thresholds(angle_min,angle_max,height_limit).validate()
    angle_filter = 'なし' if angle_min is None else f'{number(angle_min)}～{number(angle_max)}度（両端含む）'
    records = list(program.records)
    for i, s in enumerate(program.segments):
        if cancel():
            raise InterruptedError('勾配検査を中止。結果は採用しません')
        if s.motion != 'G01':
            continue
        dz = s.end[0] - s.start[0]
        dr = s.end[1] - s.start[1]
        az, ar = abs(dz), abs(dr)
        height = min(az, ar)
        if height <= height_limit + ROUNDING:
            continue
        angle = math.degrees(math.atan2(ar, az))
        if angle_min is not None and angle_min - ROUNDING <= angle <= angle_max + ROUNDING:
            continue
        records.append(Record(
            '警告', 'G01勾配', s.source, s.line, s.text,
            f'G01始点→終点に勾配：ΔZ={dz:+.9f} mm / ΔX半径={dr:+.9f} mm / '
            f'Z軸からの角度={angle:.9f}° / 高低差min(|ΔZ|,|ΔX半径|)={height:.9f} mm。'
            f'除外角度 {angle_filter} ／ 除外高低差 {number(height_limit)}mm。意図した勾配か元NCを確認してください。'
            + (f' 呼出元：{s.trace}' if s.trace else ''),
            segment=i, previous=f'始点 Z={s.start[0]:.9f} / X半径={s.start[1]:.9f} mm',
            basis='計算値：解釈済みNC指令点の実寸X半径/Z差分。工具形状・DXF干渉とは独立。'
                  '未知の軸移動は補間しない。数値丸め対策1e-10mmは加工公差ではない。'))
    return records, []
