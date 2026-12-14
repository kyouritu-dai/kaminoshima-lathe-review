from pathlib import Path

import ezdxf
import pytest
from shapely.geometry import LineString

from batch import inspect_all, inspect_program, result_summary
from core import Segment, Tool, decode, parse
from geometry import chip_sweep, load_dxf, tool_support
from picking import TrajectoryIndex
from thresholds import Thresholds, default_path, load, save


EXAMPLES = Path(__file__).resolve().parents[1] / 'examples'
INSERT = '(INSERT_R=0.4 INSERT_Z=2 INSERT_RADIAL=3 INSERT_WIDTH_AXIS=X)'


def test_synthetic_example_uses_both_inspections_and_input_is_read_only():
    nc = EXAMPLES / 'synthetic-turn.nc'
    dxf = EXAMPLES / 'synthetic-profile.dxf'
    before = [path.read_bytes() for path in (nc, dxf)]
    files = {nc.name: decode(nc)}
    program = parse(files, nc.name)
    drawing = load_dxf(dxf)
    assert drawing.units == 4 and drawing.region.area == pytest.approx(220)
    assert [segment.line for segment in program.segments] == [6, 7, 8]
    records, matches = inspect_program(program, drawing, True, 'unknown', 'combined')
    assert any(record.kind == 'G01勾配' and record.line == 7 for record in records)
    assert not any(record.severity == 'エラー' and record.line == 7 for record in records)
    for kind in ('削り込み過ぎ（指令点）', '削り込み過ぎ（チップ包絡）'):
        assert any(record.kind == kind and record.line == 8 and record.source == nc.name for record in records)
    assert any(record.line == 8 for record in matches)
    batch = inspect_all(files, drawing, {}, {}, True, 'unknown', mode='combined')
    assert batch[nc.name][2:4] == (records, matches)
    assert [path.read_bytes() for path in (nc, dxf)] == before


def test_open_or_unconfirmed_drawing_cannot_report_definite_overcut(tmp_path):
    path = tmp_path / 'synthetic-open.dxf'
    doc = ezdxf.new(units=4)
    doc.modelspace().add_line((0, 10), (22, 10))
    doc.saveas(path)
    open_drawing = load_dxf(path)
    closed_drawing = load_dxf(EXAMPLES / 'synthetic-profile.dxf')
    name = 'synthetic-turn.nc'
    result = parse({name: decode(EXAMPLES / name)}, name)
    for drawing, confirmed in ((open_drawing, True), (closed_drawing, False)):
        records, _ = inspect_program(result, drawing, confirmed, 'linear')
        assert not any(record.severity == 'エラー' for record in records)
        assert any(record.kind == '切削チップ干渉候補' for record in records)
        assert any(record.severity == '要確認' for record in records)


def test_dxf_marks_unsupported_entities_and_honours_layer_and_alignment(tmp_path):
    path = tmp_path / 'layered.dxf'
    doc = ezdxf.new(units=4)
    doc.layers.new('PROFILE')
    doc.modelspace().add_lwpolyline([(0, 0), (8, 0), (8, 4), (0, 4)], close=True, dxfattribs={'layer':'PROFILE'})
    doc.modelspace().add_ellipse((20, 20), major_axis=(5, 0), ratio=0.5)
    doc.saveas(path)
    all_layers = load_dxf(path)
    assert any('ELLIPSE' in problem for problem in all_layers.problems)
    selected = load_dxf(path, layer='PROFILE', unit_scale=2, flip_z=True, z_offset=5, r_offset=6)
    assert selected.region.bounds == (-11, 6, 5, 14)
    assert not selected.problems


@pytest.mark.parametrize('z', [-3., 3.])
@pytest.mark.parametrize('radial', [-4., 4.])
@pytest.mark.parametrize('width_axis', ['Z', 'X'])
def test_declared_signs_and_width_axis_shape_extent(z, radial, width_axis):
    tool = Tool(r=0.5, z_span=z, radial_span=radial, width_axis=width_axis)
    assert tool.valid()
    assert tool.offset() == ((0.5 if z > 0 else -0.5), (0.5 if radial > 0 else -0.5))
    point = (5, 15)
    segment = Segment('geometry.nc', 4, 'G01 Z5', 'G01', point, point, [point, point], tool)
    inner, outer = chip_sweep(segment, at=point)
    expected = (5 + min(0,z), 15 + min(0,radial), 5 + max(0,z), 15 + max(0,radial))
    assert outer.bounds == pytest.approx(expected, abs=0.00012)
    assert outer.covers(inner) and 0 < inner.area < abs(z*radial)
    for nz, nr in ((1, 0), (0, 1), (-1, 0), (0, -1), (0.6, -0.8)):
        offset = nz * point[0] + nr * point[1]
        inner_support = max(nz * x + nr * y for x,y in inner.exterior.coords) - offset
        outer_support = max(nz * x + nr * y for x,y in outer.exterior.coords) - offset
        assert inner_support <= tool_support(tool,nz,nr) + 1e-10
        assert tool_support(tool,nz,nr) <= outer_support + 1e-10


def test_early_rapid_basic_rectangle_includes_alternate_axis_order():
    tool = Tool(r=0, z_span=2, radial_span=3, width_axis='X')
    start, end = (0, 20), (10, 30)
    segment = Segment('rapid.nc', 6, 'G00 Z10 X60', 'G00', start, end, [start, end], tool)
    straight_inner, straight = chip_sweep(segment)
    _, rectangular = chip_sweep(segment, rapid_unknown=True)
    path_corner = LineString([(0, 28), (0, 30)])
    assert not straight.intersects(path_corner)
    assert rectangular.intersects(path_corner) and rectangular.covers(straight_inner)
    assert rectangular.bounds == pytest.approx((0,20,12,33), abs=1e-7)


def test_slope_filters_are_opt_in_with_zero_intrusion_default():
    code = f'G21 G18\nT0101 {INSERT}\nG00 X50 Z0\nG01 X60 Z5\nM30\n'
    program = parse({'slope.nc': code}, 'slope.nc')
    defaults = Thresholds()
    assert defaults.angle_min is None and defaults.angle_max is None
    assert defaults.height_limit == defaults.intrusion_allowance == 0
    rows, _ = inspect_program(program, None, False, 'unknown', 'slope', slope_options=defaults.slope_options())
    filtered, _ = inspect_program(program, None, False, 'unknown', 'slope', slope_options=Thresholds(40,50).slope_options())
    assert any(record.kind == 'G01勾配' and record.line == 4 for record in rows)
    assert not any(record.kind == 'G01勾配' for record in filtered)


@pytest.mark.parametrize('values', [
    {'angle_min': 5}, {'angle_max': 20}, {'angle_min': 30,'angle_max': 10},
    {'height_limit': -1}, {'height_limit': float('inf')}, {'intrusion_allowance': True},
])
def test_invalid_settings_are_rejected(values):
    with pytest.raises(ValueError):
        Thresholds(**values).validate()


def test_settings_are_independent_and_atomic(tmp_path, monkeypatch):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    path = default_path()
    assert path.parent.name == 'LatheInspectorCandidate'
    assert load(path) == (Thresholds(), '')
    chosen = Thresholds(10,15,0.2,0.1)
    save(path, chosen)
    assert load(path) == (chosen, '')
    previous = path.read_bytes()
    with pytest.raises(ValueError):
        save(path, Thresholds(intrusion_allowance=-1))
    assert path.read_bytes() == previous
    path.write_text('INVALID', encoding='utf-8')
    assert load(path)[0] == Thresholds() and load(path)[1]
    assert path.read_text(encoding='utf-8') == 'INVALID'


def test_no_motion_is_never_classified_clear_and_cancel_discards_results():
    files = {'empty.nc': 'G21\nM30\n'}
    batch = inspect_all(files, None, {}, {}, False, 'unknown', mode='slope')
    assert result_summary('empty.nc', batch['empty.nc'])['unknown'] == 1
    with pytest.raises(InterruptedError):
        inspect_all(files, None, {}, {}, False, 'unknown', mode='slope', cancel=lambda: True)


def test_trajectory_pick_keeps_execution_provenance():
    program = parse({'pick.nc': 'G21\nG00 X40 Z0\nG01 Z10\nG01 Z0\nM30'}, 'pick.nc')
    hits = TrajectoryIndex(program.segments).hits((4, 20), 0.1)
    assert [(program.segments[hit.segment].line, hit.point) for hit in hits] == [(3,(4,20)), (4,(4,20))]
    assert [hit.fraction for hit in hits] == pytest.approx([0.4, 0.6])
