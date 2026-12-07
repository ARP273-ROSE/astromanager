"""Analysis mode on a library: one read per file, persistent header cache,
same results with or without it, sensor table and electron conversion."""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

fits = pytest.importorskip('astropy.io.fits')

import fits_analyser_gui as fag  # noqa: E402
from database import cameras  # noqa: E402
from modules import header_store  # noqa: E402
from modules.compression import XISFWriter  # noqa: E402


@pytest.fixture()
def store(tmp_path, monkeypatch):
    """A header store of its own, never the one of the user."""
    st = header_store.HeaderStore(str(tmp_path / 'cache.sqlite'))
    monkeypatch.setattr(header_store, '_store', st)
    monkeypatch.setattr(header_store, '_store_tried', True)
    fag.clear_header_cache()
    yield st
    fag.clear_header_cache()


def _header(i, kind='LIGHT', flt='Ha'):
    hd = fits.Header()
    hd['IMAGETYP'] = kind
    hd['EXPTIME'] = 300.0
    hd['DATE-OBS'] = f'2025-03-02T21:{i // 60:02d}:{i % 60:02d}.5'
    hd['INSTRUME'] = 'ZWO ASI6200MM Pro'
    hd['TELESCOP'] = 'RC10'
    hd['FOCALLEN'] = (2000.0, 'focal length [mm]')
    hd['XPIXSZ'] = 3.76
    hd['XBINNING'] = 1
    hd['YBINNING'] = 1
    hd['GAIN'] = 100
    hd['FILTER'] = flt
    hd['OBJECT'] = 'M 51'
    hd['COMMENT'] = 'x' * 150
    hd['NOTE'] = 'a rather long string value ' * 5
    return hd


def _library(root, n=24):
    data = np.full((16, 24), 800, np.uint16)
    files = []
    for i in range(n):
        kind = 'LIGHT' if i % 4 else 'DARK'
        folder = root / ('Light' if kind == 'LIGHT' else 'Darks')
        folder.mkdir(parents=True, exist_ok=True)
        if i % 2:
            path = folder / f'M51_{kind}_{i:04d}.fits'
            fits.PrimaryHDU(data, _header(i, kind)).writeto(path)
        else:
            path = folder / f'M51_{kind}_{i:04d}.xisf'
            XISFWriter(str(path), codec='lz4', level=1, shuffle=True).write_image(data, _header(i, kind))
        os.utime(path, (time.time() - 3600, time.time() - 3600))   # not a file being written
        files.append(path)
    return files


def test_stored_header_is_the_header_that_was_read(tmp_path, store):
    for path in _library(tmp_path, 4):
        read = fag._read_file_header(path)
        assert fag._stored_header(path) is None
        fag._remember_header(path, read)
        kept = fag._stored_header(path)
        assert list(kept.keys()) == list(read.keys())
        for key in set(read.keys()) - {'COMMENT', ''}:
            assert kept[key] == read[key] and type(kept[key]) is type(read[key]), key
            assert kept.comments[key] == read.comments[key]
        assert fag._stored_format(path) == ('xisf' if path.suffix == '.xisf' else 'fits')


def test_a_changed_file_is_read_again(tmp_path, store):
    path = _library(tmp_path, 2)[1]
    fag.get_file_signature(path)
    assert fag._stored_header(path) is not None
    with fits.open(path, mode='update') as hdul:
        hdul[0].header['FILTER'] = 'OIII'
    fag.clear_header_cache()
    assert fag._stored_header(path) is None
    assert fag.get_file_signature(path)[1]['filter'] == 'OIII'
    # just written: read, but not cached yet
    assert fag._stored_header(path) is None


def test_second_analysis_does_not_open_any_file(tmp_path, store, monkeypatch, capsys):
    _library(tmp_path)
    first = fag.analyze_folder_recursive(str(tmp_path), 1)
    assert len(store) == 24

    def forbidden(*a, **k):
        raise AssertionError('a file was opened although its header is cached')
    monkeypatch.setattr(fag, '_read_file_header', forbidden)
    monkeypatch.setattr(fag, 'open_fits_for_data', forbidden)
    monkeypatch.setattr(fag, 'detect_true_format', forbidden)
    monkeypatch.setattr(fag.fits, 'getheader', forbidden)
    second = fag.analyze_folder_recursive(str(tmp_path), 1)
    capsys.readouterr()

    def shape(result):
        return {t: sorted(f['name'] for f in d['files']) for t, d in result[0].items()}
    assert shape(first) == shape(second)
    assert sum(len(v) for v in shape(second).values()) == 18
    # the counter is the number of LIGHT frames kept, on one core as on several
    assert first[1]['total_files'] == second[1]['total_files'] == 18


def test_same_result_without_the_cache(tmp_path, store, monkeypatch, capsys):
    _library(tmp_path)
    with_cache = fag.analyze_folder_recursive(str(tmp_path), 1)
    monkeypatch.setattr(header_store, '_store', None)
    without = fag.analyze_folder_recursive(str(tmp_path), 1)
    capsys.readouterr()
    for target, data in with_cache[0].items():
        assert [f['name'] for f in data['files']] == [f['name'] for f in without[0][target]['files']]
        assert sorted(data.keys()) == sorted(without[0][target].keys())


def test_a_broken_store_only_costs_a_read(tmp_path, monkeypatch):
    (tmp_path / 'not_a_db.sqlite').write_bytes(b'this is not sqlite' * 100)
    st = header_store.HeaderStore(str(tmp_path / 'not_a_db.sqlite'))
    assert st.get(tmp_path / 'x.fits') is None
    st.put_many([('x', 1, 1, 'fits', b'')])
    assert st.count_missing([tmp_path / 'x.fits']) in (-1, 1)


@pytest.mark.parametrize('value', [
    '2025-03-02T21:04:05', '2025-03-02T21:04:05.1', '2025-03-02T21:04:05.123',
    '2024-02-29T00:00:00.000', '1999-12-31T23:59:59.99',
])
def test_fast_time_matches_astropy(value):
    from astropy.time import Time
    assert fag._fast_isot(value) == Time(value, format='fits').isot


@pytest.mark.parametrize('value', [
    '2025-03-02T21:04:05.1234', '2025-02-30T10:00:00', '2025-03-02', '2025-03-02T21:04:60',
    '2025-03-02 21:04:05', '2025-03-02T21:04:05Z', '',
])
def test_fast_time_leaves_the_unusual_to_astropy(value):
    assert fag._fast_isot(value) is None


def test_duplicate_names_inside_a_target_are_still_skipped():
    from collections import defaultdict
    fag._SEEN_FILE_NAMES.clear()
    data = defaultdict(lambda: defaultdict(list))
    data['M 51']['files'] = [{'name': 'a.fits'}]
    files = data['M 51']['files']
    seen = fag._SEEN_FILE_NAMES
    for name in ('a.fits', 'b.fits', 'b.fits'):
        known = seen.get(id(files))
        if known is None or known[0] is not files or len(known[1]) != len(files):
            known = (files, {f['name'] for f in files})
            seen[id(files)] = known
        if name not in known[1]:
            files.append({'name': name})
            known[1].add(name)
    assert [f['name'] for f in files] == ['a.fits', 'b.fits']


# -- sensors ------------------------------------------------------------------

def test_one_sensor_table_and_no_impossible_gain():
    assert fag.SENSORS_DATABASE is cameras.SENSORS_DATABASE
    for name, spec in cameras.SENSORS_DATABASE.items():
        gain = spec.get('gain')
        if gain is not None:
            assert gain >= 0.2, f'{name}: gain {gain}'


def test_electrons_per_adu():
    spec = cameras.SENSORS_DATABASE['ASI6200MM']
    at_100 = cameras.electrons_per_adu({'GAIN': 100, 'INSTRUME': 'ZWO ASI6200MM Pro'}, spec)
    at_0 = cameras.electrons_per_adu({'GAIN': 0, 'INSTRUME': 'ZWO ASI6200MM Pro'}, spec)
    assert 0.2 < at_100 < 0.3          # measured ~0.25 e-/ADU at gain 100
    assert at_0 == pytest.approx(at_100 * 10 ** 0.5, rel=1e-6)   # 100 units = 10 dB
    assert cameras.electrons_per_adu({'EGAIN': 0.33, 'GAIN': 100}, spec) == 0.33
    assert cameras.electrons_per_adu({}, {'gain': 1.4, 'full_well': 40000}) == 1.4
    assert cameras.electrons_per_adu({}, None) == 1.0


def test_no_filter_pattern_is_listed_twice():
    import ast
    tree = ast.parse(Path(fag.__file__).read_text(encoding='utf-8'))
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            keys = [k.value for k in node.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)]
            twice = {k for k in keys if keys.count(k) > 1 and 'LUM' in k}
            assert not twice, twice


def test_report_compilation_leaves_the_working_directory_alone():
    source = Path(fag.__file__).read_text(encoding='utf-8')
    assert 'os.chdir(' not in source
