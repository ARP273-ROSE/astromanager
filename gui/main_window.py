#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
================================================================================
ASTROMANAGER - MAIN WINDOW
================================================================================
Main application window with tabbed interface, menu bar, status bar,
console output, and progress tracking.
================================================================================
"""

import html
import sys
import os
import logging
import threading
from datetime import datetime

from PyQt6.QtWidgets import QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QTabWidget, QTextEdit, QProgressBar, QLabel, QSplitter, QMessageBox, QDialog, QDialogButtonBox, QApplication, QPushButton, QGroupBox, QFormLayout, QSpinBox, QDoubleSpinBox, QLineEdit, QCheckBox, QComboBox, QScrollArea
from PyQt6.QtCore import Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QFont, QTextCursor, QAction, QIcon, QDesktopServices

from core.config import get_config
from core.signals import signals
from gui.theme import apply_fixed_style, create_cosmic_cursor, COLORS

logger = logging.getLogger(__name__)

from core import __version__


# Onglets qui chargent matplotlib dès leur construction (vérifié par tests/test_gels.py).
_MATPLOTLIB_TABS = frozenset((
    'image_viewer_tab', 'cross_section_tab', 'analytics_tab',
    'sky_chart_tab', 'calendar_tab', 'mount_tab'))

_fonts_ready = threading.Event()
_fonts_thread = None


def _warm_up_matplotlib():
    """Prépare, hors du fil graphique, la liste des polices de matplotlib.

    Au premier lancement matplotlib interroge le système (14 s relevées sur macOS,
    system_profiler). Tant que ce n'est pas fini, importer matplotlib dans le
    fil graphique l'arrêterait sur le verrou d'import : les onglets à
    graphiques attendent `_fonts_ready` avant d'être construits.
    """
    global _fonts_thread
    if _fonts_thread is not None:
        return

    def _load():
        try:
            import matplotlib.font_manager  # noqa: F401  (construit ou relit le cache des polices)
        except Exception:
            logger.debug("Préparation de matplotlib impossible", exc_info=True)
        finally:
            _fonts_ready.set()
    _fonts_thread = threading.Thread(target=_load, name='matplotlib-polices', daemon=True)
    _fonts_thread.start()


class _LazyTab(QWidget):
    """Placeholder of a tab: the real widget is created by build()."""

    def __init__(self, attr, module, cls):
        super().__init__()
        self.attr = attr
        self._module = module
        self._cls = cls
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._waiting = None

    def show_waiting(self, text):
        """Say why the tab is still empty."""
        if self._waiting is None:
            self._waiting = QLabel(text)
            self._waiting.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._layout.addWidget(self._waiting)

    def build(self):
        import importlib
        if self._waiting is not None:
            self._layout.removeWidget(self._waiting)
            self._waiting.deleteLater()
            self._waiting = None
        try:
            widget = getattr(importlib.import_module('gui.tabs.' + self._module), self._cls)()
        except Exception as e:
            # Un onglet en panne ne doit pas empêcher l'application de démarrer.
            logger.exception(f"Tab {self.attr} could not be built")
            label = QLabel(f"⚠ {self._cls}: {e}")
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setWordWrap(True)
            self._layout.addWidget(label)
            return None
        self._layout.addWidget(widget)
        return widget


class AstroManagerWindow(QMainWindow):
    """Main application window"""

    # Résultat de la recherche de mise à jour, émis depuis un fil de fond
    _update_result_signal = pyqtSignal(object, bool)

    def __init__(self):
        super().__init__()
        self.config = get_config()
        self.lang = self.config.get('application.language', 'auto')
        if self.lang == 'auto':
            self.lang = self._detect_language()

        self.setWindowTitle(f"AstroManager v{__version__}")
        self.setMinimumSize(900, 600)
        self.resize(1400, 900)

        # Set window icon (also appears in title bar)
        if getattr(sys, 'frozen', False):
            _base = sys._MEIPASS
        else:
            _base = os.path.dirname(os.path.dirname(__file__))
        icon_path = os.path.join(_base, 'assets', 'icon.ico')
        if os.path.isfile(icon_path):
            self.setWindowIcon(QIcon(icon_path))

        self._init_ui()
        self._init_menu()
        self._init_status_bar()
        self._connect_signals()

        # Apply custom cosmic cursor to window
        try:
            cursor = create_cosmic_cursor()
            self.setCursor(cursor)
        except Exception:
            pass

        logger.info(f"AstroManager v{__version__} window initialized")

    def _tr(self, en, fr):
        return fr if self.lang == 'fr' else en

    def _detect_language(self):
        """Auto-detect system language"""
        from core.i18n import get_lang
        return get_lang()

    def _init_ui(self):
        """Initialize the main UI"""
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(4, 4, 4, 4)
        main_layout.setSpacing(4)

        # Main splitter: tabs on top, console on bottom
        self.splitter = QSplitter(Qt.Orientation.Vertical)

        # ── Tab Widget ──
        self.tab_widget = QTabWidget()
        self.tab_widget.setTabPosition(QTabWidget.TabPosition.North)
        self.tab_widget.currentChanged.connect(self._on_tab_changed)

        # Create tabs
        self._create_tabs()

        self.splitter.addWidget(self.tab_widget)

        # ── Console / Output ──
        console_widget = QWidget()
        console_layout = QVBoxLayout(console_widget)
        console_layout.setContentsMargins(0, 0, 0, 0)
        console_layout.setSpacing(2)

        # Console header
        console_header = QHBoxLayout()
        console_label = QLabel(self._tr("Console Output", "Sortie Console"))
        console_label.setStyleSheet(f"color: {COLORS['accent_cyan']}; font-weight: bold; font-size: 10pt;")
        console_header.addWidget(console_label)
        console_header.addStretch()

        clear_btn = QPushButton(self._tr("Clear", "Effacer"))
        clear_btn.setToolTip(self._tr(
            "Clear console output",
            "Effacer la sortie console"
        ))
        clear_btn.setFixedWidth(80)
        clear_btn.clicked.connect(lambda: self.console.clear())
        console_header.addWidget(clear_btn)
        console_layout.addLayout(console_header)

        self.console = QTextEdit()
        self.console.setReadOnly(True)
        console_font = QFont("Consolas", 9)
        console_font.setStyleHint(QFont.StyleHint.Monospace)
        self.console.setFont(console_font)
        self.console.setMaximumHeight(200)
        # Bounded: a 50 000-file analysis prints several lines per file.
        self.console.document().setMaximumBlockCount(
            max(2000, int(self.config.get('ui.console_max_lines', 1000) or 0)))
        console_layout.addWidget(self.console)

        self.splitter.addWidget(console_widget)

        # Set splitter proportions (tabs take most space)
        self.splitter.setStretchFactor(0, 4)
        self.splitter.setStretchFactor(1, 1)

        main_layout.addWidget(self.splitter)

        # ── Progress Bar ──
        progress_layout = QHBoxLayout()
        progress_layout.setSpacing(8)

        self.progress_bar = QProgressBar()
        self.progress_bar.setToolTip(self._tr(
            "Overall operation progress",
            "Progression globale de l'opération"
        ))
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFormat("%v / %m  (%p%)")
        progress_layout.addWidget(self.progress_bar)

        self.phase_label = QLabel("")
        self.phase_label.setStyleSheet(f"color: {COLORS['text_secondary']}; font-size: 9pt;")
        self.phase_label.setMinimumWidth(200)
        progress_layout.addWidget(self.phase_label)

        self.eta_label = QLabel("")
        self.eta_label.setStyleSheet(f"color: {COLORS['accent_yellow']}; font-size: 9pt;")
        self.eta_label.setFixedWidth(120)
        progress_layout.addWidget(self.eta_label)


        main_layout.addLayout(progress_layout)

    # Onglets rangés par groupes : (libellé EN, libellé FR) puis, par onglet,
    # (attribut, module de gui.tabs, classe, libellé EN, libellé FR).
    _TAB_GROUPS = (
        (("📂 Files", "📂 Fichiers"), (
            ('analysis_tab', 'analysis_tab', 'AnalysisTab', "📊 Analysis", "📊 Analyse"),
            ('compression_tab', 'compression_tab', 'CompressionTab', "🗜️ Compression", "🗜️ Compression"),
            ('asiair_tab', 'asiair_import_tab', 'ASIAIRImportTab', "🔭 ASIAIR Import", "🔭 Import ASIAIR"),
            ('header_tab', 'header_editor_tab', 'HeaderEditorTab', "✏️ Header Editor", "✏️ Éditeur Headers"),
            ('disk_tab', 'disk_space_tab', 'DiskSpaceTab', "💾 Disk Space", "💾 Espace Disque"),
        )),
        (("⭐ Images", "⭐ Images"), (
            ('quality_tab', 'quality_tab', 'QualityTab', "⭐ Quality", "⭐ Qualité"),
            ('image_viewer_tab', 'image_viewer_tab', 'ImageViewerTab', "🖼️ Image Viewer", "🖼️ Visionneuse"),
            ('cross_section_tab', 'cross_section_tab', 'CrossSectionTab', "📐 Cross-Section", "📐 Coupe Transversale"),
            ('flat_tab', 'flat_manager_tab', 'FlatManagerTab', "📸 Flat Manager", "📸 Gestion Flats"),
            ('wbpp_tab', 'wbpp_export_tab', 'WBPPExportTab', "📦 WBPP Export", "📦 Export WBPP"),
        )),
        (("🎯 Targets", "🎯 Cibles"), (
            ('target_tab', 'target_tracking_tab', 'TargetTrackingTab', "🎯 Target Tracking", "🎯 Suivi Cibles"),
            ('sky_chart_tab', 'sky_chart_tab', 'SkyChartTab', "🌌 Sky Chart", "🌌 Carte du Ciel"),
            ('calendar_tab', 'calendar_tab', 'CalendarTab', "📅 Calendar", "📅 Calendrier"),
        )),
        (("📈 Tracking", "📈 Suivi"), (
            ('history_tab', 'history_tab', 'HistoryTab', "📈 History", "📈 Historique"),
            ('analytics_tab', 'analytics_tab', 'AnalyticsTab', "📊 Analytics", "📊 Analytique"),
            ('pixinsight_tab', 'pixinsight_tab', 'PixInsightTab', "🔬 PixInsight", "🔬 PixInsight"),
            ('mount_tab', 'mount_tab', 'MountTab', "🔭 Mount", "🔭 Monture"),
            ('database_tab', 'database_tab', 'DatabaseTab', "📚 Database", "📚 Base de Données"),
        )),
    )

    def _create_tabs(self):
        """Create the tab groups; each tab is built on first use.

        Only the visible tab is built before the window appears. The others
        are built one per event-loop turn right after, so that they still
        receive the global signals (analysis results...) as before.
        """
        self._lazy_tabs = {}        # attribut -> _LazyTab en attente
        self._tab_order = []
        for (group_en, group_fr), tabs in self._TAB_GROUPS:
            inner = QTabWidget()
            inner.setDocumentMode(True)
            for attr, module, cls, en, fr in tabs:
                holder = _LazyTab(attr, module, cls)
                self._lazy_tabs[attr] = holder
                self._tab_order.append(attr)
                inner.addTab(holder, self._tr(en, fr))
            inner.currentChanged.connect(self._on_tab_changed)
            self.tab_widget.addTab(inner, self._tr(group_en, group_fr))

        _warm_up_matplotlib()
        last = self.config.get('ui.last_tab', '')
        if last in self._lazy_tabs:
            self.show_tab(last)
        self._build_tab(self._current_tab_attr())
        QTimer.singleShot(200, self._build_next_tab)

    def _build_tab(self, attr, wait=False):
        """Build the tab ``attr`` if needed and return its widget (or None).

        A tab with charts is not built before matplotlib is ready: it says so
        and `_build_next_tab` builds it later. ``wait=True`` builds it anyway.
        """
        if (not wait and attr in _MATPLOTLIB_TABS and not _fonts_ready.is_set()
                and attr in self.__dict__.get('_lazy_tabs', {})):
            self._lazy_tabs[attr].show_waiting(self._tr(
                "Preparing the charts (first launch only)…",
                "Préparation des graphiques (premier lancement seulement)…"))
            return None
        holder = self.__dict__.get('_lazy_tabs', {}).pop(attr, None)
        if holder is None:
            return self.__dict__.get(attr)
        widget = holder.build()
        if widget is not None:
            self.__dict__[attr] = widget
        return widget

    def _build_next_tab(self):
        """Build one pending tab, then schedule the next one."""
        # L'onglet à l'écran d'abord : il a pu attendre matplotlib.
        for attr in [self._current_tab_attr()] + self._tab_order:
            if attr in self._lazy_tabs and (
                    attr not in _MATPLOTLIB_TABS or _fonts_ready.is_set()):
                self._build_tab(attr)
                QTimer.singleShot(20, self._build_next_tab)
                return
        if self._lazy_tabs:             # ne restent que des onglets à graphiques
            QTimer.singleShot(200, self._build_next_tab)

    def _build_all_tabs(self):
        for attr in list(self._lazy_tabs):
            self._build_tab(attr, wait=True)

    def __getattr__(self, name):
        # Un onglet pas encore construit l'est à la première utilisation.
        if name in self.__dict__.get('_lazy_tabs', ()):
            widget = self._build_tab(name, wait=True)
            if widget is not None:
                return widget
        raise AttributeError(name)

    def _current_tab_attr(self):
        inner = self.tab_widget.currentWidget()
        holder = inner.currentWidget() if inner is not None else None
        return getattr(holder, 'attr', '')

    def _current_tab(self):
        """The widget of the tab on screen."""
        return self._build_tab(self._current_tab_attr())

    def show_tab(self, attr):
        """Bring the tab ``attr`` (e.g. 'history_tab') to the front."""
        for g in range(self.tab_widget.count()):
            inner = self.tab_widget.widget(g)
            for i in range(inner.count()):
                if getattr(inner.widget(i), 'attr', None) == attr:
                    self.tab_widget.setCurrentIndex(g)
                    inner.setCurrentIndex(i)
                    return

    def tab_labels(self):
        """Every label of the tab bars (groups, then tabs)."""
        labels = []
        for g in range(self.tab_widget.count()):
            labels.append(self.tab_widget.tabText(g))
            inner = self.tab_widget.widget(g)
            labels += [inner.tabText(i) for i in range(inner.count())]
        return labels

    def _init_menu(self):
        """Initialize menu bar"""
        menubar = self.menuBar()

        # ── File Menu ──
        file_menu = menubar.addMenu(self._tr("&File", "&Fichier"))

        open_action = QAction(self._tr("📂 &Open Folder...", "📂 &Ouvrir Dossier..."), self)
        open_action.setShortcut("Ctrl+O")
        open_action.triggered.connect(self._open_folder)
        file_menu.addAction(open_action)

        file_menu.addSeparator()

        exit_action = QAction(self._tr("E&xit", "&Quitter"), self)
        exit_action.setShortcut("Ctrl+Q")
        exit_action.triggered.connect(self.close)
        file_menu.addAction(exit_action)

        # ── Tools Menu ──
        tools_menu = menubar.addMenu(self._tr("&Tools", "&Outils"))

        settings_action = QAction(self._tr("⚙ &Settings...", "⚙ &Réglages..."), self)
        settings_action.setShortcut("Ctrl+,")
        settings_action.triggered.connect(self._show_settings)
        tools_menu.addAction(settings_action)

        tools_menu.addSeparator()

        vacuum_action = QAction(self._tr("Optimize Database", "Optimiser Base de Données"), self)
        vacuum_action.triggered.connect(self._vacuum_database)
        tools_menu.addAction(vacuum_action)

        clear_cache_action = QAction(self._tr("Clear Old Cache", "Vider Cache Ancien"), self)
        clear_cache_action.triggered.connect(self._clear_cache)
        tools_menu.addAction(clear_cache_action)

        clear_headers_action = QAction(self._tr("Clear Header Cache", "Vider le cache d'en-têtes"), self)
        clear_headers_action.setToolTip(self._tr(
            "Forget the headers kept from previous analyses: the next analysis reads every file again",
            "Oublie les en-têtes gardés des analyses précédentes : la prochaine analyse relit tous les fichiers"))
        clear_headers_action.triggered.connect(self._clear_header_cache)
        tools_menu.addAction(clear_headers_action)

        tools_menu.addSeparator()

        export_history_action = QAction(self._tr("📤 Export History...", "📤 Exporter Historique..."), self)
        export_history_action.triggered.connect(self._export_history)
        tools_menu.addAction(export_history_action)

        import_history_action = QAction(self._tr("📥 Import History...", "📥 Importer Historique..."), self)
        import_history_action.triggered.connect(self._import_history)
        tools_menu.addAction(import_history_action)

        tools_menu.addSeparator()

        reset_config_action = QAction(self._tr("Reset Configuration", "Réinitialiser Configuration"), self)
        reset_config_action.triggered.connect(self._reset_config)
        tools_menu.addAction(reset_config_action)

        # ── View Menu ──
        view_menu = menubar.addMenu(self._tr("&View", "&Affichage"))

        toggle_console_action = QAction(self._tr("Toggle Console", "Basculer Console"), self)
        toggle_console_action.setShortcut("Ctrl+`")
        toggle_console_action.triggered.connect(self._toggle_console)
        view_menu.addAction(toggle_console_action)

        # ── Language submenu ──
        lang_menu = view_menu.addMenu(self._tr("Language", "Langue"))

        en_action = QAction("English", self)
        en_action.triggered.connect(lambda: self._set_language('en'))
        lang_menu.addAction(en_action)

        fr_action = QAction("Français", self)
        fr_action.triggered.connect(lambda: self._set_language('fr'))
        lang_menu.addAction(fr_action)

        # ── Help Menu ──
        help_menu = menubar.addMenu(self._tr("&Help", "&Aide"))

        manual_action = QAction(self._tr("📕 User &manual (PDF)", "📕 &Manuel (PDF)"), self)
        manual_action.setShortcut("Shift+F1")
        manual_action.triggered.connect(self._open_manual)
        help_menu.addAction(manual_action)

        guide_action = QAction(self._tr("📖 User &Guide", "📖 &Guide Utilisateur"), self)
        guide_action.setShortcut("F1")
        guide_action.triggered.connect(self._show_user_guide)
        help_menu.addAction(guide_action)

        shortcuts_action = QAction(self._tr("⌨ &Keyboard Shortcuts", "⌨ &Raccourcis Clavier"), self)
        shortcuts_action.triggered.connect(self._show_shortcuts)
        help_menu.addAction(shortcuts_action)

        help_menu.addSeparator()

        sysinfo_action = QAction(self._tr("System Info", "Info Système"), self)
        sysinfo_action.triggered.connect(self._show_system_info)
        help_menu.addAction(sysinfo_action)

        update_action = QAction(self._tr("🔄 Check for Updates...", "🔄 Vérifier les mises à jour..."), self)
        update_action.triggered.connect(self._check_for_updates)
        help_menu.addAction(update_action)

        bug_action = QAction(self._tr("Report a &problem...", "Signaler un &problème..."), self)
        bug_action.triggered.connect(self._show_bug_dialog)
        help_menu.addAction(bug_action)

        # Envoi automatique des rapports (plantage, gel) : accord demandé au
        # premier lancement, modifiable ici.
        self.auto_report_action = QAction(self._tr(
            "Send problem reports automatically",
            "Envoyer automatiquement les rapports de problème"), self)
        self.auto_report_action.setCheckable(True)
        try:
            import reporting as _rep
            self.auto_report_action.setChecked(_rep.consentement() is True)
        except Exception:
            pass
        self.auto_report_action.toggled.connect(self._set_auto_report)
        help_menu.addAction(self.auto_report_action)

        shortcut_action = QAction(self._tr("Create Desktop Shortcut", "Créer raccourci bureau"), self)
        shortcut_action.triggered.connect(self._create_desktop_shortcut)
        help_menu.addAction(shortcut_action)

        help_menu.addSeparator()

        about_action = QAction(self._tr("&About", "&À propos"), self)
        about_action.triggered.connect(self._show_about)
        help_menu.addAction(about_action)

    def _init_status_bar(self):
        """Initialize status bar"""
        self.status_bar = self.statusBar()
        self.status_bar.showMessage(self._tr(
            f"AstroManager v{__version__} - Ready",
            f"AstroManager v{__version__} - Prêt"
        ))

        # Add permanent widgets
        self.status_files = QLabel("")
        self.status_bar.addPermanentWidget(self.status_files)

        sys_info = self.config.get_system_info()
        workers = self.config.get_workers()
        self.status_system = QLabel(
            self._tr(f"Workers: {workers} | {sys_info.get('ram_gb', '?')} GB RAM",
                     f"Processus : {workers} | {sys_info.get('ram_gb', '?')} Go de RAM")
        )
        self.status_system.setStyleSheet(f"color: {COLORS['text_secondary']};")
        self.status_bar.addPermanentWidget(self.status_system)

    def _connect_signals(self):
        """Connect to global signal bus"""
        signals.log_message.connect(self._on_log_message)
        signals.console_text.connect(self._on_console_text)
        signals.status_message.connect(self._on_status_message)
        signals.error_occurred.connect(self._on_error)
        signals.warning_occurred.connect(self._on_warning)
        signals.busy_state_changed.connect(self._on_busy_changed)

        # Analysis signals
        signals.analysis_progress.connect(self._on_progress)
        signals.analysis_completed.connect(self._on_analysis_completed)

        # Résultat de la recherche de mise à jour (fil de fond -> fil graphique)
        self._update_result_signal.connect(self._on_update_result)

    # =========================================================================
    # Event Handlers
    # =========================================================================

    def _on_tab_changed(self, index):
        if '_lazy_tabs' not in self.__dict__:
            return      # pendant la construction de la fenêtre
        attr = self._current_tab_attr()
        if attr:
            self._build_tab(attr)
            signals.tab_changed.emit(index, attr[:-4])

    def _on_progress(self, current, total, phase):
        self.progress_bar.setMaximum(total)
        self.progress_bar.setValue(current)
        self.phase_label.setText(phase)

    def _on_console_text(self, text):
        """Raw output of a running job (already batched by the sender)."""
        if text == '\f':
            self.console.clear()
            return
        self.console.append(html.escape(text).replace('\n', '<br>'))
        self.console.moveCursor(QTextCursor.MoveOperation.End)

    def _on_log_message(self, level, message):
        self._log(message, level)

    def _on_status_message(self, message, timeout):
        self.status_bar.showMessage(message, timeout)

    def _on_error(self, title, message):
        QMessageBox.critical(self, title, message)

    def _on_warning(self, title, message):
        QMessageBox.warning(self, title, message)

    def _on_busy_changed(self, busy):
        self._busy = bool(busy)
        # Only disable the tab bar (prevent switching), not the tab content
        # so that Stop buttons inside tabs remain clickable
        self.tab_widget.tabBar().setEnabled(not busy)

    def _on_analysis_completed(self, results):
        """Auto-store analysis results in observation database + refresh history."""
        self._log(self._tr(
            "Analysis completed successfully.", "Analyse terminée avec succès."))
        if not results or 'data_by_target' not in results:
            return
        # Only auto-save if the user checked "Save to observation history"
        if not results.get('_auto_save_history', False):
            return
        try:
            from modules.observation_history import get_history
            history = get_history()
            targets, obs = history.store_analysis_results(results)
            if targets > 0:
                self._log(self._tr(
                    f"Saved {targets} targets, {obs} observations to history database.",
                    f"{targets} cibles, {obs} observations sauvegardées dans l'historique."
                ))
                signals.targets_refreshed.emit()
        except Exception as e:
            logger.error(f"Auto-store to history failed: {e}")

    def _log(self, text, level='INFO'):
        """Write to console"""
        color_map = {
            'INFO': COLORS['success'],
            'WARNING': COLORS['warning'],
            'ERROR': COLORS['error'],
        }
        color = color_map.get(level, COLORS['text_primary'])
        timestamp = datetime.now().strftime("%H:%M:%S")
        text = html.escape(str(text))
        self.console.append(f'<span style="color:{COLORS["text_secondary"]}">[{timestamp}]</span> '
                           f'<span style="color:{color}">{text}</span>')
        self.console.moveCursor(QTextCursor.MoveOperation.End)

    # =========================================================================
    # Menu Actions
    # =========================================================================

    def _open_folder(self):
        """Open folder dialog and set it in the active tab"""
        from PyQt6.QtWidgets import QFileDialog
        folder = QFileDialog.getExistingDirectory(
            self, self._tr("Select Folder", "Sélectionner Dossier"))
        if folder:
            # Set folder in the currently active tab if it has a folder_input
            current_tab = self._current_tab()
            if hasattr(current_tab, 'folder_input'):
                current_tab.folder_input.setText(folder)

    def _vacuum_database(self):
        try:
            from core.database import get_db
            db = get_db()
            db.vacuum()
            QMessageBox.information(self,
                self._tr("Database", "Base de Données"),
                self._tr("Database optimized successfully.", "Base de données optimisée avec succès."))
        except Exception as e:
            QMessageBox.warning(self, self._tr("Error", "Erreur"), str(e))

    def _clear_cache(self):
        try:
            from core.database import get_db
            db = get_db()
            db.clear_old_cache(90)
            QMessageBox.information(self,
                self._tr("Cache", "Cache"),
                self._tr("Old cache entries cleared.", "Anciennes entrées du cache supprimées."))
        except Exception as e:
            QMessageBox.warning(self, self._tr("Error", "Erreur"), str(e))

    def _clear_header_cache(self):
        if getattr(self, '_busy', False):
            QMessageBox.information(self, self._tr("Cache", "Cache"), self._tr(
                "An operation is running: try again when it is finished.",
                "Une opération est en cours : réessayez quand elle sera terminée."))
            return
        try:
            from modules.header_store import get_store
            store = get_store()
            count = len(store) if store is not None else 0
            if store is not None:
                store.clear()
            QMessageBox.information(self, self._tr("Cache", "Cache"), self._tr(
                f"{count} cached header(s) removed. The next analysis will read every file again.",
                f"{count} en-tête(s) retiré(s) du cache. La prochaine analyse relira tous les fichiers."))
        except Exception as e:
            QMessageBox.warning(self, self._tr("Error", "Erreur"), str(e))

    def _reset_config(self):
        reply = QMessageBox.question(self,
            self._tr("Reset Configuration", "Réinitialiser Configuration"),
            self._tr("Reset all settings to defaults? This cannot be undone.",
                     "Réinitialiser tous les paramètres par défaut? Ceci est irréversible."),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.config.config = self.config._get_default_config()
            self.config.save_config()
            QMessageBox.information(self,
                self._tr("Reset", "Réinitialisation"),
                self._tr("Configuration reset. Restart for full effect.",
                         "Configuration réinitialisée. Redémarrez pour effet complet."))

    def _toggle_console(self):
        """Toggle console visibility"""
        sizes = self.splitter.sizes()
        if sizes[1] > 0:
            self._saved_console_size = sizes[1]
            self.splitter.setSizes([sizes[0] + sizes[1], 0])
        else:
            restore = getattr(self, '_saved_console_size', 200)
            self.splitter.setSizes([sizes[0] - restore, restore])

    def _set_language(self, lang):
        self.config.set('application.language', lang)
        self.config.save_config()
        QMessageBox.information(self,
            self._tr("Language", "Langue"),
            self._tr("Language changed. Restart to apply.",
                     "Langue modifiée. Redémarrez pour appliquer."))

    def _create_desktop_shortcut(self):
        """Create a desktop shortcut for AstroManager."""
        try:
            from shortcut_helper import create_shortcut_force
            create_shortcut_force("AstroManager", "astromanager.py", "assets/icon.ico")
        except Exception as e:
            QMessageBox.warning(self,
                self._tr("Error", "Erreur"),
                self._tr(f"Could not create shortcut: {e}",
                         f"Impossible de créer le raccourci : {e}"))

    def _show_about(self):
        QMessageBox.about(self,
            self._tr("About AstroManager", "À propos d'AstroManager"),
            f"""<h2>AstroManager v{__version__}</h2>
            <p>{self._tr(
                "Professional Astrophotography File Management Suite",
                "Suite Professionnelle de Gestion de Fichiers Astrophotographiques"
            )}</p>
            <p><b>{self._tr("Features:", "Fonctionnalités:")}</b></p>
            <ul>
                <li>{self._tr("Universal FITS/XISF Analysis", "Analyse Universelle FITS/XISF")}</li>
                <li>{self._tr("Multi-Codec Compression", "Compression Multi-Codec")}</li>
                <li>{self._tr("Mass Header Editing", "Édition de Headers en Masse")}</li>
                <li>{self._tr("Flat Frame Management", "Gestion des Flats")}</li>
                <li>{self._tr("Target Tracking", "Suivi de Cibles")}</li>
                <li>{self._tr("Observation History & Statistics", "Historique d'Observations & Statistiques")}</li>
                <li>{self._tr("Database Browser (40,000+ references)", "Explorateur de Bases de Données (40 000+ références)")}</li>
                <li>{self._tr("Storage Optimization", "Optimisation du Stockage")}</li>
            </ul>
            <p>{self._tr("License: MIT", "Licence: MIT")}</p>
            <p>{self._tr("Made with love for the astrophotography community.",
                         "Fait avec amour pour la communauté d'astrophotographie.")}</p>"""
        )

    def _open_manual(self):
        """Manuel PDF (docs/manuel-fr.pdf, docs/manuel-en.pdf) dans la langue
        de l'interface, avec la visionneuse du système."""
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        try:
            import interface_kit
            if interface_kit.ouvrir_manuel([os.path.join(base, 'docs')], self.lang):
                return
        except Exception:
            pass
        QMessageBox.information(self, "AstroManager", self._tr(
            "The PDF manual cannot be found in the program folder.",
            "Le manuel PDF est introuvable dans le dossier du programme."))

    def _show_bug_dialog(self):
        """Signalement écrit (Aide > Signaler un problème), transmis au point
        de collecte du kit commun (reporting.py) avec l'état de l'application.
        Repli : un .zip sur le Bureau si le réseau manque."""
        try:
            import reporting
        except Exception:
            return
        title = self._tr("Report a problem", "Signaler un problème")
        dlg = QDialog(self)
        dlg.setWindowTitle(title)
        dlg.resize(560, 400)
        form = QVBoxLayout(dlg)
        form.addWidget(QLabel(self._tr(
            "Describe what happened and what you were doing:",
            "Décrivez ce qui s'est passé et ce que vous faisiez :")))
        from PyQt6.QtWidgets import QPlainTextEdit
        texte = QPlainTextEdit()
        texte.setPlaceholderText(self._tr(
            "For example: the analysis stopped after the third folder...",
            "Par exemple : l'analyse s'est arrêtée après le troisième dossier..."))
        form.addWidget(texte)
        note = QLabel(self._tr(
            "The report contains the version, the system and the recent log; "
            "no file of yours is sent.",
            "Le rapport contient la version, le système et le journal récent ; "
            "aucun de vos fichiers n'est envoyé."))
        note.setWordWrap(True)
        note.setStyleSheet("color: gray;")
        form.addWidget(note)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                | QDialogButtonBox.StandardButton.Cancel)
        btns.button(QDialogButtonBox.StandardButton.Ok).setText(self._tr("Send", "Envoyer"))
        btns.button(QDialogButtonBox.StandardButton.Cancel).setText(self._tr("Cancel", "Annuler"))
        form.addWidget(btns)
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        description = texte.toPlainText().strip()
        if not description:
            QMessageBox.information(self, title, self._tr(
                "Nothing was sent: the description is empty.",
                "Rien n'a été envoyé : la description est vide."))
            return
        # Un signalement écrit à la main est toujours transmis : on vient de
        # demander qu'on le lise. L'accord ne gouverne que l'automatique.
        accord = reporting.consentement()
        if accord is not True:
            reporting.definir_consentement(True)
        try:
            etat = {'onglet': self.tab_widget.currentIndex(), 'langue': self.lang}
        except Exception:
            etat = {}
        rapport = reporting.envoyer('manuel', description=description,
                                    version=__version__, **etat)
        if accord is not True:
            reporting.definir_consentement(bool(accord))
        try:
            chemin = reporting.paquet_local(rapport, None)
        except Exception:
            chemin = None
        if rapport.get('transmis', True) and chemin is None:
            msg = self._tr("Your report has been sent. Thank you.",
                           "Votre signalement a été transmis. Merci.")
        else:
            msg = self._tr(
                f"No connection: the report was saved here:\n{chemin or '-'}",
                f"Pas de connexion : le signalement est enregistré ici :\n{chemin or '-'}")
        QMessageBox.information(self, title, msg)

    def _set_auto_report(self, on):
        """Envoi automatique des rapports (plantage, gel, crash natif)."""
        try:
            import reporting
            reporting.definir_consentement(bool(on))
        except Exception:
            pass

    def _ask_report_consent(self):
        """Au premier lancement : demander l'accord pour l'envoi automatique
        des rapports, puis signaler l'installation ou le démarrage du jour."""
        try:
            import reporting
            premier = reporting.consentement() is None
            if premier:
                box = QMessageBox(self)
                box.setWindowTitle("AstroManager")
                box.setIcon(QMessageBox.Icon.Question)
                box.setText(self._tr(
                    "Send problem reports automatically?",
                    "Envoyer automatiquement les rapports de problème ?"))
                box.setInformativeText(self._tr(
                    "When AstroManager crashes or freezes, a short technical "
                    "report (version, system, error trace) can be sent so the "
                    "problem gets fixed. No file of yours is ever sent. You "
                    "can change this at any time in the Help menu.",
                    "Quand AstroManager plante ou se fige, un court rapport "
                    "technique (version, système, trace de l'erreur) peut être "
                    "transmis pour que le problème soit corrigé. Aucun de vos "
                    "fichiers n'est jamais envoyé. Ce choix se modifie à tout "
                    "moment dans le menu Aide."))
                oui = box.addButton(self._tr("Yes, send them", "Oui, les envoyer"),
                                    QMessageBox.ButtonRole.AcceptRole)
                box.addButton(self._tr("No", "Non"), QMessageBox.ButtonRole.RejectRole)
                box.exec()
                reporting.definir_consentement(box.clickedButton() is oui)
                try:
                    self.auto_report_action.setChecked(reporting.consentement() is True)
                except Exception:
                    pass
            reporting.signaler_demarrage(premier=premier)
        except Exception:
            pass

    def _show_system_info(self):
        """Show system information dialog"""
        info = self.config.get_system_info()
        workers = self.config.get_workers()
        batch = self.config.get_batch_size()

        os_display = info.get('os', '?')
        os_ver = info.get('os_version', '')
        # Don't repeat version if OS already contains "Windows 11" etc.
        if os_ver and os_ver not in os_display:
            os_display = f"{os_display} (build {os_ver.split('.')[-1]})" if 'Windows' in os_display else f"{os_display} {os_ver}"

        cpu_name = info.get('cpu_name', '?')
        cpu_cores = f"{info.get('cpu_count_physical', '?')}P / {info.get('cpu_count_logical', '?')}L"

        _esc = html.escape
        text = f"""<h3>{self._tr("System Information", "Informations Système")}</h3>
        <table>
        <tr><td><b>OS:</b></td><td>{_esc(str(os_display))}</td></tr>
        <tr><td><b>CPU:</b></td><td>{_esc(str(cpu_name))}</td></tr>
        <tr><td><b>{self._tr("Cores:", "Coeurs :")}</b></td><td>{_esc(str(cpu_cores))}</td></tr>
        <tr><td><b>RAM:</b></td><td>{_esc(str(info.get('ram_gb', '?')))} GB</td></tr>
        <tr><td><b>Storage:</b></td><td>{_esc(str(info.get('storage_type', '?')).upper())}</td></tr>
        <tr><td><b>Python:</b></td><td>{_esc(str(info.get('python_version', '?')))}</td></tr>
        <tr><td><b>Workers:</b></td><td>{_esc(str(workers))}</td></tr>
        <tr><td><b>Batch Size:</b></td><td>{_esc(str(batch))}</td></tr>
        </table>"""

        QMessageBox.information(self,
            self._tr("System Info", "Info Système"), text)

    # =========================================================================
    # Update System
    # =========================================================================

    def _check_for_updates(self, silent=False):
        """Interroge GitHub dans un fil séparé (updater.py du kit commun).

        Paquet installé (Windows, macOS, Linux) : l'archive de la Release est
        téléchargée et déballée dans app/, puis l'application redémarre.
        Depuis les sources : on ouvre seulement la page de téléchargement.
        """
        self._update_silent = bool(silent)
        if not silent:
            self.status_bar.showMessage(self._tr(
                "Checking for updates...", "Recherche de mises à jour..."))

        def _worker():
            try:
                import updater
                info = updater.check(__version__)
                if not info and updater.DERNIERE_ERREUR:
                    info = {"erreur": updater.DERNIERE_ERREUR}
            except Exception as e:            # ne jamais faire tomber l'app
                info = {"erreur": str(e) or type(e).__name__}
            self._update_result_signal.emit(info, not silent)

        self._update_thread = threading.Thread(
            target=_worker, daemon=True, name='astromanager-maj')
        self._update_thread.start()

    def _maj_non_verifiee(self, erreur: str) -> None:
        """« Impossible de vérifier » n'est pas « à jour » (réseau coupé,
        certificat refusé…) : le dire, et donner la page de téléchargement."""
        import updater
        box = QMessageBox(QMessageBox.Icon.Warning, self._tr("Updates", "Mises à jour"),
                          self._tr(
                              f"Could not check for a version newer than {__version__}.\n\n"
                              "Check your connection, or open the download page.",
                              f"Impossible de vérifier s'il existe une version plus récente que la {__version__}.\n\n"
                              "Vérifiez votre connexion, ou ouvrez la page de téléchargement."), parent=self)
        box.setDetailedText(erreur)
        page = box.addButton(self._tr("Open the download page", "Ouvrir la page de téléchargement"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(self._tr("Later", "Plus tard"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is page:
            QDesktopServices.openUrl(QUrl(f"https://github.com/{updater.REPO}/releases/latest"))

    def _on_update_result(self, info, manual):
        if info and "erreur" in info:
            self.status_bar.showMessage("")
            if manual:
                self._maj_non_verifiee(info["erreur"])
            return
        L = self.lang
        title = self._tr("Updates", "Mises à jour")
        if not info:
            self.status_bar.showMessage("")
            if manual:
                QMessageBox.information(self, title, self._tr(
                    f"You are up to date (v{__version__}).",
                    f"Vous êtes à jour (v{__version__})."))
            return
        try:
            import updater
            installe = bool(updater.is_packaged())
            page = f"https://github.com/{updater.REPO}/releases/latest"
        except Exception:
            installe, page = False, ""
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(self._tr(
            f"Version {info['version']} is available (installed: {__version__}).",
            f"La version {info['version']} est disponible (installée : {__version__})."))
        notes = (info.get('notes') or '').strip()
        try:
            import updater as _upd
            # Les notes publiées portent les deux langues : on ne montre que
            # celle de l'interface.
            notes = _upd.notes_dans_la_langue(notes, L).strip()
        except Exception:
            pass
        if notes:
            box.setDetailedText(notes[:4000])
        if installe:
            oui = box.addButton(self._tr("Install and restart", "Installer et redémarrer"),
                                QMessageBox.ButtonRole.AcceptRole)
        else:
            box.setInformativeText(self._tr(
                "This copy runs from the sources: download the new version "
                "from the release page.",
                "Cette copie tourne depuis les sources : téléchargez la "
                "nouvelle version sur la page de publication."))
            oui = box.addButton(self._tr("Open the download page", "Ouvrir la page de téléchargement"),
                                QMessageBox.ButtonRole.AcceptRole)
        box.addButton(self._tr("Later", "Plus tard"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is not oui:
            return
        if not installe:
            if page:
                QDesktopServices.openUrl(QUrl(page))
            return
        self._download_update(info)

    def _download_update(self, info):
        """Télécharge et pose l'archive dans un fil de fond. Le fil ne touche
        jamais Qt : il écrit dans un dict qu'un QTimer relit à 10 Hz."""
        import updater
        from PyQt6.QtWidgets import QProgressDialog
        title = self._tr("Updates", "Mises à jour")
        dlg = QProgressDialog(self._tr("Downloading the update...",
                                       "Téléchargement de la mise à jour..."),
                              None, 0, 100, self)
        dlg.setWindowTitle(title)
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        dlg.setCancelButton(None)
        dlg.setMinimumDuration(0)
        etat = {'fait': 0, 'total': 0, 'fini': False, 'erreur': None, 'pose': False}

        def _progress(done, total):
            etat['fait'], etat['total'] = done, total

        def _worker():
            try:
                etat['pose'] = bool(updater.download_and_apply(info, progress=_progress))
            except Exception as exc:
                etat['erreur'] = exc
            finally:
                etat['fini'] = True

        threading.Thread(target=_worker, daemon=True,
                         name='astromanager-maj-pose').start()
        poll = QTimer(self)
        poll.setInterval(100)

        def _tick():
            if not etat['fini']:
                if etat['total'] > 0:
                    dlg.setValue(min(99, etat['fait'] * 100 // etat['total']))
                return
            poll.stop()
            dlg.close()
            err = etat['erreur']
            if err is not None or not etat['pose']:
                texte = str(err) if err is not None else 'archive'
                verrouille = (isinstance(err, PermissionError)
                              or 'WinError 32' in texte
                              or 'used by another process' in texte
                              or 'utilisé par un autre processus' in texte)
                QMessageBox.warning(self, title, self._tr(
                    "A file of the application is in use. Close every "
                    "AstroManager window and try again.",
                    "Un fichier de l'application est en cours d'utilisation. "
                    "Fermez toutes les fenêtres d'AstroManager et réessayez.")
                    if verrouille else self._tr(
                    f"The update failed:\n{texte}",
                    f"La mise à jour a échoué :\n{texte}"))
                return
            QMessageBox.information(self, title, self._tr(
                "The update is installed. AstroManager will now restart.",
                "La mise à jour est installée. AstroManager va redémarrer."))
            try:
                updater.restart()
            finally:
                QApplication.quit()

        poll.timeout.connect(_tick)
        poll.start()
        self._update_poll = poll

    def _show_settings(self):
        """Show settings dialog with all configurable options"""
        dialog = QDialog(self)
        dialog.setWindowTitle(self._tr("Settings", "Réglages"))
        dialog.setMinimumSize(550, 500)
        main_layout = QVBoxLayout(dialog)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll_widget = QWidget()
        layout = QVBoxLayout(scroll_widget)

        # ── General ──
        gen_group = QGroupBox(self._tr("General", "Général"))
        gen_form = QFormLayout(gen_group)

        lang_combo = QComboBox()
        lang_combo.addItem(self._tr("Auto-detect", "Auto-détection"), "auto")
        lang_combo.addItem("English", "en")
        lang_combo.addItem("Français", "fr")
        current_lang = self.config.get('application.language', 'auto')
        for i in range(lang_combo.count()):
            if lang_combo.itemData(i) == current_lang:
                lang_combo.setCurrentIndex(i)
        lang_combo.setToolTip(self._tr("Application display language", "Langue d'affichage de l'application"))
        gen_form.addRow(self._tr("Language:", "Langue:"), lang_combo)

        cb_updates = QCheckBox()
        cb_updates.setChecked(self.config.get('application.check_updates_on_startup', True))
        cb_updates.setToolTip(self._tr(
            "Automatically check for updates on startup (single HTTPS call to GitHub, max once per day)",
            "Vérifier automatiquement les mises à jour au démarrage (un seul appel HTTPS vers GitHub, max une fois par jour)"))
        gen_form.addRow(self._tr("Check updates on startup:", "Vérifier mises à jour au démarrage:"), cb_updates)

        layout.addWidget(gen_group)

        # ── Observatory ──
        obs_group = QGroupBox(self._tr("Observatory", "Observatoire"))
        obs_form = QFormLayout(obs_group)

        lat_spin = QDoubleSpinBox()
        lat_spin.setRange(-90, 90)
        lat_spin.setDecimals(4)
        lat_spin.setValue(self.config.get('observatory.latitude', 51.4769))
        lat_spin.setToolTip(self._tr("Observatory latitude in decimal degrees", "Latitude de l'observatoire en degrés décimaux"))
        obs_form.addRow(self._tr("Latitude:", "Latitude:"), lat_spin)

        lon_spin = QDoubleSpinBox()
        lon_spin.setRange(-180, 180)
        lon_spin.setDecimals(4)
        lon_spin.setValue(self.config.get('observatory.longitude', -0.0005))
        lon_spin.setToolTip(self._tr("Observatory longitude in decimal degrees", "Longitude de l'observatoire en degrés décimaux"))
        obs_form.addRow(self._tr("Longitude:", "Longitude:"), lon_spin)

        elev_spin = QSpinBox()
        elev_spin.setRange(0, 9000)
        elev_spin.setValue(int(self.config.get('observatory.elevation_m', 0)))
        elev_spin.setSuffix(" m")
        elev_spin.setToolTip(self._tr("Observatory elevation above sea level", "Altitude de l'observatoire au-dessus du niveau de la mer"))
        obs_form.addRow(self._tr("Elevation:", "Altitude:"), elev_spin)

        tz_input = QLineEdit(str(self.config.get('observatory.timezone', 'UTC')))
        tz_input.setToolTip(self._tr("Timezone (e.g. Europe/Paris, America/New_York, UTC)", "Fuseau horaire (ex: Europe/Paris, America/New_York, UTC)"))
        obs_form.addRow(self._tr("Timezone:", "Fuseau:"), tz_input)

        detect_btn = QPushButton(self._tr(
            "📍 Auto-detect from FITS headers",
            "📍 Auto-détecter depuis les headers FITS"))
        detect_btn.setToolTip(self._tr(
            "Scan a folder of FITS files to find observatory coordinates (SITELAT/SITELONG)",
            "Scanner un dossier de fichiers FITS pour trouver les coordonnées de l'observatoire (SITELAT/SITELONG)"))

        def _auto_detect_position():
            from PyQt6.QtWidgets import QFileDialog
            folder = QFileDialog.getExistingDirectory(
                dialog,
                self._tr("Select folder with FITS files", "Sélectionner dossier avec fichiers FITS"))
            if not folder:
                return

            # Scan FITS files for location headers
            # Smart: one file per target (OBJECT), no point scanning 200 files
            # from the same target — the telescope didn't move
            locations = {}
            import glob as g
            fits_files = []
            for ext in ('*.fits', '*.fit', '*.fts', '*.fz', '*.FITS', '*.FIT'):
                fits_files.extend(g.glob(os.path.join(folder, '**', ext), recursive=True))

            if not fits_files:
                QMessageBox.information(dialog,
                    self._tr("Auto-detect", "Auto-détection"),
                    self._tr("No FITS files found in this folder.",
                             "Aucun fichier FITS trouvé dans ce dossier."))
                return

            # Perf (finding #17): sample ONE file per sub-directory BEFORE
            # opening anything. Astro trees are organised as
            # "YYYY-MM-DD Target/Night_N/{Light,Flats,...}"; the mount location
            # is identical for every frame in a directory, so opening all 200+
            # files of a target is wasted I/O (the previous 'skip by OBJECT'
            # test ran only AFTER the file was already opened). We also cap the
            # number of headers read and use fits.getheader() (primary header
            # only, no data, no memmap handle) instead of fits.open().
            # NOTE: this closure runs on the GUI thread; moving it to a QThread
            # is non-trivial here (it drives dialog widgets / QMessageBox
            # directly). The sampling + cap below keep it responsive; deferring
            # to a worker is left as a future improvement.
            by_dir = {}
            for fp in fits_files:
                d = os.path.dirname(fp)
                if d not in by_dir:
                    by_dir[d] = fp
            sample_files = list(by_dir.values())

            MAX_SAMPLE = 300  # cap headers read on very large trees
            if len(sample_files) > MAX_SAMPLE:
                sample_files = sample_files[:MAX_SAMPLE]

            from astropy.io import fits as pyfits

            scanned = 0
            seen_targets = set()  # track distinct targets seen (for reporting)

            for fp in sample_files:
                try:
                    hdr = pyfits.getheader(fp)

                    obj = str(hdr.get('OBJECT', '')).strip().upper()
                    if obj:
                        seen_targets.add(obj)

                    lat = lon = elev = None
                    for lat_key in ('SITELAT', 'OBSLAT', 'LAT-OBS', 'OBSGEO-B'):
                        if lat_key in hdr and hdr[lat_key] is not None:
                            try:
                                lat = float(hdr[lat_key])
                                break
                            except (ValueError, TypeError):
                                pass
                    for lon_key in ('SITELONG', 'OBSLONG', 'LONG-OBS', 'OBSGEO-L'):
                        if lon_key in hdr and hdr[lon_key] is not None:
                            try:
                                lon = float(hdr[lon_key])
                                break
                            except (ValueError, TypeError):
                                pass
                    for elev_key in ('SITEELEV', 'OBSELEV', 'ALT-OBS', 'OBSGEO-H'):
                        if elev_key in hdr and hdr[elev_key] is not None:
                            try:
                                elev = float(hdr[elev_key])
                                break
                            except (ValueError, TypeError):
                                pass
                    if lat is not None and lon is not None:
                        key = (round(lat, 4), round(lon, 4))
                        if key not in locations:
                            locations[key] = {'lat': key[0], 'lon': key[1],
                                              'elev': round(elev, 0) if elev else None,
                                              'targets': []}
                        if obj:
                            locations[key]['targets'].append(obj)
                    scanned += 1
                except Exception:
                    continue

            if not locations:
                QMessageBox.information(dialog,
                    self._tr("Auto-detect", "Auto-détection"),
                    self._tr(f"No location data found in {scanned} scanned files "
                             f"({len(seen_targets)} targets).\n"
                             "Your FITS files may not contain SITELAT/SITELONG headers.",
                             f"Aucune donnée de position trouvée dans {scanned} fichiers scannés "
                             f"({len(seen_targets)} cibles).\n"
                             "Vos fichiers FITS ne contiennent peut-être pas les headers SITELAT/SITELONG."))
                return

            # Sort by number of targets using this position (most used first)
            sorted_locs = sorted(locations.values(), key=lambda x: -len(x['targets']))

            if len(sorted_locs) == 1:
                loc = sorted_locs[0]
                lat_spin.setValue(loc['lat'])
                lon_spin.setValue(loc['lon'])
                if loc['elev'] is not None:
                    elev_spin.setValue(int(loc['elev']))
                n_tgt = len(loc['targets'])
                QMessageBox.information(dialog,
                    self._tr("Auto-detect", "Auto-détection"),
                    self._tr(f"Position found: {loc['lat']:.4f}, {loc['lon']:.4f}"
                             f" ({n_tgt} target{'s' if n_tgt > 1 else ''} scanned)",
                             f"Position trouvée : {loc['lat']:.4f}, {loc['lon']:.4f}"
                             f" ({n_tgt} cible{'s' if n_tgt > 1 else ''} scannée{'s' if n_tgt > 1 else ''})"))
            else:
                choice_dialog = QDialog(dialog)
                choice_dialog.setWindowTitle(self._tr(
                    "Choose Observatory Position",
                    "Choisir la Position de l'Observatoire"))
                choice_dialog.setMinimumWidth(450)
                cl = QVBoxLayout(choice_dialog)
                cl.addWidget(QLabel(self._tr(
                    f"Found {len(sorted_locs)} different positions ({len(seen_targets)} targets scanned):",
                    f"{len(sorted_locs)} positions différentes ({len(seen_targets)} cibles scannées) :")))

                from PyQt6.QtWidgets import QRadioButton, QButtonGroup
                btn_group = QButtonGroup(choice_dialog)
                for i, loc in enumerate(sorted_locs):
                    elev_str = f", {int(loc['elev'])}m" if loc['elev'] else ""
                    n_tgt = len(loc['targets'])
                    label = (f"{loc['lat']:.4f}, {loc['lon']:.4f}{elev_str}"
                             f"  ({n_tgt} target{'s' if n_tgt > 1 else ''})")
                    radio = QRadioButton(label)
                    if i == 0:
                        radio.setChecked(True)
                    btn_group.addButton(radio, i)
                    cl.addWidget(radio)

                btns = QDialogButtonBox(
                    QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
                btns.accepted.connect(choice_dialog.accept)
                btns.rejected.connect(choice_dialog.reject)
                cl.addWidget(btns)

                if choice_dialog.exec() == QDialog.DialogCode.Accepted:
                    idx = btn_group.checkedId()
                    if 0 <= idx < len(sorted_locs):
                        loc = sorted_locs[idx]
                        lat_spin.setValue(loc['lat'])
                        lon_spin.setValue(loc['lon'])
                        if loc['elev'] is not None:
                            elev_spin.setValue(int(loc['elev']))

        detect_btn.clicked.connect(_auto_detect_position)
        obs_form.addRow("", detect_btn)

        layout.addWidget(obs_group)

        # ── Performance ──
        perf_group = QGroupBox(self._tr("Performance", "Performance"))
        perf_form = QFormLayout(perf_group)

        workers_spin = QSpinBox()
        workers_spin.setRange(0, 64)
        workers_spin.setValue(self.config.get('system.workers', 0))
        workers_spin.setToolTip(self._tr("Number of parallel workers (0 = auto-detect based on CPU/RAM)", "Nombre de workers parallèles (0 = auto-détection selon CPU/RAM)"))
        perf_form.addRow(self._tr("Workers (0=auto):", "Workers (0=auto):"), workers_spin)

        batch_spin = QSpinBox()
        batch_spin.setRange(50, 10000)
        batch_spin.setSingleStep(100)
        batch_spin.setValue(self.config.get('system.batch_size', 1000))
        batch_spin.setToolTip(self._tr("Number of files to process per batch (higher = faster but more RAM)", "Nombre de fichiers par lot (plus élevé = plus rapide mais plus de RAM)"))
        perf_form.addRow(self._tr("Batch size:", "Taille lot:"), batch_spin)

        layout.addWidget(perf_group)

        # ── Compression ──
        comp_group = QGroupBox(self._tr("Compression Defaults (XISF)", "Compression par Défaut (XISF)"))
        comp_form = QFormLayout(comp_group)

        profile_combo = QComboBox()
        profiles = ['zlib_1', 'zlib_6', 'zlib_9', 'zstd_3', 'zstd_6', 'zstd_10', 'zstd_19', 'lz4', 'lz4_hc']
        current_profile = self.config.get('compression.default_profile', 'zlib_6')
        for p in profiles:
            profile_combo.addItem(p, p)
            if p == current_profile:
                profile_combo.setCurrentIndex(profile_combo.count() - 1)
        profile_combo.setToolTip(self._tr("Default compression profile for new compressions", "Profil de compression par défaut pour les nouvelles compressions"))
        comp_form.addRow(self._tr("Default profile:", "Profil par défaut:"), profile_combo)

        cb_delete = QCheckBox()
        cb_delete.setChecked(self.config.get('compression.delete_source', False))
        cb_delete.setToolTip(self._tr("Delete source files after successful compression", "Supprimer les fichiers source après compression réussie"))
        comp_form.addRow(self._tr("Delete source:", "Supprimer source:"), cb_delete)

        cb_verify = QCheckBox()
        cb_verify.setChecked(self.config.get('compression.verify_integrity', True))
        cb_verify.setToolTip(self._tr("Verify integrity with SHA-256 after compression", "Vérifier l'intégrité SHA-256 après compression"))
        comp_form.addRow(self._tr("Verify integrity:", "Vérifier intégrité:"), cb_verify)

        layout.addWidget(comp_group)

        # ── Analysis ──
        analysis_group = QGroupBox(self._tr("Analysis Defaults", "Analyse par Défaut"))
        analysis_form = QFormLayout(analysis_group)

        cb_simbad = QCheckBox()
        cb_simbad.setChecked(self.config.get('analysis.enable_simbad', True))
        cb_simbad.setToolTip(self._tr("Enable SIMBAD queries by default", "Activer les requêtes SIMBAD par défaut"))
        analysis_form.addRow(self._tr("SIMBAD:", "SIMBAD:"), cb_simbad)

        cb_platesolve = QCheckBox()
        cb_platesolve.setChecked(self.config.get('analysis.enable_plate_solving', False))
        cb_platesolve.setToolTip(self._tr("Enable plate solving by default", "Activer le plate solving par défaut"))
        analysis_form.addRow(self._tr("Plate solving:", "Plate solving :"), cb_platesolve)

        cb_weather = QCheckBox()
        cb_weather.setChecked(self.config.get('analysis.enable_weather_fetch', False))
        cb_weather.setToolTip(self._tr("Enable weather data fetch by default", "Activer la récupération météo par défaut"))
        analysis_form.addRow(self._tr("Weather:", "Météo:"), cb_weather)

        cb_duplicates = QCheckBox()
        cb_duplicates.setChecked(self.config.get('analysis.duplicate_detection', True))
        cb_duplicates.setToolTip(self._tr("Detect duplicate files during analysis", "Détecter les fichiers en double lors de l'analyse"))
        analysis_form.addRow(self._tr("Duplicate detection:", "Détection doublons:"), cb_duplicates)

        cb_graphs = QCheckBox()
        cb_graphs.setChecked(self.config.get('analysis.generate_graphs', True))
        cb_graphs.setToolTip(self._tr("Generate graphs and charts in analysis reports", "Générer des graphiques dans les rapports d'analyse"))
        analysis_form.addRow(self._tr("Generate graphs:", "Générer graphiques:"), cb_graphs)

        cb_latex = QCheckBox()
        cb_latex.setChecked(self.config.get('analysis.generate_latex', True))
        cb_latex.setToolTip(self._tr("Generate LaTeX/PDF report (requires LaTeX installed)", "Générer un rapport LaTeX/PDF (nécessite LaTeX installé)"))
        analysis_form.addRow(self._tr("LaTeX/PDF report:", "Rapport LaTeX/PDF:"), cb_latex)

        cb_csv = QCheckBox()
        cb_csv.setChecked(self.config.get('analysis.generate_csv', True))
        cb_csv.setToolTip(self._tr("Generate CSV export of analysis results", "Générer un export CSV des résultats d'analyse"))
        analysis_form.addRow(self._tr("CSV export:", "Export CSV:"), cb_csv)

        layout.addWidget(analysis_group)

        # ── File Naming Pattern ──
        naming_group = QGroupBox(self._tr("File Naming Pattern (NINA)", "Pattern Nom de Fichier (NINA)"))
        naming_form = QVBoxLayout(naming_group)

        naming_pattern_input = QLineEdit()
        default_pattern = "$IMAGETYPE$_$TARGETNAME$_$DATETIME$_$FILTER$_$BINNING$_$EXPOSURETIME$s_$ROTATORANGLE$deg_$SENSORTEMP$_$TELESCOPE$_$CAMERA$_$FRAMENR$"
        naming_pattern_input.setText(self.config.get('file_naming.pattern', default_pattern))
        naming_pattern_input.setToolTip(self._tr(
            "NINA-compatible filename pattern using tokens from FITS headers",
            "Pattern de nom de fichier compatible NINA utilisant les tokens des headers FITS"
        ))
        naming_form.addWidget(naming_pattern_input)

        tokens_label = QLabel(
            self._tr(
                "Tokens: $IMAGETYPE$ $TARGETNAME$ $DATETIME$ $FILTER$ $BINNING$ $EXPOSURETIME$ "
                "$ROTATORANGLE$ $SENSORTEMP$ $TELESCOPE$ $CAMERA$ $FRAMENR$ $GAIN$ $OFFSET$",
                "Tokens: $IMAGETYPE$ $TARGETNAME$ $DATETIME$ $FILTER$ $BINNING$ $EXPOSURETIME$ "
                "$ROTATORANGLE$ $SENSORTEMP$ $TELESCOPE$ $CAMERA$ $FRAMENR$ $GAIN$ $OFFSET$"
            ))
        tokens_label.setStyleSheet("color: #8b95b0; font-size: 9pt;")
        tokens_label.setWordWrap(True)
        naming_form.addWidget(tokens_label)

        layout.addWidget(naming_group)

        # ── Bug Reporting ──
        bug_group = QGroupBox(self._tr("Bug Reporting", "Rapports de Bugs"))
        bug_form = QFormLayout(bug_group)

        cb_bugs = QCheckBox()
        try:
            import reporting as _rep
            cb_bugs.setChecked(_rep.consentement() is True)
        except Exception:
            cb_bugs.setChecked(False)
        cb_bugs.setToolTip(self._tr("Send anonymous crash reports to help improve AstroManager", "Envoyer des rapports de crash anonymes pour améliorer AstroManager"))
        bug_form.addRow(self._tr("Enable:", "Activer:"), cb_bugs)

        layout.addWidget(bug_group)

        layout.addStretch()
        scroll.setWidget(scroll_widget)
        main_layout.addWidget(scroll)

        # ── Buttons ──
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        main_layout.addWidget(buttons)

        if dialog.exec() == QDialog.DialogCode.Accepted:
            # Save all settings
            self.config.set('application.language', lang_combo.currentData())
            self.config.set('application.check_updates_on_startup', cb_updates.isChecked())
            self.config.set('observatory.latitude', lat_spin.value())
            self.config.set('observatory.longitude', lon_spin.value())
            self.config.set('observatory.elevation_m', elev_spin.value())
            self.config.set('observatory.timezone', tz_input.text().strip())
            self.config.set('system.workers', workers_spin.value())
            self.config.set('system.batch_size', batch_spin.value())
            self.config.set('compression.default_profile', profile_combo.currentData())
            self.config.set('compression.delete_source', cb_delete.isChecked())
            self.config.set('compression.verify_integrity', cb_verify.isChecked())
            self.config.set('analysis.enable_simbad', cb_simbad.isChecked())
            self.config.set('analysis.enable_plate_solving', cb_platesolve.isChecked())
            self.config.set('analysis.enable_weather_fetch', cb_weather.isChecked())
            self.config.set('analysis.duplicate_detection', cb_duplicates.isChecked())
            self.config.set('analysis.generate_graphs', cb_graphs.isChecked())
            self.config.set('analysis.generate_latex', cb_latex.isChecked())
            self.config.set('analysis.generate_csv', cb_csv.isChecked())
            self._set_auto_report(cb_bugs.isChecked())
            try:
                self.auto_report_action.setChecked(cb_bugs.isChecked())
            except Exception:
                pass
            self.config.set('file_naming.pattern', naming_pattern_input.text().strip())
            self.config.save_config()

            QMessageBox.information(self,
                self._tr("Settings", "Réglages"),
                self._tr("Settings saved. Some changes require a restart.",
                         "Réglages sauvegardés. Certains changements nécessitent un redémarrage."))

    def _export_history(self):
        """Export observation history via the history tab"""
        if hasattr(self, 'history_tab'):
            self.history_tab._export_json()

    def _import_history(self):
        """Import observation history via the history tab"""
        if hasattr(self, 'history_tab'):
            self.history_tab._import_json()

    def _show_user_guide(self):
        """Show comprehensive user guide dialog"""
        dialog = QDialog(self)
        dialog.setWindowTitle(self._tr("User Guide", "Guide Utilisateur"))
        dialog.setMinimumSize(650, 550)
        layout = QVBoxLayout(dialog)

        text = QTextEdit()
        text.setReadOnly(True)
        font = QFont("Segoe UI", 10)
        font.setStyleHint(QFont.StyleHint.SansSerif)
        text.setFont(font)

        if self.lang == 'fr':
            text.setHtml("""
            <h2>Guide Utilisateur AstroManager</h2>
            <h3>1. Analyse (onglet principal)</h3>
            <ul>
                <li><b>Sélection dossier :</b> Choisissez le dossier contenant vos fichiers FITS/XISF</li>
                <li><b>SIMBAD :</b> Résout les noms d'objets (M31 = NGC 224) et fusionne automatiquement</li>
                <li><b>Plate solving :</b> Détecte les réducteurs focaux via ASTAP</li>
                <li><b>Solve all lights :</b> Résout en masse tous les LIGHT bruts non résolus (FITS/XISF/FITS.FZ) et écrit la solution WCS dans les headers. Ignore automatiquement les fichiers traités par PixInsight, les masters, et les frames de calibration (Dark/Flat/Bias)</li>
                <li><b>Météo :</b> Récupère les conditions météo historiques pour chaque nuit</li>
                <li><b>Workers :</b> 0 = auto-détection optimale selon votre CPU/RAM/disque</li>
                <li><b>Sorties :</b> Graphiques, rapport PDF/LaTeX, miniatures, CSV AstroBin</li>
            </ul>
            <h3>2. Compression</h3>
            <ul>
                <li><b>Profils :</b> zlib (universel), zstd (haute compression), lz4 (ultra-rapide)</li>
                <li><b>Formats :</b> FITS → XISF, FITS → FITS.FZ (RICE), et inversement</li>
                <li><b>Intégrité :</b> Vérification SHA-256 optionnelle après compression</li>
            </ul>
            <h3>3. Éditeur Headers</h3>
            <ul>
                <li><b>Édition en masse :</b> Modifiez les headers FITS/XISF de centaines de fichiers</li>
                <li><b>Catégories :</b> Acquisition, Caméra, Filtre, Image, Télescope, etc.</li>
                <li><b>Pattern NINA :</b> Générateur de pattern de nom de fichier compatible NINA</li>
                <li><b>Renommage auto :</b> Après modification des headers, proposition automatique de renommer les fichiers selon le pattern NINA configuré</li>
            </ul>
            <h3>4. Gestion Flats</h3>
            <ul>
                <li><b>Scan :</b> Détecte et groupe les flat frames par setup/filtre/date</li>
                <li><b>Couverture :</b> Vérifie que chaque combinaison a assez de flats</li>
            </ul>
            <h3>5. Analyse Qualité (⭐ Qualité)</h3>
            <ul>
                <li><b>Détection d'étoiles :</b> Algorithme automatique sur chaque frame FITS/XISF</li>
                <li><b>Fitting PSF :</b> Moffat 2D elliptique avec fallback Gaussien pour chaque étoile</li>
                <li><b>Métriques par frame :</b> FWHM, HFR, excentricité, SNR, nombre d'étoiles, bruit de fond</li>
                <li><b>Score qualité 0-100 :</b> Composite pondéré (FWHM 35%, excentricité 20%, SNR 20%, étoiles 15%, rondeur 10%)</li>
                <li><b>Rejet automatique :</b> Suggestions de rejet basées sur des seuils configurables</li>
                <li><b>Détection de traînées :</b> Test de Rayleigh R² pour détecter les satellites/avions</li>
                <li><b>Carte d'étoiles :</b> Double-clic sur un frame pour visualiser les étoiles détectées</li>
                <li><b>Export :</b> Liste de fichiers acceptés (.txt) et rapport complet (.csv)</li>
            </ul>
            <h3>6. Export WBPP (📦 Export WBPP)</h3>
            <ul>
                <li><b>Organisation :</b> Structure de dossiers prête pour PixInsight WBPP</li>
                <li><b>Templates :</b> Tokens configurables ({OBJECT}, {FILTER}, {IMAGETYP}, {DATE}, {CAMERA})</li>
                <li><b>Calibrations :</b> Matching automatique Darks/Flats/Biases par caméra, température, filtre</li>
                <li><b>Scoring :</b> Score de qualité 0-1 pour chaque correspondance de calibration</li>
                <li><b>Aperçu :</b> Visualisation de l'arborescence avant export</li>
                <li><b>Modes :</b> Copie, lien symbolique, ou aperçu seul</li>
            </ul>
            <h3>7. Suivi Cibles</h3>
            <ul>
                <li><b>Historique :</b> Temps d'observation par cible au fil du temps</li>
                <li><b>Prévisions :</b> Météo et visibilité des cibles pour les prochaines nuits</li>
            </ul>
            <h3>8. Carte du Ciel (🌌 Carte du Ciel)</h3>
            <ul>
                <li><b>Projection Aitoff/Mollweide :</b> Carte céleste interactive de toutes vos cibles</li>
                <li><b>Couleurs :</b> Par type d'objet (galaxie, nébuleuse, amas...), filtre, ou temps d'intégration</li>
                <li><b>Taille :</b> Proportionnelle au temps d'intégration total par cible</li>
                <li><b>Voie Lactée :</b> Bande galactique semi-transparente (activable)</li>
                <li><b>Interactif :</b> Survol = info cible, clic = sélection</li>
                <li><b>Export :</b> PNG haute résolution (200 DPI)</li>
            </ul>
            <h3>9. Calendrier (📅 Calendrier)</h3>
            <ul>
                <li><b>Vue mensuelle :</b> Grille calendrier avec données de session par jour</li>
                <li><b>Vue annuelle :</b> Heatmap GitHub-style (52 semaines × 7 jours)</li>
                <li><b>Statistiques :</b> Nuits d'imagerie, intégration totale, meilleur mois, plus longue série</li>
                <li><b>Détails :</b> Clic sur un jour pour voir le détail par cible/filtre/télescope</li>
                <li><b>Export :</b> PNG du calendrier</li>
            </ul>
            <h3>10. Historique & Statistiques</h3>
            <ul>
                <li><b>Tableau de bord :</b> Statistiques globales (cibles, intégration, nuits, HFR)</li>
                <li><b>Classement cibles :</b> Cibles triées par temps d'intégration</li>
                <li><b>Filtres :</b> Statistiques par filtre (temps, images, HFR moyen)</li>
                <li><b>Équipement :</b> Statistiques par télescope, caméra et setup</li>
                <li><b>Temporel :</b> Statistiques mensuelles, annuelles, par jour de la semaine</li>
                <li><b>Meilleures nuits :</b> Classement par qualité (HFR) ou productivité</li>
                <li><b>Export/Import :</b> JSON (complet) ou CSV (tableur) pour sauvegarde et partage</li>
                <li><b>Sauvegarde auto :</b> Base de données sauvegardée automatiquement à la fermeture</li>
            </ul>
            <h3>11. Base de Données</h3>
            <ul>
                <li><b>Caméras :</b> 1 600+ capteurs avec specs (pixel, bruit, QE, résolution)</li>
                <li><b>Télescopes :</b> 3 900+ modèles avec ouverture, focale, rapport f/</li>
                <li><b>Filtres :</b> 1 600+ filtres avec longueur d'onde et bande passante</li>
                <li><b>Cibles :</b> 32 900+ objets astronomiques (Messier, NGC, IC, Arp, etc.)</li>
                <li><b>Recherche :</b> Recherche par nom + filtre par marque/type/catalogue</li>
            </ul>
            <h3>12. Espace Disque</h3>
            <ul>
                <li><b>Analyse :</b> Répartition FITS/XISF/FZ et espace utilisé</li>
                <li><b>Organisation :</b> Organiser les fichiers par type/date/cible avec des presets</li>
            </ul>
            <h3>13. Exécutable Autonome (.exe)</h3>
            <ul>
                <li><b>Windows :</b> Lancez <code>build.bat</code> pour créer <code>dist\\AstroManager\\AstroManager.exe</code></li>
                <li><b>Linux / macOS :</b> Lancez <code>./build.sh</code> pour créer <code>dist/AstroManager/AstroManager</code></li>
                <li><b>Prérequis :</b> PyInstaller (<code>pip install pyinstaller</code>)</li>
                <li><b>Données :</b> Configuration et base de données restent dans le répertoire du projet</li>
                <li><b>Multiplateforme :</b> Fonctionne sur Windows, Linux et macOS</li>
            </ul>
            <h3>14. Mises à jour</h3>
            <ul>
                <li><b>Automatique :</b> Vérifie les nouvelles versions au démarrage (opt-in dans Réglages)</li>
                <li><b>Manuel :</b> Aide > Vérifier les mises à jour</li>
                <li><b>Ignorer :</b> Bouton « Ignorer cette version » pour ne plus être notifié</li>
                <li><b>Fréquence :</b> Un seul appel HTTPS vers GitHub, max une fois par 24h</li>
            </ul>
            <h3>15. Analytique N.I.N.A. (📊 Analytique)</h3>
            <ul>
                <li><b>Import CSV :</b> Parcourir un dossier de sessions N.I.N.A. — importe récursivement ImageMetaData.csv et WeatherData.csv</li>
                <li><b>Efficacité :</b> Graphique barres comparant heures d'obscurité astronomique vs temps d'intégration par nuit</li>
                <li><b>Corrélations :</b> Nuage de points X/Y (température, humidité, vent vs HFR, FWHM, excentricité) avec régression linéaire, Pearson r, Spearman ρ, R², bande de confiance 95%</li>
                <li><b>Séries temporelles :</b> Médiane nocturne d'une métrique avec moyennes mobiles 7j et 30j</li>
                <li><b>Équipement :</b> Statistiques par combinaison télescope+caméra+filtre (HFR, FWHM, excentricité médians)</li>
                <li><b>Notes de session :</b> Notes texte par date d'observation, associées à une cible ou générales</li>
            </ul>
            <h3>16. Visionneuse d'Images (🔭 Visionneuse)</h3>
            <ul>
                <li><b>Navigateur :</b> Scanne un dossier pour les fichiers FITS/XISF, tri par nom/FWHM/étoiles, navigation clavier et molette</li>
                <li><b>Affichage :</b> pyqtgraph (GPU) ou matplotlib, zoom/pan, valeur pixel sous le curseur</li>
                <li><b>Autostretch STF :</b> Screen Transfer Function style PixInsight — percentile 0.05-99.95%, MAD shadow clip, MTF midtone</li>
                <li><b>Carte FWHM :</b> Détection d'étoiles + fitting Moffat 2D elliptique, heatmap vert→rouge avec contours, régression Nadaraya-Watson</li>
                <li><b>Inspecteur de coins :</b> Grille 3×3 de crops 100% (TL/Top/TR/Left/Center/Right/BL/Bottom/BR) avec statistiques FWHM par cellule</li>
                <li><b>Overlay étoiles :</b> Cercles colorés par qualité FWHM sur l'image</li>
                <li><b>Headers :</b> Ctrl+H pour voir tous les mots-clés FITS/XISF dans un dialogue modal</li>
                <li><b>Cache :</b> LRU 5 images + prefetch ±2 voisins pour navigation fluide</li>
            </ul>
            <h3>17. Coupe Transversale (📐 Coupe Transversale)</h3>
            <ul>
                <li><b>Double visionneuse :</b> Chargez deux images FITS/XISF côte à côte pour comparaison</li>
                <li><b>Profil de ligne :</b> Tracez une ligne sur l'image 1, miroir automatique sur l'image 2, courbes d'intensité superposées</li>
                <li><b>Modes couleur :</b> Luminance (BT.709), Rouge, Vert, Bleu, ou RGB complet</li>
                <li><b>Histogrammes :</b> 256 bins, échelle log, médianes marquées pour chaque image</li>
                <li><b>Atténuation filtre :</b> Sélection interactive régions signal/fond, test Welch t, atténuation %, Cohen's d, SNR photon et flux, facteur d'exposition</li>
                <li><b>Alignement auto :</b> Registration par étoiles via astroalign avec diagnostic (décalage, rotation)</li>
                <li><b>Export CSV :</b> Profils d'intensité et histogrammes exportables</li>
            </ul>
            <h3>Raccourcis</h3>
            <p>Ctrl+, = Réglages | Ctrl+Q = Quitter | Ctrl+` = Console | Ctrl+H = Headers | F1 = Aide</p>
            """)
        else:
            text.setHtml("""
            <h2>AstroManager User Guide</h2>
            <h3>1. Analysis (main tab)</h3>
            <ul>
                <li><b>Folder selection:</b> Choose the folder containing your FITS/XISF files</li>
                <li><b>SIMBAD:</b> Resolves object names (M31 = NGC 224) and auto-merges</li>
                <li><b>Plate solving:</b> Detects focal reducers via ASTAP</li>
                <li><b>Solve all lights:</b> Batch-solve all unsolved raw LIGHT frames (FITS/XISF/FITS.FZ) and write WCS solution to headers. Automatically skips PixInsight processed files, masters, and calibration frames (Dark/Flat/Bias)</li>
                <li><b>Weather:</b> Fetches historical weather data for each observation night</li>
                <li><b>Workers:</b> 0 = optimal auto-detection based on CPU/RAM/disk</li>
                <li><b>Outputs:</b> Graphs, PDF/LaTeX report, thumbnails, AstroBin CSV</li>
            </ul>
            <h3>2. Compression</h3>
            <ul>
                <li><b>Profiles:</b> zlib (universal), zstd (high compression), lz4 (ultra-fast)</li>
                <li><b>Formats:</b> FITS → XISF, FITS → FITS.FZ (RICE), and reverse</li>
                <li><b>Integrity:</b> Optional SHA-256 verification after compression</li>
            </ul>
            <h3>3. Header Editor</h3>
            <ul>
                <li><b>Mass editing:</b> Modify FITS/XISF headers for hundreds of files at once</li>
                <li><b>Categories:</b> Acquisition, Camera, Filter, Image, Telescope, etc.</li>
                <li><b>NINA pattern:</b> NINA-compatible filename pattern generator</li>
                <li><b>Auto-rename:</b> After header changes, automatically proposes renaming files to match the configured NINA pattern</li>
            </ul>
            <h3>4. Flat Management</h3>
            <ul>
                <li><b>Scan:</b> Detect and group flat frames by setup/filter/date</li>
                <li><b>Coverage:</b> Verify each combination has enough flats</li>
            </ul>
            <h3>5. Quality Analysis (⭐ Quality)</h3>
            <ul>
                <li><b>Star detection:</b> Automatic algorithm on each FITS/XISF frame</li>
                <li><b>PSF fitting:</b> 2D elliptical Moffat with Gaussian fallback for each star</li>
                <li><b>Per-frame metrics:</b> FWHM, HFR, eccentricity, SNR, star count, background noise</li>
                <li><b>Quality score 0-100:</b> Weighted composite (FWHM 35%, eccentricity 20%, SNR 20%, stars 15%, roundness 10%)</li>
                <li><b>Auto-reject:</b> Rejection suggestions based on configurable thresholds</li>
                <li><b>Trail detection:</b> Rayleigh R² test for satellite/aircraft trails</li>
                <li><b>Star map:</b> Double-click a frame to visualize detected stars</li>
                <li><b>Export:</b> Accepted file list (.txt) and full report (.csv)</li>
            </ul>
            <h3>6. WBPP Export (📦 WBPP Export)</h3>
            <ul>
                <li><b>Organization:</b> Folder structure ready for PixInsight WBPP</li>
                <li><b>Templates:</b> Configurable tokens ({OBJECT}, {FILTER}, {IMAGETYP}, {DATE}, {CAMERA})</li>
                <li><b>Calibrations:</b> Auto-matching Darks/Flats/Biases by camera, temperature, filter</li>
                <li><b>Scoring:</b> Quality score 0-1 for each calibration match</li>
                <li><b>Preview:</b> Folder tree visualization before export</li>
                <li><b>Modes:</b> Copy, symlink, or preview-only</li>
            </ul>
            <h3>7. Target Tracking</h3>
            <ul>
                <li><b>History:</b> Observation time per target over time</li>
                <li><b>Forecast:</b> Weather and target visibility for upcoming nights</li>
            </ul>
            <h3>8. Sky Chart (🌌 Sky Chart)</h3>
            <ul>
                <li><b>Aitoff/Mollweide projection:</b> Interactive celestial map of all your targets</li>
                <li><b>Colors:</b> By object type (galaxy, nebula, cluster...), filter, or integration time</li>
                <li><b>Size:</b> Proportional to total integration time per target</li>
                <li><b>Milky Way:</b> Semi-transparent galactic band (toggleable)</li>
                <li><b>Interactive:</b> Hover = target info, click = selection</li>
                <li><b>Export:</b> High-resolution PNG (200 DPI)</li>
            </ul>
            <h3>9. Calendar (📅 Calendar)</h3>
            <ul>
                <li><b>Monthly view:</b> Calendar grid with session data per day</li>
                <li><b>Yearly view:</b> GitHub-style heatmap (52 weeks × 7 days)</li>
                <li><b>Statistics:</b> Imaging nights, total integration, best month, longest streak</li>
                <li><b>Details:</b> Click a day to see per-target/filter/telescope breakdown</li>
                <li><b>Export:</b> Calendar as PNG</li>
            </ul>
            <h3>10. History & Statistics</h3>
            <ul>
                <li><b>Dashboard:</b> Global stats (targets, integration, nights, HFR)</li>
                <li><b>Target Rankings:</b> Targets sorted by integration time</li>
                <li><b>Filters:</b> Per-filter stats (time, frames, average HFR)</li>
                <li><b>Equipment:</b> Stats per telescope, camera, and setup</li>
                <li><b>Temporal:</b> Monthly, yearly, day-of-week statistics</li>
                <li><b>Best Nights:</b> Ranked by quality (HFR) or productivity</li>
                <li><b>Export/Import:</b> JSON (complete) or CSV (spreadsheet) for backup and sharing</li>
                <li><b>Auto-save:</b> Database automatically backed up on exit</li>
            </ul>
            <h3>11. Database Browser</h3>
            <ul>
                <li><b>Cameras:</b> 1,600+ sensors with specs (pixel size, noise, QE, resolution)</li>
                <li><b>Telescopes:</b> 3,900+ models with aperture, focal length, f-ratio</li>
                <li><b>Filters:</b> 1,600+ filters with wavelength and bandwidth</li>
                <li><b>Targets:</b> 32,900+ astronomical objects (Messier, NGC, IC, Arp, etc.)</li>
                <li><b>Search:</b> Search by name + filter by brand/type/catalog</li>
            </ul>
            <h3>12. Disk Space</h3>
            <ul>
                <li><b>Analysis:</b> FITS/XISF/FZ breakdown and space usage</li>
                <li><b>Organization:</b> Organize files by type/date/target with presets</li>
            </ul>
            <h3>13. Standalone Executable (.exe)</h3>
            <ul>
                <li><b>Windows:</b> Run <code>build.bat</code> to create <code>dist\\AstroManager\\AstroManager.exe</code></li>
                <li><b>Linux / macOS:</b> Run <code>./build.sh</code> to create <code>dist/AstroManager/AstroManager</code></li>
                <li><b>Prerequisite:</b> PyInstaller (<code>pip install pyinstaller</code>)</li>
                <li><b>Data:</b> Configuration and database remain in the project directory</li>
                <li><b>Cross-platform:</b> Works on Windows, Linux, and macOS</li>
            </ul>
            <h3>14. Updates</h3>
            <ul>
                <li><b>Automatic:</b> Checks for new versions on startup (opt-in via Settings)</li>
                <li><b>Manual:</b> Help > Check for Updates</li>
                <li><b>Skip:</b> "Skip This Version" button to dismiss specific releases</li>
                <li><b>Frequency:</b> Single HTTPS call to GitHub, max once per 24 hours</li>
            </ul>
            <h3>15. N.I.N.A. Analytics (📊 Analytics)</h3>
            <ul>
                <li><b>CSV Import:</b> Browse a N.I.N.A. session folder — recursively imports ImageMetaData.csv and WeatherData.csv</li>
                <li><b>Efficiency:</b> Bar chart comparing astronomical dark hours vs integration time per night</li>
                <li><b>Correlations:</b> X/Y scatter plot (temperature, humidity, wind vs HFR, FWHM, eccentricity) with linear regression, Pearson r, Spearman ρ, R², 95% confidence band</li>
                <li><b>Time Series:</b> Nightly median of a selected metric with 7-day and 30-day moving averages</li>
                <li><b>Equipment:</b> Performance stats per telescope+camera+filter combination (median HFR, FWHM, eccentricity)</li>
                <li><b>Session Notes:</b> Per-date text notes associated with a target or general session notes</li>
            </ul>
            <h3>16. Image Viewer (🔭 Image Viewer)</h3>
            <ul>
                <li><b>File browser:</b> Scan a folder for FITS/XISF files, sort by name/FWHM/star count, keyboard and scroll navigation</li>
                <li><b>Display:</b> pyqtgraph (GPU) or matplotlib fallback, zoom/pan, pixel value under cursor</li>
                <li><b>STF Autostretch:</b> PixInsight-style Screen Transfer Function — percentile 0.05-99.95%, MAD shadow clip, MTF midtone transfer</li>
                <li><b>FWHM Heatmap:</b> Star detection + 2D elliptical Moffat fitting, green-to-red overlay with contour lines, Nadaraya-Watson regression</li>
                <li><b>Corner Inspector:</b> 3×3 grid of 100% crops (TL/Top/TR/Left/Center/Right/BL/Bottom/BR) with per-cell FWHM statistics</li>
                <li><b>Star Overlay:</b> Circles colored by FWHM quality on the image</li>
                <li><b>Headers:</b> Ctrl+H to view all FITS/XISF keywords in a modal dialog</li>
                <li><b>Cache:</b> LRU 5 images + prefetch ±2 neighbors for smooth navigation</li>
            </ul>
            <h3>17. Cross-Section (📐 Cross-Section)</h3>
            <ul>
                <li><b>Dual viewer:</b> Load two FITS/XISF images side by side for comparison</li>
                <li><b>Line profile:</b> Draw a line on image 1, auto-mirrored on image 2, overlay intensity curves</li>
                <li><b>Color modes:</b> Luminance (BT.709), Red, Green, Blue, or full RGB</li>
                <li><b>Histograms:</b> 256 bins, log scale, median markers for each image</li>
                <li><b>Filter attenuation:</b> Interactive signal/background region selection, Welch t-test, attenuation %, Cohen's d, photon & flux SNR, exposure factor</li>
                <li><b>Auto-align:</b> Star-based registration via astroalign with diagnostic (shift, rotation)</li>
                <li><b>CSV Export:</b> Intensity profiles and histograms exportable</li>
            </ul>
            <h3>Shortcuts</h3>
            <p>Ctrl+, = Settings | Ctrl+Q = Quit | Ctrl+` = Console | Ctrl+H = Headers | F1 = Help</p>
            """)

        layout.addWidget(text)
        close_btn = QPushButton(self._tr("Close", "Fermer"))
        close_btn.clicked.connect(dialog.accept)
        layout.addWidget(close_btn)
        dialog.exec()

    def _show_shortcuts(self):
        """Show keyboard shortcuts dialog"""
        shortcuts = [
            ("Ctrl+O", self._tr("Open folder", "Ouvrir un dossier")),
            ("Ctrl+,", self._tr("Open Settings", "Ouvrir Réglages")),
            ("Ctrl+Q", self._tr("Quit application", "Quitter l'application")),
            ("Ctrl+`", self._tr("Toggle console panel", "Basculer panneau console")),
            ("F1", self._tr("Open user guide", "Ouvrir le guide utilisateur")),
        ]
        rows = "".join(
            f"<tr><td style='padding:4px 12px 4px 0;'><code>{key}</code></td><td>{desc}</td></tr>"
            for key, desc in shortcuts
        )
        QMessageBox.information(self,
            self._tr("Keyboard Shortcuts", "Raccourcis Clavier"),
            f"<h3>{self._tr('Keyboard Shortcuts', 'Raccourcis Clavier')}</h3>"
            f"<table>{rows}</table>")

    def closeEvent(self, event):
        """Handle window close - check for running analysis"""
        # Check if analysis is running
        if hasattr(self, 'analysis_tab') and self.analysis_tab.is_running():
            reply = QMessageBox.question(self,
                self._tr("Confirm Exit", "Confirmer la Fermeture"),
                self._tr(
                    "An analysis is currently running.\nAre you sure you want to exit?",
                    "Une analyse est en cours d'exécution.\nÊtes-vous sûr de vouloir quitter?"
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No
            )
            if reply == QMessageBox.StandardButton.No:
                event.ignore()
                return
            # Stop the worker
            self.analysis_tab._stop_analysis()

        # Save window geometry
        try:
            self.config.set('ui.window_width', self.width())
            self.config.set('ui.window_height', self.height())
            self.config.set('ui.last_tab', self._current_tab_attr())
            self.config.save_config()
        except Exception:
            pass

        # Auto-save: backup database on exit
        try:
            from core.database import get_db
            db = get_db()
            backup_path = db.backup_database()
            if backup_path:
                signals.history_auto_saved.emit()
                logger.info(f"Auto-save: database backed up to {backup_path}")
        except Exception as e:
            logger.warning(f"Auto-save backup failed: {e}")

        # WAL checkpoint + close DB connection
        try:
            from core.database import get_db
            db = get_db()
            db.checkpoint()
            db.close_connection()
        except Exception as e:
            logger.warning(f"WAL checkpoint failed: {e}")

        event.accept()


def create_application():
    """Create and configure the Qt application"""
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)

    app.setApplicationName("AstroManager")
    app.setApplicationVersion(__version__)

    # Verrou nommé lu par l'installeur Inno (AppMutex = <nom_fichier>EnCours) :
    # installer par-dessus une application ouverte ne remplacerait pas les
    # fichiers en cours d'utilisation, et annoncerait pourtant « terminé ».
    if sys.platform == 'win32':
        try:
            import ctypes
            app._mutex_installeur = ctypes.windll.kernel32.CreateMutexW(
                None, False, 'AstroManagerEnCours')
        except Exception:
            pass

    # Set application icon (taskbar + window)
    if getattr(sys, 'frozen', False):
        _base = sys._MEIPASS
    else:
        _base = os.path.dirname(os.path.dirname(__file__))
    icon_path = os.path.join(_base, 'assets', 'icon.png')
    if os.path.isfile(icon_path):
        app.setWindowIcon(QIcon(icon_path))

    # Apparence figée (Fusion, palette complète, police embarquée) et vrais
    # explorateurs de fichiers sous Linux — kit commun, interface_kit.py
    apply_fixed_style(app)

    return app


def main():
    """Main entry point for AstroManager GUI"""
    app = create_application()

    # Initialize core services
    config = None
    try:
        from core.config import get_config
        from core.database import get_db
        config = get_config()
        db = get_db()
        db.backup_database()
    except Exception as e:
        logger.error(f"Core initialization failed: {e}")

    window = AstroManagerWindow()
    window.show()

    try:
        import updater
        installe = bool(updater.is_packaged())
    except Exception:
        installe = False

    # Raccourci sur le bureau : seulement depuis les sources. Installée,
    # l'application a déjà le sien (installeur Windows, installer.sh sous
    # Linux, dossier Applications sous macOS).
    if not installe:
        from shortcut_helper import offer_shortcut
        offer_shortcut("AstroManager", "astromanager.py", "assets/icon.ico",
                       get_config=lambda k: config.get(k) if config else None,
                       set_config=lambda k, v: (config.set(k, v), config.save_config()) if config else None)

    # Accord pour l'envoi automatique des rapports (premier lancement), puis
    # preuve de vie ; et recherche silencieuse des mises à jour 3 s après
    # l'ouverture, seulement pour une version installée.
    QTimer.singleShot(1200, window._ask_report_consent)
    if installe and (not config or config.get('application.check_updates_on_startup', True)):
        QTimer.singleShot(3000, lambda: window._check_for_updates(silent=True))

    # Vigie anti-gel : un fil graphique bloqué ne laisse sinon aucune trace ;
    # la pile capturée nomme l'opération fautive.
    try:
        import reporting
        vigie = reporting.Vigie(seuil=10.0, periode=2.0)
        vigie.demarrer()
        minuteur = QTimer(window)
        minuteur.timeout.connect(vigie.battre)
        # 1 s, plus court que la période de la vigie (2 s) : son premier
        # contrôle trouve déjà un battement.
        minuteur.start(1000)
        window._vigie, window._vigie_timer = vigie, minuteur
    except Exception:
        pass

    return app.exec()


if __name__ == '__main__':
    sys.exit(main())
