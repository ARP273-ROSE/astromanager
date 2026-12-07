"""Calculation core: frame quality analysis, XISF writer, merge of duplicate targets.

The fast paths (vectorised background, on-demand interpolation, sparse peak
search, analytic Jacobians) are checked against plain reference computations.
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from modules import compression, quality_analysis as qa  # noqa: E402

fits = pytest.importorskip('astropy.io.fits')
pytest.importorskip('scipy')


def _frame(h=420, w=600, n=45, fwhm=3.2, seed=4):
    rng = np.random.default_rng(seed)
    img = rng.normal(800, 12, (h, w))
    yy, xx = np.mgrid[-12:13, -12:13]
    sigma = fwhm / 2.3548
    for _ in range(n):
        y, x = rng.integers(30, h - 30), rng.integers(30, w - 30)
        dx, dy = rng.uniform(-.5, .5, 2)
        img[y - 12:y + 13, x - 12:x + 13] += 10 ** rng.uniform(2.6, 4) * np.exp(
            -((xx - dx) ** 2 + (yy - dy) ** 2) / (2 * sigma * sigma))
    return np.clip(img, 0, 65535).astype(np.uint16)


def _reference_background(data, mesh, iters=3, k=3.0):
    """Sigma-clipped median / MAD of every cell, one cell at a time."""
    h, w = data.shape
    ny, nx = max(1, h // mesh), max(1, w // mesh)
    ch, cw = h // ny, w // nx
    bg, noise = np.zeros((ny, nx)), np.zeros((ny, nx))
    for iy in range(ny):
        for ix in range(nx):
            y0, x0 = iy * h // ny, ix * w // nx
            c = data[y0:y0 + ch, x0:x0 + cw].ravel()
            for _ in range(iters):
                if len(c) < 5:
                    break
                med = np.median(c)
                s = np.median(np.abs(c - med)) * 1.4826
                if s <= 0:
                    break
                m = (c >= med - k * s) & (c <= med + k * s)
                if m.sum() < 5:
                    break
                c = c[m]
            bg[iy, ix] = np.median(c)
            noise[iy, ix] = np.median(np.abs(c - bg[iy, ix])) * 1.4826
    return bg, noise


def test_background_grids_match_the_cell_by_cell_reference():
    data = _frame().astype(np.float32)
    data[100:120, 200:230] += 30000          # a saturated blob
    for mesh in (20, 21, 30):                # even and odd cell sizes, no subsampling
        bg, noise = qa._background_grids(data, mesh, 3, 3.0, 3.0)
        ref_bg, ref_noise = _reference_background(data, mesh)
        assert np.allclose(bg, ref_bg, atol=1e-3), mesh
        assert np.allclose(noise, ref_noise, atol=1e-3), mesh


def test_background_ignores_nan_and_survives_a_flat_frame():
    data = _frame().astype(np.float32)
    data[40:60, 40:60] = np.nan
    bg, noise = qa._background_grids(data, 20, 3, 3.0, 3.0)
    assert np.isfinite(bg).all() and np.isfinite(noise).all()
    bg, noise = qa._background_grids(np.full((64, 64), 7, np.float32), 16, 3, 3.0, 3.0)
    assert (bg == 7).all() and (noise == 0).all()


def test_interpolation_matches_scipy_zoom():
    from scipy.ndimage import zoom
    grid = np.random.default_rng(1).random((7, 9))
    for h, w in ((448, 576), (451, 601), (64, 64)):
        interp = qa._GridInterp(grid, h, w)
        ref = zoom(grid, (h / 7, w / 9), order=1)[:h, :w]
        assert np.abs(interp.full() - ref).max() < 1e-5
        assert np.abs(interp.band(10, 40) - ref[10:40]).max() < 1e-5
        ys, xs = np.array([0, 5, h - 1]), np.array([0, 17, w - 1])
        assert np.abs(interp.points(ys, xs) - ref[ys, xs]).max() < 1e-5
        assert abs(interp[h // 2, w // 3] - ref[h // 2, w // 3]) < 1e-5
    assert qa._GridInterp(np.array([[3.0]]), 5, 6).full().tolist() == [[3.0] * 6] * 5


def test_peaks_match_a_full_frame_maximum_filter():
    from scipy import ndimage
    data = _frame().astype(np.float32)
    bg_map, noise_map = qa.estimate_background(data, mesh_size=60)
    sub = data - bg_map
    peak = sub == ndimage.maximum_filter(sub, size=21)
    ok = (sub >= 5.0 * noise_map) & (noise_map > 0) & (data < np.nanmax(data) * 0.95)
    ok[:20], ok[-20:], ok[:, :20], ok[:, -20:] = False, False, False, False
    rows, cols = np.where(peak & ok)
    found = qa.detect_stars(data, bg_map, noise_map, max_stars=10_000)
    assert {(x, y) for x, y, _f, _p in found} == set(zip(cols.tolist(), rows.tolist()))
    assert len(found) >= 30
    x, y, flux, peak_value = found[0]
    cut = sub[y - 2:y + 3, x - 2:x + 3]
    assert flux == pytest.approx(float(cut[cut > 0].sum()), rel=1e-5)
    assert peak_value == pytest.approx(float(sub[y, x]), rel=1e-5)


@pytest.mark.parametrize('model, jac, p', [
    (qa._moffat_2d, qa._moffat_2d_jac, [900, 10.3, 9.6, 2.2, 3.1, 2.7, 0.4, 5.0]),
    (qa._gaussian_2d, qa._gaussian_2d_jac, [900, 10.3, 9.6, 1.8, 2.6, 0.4, 5.0]),
])
def test_analytic_jacobians(model, jac, p):
    yy, xx = np.mgrid[0:21, 0:21]
    xy = (xx.astype(float), yy.astype(float))
    analytic = jac(xy, *p)
    for i in range(len(p)):
        step = np.zeros(len(p))
        step[i] = 1e-6
        numeric = (model(xy, *(np.array(p) + step)) - model(xy, *(np.array(p) - step))) / 2e-6
        assert np.abs(numeric - analytic[:, i]).max() < 1e-4 * max(1.0, np.abs(numeric).max()), i


def test_analyze_frame_and_batch(tmp_path):
    paths = []
    for i in range(4):
        p = tmp_path / f'light_{i}.fits'
        header = fits.Header()
        header['XPIXSZ'], header['FOCALLEN'] = 3.76, 800.0
        fits.PrimaryHDU(_frame(seed=i), header).writeto(p)
        paths.append(str(p))
    r = qa.analyze_frame(paths[0])
    assert r.error is None and r.star_count >= 30
    assert r.fwhm_median == pytest.approx(3.2, rel=0.06)
    assert r.eccentricity_median < 0.2
    assert r.background_level == pytest.approx(800, abs=2)
    assert r.background_noise == pytest.approx(12, abs=1)
    batch = qa.analyze_batch(paths, max_workers=2)
    assert [b.filepath for b in batch] == paths
    assert all(b.error is None for b in batch)
    assert batch[0].fwhm_median == r.fwhm_median          # same result in a worker process
    assert qa.analyze_batch(paths, max_workers=2, should_stop=lambda: True) != batch


def test_workers_follow_free_memory(tmp_path, monkeypatch):
    psutil = pytest.importorskip('psutil')
    p = tmp_path / 'big.fits'
    p.write_bytes(b'0' * 1024)
    monkeypatch.setattr(qa.os.path, 'getsize', lambda _p: 120 * 1024 * 1024)

    class Mem:
        available = 3 * 1024 ** 3
    monkeypatch.setattr(psutil, 'virtual_memory', lambda: Mem)
    assert qa._cap_workers_to_memory([str(p)], 8) == 2      # 840 MB per frame, 2.4 GB usable
    Mem.available = 64 * 1024 ** 3
    assert qa._cap_workers_to_memory([str(p)], 8) == 8
    Mem.available = 100 * 1024 ** 2
    assert qa._cap_workers_to_memory([str(p)], 8) == 1


def test_xisf_writer_is_atomic_and_always_writes_the_comment(tmp_path):
    header = fits.Header()
    header['OBJECT'] = 'M 31'
    header['GAIN'] = (100, 'camera gain')
    p = tmp_path / 'light.xisf'
    image = _frame(64, 96, 3)
    info = compression.XISFWriter(str(p), codec='zlib', level=6, shuffle=True).write_image(image, header)
    assert info['verified'] and [f.name for f in tmp_path.iterdir()] == ['light.xisf']
    assert np.array_equal(compression.XISFReader(str(p)).read_image()[0], image)
    xml = p.read_bytes()[16:4096].decode('utf-8', 'replace')
    assert '<FITSKeyword name="OBJECT" value="\'M 31\'" comment="" />' in xml
    from modules.plate_solving import read_xisf_header_fast
    keywords = read_xisf_header_fast(str(p))
    assert keywords['GAIN'] == {'value': '100', 'comment': 'camera gain'}


def test_header_without_comment_attribute_is_still_read(tmp_path):
    """Files written before 1.5.5 carry no comment attribute when it is empty."""
    xml = (b'<?xml version="1.0"?><xisf><Image><FITSKeyword name="CRVAL1" value="10.5" />'
           b'<FITSKeyword name="CRVAL2" value="41.2" comment="dec" /></Image></xisf>')
    p = tmp_path / 'old.xisf'
    p.write_bytes(b'XISF0100' + len(xml).to_bytes(4, 'little') + b'\0\0\0\0' + xml)
    from modules.plate_solving import read_xisf_header_fast
    assert read_xisf_header_fast(str(p)) == {'CRVAL1': {'value': '10.5', 'comment': ''},
                                             'CRVAL2': {'value': '41.2', 'comment': 'dec'}}


def test_merging_targets_with_the_same_night_does_not_break_the_unique_index():
    from modules.observation_history import ObservationHistory
    conn = sqlite3.connect(':memory:')
    conn.row_factory = sqlite3.Row
    c = conn.cursor()
    c.execute("""CREATE TABLE observations (id INTEGER PRIMARY KEY, target_id INTEGER,
                 observation_date DATE, filter TEXT, exposure_time REAL, frame_count INTEGER,
                 setup TEXT, telescope TEXT, camera TEXT, hfr REAL, fwhm REAL, temperature REAL,
                 weather_data TEXT, file_paths TEXT, notes TEXT)""")
    c.execute("""CREATE UNIQUE INDEX idx_obs_dedup ON observations(target_id, observation_date,
                 COALESCE(filter, ''), COALESCE(telescope, ''), COALESCE(camera, ''))""")
    rows = [(1, '2026-01-10', 'L', 300, 10, 'RC10', 'ASI'),      # kept target
            (1, '2026-01-11', 'L', 300, 5, 'RC10', 'ASI'),
            (2, '2026-01-10', 'L', 300, 24, 'RC10', 'ASI'),      # same night, richer
            (2, '2026-01-11', 'L', 300, 2, 'RC10', 'ASI'),       # same night, poorer
            (2, '2026-01-12', None, 300, 7, 'RC10', 'ASI')]      # only on the duplicate
    c.executemany("""INSERT INTO observations (target_id, observation_date, filter, exposure_time,
                     frame_count, telescope, camera) VALUES (?,?,?,?,?,?,?)""", rows)
    ObservationHistory._reassign_observations(c, 1, 2)
    got = c.execute("SELECT target_id, observation_date, frame_count FROM observations "
                    "ORDER BY observation_date").fetchall()
    assert [tuple(r) for r in got] == [(1, '2026-01-10', 24), (1, '2026-01-11', 5),
                                       (1, '2026-01-12', 7)]


def test_latex_escaping_is_single_pass():
    pytest.importorskip('PyQt6')
    import fits_analyser_gui
    assert fits_analyser_gui.escape_latex('a\\b') == 'a\\textbackslash{}b'
    assert fits_analyser_gui.escape_latex('x_{1}^2 50%') == 'x\\_\\{1\\}\\textasciicircum{}2 50\\%'
