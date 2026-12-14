import json
import os
from time import monotonic, sleep

import pytest


@pytest.mark.skipif(os.getenv('LATHE_CANDIDATE_TEST_GUI') != '1', reason='Needs a Tk display')
def test_gui_normal_sample_confirmation_and_export(tmp_path, monkeypatch):
    import tkinter as tk

    from app import App, filedialog

    root = tk.Tk()
    app = App(root, settings_path=tmp_path/'isolated-settings.json')
    root.geometry('1220x830')
    root.update()

    def wait_for_result():
        deadline = monotonic() + 10
        while app.busy and monotonic() < deadline:
            root.update()
            sleep(0.02)
        assert not app.busy and not app.dirty and app.program is not None, app.status.get()

    try:
        assert root.title() == 'Kaminoshima Lathe Review — 2軸旋削 NC・DXF照合'
        app.sample()
        wait_for_result()
        assert not app.confirmed.get() and not any(record.severity == 'エラー' for record in app.records)
        app.confirmed.set(True)
        assert app.dirty
        app.check.invoke()
        wait_for_result()
        assert any(record.kind == '削り込み過ぎ（チップ包絡）' and record.line == 8 for record in app.records)
        rows = app.tables['指摘行']
        entry = next(i for i in rows.get_children() if app.row_records['指摘行',i].kind == '削り込み過ぎ（チップ包絡）')
        rows.selection_set(entry)
        app.select_record('指摘行')
        assert app.program.segments[app.current].line == 8
        destination = tmp_path/'report.json'
        monkeypatch.setattr(filedialog, 'asksaveasfilename', lambda **kwargs: str(destination))
        app.export()
        result = json.loads(destination.read_text(encoding='utf-8'))
        assert result['manifest']['settings']['intrusion_allowance_mm'] == 0
        assert result['manifest']['settings']['slope_excluded_angle_range_degrees'] == [None,None]
        assert not (tmp_path/'isolated-settings.json').exists()
    finally:
        app.close()


@pytest.mark.parametrize('text', ['=SYNTHETIC', '+SYNTHETIC', '-SYNTHETIC', ' @SYNTHETIC', '\tSYNTHETIC'])
def test_csv_formula_like_fields_are_literal(text):
    from app import csv_cell

    assert csv_cell(text) == "'" + text
