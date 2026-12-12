"""Hoofdvenster van Interieur Render."""
from __future__ import annotations

import dataclasses
import shutil
import time
from pathlib import Path

from PySide6.QtCore import QByteArray, QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication, QIcon, QImage, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QFrame, QScrollArea,
    QGroupBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
    QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSpinBox, QSplitter, QTabWidget, QTextEdit,
    QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from . import store
from .config import PROJECTS_DIR, Settings, build_prompt
from .enhancer import PromptEnhancer
from .generator import Generator, Job, missing_files, output_size, prepare_ref
from .store import Node, Project

IMG_FILTER = "Afbeeldingen (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff);;Alle bestanden (*)"
IMG_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}


class ImageView(QLabel):
    def __init__(self):
        super().__init__("Kies een SketchUp-beeld en klik op Render")
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumSize(360, 300)
        self.setStyleSheet("background:#202020;color:#aaa;")
        self._img: QImage | None = None

    def set_image(self, img: QImage | None, text: str = ""):
        self._img = img
        if img is None:
            self.clear()
            self.setText(text or "Geen beeld")
        else:
            self._rescale()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._rescale()

    def _rescale(self):
        if self._img is not None:
            pm = QPixmap.fromImage(self._img)
            self.setPixmap(pm.scaled(self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))


class ImageList(QListWidget):
    """Miniaturen van invoerbeelden; sleep bestanden erin of gebruik de knop."""

    def __init__(self, project_getter, single: bool = False, height: int = 96):
        super().__init__()
        self.get_project = project_getter
        self.single = single
        self.names: list[str] = []
        self.on_change = lambda: None
        self.setViewMode(QListWidget.IconMode)
        self.setIconSize(QSize(height - 16, height - 16))
        self.setResizeMode(QListWidget.Adjust)
        self.setMovement(QListWidget.Static)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setAcceptDrops(True)
        self.setFixedHeight(height + 12)
        self.setToolTip("Sleep afbeeldingen hierheen. Delete verwijdert de geselecteerde.")

    def set_names(self, names: list[str]):
        self.names = list(names)
        self._refresh()

    def _refresh(self):
        self.clear()
        proj: Project = self.get_project()
        for n in self.names:
            p = proj.input_path(n)
            if not p.exists():
                continue
            it = QListWidgetItem(QIcon(QPixmap(str(p)).scaled(
                self.iconSize(), Qt.KeepAspectRatio, Qt.SmoothTransformation)), "")
            it.setData(Qt.UserRole, n)
            it.setToolTip(n)
            self.addItem(it)

    def add_files(self, paths: list[Path]):
        proj: Project = self.get_project()
        for p in paths:
            if p.suffix.lower() not in IMG_EXT or not p.is_file():
                continue
            name = proj.import_image(p)
            if self.single:
                self.names = [name]
                break
            if name not in self.names:
                self.names.append(name)
        self._refresh()
        self.on_change()

    def pick(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Kies afbeelding(en)", "", IMG_FILTER)
        self.add_files([Path(f) for f in files])

    def remove_selected(self):
        for it in self.selectedItems():
            n = it.data(Qt.UserRole)
            if n in self.names:
                self.names.remove(n)
        self._refresh()
        self.on_change()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Delete:
            self.remove_selected()
        else:
            super().keyPressEvent(e)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        e.acceptProposedAction()

    def dropEvent(self, e):
        self.add_files([Path(u.toLocalFile()) for u in e.mimeData().urls() if u.isLocalFile()])
        e.acceptProposedAction()


def input_group(title: str, widget: ImageList, hint: str) -> QGroupBox:
    box = QGroupBox(title)
    lay = QVBoxLayout(box)
    lay.setContentsMargins(6, 6, 6, 6)
    lay.setSpacing(3)
    row = QHBoxLayout()
    add = QPushButton("+ Toevoegen" if not widget.single else "Kies...")
    add.clicked.connect(widget.pick)
    rem = QPushButton("Verwijder")
    rem.clicked.connect(widget.remove_selected)
    h = QLabel(hint)
    h.setStyleSheet("color:#888;")
    row.addWidget(add)
    row.addWidget(rem)
    row.addWidget(h, 1)
    lay.addLayout(row)
    lay.addWidget(widget)
    return box


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Interieur Render")
        self.resize(1500, 920)
        self.settings = Settings.load()
        self.project: Project | None = None
        self.nodes: list[Node] = []
        self.generator = Generator(self)
        self.enhancer = PromptEnhancer(self)
        self._queue = 0
        self._after_enhance = False
        self._current: Node | None = None
        self._thumbs: dict[str, QIcon] = {}
        self._build_ui()
        self._connect()
        self._restore_geometry()
        self._load_projects()
        self._check_setup()

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        self.splitter = QSplitter(Qt.Horizontal)
        self.setCentralWidget(self.splitter)

        # links: project + boom
        left = QWidget()
        ll = QVBoxLayout(left)
        prow = QHBoxLayout()
        self.project_combo = QComboBox()
        self.btn_new_project = QPushButton("Nieuw")
        self.btn_rename_project = QPushButton("Hernoem")
        prow.addWidget(QLabel("Kamer:"))
        prow.addWidget(self.project_combo, 1)
        prow.addWidget(self.btn_new_project)
        prow.addWidget(self.btn_rename_project)
        ll.addLayout(prow)
        ll.addWidget(QLabel("Historie (vertakkingen staan ingesprongen):"))
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIconSize(QSize(88, 66))
        self.tree.setIndentation(18)
        self.tree.setUniformRowHeights(False)
        ll.addWidget(self.tree, 1)
        self.btn_branch = QPushButton("Vertakken vanaf deze  ⑂")
        self.btn_branch.setToolTip("Gebruik deze render als nieuw uitgangspunt: volgende renders hangen eronder.")
        self.btn_restore = QPushButton("Instellingen terugzetten")
        self.btn_restore.setToolTip("Zet prompt, seed en invoerbeelden van deze render terug.")
        self.btn_delete = QPushButton("Verwijderen")
        ll.addWidget(self.btn_branch)
        r = QHBoxLayout()
        r.addWidget(self.btn_restore)
        r.addWidget(self.btn_delete)
        ll.addLayout(r)
        self.splitter.addWidget(left)

        # midden: beeld
        mid = QWidget()
        ml = QVBoxLayout(mid)
        top = QHBoxLayout()
        top.addWidget(QLabel("Toon:"))
        self.view_mode = QComboBox()
        self.view_mode.addItems(["Render", "SketchUp", "Naast elkaar"])
        top.addWidget(self.view_mode)
        self.info = QLabel("")
        self.info.setStyleSheet("color:#888;")
        top.addWidget(self.info, 1)
        ml.addLayout(top)
        self.view = ImageView()
        ml.addWidget(self.view, 1)
        self.refine = QLineEdit()
        self.refine.setPlaceholderText("Pas deze render aan, bijv. 'maak de stoelen rood en de muren warm wit'  (Enter)")
        self.btn_refine = QPushButton("Pas aan \u21bb")
        self.btn_refine.setToolTip("Maakt een nieuwe render op basis van de getoonde render, met alleen deze wijziging.")
        rrow = QHBoxLayout()
        rrow.addWidget(self.refine, 1)
        rrow.addWidget(self.btn_refine)
        ml.addLayout(rrow)
        self.note = QLineEdit()
        self.note.setPlaceholderText("Notitie bij deze render (bijv. 'favoriet, eiken vloer')")
        ml.addWidget(self.note)
        acts = QHBoxLayout()
        self.btn_copy = QPushButton("Kopieer")
        self.btn_save = QPushButton("Opslaan als...")
        self.btn_folder = QPushButton("Open map")
        for b in (self.btn_copy, self.btn_save, self.btn_folder):
            acts.addWidget(b)
        acts.addStretch(1)
        ml.addLayout(acts)
        self.splitter.addWidget(mid)

        # rechts: invoer + prompt
        right = QWidget()
        rl = QVBoxLayout(right)
        tabs = QTabWidget()
        rl.addWidget(tabs, 1)

        main_tab = QWidget()
        mt = QVBoxLayout(main_tab)
        self.sketch_list = ImageList(lambda: self.project, single=True)
        self.house_list = ImageList(lambda: self.project)
        self.mood_list = ImageList(lambda: self.project)
        mt.addWidget(input_group("1. SketchUp-beeld (verplicht)", self.sketch_list,
                                 "Geometrie blijft behouden"))
        mt.addWidget(input_group("2. Foto's van het echte huis (optioneel)", self.house_list,
                                 "Echte omgeving, licht, bestaande materialen"))
        mt.addWidget(input_group("3. Moodboard / stijl (optioneel)", self.mood_list,
                                 "Stijl, kleuren, sfeer"))

        mt.addWidget(QLabel("Vaste kenmerken van deze kamer (gaat bij elke render mee):"))
        self.room = QPlainTextEdit()
        self.room.setPlaceholderText(
            "Wat het model niet goed uit de tekening haalt, liefst in het Engels, bijv. 'The window wall is a curved "
            "glass facade with thin vertical mullions. Curtains hang open at the far left and right ends.'")
        self.room.setFixedHeight(70)
        mt.addWidget(self.room)

        self.base_label = QLabel()
        self.base_label.setWordWrap(True)
        self.btn_base_reset = QToolButton()
        self.btn_base_reset.setText("Terug naar SketchUp")
        brow = QHBoxLayout()
        brow.addWidget(self.base_label, 1)
        brow.addWidget(self.btn_base_reset)
        mt.addLayout(brow)

        mt.addWidget(QLabel("Wat wil je? (Nederlands mag)"))
        self.prompt = QPlainTextEdit()
        self.prompt.setPlaceholderText(
            "bijv. 'Scandinavisch, lichte eiken vloer, witte muren, salie-groene keuken, warm licht'\n"
            "of bij een vertakking: 'maak de bank donkerblauw fluweel'")
        self.prompt.setFixedHeight(90)
        mt.addWidget(self.prompt)
        self.branch_refs = QCheckBox("Bij aanpassen van een render ook huisfoto's/moodboard meesturen (trager)")
        mt.addWidget(self.branch_refs)
        self.auto_enhance = QCheckBox("Automatisch verbeteren met Qwen (vertaalt en vult aan)")
        mt.addWidget(self.auto_enhance)
        mt.addWidget(QLabel("Verbeterde prompt (aanpasbaar):"))
        self.improved = QPlainTextEdit()
        self.improved.setFixedHeight(90)
        mt.addWidget(self.improved)
        self.btn_enhance = QPushButton("✨ Verbeter prompt (Qwen)")
        mt.addWidget(self.btn_enhance)

        row = QHBoxLayout()
        self.count = QSpinBox()
        self.count.setRange(1, 12)
        self.seed = QSpinBox()
        self.seed.setRange(-1, 2**31 - 1)
        self.seed.setSpecialValueText("willekeurig")
        row.addWidget(QLabel("Aantal:"))
        row.addWidget(self.count)
        row.addWidget(QLabel("Seed:"))
        row.addWidget(self.seed)
        row.addStretch(1)
        mt.addLayout(row)

        self.btn_generate = QPushButton("Render  (Ctrl+Enter)")
        self.btn_generate.setStyleSheet("font-weight:bold;padding:8px;")
        self.btn_cancel = QPushButton("Annuleer")
        self.btn_cancel.setEnabled(False)
        gr = QHBoxLayout()
        gr.addWidget(self.btn_generate, 1)
        gr.addWidget(self.btn_cancel)
        mt.addLayout(gr)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(8)
        self.status = QLabel("")
        mt.addWidget(self.progress)
        mt.addWidget(self.status)
        mt.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(main_tab)
        tabs.addTab(scroll, "Invoer")

        # tab: instellingen
        st = QWidget()
        sf = QFormLayout(st)
        self.s_long = QSpinBox(); self.s_long.setRange(512, 2048); self.s_long.setSingleStep(64)
        self.s_ref = QSpinBox(); self.s_ref.setRange(256, 2048); self.s_ref.setSingleStep(64)
        self.s_steps = QSpinBox(); self.s_steps.setRange(1, 50)
        self.s_cfg = QDoubleSpinBox(); self.s_cfg.setRange(0, 20); self.s_cfg.setSingleStep(0.5)
        self.s_flash = QComboBox(); self.s_flash.addItems(["auto", "on", "off"])
        self.s_offload = QCheckBox("Gewichten in RAM (minder VRAM, trager)")
        self.s_tiling = QCheckBox("VAE tiling (minder VRAM)")
        self.s_keep_llm = QCheckBox("Qwen geladen houden tijdens renderen")
        self.s_temp = QDoubleSpinBox(); self.s_temp.setRange(0, 2); self.s_temp.setSingleStep(0.1)
        self.s_extra = QLineEdit()
        sf.addRow("Lange zijde render (px):", self.s_long)
        sf.addRow("Max. grootte invoerbeelden (px):", self.s_ref)
        sf.addRow("Stappen:", self.s_steps)
        sf.addRow("CFG:", self.s_cfg)
        sf.addRow("Flash attention:", self.s_flash)
        sf.addRow(self.s_offload)
        sf.addRow(self.s_tiling)
        sf.addRow(self.s_keep_llm)
        sf.addRow("Qwen creativiteit:", self.s_temp)
        sf.addRow("Extra sd-cli opties:", self.s_extra)
        note = QLabel("Veel VRAM-gebruik of een fout over geheugen? Verklein de lange zijde of "
                      "de invoerbeelden, of zet VAE tiling aan.")
        note.setWordWrap(True)
        note.setStyleSheet("color:#888;")
        sf.addRow(note)
        tabs.addTab(st, "Instellingen")

        # tab: teksten
        tx = QWidget()
        tl = QVBoxLayout(tx)
        self.t_context = QPlainTextEdit()
        self.t_branch = QPlainTextEdit()
        self.t_house = QPlainTextEdit()
        self.t_mood = QPlainTextEdit()
        self.t_enh = QPlainTextEdit()
        self.t_enh_edit = QPlainTextEdit()
        for lbl, w, h in (
                ("Context (rendering uit SketchUp). {room}, {references} en {prompt} worden ingevuld:", self.t_context, 150),
                ("Context bij vertakking vanaf een render:", self.t_branch, 120),
                ("Rol van huisfoto's:", self.t_house, 55),
                ("Rol van moodboard:", self.t_mood, 55),
                ("Qwen-instructie:", self.t_enh, 150),
                ("Qwen-instructie bij aanpassen van een render:", self.t_enh_edit, 120)):
            tl.addWidget(QLabel(lbl))
            w.setMinimumHeight(h)
            tl.addWidget(w)
        self.btn_reset_texts = QPushButton("Standaardteksten herstellen")
        tl.addWidget(self.btn_reset_texts)
        self.final_preview = QPlainTextEdit()
        self.final_preview.setReadOnly(True)
        self.final_preview.setMinimumHeight(120)
        tl.addWidget(QLabel("Zo gaat de prompt naar het model:"))
        tl.addWidget(self.final_preview)
        tabs.addTab(tx, "Teksten")

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(3000)
        tabs.addTab(self.log, "Log")

        self.splitter.addWidget(right)
        self.splitter.setSizes([300, 700, 480])
        self.splitter.setStretchFactor(1, 1)

        self._load_settings_into_ui()

    def _load_settings_into_ui(self):
        s = self.settings
        self.s_long.setValue(s.long_side)
        self.s_ref.setValue(s.ref_max)
        self.s_steps.setValue(s.steps)
        self.s_cfg.setValue(s.cfg_scale)
        self.s_flash.setCurrentText(s.flash_attention)
        self.s_offload.setChecked(s.offload_to_cpu)
        self.s_tiling.setChecked(s.vae_tiling)
        self.s_keep_llm.setChecked(s.keep_llm_loaded)
        self.s_temp.setValue(s.enhancer_temperature)
        self.s_extra.setText(s.extra_args)
        self.count.setValue(s.count)
        self.seed.setValue(s.seed)
        self.auto_enhance.setChecked(s.auto_enhance)
        self.t_context.setPlainText(s.context_prompt)
        self.t_branch.setPlainText(s.branch_context)
        self.t_house.setPlainText(s.role_house)
        self.t_mood.setPlainText(s.role_mood)
        self.t_enh.setPlainText(s.enhancer_system)
        self.t_enh_edit.setPlainText(s.enhancer_edit_system)
        self.branch_refs.setChecked(s.branch_with_refs)

    def _ui_into_settings(self):
        s = self.settings
        s.long_side = self.s_long.value()
        s.ref_max = self.s_ref.value()
        s.steps = self.s_steps.value()
        s.cfg_scale = self.s_cfg.value()
        s.flash_attention = self.s_flash.currentText()
        s.offload_to_cpu = self.s_offload.isChecked()
        s.vae_tiling = self.s_tiling.isChecked()
        s.keep_llm_loaded = self.s_keep_llm.isChecked()
        s.enhancer_temperature = self.s_temp.value()
        s.extra_args = self.s_extra.text()
        s.count = self.count.value()
        s.seed = self.seed.value()
        s.auto_enhance = self.auto_enhance.isChecked()
        s.context_prompt = self.t_context.toPlainText()
        s.branch_context = self.t_branch.toPlainText()
        s.role_house = self.t_house.toPlainText()
        s.role_mood = self.t_mood.toPlainText()
        s.enhancer_system = self.t_enh.toPlainText()
        s.enhancer_edit_system = self.t_enh_edit.toPlainText()
        s.branch_with_refs = self.branch_refs.isChecked()

    def _restore_geometry(self):
        if self.settings.window_geometry:
            self.restoreGeometry(QByteArray.fromBase64(self.settings.window_geometry.encode()))
        if self.settings.splitter_state:
            self.splitter.restoreState(QByteArray.fromBase64(self.settings.splitter_state.encode()))

    def _connect(self):
        self.project_combo.activated.connect(lambda _i: self.open_project(self.project_combo.currentText()))
        self.btn_new_project.clicked.connect(self.new_project)
        self.btn_rename_project.clicked.connect(self.rename_project)
        self.tree.currentItemChanged.connect(lambda cur, _p: self._show_node(self._node_of(cur)))
        self.btn_branch.clicked.connect(self.branch_from_current)
        self.refine.returnPressed.connect(self.refine_current)
        self.btn_refine.clicked.connect(self.refine_current)
        self.branch_refs.toggled.connect(lambda _c: self._update_final_preview())
        self.btn_base_reset.clicked.connect(self.reset_base)
        self.btn_restore.clicked.connect(self.restore_settings)
        self.btn_delete.clicked.connect(self.delete_current)
        self.view_mode.currentIndexChanged.connect(lambda _i: self._refresh_view())
        self.note.editingFinished.connect(self._save_note)
        self.btn_copy.clicked.connect(self.copy_image)
        self.btn_save.clicked.connect(self.save_as)
        self.btn_folder.clicked.connect(self.open_folder)
        self.btn_enhance.clicked.connect(lambda: self.enhance_prompt())
        self.btn_generate.clicked.connect(lambda: self.generate())
        self.btn_cancel.clicked.connect(self.cancel)
        self.btn_reset_texts.clicked.connect(self.reset_texts)
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=lambda: self.generate())
        QShortcut(QKeySequence("Ctrl+Enter"), self, activated=lambda: self.generate())
        for lst in (self.sketch_list, self.house_list, self.mood_list):
            lst.on_change = self._inputs_changed
        self.prompt.textChanged.connect(self._prompt_changed)
        self.room.textChanged.connect(self._update_final_preview)
        for w in (self.improved, self.t_context, self.t_branch, self.t_house, self.t_mood):
            w.textChanged.connect(self._update_final_preview)
        self.generator.progress.connect(self._on_progress)
        self.generator.status.connect(self.status.setText)
        self.generator.log.connect(self.log.appendPlainText)
        self.generator.finished.connect(self._on_finished)
        self.generator.failed.connect(self._on_failed)
        self.enhancer.status.connect(self.status.setText)
        self.enhancer.log.connect(self.log.appendPlainText)
        self.enhancer.done.connect(self._on_enhanced)
        self.enhancer.failed.connect(self._on_enhance_failed)

    def _check_setup(self):
        miss = missing_files(self.settings)
        if miss:
            self.status.setText("Setup onvolledig: " + ", ".join(miss) + ". Draai setup.bat.")
            self.btn_generate.setEnabled(False)

    # ------------------------------------------------------------ projecten
    def _load_projects(self):
        names = store.list_projects()
        if not names:
            store.create_project("Kamer 1")
            names = store.list_projects()
        self.project_combo.clear()
        self.project_combo.addItems(names)
        last = self.settings.last_project
        self.open_project(last if last in names else names[0])

    def open_project(self, name: str):
        if self.generator.is_running():
            QMessageBox.information(self, "Bezig", "Wacht tot de render klaar is (of annuleer).")
            self.project_combo.setCurrentText(self.project.name if self.project else name)
            return
        self._save_project_state()
        self.project = Project(name)
        self.settings.last_project = name
        self.project_combo.setCurrentText(name)
        p = self.project
        self.sketch_list.set_names([p.sketch] if p.sketch else [])
        self.house_list.set_names(p.houses)
        self.mood_list.set_names(p.moods)
        self.prompt.blockSignals(True)
        self.prompt.setPlainText(p.prompt)
        self.prompt.blockSignals(False)
        self.improved.setPlainText(p.improved)
        self.room.blockSignals(True)
        self.room.setPlainText(p.room)
        self.room.blockSignals(False)
        self.reload_tree()
        self._update_base_label()
        self._update_final_preview()

    def new_project(self):
        name, ok = QInputDialog.getText(self, "Nieuwe kamer", "Naam (bijv. Woonkamer):")
        if ok and name.strip():
            self._save_project_state()
            store.create_project(name)
            self._load_projects_select(store.safe_name(name))

    def rename_project(self):
        if not self.project:
            return
        name, ok = QInputDialog.getText(self, "Hernoem kamer", "Nieuwe naam:", text=self.project.name)
        name = store.safe_name(name) if ok else ""
        if not name or name == self.project.name:
            return
        if (PROJECTS_DIR / name).exists():
            QMessageBox.warning(self, "Bestaat al", f"'{name}' bestaat al.")
            return
        self._save_project_state()
        (PROJECTS_DIR / self.project.name).rename(PROJECTS_DIR / name)
        self.project = None
        self._load_projects_select(name)

    def _load_projects_select(self, name: str):
        self.settings.last_project = name
        self._load_projects()

    def _save_project_state(self):
        p = self.project
        if not p:
            return
        p.sketch = self.sketch_list.names[0] if self.sketch_list.names else ""
        p.houses = list(self.house_list.names)
        p.moods = list(self.mood_list.names)
        p.prompt = self.prompt.toPlainText()
        p.improved = self.improved.toPlainText()
        p.room = self.room.toPlainText()
        p.save()

    # ----------------------------------------------------------- historie
    def _thumb(self, n: Node) -> QIcon:
        ic = self._thumbs.get(n.id)
        if ic is None:
            img = QImage(str(n.image_path)).scaled(176, 132, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            ic = self._thumbs[n.id] = QIcon(QPixmap.fromImage(img))
        return ic

    def _node_of(self, item: QTreeWidgetItem | None) -> Node | None:
        return item.data(0, Qt.UserRole) if item else None

    def reload_tree(self, select_id: str | None = None):
        self.nodes = self.project.load_nodes() if self.project else []
        by_id = {n.id: n for n in self.nodes}
        items: dict[str, QTreeWidgetItem] = {}
        self.tree.blockSignals(True)
        self.tree.clear()
        for n in self.nodes:  # op id gesorteerd: ouders komen voor kinderen
            text = f"{n.created[5:16].replace('T', ' ')}"
            text += "\n" + ((n.improved_prompt or n.prompt)[:60] or "(geen prompt)")
            if n.note:
                text += "\n★ " + n.note[:40]
            it = QTreeWidgetItem([text])
            it.setIcon(0, self._thumb(n))
            it.setData(0, Qt.UserRole, n)
            it.setToolTip(0, n.improved_prompt or n.prompt)
            items[n.id] = it
            parent = items.get(n.parent_id) if n.parent_id in by_id else None
            (parent or self.tree.invisibleRootItem()).addChild(it)
        self.tree.expandAll()
        self.tree.blockSignals(False)
        target = select_id or (self.project.base_id if self.project and self.project.base_id else "")
        if target and target in items:
            self.tree.setCurrentItem(items[target])
        elif self.nodes:
            self.tree.setCurrentItem(items[self.nodes[-1].id])
        else:
            self._show_node(None)

    def _show_node(self, n: Node | None):
        self._current = n
        has = n is not None
        for b in (self.btn_branch, self.btn_restore, self.btn_delete, self.btn_copy, self.btn_save):
            b.setEnabled(has)
        self.note.blockSignals(True)
        self.note.setText(n.note if n else "")
        self.note.blockSignals(False)
        self.note.setEnabled(has)
        self.refine.setEnabled(has)
        self.btn_refine.setEnabled(has)
        self._refresh_view()

    def _refresh_view(self):
        n = self._current
        mode = self.view_mode.currentText()
        sketch = self._sketch_image(n)
        if n is None:
            self.view.set_image(sketch if mode != "Render" else None, "Nog geen renders")
            self.info.setText("")
            return
        render = QImage(str(n.image_path))
        if mode == "Render":
            self.view.set_image(render)
        elif mode == "SketchUp":
            self.view.set_image(sketch, "Geen SketchUp-beeld")
        else:
            self.view.set_image(self._side_by_side(sketch, render))
        self.info.setText(f"{n.width}x{n.height}  seed {n.seed}  {n.duration_s:.0f}s"
                          + ("  (vertakking)" if n.parent_id else ""))

    def _sketch_image(self, n: Node | None) -> QImage | None:
        name = (n.sketch if n else "") or (self.sketch_list.names[0] if self.sketch_list.names else "")
        p = self.project.input_path(name) if name else None
        if p and p.exists():
            img = QImage(str(p))
            return None if img.isNull() else img
        return None

    @staticmethod
    def _side_by_side(a: QImage | None, b: QImage) -> QImage:
        if a is None:
            return b
        h = 700
        a2 = a.scaledToHeight(h, Qt.SmoothTransformation)
        b2 = b.scaledToHeight(h, Qt.SmoothTransformation)
        out = QImage(a2.width() + b2.width() + 10, h, QImage.Format_RGB32)
        out.fill(Qt.black)
        p = QPainter(out)
        p.drawImage(0, 0, a2)
        p.drawImage(a2.width() + 10, 0, b2)
        p.end()
        return out

    def _save_note(self):
        n = self._current
        if n and n.note != self.note.text():
            n.note = self.note.text()
            n.save()
            it = self.tree.currentItem()
            self.reload_tree(select_id=n.id)

    def delete_current(self):
        n = self._current
        if not n:
            return
        kids = sum(1 for c in self.nodes if c.parent_id == n.id)
        extra = f"\n{kids} vertakking(en) hangen daarna aan de bovenliggende render." if kids else ""
        if QMessageBox.question(self, "Verwijderen", "Deze render verwijderen?" + extra) == QMessageBox.Yes:
            self.project.delete_node(n, self.nodes)
            self._update_base_label()
            self.reload_tree()

    # ---------------------------------------------------------- vertakken
    def branch_from_current(self):
        n = self._current
        if not n or not self.project:
            return
        self.project.base_id = n.id
        self.project.save()
        self._update_base_label()
        self.prompt.setFocus()

    def refine_current(self):
        """Eén stap: de getoonde render als basis nemen en de aanpassing als prompt gebruiken."""
        n, text = self._current, self.refine.text().strip()
        if not n or not text or self.generator.is_running() or self.enhancer.is_busy():
            return
        if not self.sketch_list.names:
            QMessageBox.information(self, "SketchUp-beeld nodig", "Kies eerst een SketchUp-beeld.")
            return
        self.project.base_id = n.id
        self.project.save()
        self._update_base_label()
        self.prompt.setPlainText(text)
        self.refine.clear()
        self.generate()

    def reset_base(self):
        if self.project:
            self.project.base_id = ""
            self.project.save()
            self._update_base_label()

    def _base_node(self) -> Node | None:
        bid = self.project.base_id if self.project else ""
        return next((n for n in self.nodes if n.id == bid), None) if bid else None

    def _update_base_label(self):
        b = self._base_node()
        if self.project and self.project.base_id and b is None:
            self.project.base_id = ""
        if b:
            self.base_label.setText(f"<b>Basis: render van {b.created[5:16].replace('T', ' ')}</b> "
                                    "(vertakking). Beschrijf alleen wat er veranderd moet worden.")
        else:
            self.base_label.setText("<b>Basis: SketchUp-beeld</b> (nieuwe tak)")
        self.btn_base_reset.setVisible(b is not None)
        self._update_final_preview()

    def restore_settings(self):
        n = self._current
        if not n:
            return
        self.sketch_list.set_names([n.sketch] if n.sketch else [])
        self.house_list.set_names(n.houses)
        self.mood_list.set_names(n.moods)
        self.prompt.setPlainText(n.prompt)
        self.improved.setPlainText(n.improved_prompt)
        self.room.setPlainText(n.room)
        self.seed.setValue(n.seed)
        self._save_project_state()

    # -------------------------------------------------------------- prompt
    def _inputs_changed(self):
        self._save_project_state()
        self._refresh_view()
        self._update_final_preview()

    def _prompt_changed(self):
        self._update_final_preview()

    def _improved_valid(self) -> bool:
        return bool(self.improved.toPlainText().strip()) and \
            bool(self.project) and self.project.improved_for == self.prompt.toPlainText().strip()

    def _subject(self) -> str:
        raw = self.prompt.toPlainText().strip()
        if self.improved.toPlainText().strip() and self._improved_valid():
            return self.improved.toPlainText().strip()
        return raw or "Choose tasteful, realistic materials and furnishings that fit the room."

    def _active_refs(self) -> tuple[list[str], list[str]]:
        """Huisfoto's en moodboard die echt meegestuurd worden (bij een vertakking standaard niet)."""
        if self._base_node() is not None and not self.branch_refs.isChecked():
            return [], []
        return list(self.house_list.names), list(self.mood_list.names)

    def _reference_text(self, base_is_render: bool) -> str:
        """Beschrijft de rol van elke referentie, met de juiste beeldnummers."""
        idx = 3 if base_is_render else 2
        parts = []
        houses, moods = self._active_refs()
        for names, role in ((houses, self.t_house), (moods, self.t_mood)):
            if not names:
                continue
            a, b = idx, idx + len(names) - 1
            idx = b + 1
            label = f"Image {a}" if a == b else f"Images {a} to {b}"
            parts.append(f"{label}: {role.toPlainText().strip()}")
        return "\n".join(parts)

    def _full_prompt(self) -> str:
        base_render = self._base_node() is not None
        ctx = (self.t_branch if base_render else self.t_context).toPlainText()
        return build_prompt(ctx, self._subject(), self._reference_text(base_render), self.room.toPlainText())

    def _update_final_preview(self):
        if hasattr(self, "final_preview") and self.project:
            self.final_preview.setPlainText(self._full_prompt())

    def enhance_prompt(self, then_generate: bool = False):
        raw = self.prompt.toPlainText().strip()
        if not raw:
            self.status.setText("Typ eerst wat je wilt.")
            return
        if self.enhancer.is_busy() or self.generator.is_running():
            return
        self._ui_into_settings()
        self._after_enhance = then_generate
        self.btn_enhance.setEnabled(False)
        self.btn_generate.setEnabled(False)
        s = self.settings
        if self._base_node() is not None:
            s = dataclasses.replace(s, enhancer_system=s.enhancer_edit_system)
        self.enhancer.enhance(s, raw)

    def _on_enhanced(self, text: str, for_prompt: str):
        self.improved.setPlainText(text)
        self.project.improved_for = for_prompt.strip()
        self._update_final_preview()
        self.btn_enhance.setEnabled(True)
        self.btn_generate.setEnabled(True)
        self.status.setText("Prompt verbeterd.")
        if self._after_enhance:
            self._after_enhance = False
            self._start_generation()
        elif not self.settings.keep_llm_loaded:
            self.enhancer.stop()

    def _on_enhance_failed(self, msg: str):
        self.btn_enhance.setEnabled(True)
        self.btn_generate.setEnabled(True)
        self.status.setText("Verbeteren mislukt: de originele prompt wordt gebruikt.")
        self.log.appendPlainText(msg)
        if self._after_enhance:
            self._after_enhance = False
            self._start_generation()

    def reset_texts(self):
        from .config import (DEFAULT_BRANCH_CONTEXT, DEFAULT_CONTEXT, DEFAULT_ENHANCER, DEFAULT_ENHANCER_EDIT, DEFAULT_ROLE_HOUSE,
                             DEFAULT_ROLE_MOOD)
        self.t_context.setPlainText(DEFAULT_CONTEXT)
        self.t_branch.setPlainText(DEFAULT_BRANCH_CONTEXT)
        self.t_house.setPlainText(DEFAULT_ROLE_HOUSE)
        self.t_mood.setPlainText(DEFAULT_ROLE_MOOD)
        self.t_enh.setPlainText(DEFAULT_ENHANCER)
        self.t_enh_edit.setPlainText(DEFAULT_ENHANCER_EDIT)

    # ------------------------------------------------------------- renderen
    def generate(self):
        if self.generator.is_running() or self.enhancer.is_busy():
            return
        if not self.sketch_list.names:
            QMessageBox.information(self, "SketchUp-beeld nodig", "Kies eerst een SketchUp-beeld.")
            return
        self._ui_into_settings()
        self._save_project_state()
        raw = self.prompt.toPlainText().strip()
        if self.settings.auto_enhance and raw and not self._improved_valid():
            self.enhance_prompt(then_generate=True)
            return
        self._start_generation()

    def _start_generation(self):
        if not self.settings.keep_llm_loaded:
            self.enhancer.stop()
        self._queue = self.settings.count
        self._batch_first_seed: int | None = None
        self._set_busy(True)
        self._start_next()

    def _start_next(self):
        s, p = self.settings, self.project
        base = self._base_node()
        try:
            tmp = p.dir / "tmp"
            if tmp.exists():
                shutil.rmtree(tmp, ignore_errors=True)
            order: list[tuple[Path, str]] = []
            sketch_name = self.sketch_list.names[0]
            if base:
                order.append((base.image_path, "base"))
            order.append((p.input_path(sketch_name), "sketch"))
            houses, moods = self._active_refs()
            order += [(p.input_path(n), "house") for n in houses]
            order += [(p.input_path(n), "mood") for n in moods]
            refs, first_size = [], None
            for i, (src, _role) in enumerate(order):
                dest = tmp / f"ref{i + 1}.png"
                size = prepare_ref(src, dest, s.ref_max)
                first_size = first_size or size
                refs.append(dest)
            w, h = output_size(*first_size, s.long_side)
            seed = None
            if s.seed >= 0:
                seed = s.seed + (s.count - self._queue)
            node = p.new_node(
                parent_id=base.id if base else "", prompt=self.prompt.toPlainText().strip(),
                improved_prompt=self.improved.toPlainText().strip() if self._improved_valid() else "",
                full_prompt=self._full_prompt(), width=w, height=h, steps=s.steps,
                room=self.room.toPlainText().strip(), sketch=sketch_name, houses=list(houses), moods=list(moods))
            self._pending_node = node
            node.dir.mkdir(parents=True, exist_ok=True)
            job = self.generator.start(s, node.full_prompt, refs, (w, h), node.image_path, seed)
            node.seed = job.seed
        except Exception as ex:  # noqa: BLE001
            self._set_busy(False)
            QMessageBox.warning(self, "Fout", str(ex))

    def cancel(self):
        self._queue = 0
        self.enhancer.cancel()
        self.generator.cancel()
        self._after_enhance = False
        self.btn_enhance.setEnabled(True)
        if not self.generator.is_running():
            self._set_busy(False)

    def _set_busy(self, busy: bool):
        self.btn_generate.setEnabled(not busy and not missing_files(self.settings))
        self.btn_cancel.setEnabled(busy)
        self.btn_branch.setEnabled(not busy and self._current is not None)
        self.project_combo.setEnabled(not busy)
        self.progress.setRange(0, 0 if busy else 1)
        if not busy:
            self.progress.setValue(0)

    def _on_progress(self, step: int, total: int):
        self.progress.setRange(0, total)
        self.progress.setValue(step)

    def _on_finished(self, job: Job):
        node = self._pending_node
        node.duration_s = time.time() - job.started
        node.seed = job.seed
        node.save()
        shutil.rmtree(self.project.dir / "tmp", ignore_errors=True)
        self._queue -= 1
        self.reload_tree(select_id=node.id)
        if self._queue > 0:
            self.status.setText(f"Klaar in {node.duration_s:.0f}s. Volgende...")
            self._start_next()
        else:
            self._set_busy(False)
            self.status.setText(f"Klaar in {node.duration_s:.0f}s.")

    def _on_failed(self, msg: str):
        self._queue = 0
        self._set_busy(False)
        shutil.rmtree(self.project.dir / "tmp", ignore_errors=True)
        self._pending_node.image_path.unlink(missing_ok=True)
        self.status.setText("Mislukt." if msg != "Geannuleerd." else "Geannuleerd.")
        if msg != "Geannuleerd.":
            self.log.appendPlainText(msg)
            QMessageBox.warning(self, "Renderen mislukt", msg)

    # ------------------------------------------------------------ uitvoer
    def copy_image(self):
        if self._current:
            QGuiApplication.clipboard().setImage(QImage(str(self._current.image_path)))
            self.status.setText("Gekopieerd naar klembord.")

    def save_as(self):
        n = self._current
        if not n:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Opslaan als", f"{self.project.name}_{n.id}.png",
                                              "PNG (*.png);;JPEG (*.jpg)")
        if path:
            QImage(str(n.image_path)).save(path)

    def open_folder(self):
        if self.project:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.project.nodes_dir)))

    def closeEvent(self, e):
        self._ui_into_settings()
        self._save_project_state()
        self.settings.window_geometry = bytes(self.saveGeometry().toBase64()).decode()
        self.settings.splitter_state = bytes(self.splitter.saveState().toBase64()).decode()
        self.settings.save()
        self.generator.cancel()
        self.enhancer.stop()
        super().closeEvent(e)
