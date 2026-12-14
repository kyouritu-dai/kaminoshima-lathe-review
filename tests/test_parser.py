import pytest

from core import ERROR_BOUND, parse


HEADER = 'G21 G18 G40\nG00 X30 Z0\nG01 Z3\n'
INSERT = '(INSERT_R=0.4 INSERT_Z=2 INSERT_RADIAL=-3 INSERT_WIDTH_AXIS=X)'


def main(body):
    return parse({'synthetic.nc': HEADER + body}, 'synthetic.nc')


@pytest.mark.parametrize('invalid', [
    'M3.9', 'M-0.2', 'M.5', 'M30.1', 'M02.5', 'M99.1',
    'M98.5 P200', 'M03 M30.1', 'M30 M3.1', 'M3.0000000000000000000001',
    'M30.0000000000000000000001', 'Ｍ３．９', 'N50 M3.9 G01 Z30',
])
def test_fractional_m_never_executes_or_terminates_as_integer(invalid):
    program = main(invalid + '\nG40 G00 X30 Z50\nG01 Z70\nM30\n')
    assert [segment.line for segment in program.segments] == [3]
    stop, = [record for record in program.records if record.kind == '実行展開停止']
    assert (stop.severity, stop.source, stop.line, stop.text) == ('要確認', 'synthetic.nc', 4, invalid)
    assert '非整数' in stop.message


@pytest.mark.parametrize('code', ['M3', 'M03.000', 'M+3.0', 'M.0', 'M5 (M30.3)', 'M8 ; M98.2 P123'])
def test_exact_integer_and_comment_do_not_stop_motion(code):
    program = main(code + '\nG01 Z10\nM30.000\nG01 Z20\n')
    assert [segment.line for segment in program.segments] == [3, 5]
    assert not any(record.kind == '実行展開停止' for record in program.records)


@pytest.mark.parametrize('end', ['M02', 'M30', 'M30.0', 'M05 M30'])
def test_exact_integer_end_hides_post_end_geometry(end):
    assert [segment.line for segment in main(end + '\nG01 Z12\n').segments] == [3]


@pytest.mark.parametrize('end', ['M30 X0', 'M30.0ABC', 'M30 M999', 'M02 M99', 'M99999'])
def test_bad_terminal_block_is_reported(end):
    result = main(end + '\nG01 Z75\n')
    assert len(result.segments) == 1
    assert (result.records[-1].kind, result.records[-1].line) == ('実行展開停止', 4)


def test_m98_and_return_preserve_source_and_repeat_count():
    files = {
        'main.nc': HEADER + 'M98.0 P00200 L2\nG01 Z20\nM30\n',
        'sub.nc': 'O200\nG01 W2\nM99.0\nG01 Z99\n',
    }
    result = parse(files, 'main.nc')
    assert [(s.source, s.line, s.end[0]) for s in result.segments] == [
        ('main.nc', 3, 3), ('sub.nc', 2, 5), ('sub.nc', 2, 7), ('main.nc', 5, 20),
    ]
    assert [s.trace for s in result.segments[1:3]] == ['main.nc L4 #1', 'main.nc L4 #2']


@pytest.mark.parametrize('invalid', ['M99.00000000000000001', 'M98.1 P210', 'M03.1 M99'])
def test_invalid_m_inside_sub_stops_parent_and_preserves_actual_line(invalid):
    files = {
        'main.nc': HEADER + 'M98 P200 L2\nG01 Z20\nM30\n',
        'sub.nc': f'O200\nG01 W2\n{invalid}\nG01 Z99\nM99\n',
    }
    result = parse(files, 'main.nc')
    assert [s.source for s in result.segments] == ['main.nc', 'sub.nc']
    stop = result.records[-1]
    assert (stop.source, stop.line, stop.text, stop.previous) == ('sub.nc', 3, invalid, 'main.nc L4 #1')


@pytest.mark.parametrize('sub', [None, 'O200\nM98 P200\nM99', 'O200\nM99\nO200\nM99'])
def test_subprogram_missing_cyclic_or_ambiguous(sub):
    files = {'main.nc': HEADER + 'M98 P200\nG01 Z20\nM30\n'}
    if sub is not None:
        files['sub.nc'] = sub
    result = parse(files, 'main.nc')
    assert len(result.segments) == 1
    assert result.records[-1].kind == '実行展開停止'


@pytest.mark.parametrize('unknown', ['G71 U1', 'G41', 'G20', 'G65 P800', 'M41', 'M42', '#1=0', 'G01 X28 X29'])
def test_unknown_commands_break_continuity_until_new_anchor(unknown):
    result = main(unknown + '\nG01 Z20\nG40 G00 X20 Z40\nG01 Z45\nM30\n')
    assert [s.line for s in result.segments] == [3, 7]
    assert result.segments[-1].start == (40, 10)
    assert {4, 5} <= {record.line for record in result.records if record.severity == '要確認'}


@pytest.mark.parametrize(('diameter', 'expected'), [(True, 17), (False, 34)])
def test_x_and_u_allow_either_diameter_or_radius(diameter, expected):
    text = 'G21 G18\nG00 X30 Z0\nG01 U4 W5\nM30\n'
    result = parse({'synthetic.nc': text}, 'synthetic.nc', diameter=diameter)
    assert result.segments[0].end == (5, expected)


def test_unit_recovery_and_no_motion_review():
    files = {'unit.nc': 'G00 X30 Z0\nG01 Z5\nM30\n'}
    assert not parse(files, 'unit.nc').segments
    assert len(parse(files, 'unit.nc', initial_mm=True).segments) == 1
    empty = parse({'empty.nc': '(EMPTY)\nM30'}, 'empty.nc')
    assert empty.records[0].kind == '移動区間なし'


@pytest.mark.parametrize(('arc', 'center'), [
    ('G03 Z10 X40 I0 K5', (5, 20)),
    ('G02 Z10 X40 R5', (5, 20)),
    ('G03 Z0 X40 I0 K5', (5, 20)),
])
def test_arc_centres_and_chord_error(arc, center):
    result = parse({'arc.nc': f'G21 G18\nG00 X40 Z0\n{arc}\nM30'}, 'arc.nc')
    segment, = result.segments
    assert segment.center == pytest.approx(center)
    assert segment.points[0] == segment.start and segment.points[-1] == segment.end
    assert len(segment.points) > 3 and 0 < segment.error <= ERROR_BOUND


def test_declaration_follows_tool_and_missing_dimensions_do_not_inherit():
    text = (
        f'G21 G18\n{INSERT}\nT0101\nG00 X40 Z0\nG01 Z4\n'
        'T0202 (INSERT_R=0.4)\nG01 Z8\nT0101\nG01 Z12\nM30\n'
    )
    result = parse({'insert.nc': text}, 'insert.nc')
    first, second, third = [segment.tool for segment in result.segments]
    assert first.valid() and third == first and not second.valid()
    assert first.evidence == {'INSERT': 'insert.nc L2'}
    assert second.evidence == {'INSERT': 'insert.nc L6'}


@pytest.mark.parametrize('declaration', [
    '(INSERT_R=0.4 INSERT_Z=2 INSERT_RADIAL=3 INSERT_WIDTH_AXIS=Y)',
    '(INSERT_R=0.4 INSERT_Z=2 INSERT_RADIAL=3 INSERT_WIDTH_AXIS=X INSERT_R=1)',
    '(INSERT_R=0.4 INSERT_Z=2 INSERT_RADIAL=0.5 INSERT_WIDTH_AXIS=X)',
    '(INSERT_R=0.4 INSERT_Z=0 INSERT_RADIAL=3 INSERT_WIDTH_AXIS=X)',
    '(INSERT_R=abc INSERT_Z=2 INSERT_RADIAL=3 INSERT_WIDTH_AXIS=X)',
])
def test_invalid_insert_does_not_create_tool_envelope(declaration):
    result = main(f'T0101 {declaration}\nG01 Z4\nM30')
    assert not result.segments[-1].tool.valid()
    assert any(record.kind == 'チップ情報不足' for record in result.records)
