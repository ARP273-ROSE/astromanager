# Changelog

## 1.5.6 — 2026-12-28

- Updates blocked on some Windows PCs: an old expired certificate in the Windows store made the check fail, and the application reported it was “up to date”. Expired certificates are now set aside, backup roots ship with the application (verification always stays on), and a failure says “Could not check”, with a button to the download page. If your old version offers nothing, install this one once by hand.
- More accurate incident reports: a real crash is no longer left out, the computer going to sleep is no longer taken for a freeze, and reports left waiting are sent instead of being erased.
- **Anonymous incident reports**: the name of the computer is never sent any more, a random installation
  identifier replaces it; reports still waiting are cleaned the same way before they leave.
- **Tools → Clear Header Cache**: empties the cache of headers kept by the analysis.
- The count of analysed files is the number of light frames on one core as on several (it counted
  every file, calibration included, when a single worker was used).
- The LaTeX report is compiled without changing the working directory of the application.
- Manuals (FR/EN) and their screenshots follow the four groups of tabs and the single console.
- **Command line: the LaTeX/PDF report is complete again.** `--folder` runs stopped the LaTeX report on an
  undefined setting and fell back to the short PDF.
- Clean-up: the old stand-alone window and interactive prompts of the analysis engine, which nothing
  could reach any more, are removed (3,800 lines, including a code path that installed packages with
  `pip`), together with about 160 unused imports across the application.
- **First launch: the window no longer freezes** while matplotlib lists the fonts of the system (14 s
  seen on macOS). The tabs with charts are built once the list is ready and say so meanwhile.

## 1.5.5 — 2026-12-07

### Interface
- **Tabs in four groups** (Files, Images, Targets, Tracking) instead of a single row of 18 that did not
  fit on screen. The window opens on the tab used last.
- **One console**: the Analysis tab no longer has its own, its output goes to the console of the
  window (bounded, so a long analysis does not fill the memory). The summary keeps its place in the tab.
- **Faster start-up**: only the visible tab is built before the window appears, the others right after.
  A tab that fails to load shows its error instead of preventing the application from starting.

### Performance
- **Analysis of a large library about 5 times faster** (50,000 files: 90 s down to 18 s, same results),
  and **about 10 times on the following runs** (8 s). Each file is now read once instead of three times,
  and its header is kept in a cache (`header_cache.sqlite` in the user data folder, safe to delete):
  a new analysis only reads the files that changed. On hard disks, where each read is a head movement,
  the gain is larger still. Signatures are computed by worker processes, a duplicate check that grew
  with the square of the number of files is gone, and the progress bar no longer costs one signal per file.
- **Frame quality analysis about 3 to 4 times faster, with a quarter of the memory** (62 Mpx frame:
  3.2 GB down to 0.8 GB per worker, same stars and same FWHM/HFR): vectorised background, background
  maps interpolated on demand, local maxima searched among the significant pixels only, analytic
  Jacobians for the Moffat and Gaussian fits.
- The number of parallel workers follows the free memory, and the header scans of the Flat Manager,
  WBPP export and file organizer follow the configured worker count (lowered on hard disks and network
  shares).
- Compression: the freshly written XISF is no longer read a third time.

### Fixed
- **History**: merging duplicate targets failed at every start-up when both targets held the same night
  (unique index), so duplicates were never merged.
- **XISF writer**: the mandatory `comment` attribute is always written; keywords without it are read by
  the plate-solving code (they used to be ignored, and WCS keywords could be duplicated).
- **Sensor table**: the analysis used an old copy of 170 sensors (8 of them listed twice with
  different values) instead of the 1,600 of the database. ZWO cameras were listed with a gain of 0.1,
  which is not a setting that exists: they are now at gain 100 (the usual high conversion gain setting),
  and the ADU → electron conversion uses `EGAIN` from the header, or the real e-/ADU computed from the
  full well and the gain setting, instead of multiplying by the gain setting. ASI2600MC: 6248 × 4176.
- LaTeX report: a backslash in a header value no longer prints stray braces.
- Background estimation ignores NaN pixels instead of propagating them.

### Security
- XISF files are written under a temporary name and renamed once verified.
- The LaTeX report is compiled with `-no-shell-escape`.
- The self-contained package never runs `pip` at start-up; from sources, `xisf` is installed with the
  same bounds as `requirements.txt` (the old bound fetched a version that cannot read PixInsight 1.9.6 files).

## 1.5.4 — 2026-11-24

- Sécurité : Python embarqué 3.14.10 (la 3.12.10 ne recevait plus de correctifs de sécurité sous Windows) ; l'interpréteur téléchargé à la construction est vérifié par son empreinte SHA-256. Rapports d'incident : plus de faux avertissement « vigie sans battement » au démarrage.
- Security: bundled Python 3.14.10 (3.12.10 no longer received security fixes on Windows); the interpreter downloaded at build time is checked against its SHA-256. Incident reports: no more false “watchdog without heartbeat” warning at start-up.

## 1.5.3 — 2026-11-18

### Security
- **Signed updates**: each release publishes a manifest (version number and SHA-256 of every
  archive) signed with an Ed25519 key that is not on GitHub; the application installs an update
  only if its archive is listed in it. A stolen GitHub access can no longer push code to installed
  copies.
- **Common kit brought to its current level**: SHA256SUMS and archive checks before extraction,
  address checked after redirects, Linux distribution certificates, up-to-date problem reports.

## 1.5.2 — 2026-11-10

### Fixed
- **XISF files from PixInsight 1.9.6**: compressed XISF files written under revision 2 of the specification
  (October 2026) are read: block split into 4 MiB subblocks, subblocks that do not compress stored as is. They
  used to fail ("Zlib decompressed data exceeds…", zstd/lz4 errors).
- The built-in XISF reader no longer misses an `<Image>` element that has no child element.
- `xisf>=1.0.1` (first release of the library that reads subblocks).

## 1.5.1 — 2026-10-14

### Removed
- The small "☕" button of the status bar and the "☕" link of *About*: they led to a personal
  page. Nothing else changes.

## 1.5.0 — 2026-10-14

### Added
- **Fixed look**: Fusion style, complete cosmic palette (disabled states included) and
  embedded Source Sans 3 font (`assets/polices`, OFL) — the interface no longer depends on
  the system's light/dark theme or fonts (`gui/theme.py`, shared `interface_kit.py`).
- **Full file browser** on Linux for every Open / Save / Choose-folder dialog: Qt's complete
  dialog with the usual places in the sidebar, instead of the reduced desktop-portal one;
  Windows and macOS keep their own (complete) dialogs.
- **PDF manual** in French and English, house format, real screenshots, opened by
  *Help > User manual (PDF)* (Shift+F1); sources in `docs/src/`, screenshots by
  `docs/captures.py`, build by `docs/src/compiler.py`. It replaces `USER_MANUAL_*.pdf`, whose
  installation, update and bug-report chapters described the former mechanisms.
- **Icon**: one vector source, `assets/icon.svg`, rendered by `assets/make_logo.py` to PNG
  16–1024, `.ico` (Windows) and `.icns` (macOS); also on the manual's cover and in *About*.
- Tests: real start-up of the program, fixed style, manuals present.

## 1.4.0 — 2026-10-14

### Added
- **macOS and Linux packages**, built by the same single workflow as the Windows installer
  (`release.yml`, triggered by a `vX.Y.Z` tag): `.dmg` for Apple Silicon and Intel, `.tar.gz`
  for Linux x86_64 and ARM64 with `installer.sh` (user install, menu entry, no sudo), plus the
  permanent link `releases/latest/download/AstroManager-Setup.exe`.
- **Automatic update on all three systems** through the shared kit (`updater.py`): it downloads
  the application archive `astromanager-app-X.Y.Z.zip`, refuses any address outside GitHub,
  restores executable bits, and shows the release notes in the interface language.
- Problem reports (`reporting.py`): consent asked at first launch, *Help > Report a problem…*
  and *Help > Send problem reports automatically*; crashes, native crashes and interface
  freezes are reported (freeze watchdog). Reports stay outside the installation folder.
- `--check`: checks that the application and its dependencies load, then exits (used by the
  package build on every system).
- Tests: no hard-coded interface text (`tests/test_i18n_textes.py`), interface under Xvfb
  (`tests/test_gui.py`), both run by CI.
- Observatory instruments of the Observatoire de Haute-Provence used by the DU ECU of the Observatoire de
  Paris, recognised automatically from FITS and XISF headers (`database/observatories.py`):
  - T120 (1 200 mm Newtonian, measured focal length 7 232 mm, f/6) with the Andor iKon-L 936
    (13.5 µm; 2×2 binning → 0.770″/px, 1×1 → 0.385″/px) and the Andor Marana 4.2B-11 sCMOS
    (11 µm; 2×2 binning → 0.627″/px);
  - IRIS (500 mm, ~4 072 mm, f/8.1) with FLI ProLine 2048 (13.5 µm, 0.684″/px) and ProLine 4096
    (9 µm, 0.456″/px).
  Keywords used: `TELESCOP` ('OHP T120', 'IRIS OHP', 'ACP->NTM' with `OBSERVAT` = 'IRiS'), `INSTRUME`
  ('Andor Tech', 'Andor sCMOS (SDK3)', FLI serial numbers or 'FLI'), `APTDIA`, `FOCALLEN`, `XPIXSZ`,
  `XBINNING`, `NAXIS1`. Tests on real, anonymised headers (`tests/test_observatoires_ohp.py`).

### Changed
- The Windows installer now deletes the previous version before copying the new one, and
  detects a running AstroManager (named mutex `AstroManagerEnCours`).
- Releases are published only by `release.yml` on a version tag; the automatic patch bump on
  every push to `main` (`auto-release.yml`) is gone, as is the source-zipball updater with its
  `SHA256SUMS` asset.
- On Windows, a French system (locale `French_France`) now starts the interface in French.
- The remaining hard-coded texts (PixInsight import, disk space, target tracking, status bar,
  calendar) are translated.
- Removal of personal mentions; installer publisher, header of `reporting.py` and author line now read
  ARP273-ROSE. Privacy guard `tests/test_confidentialite.py` (files, PDF text, PNG, binaries), run by CI.
- The Andor iKon-L 936 entry now uses datasheet values (read noise 2.9 e-, QE 0.9).

### Removed
- PyInstaller build (`astromanager.spec`, `build.bat`, `build.sh`), the former in-app update
  dialog and the former bug reporter (its endpoint did not exist; it wrote into the program
  folder).
