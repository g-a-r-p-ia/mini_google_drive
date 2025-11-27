"""
Remote File Client - Desktop Application (Part 2)
===================================================
A PyQt5 desktop client for the Remote File Client system.

VARIANT 5 IMPLEMENTATION:
- Target File Types: .js (JavaScript) and .png (Images)
- Attributes: Name, Created Date, Modified Date, Uploader, Editor
- Sort by File Type/Extension (Ascending/Descending)
- Filter: Show "All files" OR "Only .js and .png"
- Content Preview: .js shows source code, .png shows image

BONUS FEATURES:
- BONUS 1: Drag-n-Drop upload from OS
- BONUS 2: Background synchronization with local folder
"""

import sys
import os
import hashlib
import json
import base64
from pathlib import Path
from datetime import datetime
from typing import Optional, List, Dict, Any

from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QTableWidget, QTableWidgetItem, QPushButton, QLabel, QLineEdit,
    QFileDialog, QMessageBox, QDialog, QFormLayout, QSplitter,
    QTextEdit, QComboBox, QCheckBox, QGroupBox, QHeaderView,
    QMenu, QProgressBar, QStatusBar, QFrame, QScrollArea
)
from PyQt5.QtCore import (
    Qt, QThread, pyqtSignal, QTimer, QMimeData, QUrl
)
from PyQt5.QtGui import (
    QPixmap, QDragEnterEvent, QDropEvent, QImage
)

import requests
from requests.exceptions import RequestException

# =============================================================================
# CONFIGURATION
# =============================================================================

SERVER_URL = "http://localhost:8000"
SYNC_FOLDER = Path.home() / "RemoteFileSync"  # BONUS 2: Local sync folder
SYNC_INTERVAL_MS = 30000  # 30 seconds sync interval

# Variant 5: Supported file types
VARIANT_5_EXTENSIONS = {".js", ".png"}

# =============================================================================
# API CLIENT
# =============================================================================

class APIClient:
    """HTTP client for server communication"""
    
    def __init__(self, base_url: str):
        self.base_url = base_url
        self.token: Optional[str] = None
        self.username: Optional[str] = None
    
    def _headers(self) -> dict:
        """Get authorization headers"""
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers
    
    def login(self, username: str, password: str) -> bool:
        """Authenticate and store token"""
        try:
            response = requests.post(
                f"{self.base_url}/auth/login",
                json={"username": username, "password": password}
            )
            if response.status_code == 200:
                data = response.json()
                self.token = data["access_token"]
                self.username = username
                return True
            return False
        except RequestException:
            return False
    
    def list_files(self, filter_variant5: bool = False, 
                   sort_by: str = "name", sort_order: str = "asc") -> List[Dict]:
        """
        VARIANT 5: List files with optional filter for .js/.png only
        """
        try:
            response = requests.get(
                f"{self.base_url}/files",
                headers=self._headers(),
                params={
                    "filter_variant5": filter_variant5,
                    "sort_by": sort_by,
                    "sort_order": sort_order
                }
            )
            if response.status_code == 200:
                return response.json()["files"]
            return []
        except RequestException:
            return []
    
    def upload_file(self, file_path: str) -> bool:
        """Upload a file to the server"""
        try:
            with open(file_path, "rb") as f:
                files = {"file": (Path(file_path).name, f)}
                headers = {"Authorization": f"Bearer {self.token}"}
                response = requests.post(
                    f"{self.base_url}/files/upload",
                    headers=headers,
                    files=files
                )
                return response.status_code == 200
        except (RequestException, IOError):
            return False
    
    def download_file(self, filename: str, save_path: str) -> bool:
        """Download a file from the server"""
        try:
            response = requests.get(
                f"{self.base_url}/files/download/{filename}",
                headers=self._headers()
            )
            if response.status_code == 200:
                with open(save_path, "wb") as f:
                    f.write(response.content)
                return True
            return False
        except (RequestException, IOError):
            return False
    
    def delete_file(self, filename: str) -> bool:
        """Delete a file from the server"""
        try:
            response = requests.delete(
                f"{self.base_url}/files/{filename}",
                headers=self._headers()
            )
            return response.status_code == 200
        except RequestException:
            return False
    
    def preview_file(self, filename: str) -> Optional[Dict]:
        """
        VARIANT 5: Get file preview data
        - .js: Returns source code text
        - .png: Returns base64 image data
        """
        try:
            response = requests.get(
                f"{self.base_url}/files/preview/{filename}",
                headers=self._headers()
            )
            if response.status_code == 200:
                return response.json()
            return None
        except RequestException:
            return None
    
    def get_sync_info(self) -> Dict[str, str]:
        """BONUS 2: Get remote file checksums for sync"""
        try:
            response = requests.get(
                f"{self.base_url}/sync/info",
                headers=self._headers()
            )
            if response.status_code == 200:
                return response.json()["files"]
            return {}
        except RequestException:
            return {}

# =============================================================================
# SYNCHRONIZATION WORKER (BONUS 2)
# =============================================================================

class SyncWorker(QThread):
    """
    BONUS 2: Background synchronization thread.
    
    ALGORITHM:
    1. Get list of remote files with checksums
    2. Get list of local files with checksums
    3. Compare:
       - File exists locally but not remotely -> UPLOAD
       - File exists remotely but not locally -> DOWNLOAD
       - File exists in both but checksums differ -> Use newer (by modified date)
    4. Emit signals for each action taken
    """
    
    sync_started = pyqtSignal()
    sync_progress = pyqtSignal(str)  # Status message
    sync_completed = pyqtSignal(dict)  # Results summary
    sync_error = pyqtSignal(str)
    
    def __init__(self, api_client: APIClient, sync_folder: Path):
        super().__init__()
        self.api_client = api_client
        self.sync_folder = sync_folder
        self._running = True
    
    def stop(self):
        self._running = False
    
    def calculate_local_checksum(self, file_path: Path) -> str:
        """Calculate MD5 checksum for local file"""
        hash_md5 = hashlib.md5()
        try:
            with open(file_path, "rb") as f:
                for chunk in iter(lambda: f.read(4096), b""):
                    hash_md5.update(chunk)
            return hash_md5.hexdigest()
        except IOError:
            return ""
    
    def run(self):
        """Execute synchronization"""
        if not self._running:
            return
        
        self.sync_started.emit()
        results = {"uploaded": 0, "downloaded": 0, "errors": 0}
        
        try:
            # Ensure sync folder exists
            self.sync_folder.mkdir(parents=True, exist_ok=True)
            
            # Step 1: Get remote file checksums
            self.sync_progress.emit("Fetching remote file list...")
            remote_files = self.api_client.get_sync_info()
            
            # Step 2: Get local file checksums
            self.sync_progress.emit("Scanning local files...")
            local_files = {}
            for file_path in self.sync_folder.iterdir():
                if file_path.is_file():
                    local_files[file_path.name] = self.calculate_local_checksum(file_path)
            
            # Step 3: Sync logic
            all_files = set(remote_files.keys()) | set(local_files.keys())
            
            for filename in all_files:
                if not self._running:
                    break
                
                in_remote = filename in remote_files
                in_local = filename in local_files
                
                if in_local and not in_remote:
                    # UPLOAD: Exists locally but not remotely
                    self.sync_progress.emit(f"Uploading: {filename}")
                    local_path = self.sync_folder / filename
                    if self.api_client.upload_file(str(local_path)):
                        results["uploaded"] += 1
                    else:
                        results["errors"] += 1
                
                elif in_remote and not in_local:
                    # DOWNLOAD: Exists remotely but not locally
                    self.sync_progress.emit(f"Downloading: {filename}")
                    local_path = self.sync_folder / filename
                    if self.api_client.download_file(filename, str(local_path)):
                        results["downloaded"] += 1
                    else:
                        results["errors"] += 1
                
                elif in_remote and in_local:
                    # COMPARE: Exists in both - check checksums
                    if remote_files[filename] != local_files[filename]:
                        # Checksums differ - prefer remote (server is authoritative)
                        self.sync_progress.emit(f"Updating: {filename}")
                        local_path = self.sync_folder / filename
                        if self.api_client.download_file(filename, str(local_path)):
                            results["downloaded"] += 1
                        else:
                            results["errors"] += 1
            
            self.sync_completed.emit(results)
            
        except Exception as e:
            self.sync_error.emit(str(e))

# =============================================================================
# LOGIN DIALOG
# =============================================================================

class LoginDialog(QDialog):
    """Login dialog for authentication"""
    
    def __init__(self, api_client: APIClient, parent=None):
        super().__init__(parent)
        self.api_client = api_client
        self.setup_ui()
    
    def setup_ui(self):
        self.setWindowTitle("Login - Remote File Client")
        self.setFixedSize(350, 180)
        
        layout = QVBoxLayout(self)
        
        # Form
        form_layout = QFormLayout()
        
        self.username_input = QLineEdit()
        self.username_input.setPlaceholderText("Enter username")
        form_layout.addRow("Username:", self.username_input)
        
        self.password_input = QLineEdit()
        self.password_input.setPlaceholderText("Enter password")
        self.password_input.setEchoMode(QLineEdit.Password)
        form_layout.addRow("Password:", self.password_input)
        
        layout.addLayout(form_layout)
        
        # Hint
        hint = QLabel("Test: admin/admin123, user1/password1")
        hint.setStyleSheet("color: gray; font-size: 11px;")
        layout.addWidget(hint)
        
        # Buttons
        btn_layout = QHBoxLayout()
        
        self.login_btn = QPushButton("Login")
        self.login_btn.clicked.connect(self.do_login)
        self.login_btn.setDefault(True)
        btn_layout.addWidget(self.login_btn)
        
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.clicked.connect(self.reject)
        btn_layout.addWidget(self.cancel_btn)
        
        layout.addLayout(btn_layout)
        
        # Status
        self.status_label = QLabel("")
        self.status_label.setStyleSheet("color: red;")
        layout.addWidget(self.status_label)
    
    def do_login(self):
        username = self.username_input.text().strip()
        password = self.password_input.text()
        
        if not username or not password:
            self.status_label.setText("Please enter username and password")
            return
        
        self.login_btn.setEnabled(False)
        self.status_label.setText("Logging in...")
        
        if self.api_client.login(username, password):
            self.accept()
        else:
            self.status_label.setText("Invalid credentials")
            self.login_btn.setEnabled(True)

# =============================================================================
# PREVIEW PANEL (VARIANT 5)
# =============================================================================

class PreviewPanel(QFrame):
    """
    VARIANT 5: Content Preview Panel
    
    - Clicking a .js file shows source code
    - Clicking a .png file shows the image
    """
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setup_ui()
    
    def setup_ui(self):
        self.setFrameStyle(QFrame.StyledPanel | QFrame.Sunken)
        self.setMinimumWidth(300)
        
        layout = QVBoxLayout(self)
        
        # Header
        self.header_label = QLabel("Preview")
        self.header_label.setStyleSheet("font-weight: bold; font-size: 14px;")
        layout.addWidget(self.header_label)
        
        # File info
        self.info_label = QLabel("Select a .js or .png file to preview")
        self.info_label.setStyleSheet("color: gray;")
        layout.addWidget(self.info_label)
        
        # Text preview for .js files
        self.text_preview = QTextEdit()
        self.text_preview.setReadOnly(True)
        self.text_preview.setStyleSheet("""
            QTextEdit {
                font-family: 'Consolas', 'Monaco', monospace;
                font-size: 12px;
                background-color: #1e1e1e;
                color: #d4d4d4;
                border: 1px solid #333;
            }
        """)
        self.text_preview.hide()
        layout.addWidget(self.text_preview)
        
        # Image preview for .png files
        self.image_scroll = QScrollArea()
        self.image_label = QLabel()
        self.image_label.setAlignment(Qt.AlignCenter)
        self.image_scroll.setWidget(self.image_label)
        self.image_scroll.setWidgetResizable(True)
        self.image_scroll.hide()
        layout.addWidget(self.image_scroll)
        
        # Placeholder
        self.placeholder = QLabel("No Preview Available")
        self.placeholder.setAlignment(Qt.AlignCenter)
        self.placeholder.setStyleSheet("color: #888; font-size: 18px;")
        layout.addWidget(self.placeholder)
    
    def show_js_preview(self, filename: str, content: str):
        """VARIANT 5: Display JavaScript source code"""
        self.header_label.setText(f"Preview: {filename}")
        self.info_label.setText(f"JavaScript Source ({len(content)} characters)")
        
        self.placeholder.hide()
        self.image_scroll.hide()
        self.text_preview.show()
        self.text_preview.setPlainText(content)
    
    def show_png_preview(self, filename: str, base64_data: str):
        """VARIANT 5: Display PNG image"""
        self.header_label.setText(f"Preview: {filename}")
        
        self.placeholder.hide()
        self.text_preview.hide()
        self.image_scroll.show()
        
        try:
            # Decode base64 image
            if base64_data.startswith("data:image"):
                base64_data = base64_data.split(",")[1]
            
            image_data = base64.b64decode(base64_data)
            image = QImage()
            image.loadFromData(image_data)
            
            pixmap = QPixmap.fromImage(image)
            
            # Scale if too large
            max_size = 400
            if pixmap.width() > max_size or pixmap.height() > max_size:
                pixmap = pixmap.scaled(
                    max_size, max_size,
                    Qt.KeepAspectRatio,
                    Qt.SmoothTransformation
                )
            
            self.image_label.setPixmap(pixmap)
            self.info_label.setText(f"PNG Image ({image.width()}x{image.height()})")
        except Exception as e:
            self.info_label.setText(f"Error loading image: {e}")
    
    def clear_preview(self):
        """Clear the preview panel"""
        self.header_label.setText("Preview")
        self.info_label.setText("Select a .js or .png file to preview")
        self.text_preview.hide()
        self.image_scroll.hide()
        self.placeholder.show()

# =============================================================================
# MAIN WINDOW
# =============================================================================

class MainWindow(QMainWindow):
    """
    Main application window with:
    - File table with hideable columns
    - Variant 5 filtering and sorting
    - Drag-n-drop upload (BONUS 1)
    - Background sync (BONUS 2)
    - Preview panel
    """
    
    def __init__(self, api_client: APIClient):
        super().__init__()
        self.api_client = api_client
        self.sync_worker: Optional[SyncWorker] = None
        self.sync_timer = QTimer(self)
        
        self.setup_ui()
        self.setup_sync()
        self.load_files()
    
    def setup_ui(self):
        self.setWindowTitle(f"Remote File Client - {self.api_client.username}")
        self.setGeometry(100, 100, 1200, 700)
        
        # BONUS 1: Enable drag-n-drop
        self.setAcceptDrops(True)
        
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)
        
        # Toolbar
        toolbar = self.create_toolbar()
        main_layout.addLayout(toolbar)
        
        # Splitter for table and preview
        splitter = QSplitter(Qt.Horizontal)
        
        # Left side: File table
        table_widget = QWidget()
        table_layout = QVBoxLayout(table_widget)
        table_layout.setContentsMargins(0, 0, 0, 0)
        
        # Column visibility controls
        columns_group = self.create_column_controls()
        table_layout.addWidget(columns_group)
        
        # File table
        self.file_table = QTableWidget()
        self.setup_table()
        table_layout.addWidget(self.file_table)
        
        splitter.addWidget(table_widget)
        
        # Right side: Preview panel (VARIANT 5)
        self.preview_panel = PreviewPanel()
        splitter.addWidget(self.preview_panel)
        
        splitter.setSizes([700, 300])
        main_layout.addWidget(splitter)
        
        # Status bar
        self.statusBar().showMessage("Ready")
        
        # Sync progress
        self.sync_progress = QProgressBar()
        self.sync_progress.setMaximumWidth(200)
        self.sync_progress.setTextVisible(False)
        self.sync_progress.hide()
        self.statusBar().addPermanentWidget(self.sync_progress)
    
    def create_toolbar(self) -> QHBoxLayout:
        """Create the toolbar with buttons and Variant 5 controls"""
        layout = QHBoxLayout()
        
        # Upload button
        upload_btn = QPushButton("Upload")
        upload_btn.clicked.connect(self.upload_file_dialog)
        layout.addWidget(upload_btn)
        
        # Download button
        download_btn = QPushButton("Download")
        download_btn.clicked.connect(self.download_selected)
        layout.addWidget(download_btn)
        
        # Delete button
        delete_btn = QPushButton("Delete")
        delete_btn.clicked.connect(self.delete_selected)
        layout.addWidget(delete_btn)
        
        # Refresh button
        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(self.load_files)
        layout.addWidget(refresh_btn)
        
        layout.addStretch()
        
        # =================================================================
        # VARIANT 5: Filter Toggle
        # =================================================================
        filter_label = QLabel("Filter:")
        layout.addWidget(filter_label)
        
        self.filter_combo = QComboBox()
        self.filter_combo.addItems(["All Files", "Only .js and .png (Variant 5)"])
        self.filter_combo.currentIndexChanged.connect(self.on_filter_changed)
        layout.addWidget(self.filter_combo)
        
        # =================================================================
        # VARIANT 5: Sort Controls
        # =================================================================
        sort_label = QLabel("Sort by:")
        layout.addWidget(sort_label)
        
        self.sort_combo = QComboBox()
        self.sort_combo.addItems(["Name", "Extension", "Created Date", "Modified Date"])
        self.sort_combo.currentIndexChanged.connect(self.on_sort_changed)
        layout.addWidget(self.sort_combo)
        
        self.sort_order_combo = QComboBox()
        self.sort_order_combo.addItems(["Ascending", "Descending"])
        self.sort_order_combo.currentIndexChanged.connect(self.on_sort_changed)
        layout.addWidget(self.sort_order_combo)
        
        layout.addStretch()
        
        # BONUS 2: Sync controls
        self.sync_btn = QPushButton("Sync Now")
        self.sync_btn.clicked.connect(self.trigger_sync)
        layout.addWidget(self.sync_btn)
        
        self.auto_sync_check = QCheckBox("Auto-Sync")
        self.auto_sync_check.setChecked(True)
        self.auto_sync_check.stateChanged.connect(self.toggle_auto_sync)
        layout.addWidget(self.auto_sync_check)
        
        return layout
    
    def create_column_controls(self) -> QGroupBox:
        """
        Create column visibility controls.
        Requirement: Ability to hide columns (except Name)
        """
        group = QGroupBox("Visible Columns")
        layout = QHBoxLayout(group)
        
        self.column_checkboxes = {}
        columns = [
            ("Name", False),  # Cannot be hidden
            ("Created Date", True),
            ("Modified Date", True),
            ("Uploader", True),
            ("Editor", True),
            ("Extension", True),
            ("Size", True)
        ]
        
        for col_name, can_hide in columns:
            checkbox = QCheckBox(col_name)
            checkbox.setChecked(True)
            checkbox.setEnabled(can_hide)
            checkbox.stateChanged.connect(self.update_column_visibility)
            self.column_checkboxes[col_name] = checkbox
            layout.addWidget(checkbox)
        
        return group
    
    def setup_table(self):
        """Setup the file table with Variant 5 columns"""
        # Variant 5 Attributes: Name, Created Date, Modified Date, Uploader, Editor
        columns = ["Name", "Created Date", "Modified Date", "Uploader", "Editor", "Extension", "Size"]
        
        self.file_table.setColumnCount(len(columns))
        self.file_table.setHorizontalHeaderLabels(columns)
        self.file_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.file_table.setSelectionMode(QTableWidget.SingleSelection)
        self.file_table.setAlternatingRowColors(True)
        
        # Enable sorting by clicking headers
        self.file_table.horizontalHeader().setSortIndicatorShown(True)
        self.file_table.horizontalHeader().sectionClicked.connect(self.on_header_clicked)
        
        # Stretch columns
        header = self.file_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for i in range(1, len(columns)):
            header.setSectionResizeMode(i, QHeaderView.ResizeToContents)
        
        # Connect selection change for preview
        self.file_table.itemSelectionChanged.connect(self.on_file_selected)
    
    def update_column_visibility(self):
        """Show/hide table columns based on checkboxes"""
        column_order = ["Name", "Created Date", "Modified Date", "Uploader", "Editor", "Extension", "Size"]
        for i, col_name in enumerate(column_order):
            visible = self.column_checkboxes[col_name].isChecked()
            self.file_table.setColumnHidden(i, not visible)
    
    # =========================================================================
    # BONUS 1: DRAG-N-DROP IMPLEMENTATION
    # =========================================================================
    
    def dragEnterEvent(self, event: QDragEnterEvent):
        """
        BONUS 1: Accept drag events with file URLs.
        This enables dragging files from the OS file manager.
        """
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self.statusBar().showMessage("Drop files to upload...")
    
    def dropEvent(self, event: QDropEvent):
        """
        BONUS 1: Handle dropped files - upload them to server.
        """
        urls = event.mimeData().urls()
        uploaded_count = 0
        error_count = 0
        
        for url in urls:
            file_path = url.toLocalFile()
            if os.path.isfile(file_path):
                self.statusBar().showMessage(f"Uploading: {Path(file_path).name}")
                QApplication.processEvents()
                
                if self.api_client.upload_file(file_path):
                    uploaded_count += 1
                else:
                    error_count += 1
        
        # Refresh file list
        self.load_files()
        
        # Show result
        if error_count == 0:
            self.statusBar().showMessage(f"Uploaded {uploaded_count} file(s) successfully")
        else:
            self.statusBar().showMessage(f"Uploaded {uploaded_count}, failed {error_count}")
    
    # =========================================================================
    # BONUS 2: SYNCHRONIZATION
    # =========================================================================
    
    def setup_sync(self):
        """BONUS 2: Setup synchronization timer and folder"""
        # Create sync folder if it doesn't exist
        SYNC_FOLDER.mkdir(parents=True, exist_ok=True)
        
        # Setup timer for periodic sync
        self.sync_timer.timeout.connect(self.trigger_sync)
        if self.auto_sync_check.isChecked():
            self.sync_timer.start(SYNC_INTERVAL_MS)
    
    def toggle_auto_sync(self, state):
        """Toggle automatic synchronization"""
        if state == Qt.Checked:
            self.sync_timer.start(SYNC_INTERVAL_MS)
            self.statusBar().showMessage("Auto-sync enabled")
        else:
            self.sync_timer.stop()
            self.statusBar().showMessage("Auto-sync disabled")
    
    def trigger_sync(self):
        """BONUS 2: Start synchronization worker thread"""
        if self.sync_worker and self.sync_worker.isRunning():
            return  # Already syncing
        
        self.sync_worker = SyncWorker(self.api_client, SYNC_FOLDER)
        self.sync_worker.sync_started.connect(self.on_sync_started)
        self.sync_worker.sync_progress.connect(self.on_sync_progress)
        self.sync_worker.sync_completed.connect(self.on_sync_completed)
        self.sync_worker.sync_error.connect(self.on_sync_error)
        self.sync_worker.start()
    
    def on_sync_started(self):
        self.sync_btn.setEnabled(False)
        self.sync_progress.show()
        self.sync_progress.setRange(0, 0)  # Indeterminate
        self.statusBar().showMessage("Synchronizing...")
    
    def on_sync_progress(self, message: str):
        self.statusBar().showMessage(message)
    
    def on_sync_completed(self, results: dict):
        self.sync_btn.setEnabled(True)
        self.sync_progress.hide()
        msg = f"Sync complete: Up:{results['uploaded']} Down:{results['downloaded']}"
        if results['errors'] > 0:
            msg += f" Errors:{results['errors']}"
        self.statusBar().showMessage(msg)
        self.load_files()  # Refresh file list
    
    def on_sync_error(self, error: str):
        self.sync_btn.setEnabled(True)
        self.sync_progress.hide()
        self.statusBar().showMessage(f"Sync error: {error}")
    
    # =========================================================================
    # VARIANT 5: FILTERING AND SORTING
    # =========================================================================
    
    def on_filter_changed(self, index: int):
        """
        VARIANT 5: Handle filter toggle change.
        Index 0 = All Files
        Index 1 = Only .js and .png
        """
        self.load_files()
    
    def on_sort_changed(self, index: int):
        """VARIANT 5: Handle sort option change"""
        self.load_files()
    
    def on_header_clicked(self, logical_index: int):
        """VARIANT 5: Sort by column header click"""
        column_map = {
            0: "name",
            1: "created_date",
            2: "modified_date",
            3: "name",  # Uploader - sort by name
            4: "name",  # Editor - sort by name
            5: "extension",  # Extension column
            6: "name"   # Size
        }
        
        if logical_index == 5:  # Extension column
            self.sort_combo.setCurrentIndex(1)  # Set to "Extension"
        
        self.load_files()
    
    def load_files(self):
        """Load files from server with Variant 5 filter and sort"""
        # Get filter setting
        filter_variant5 = self.filter_combo.currentIndex() == 1
        
        # Get sort settings
        sort_map = {0: "name", 1: "extension", 2: "created_date", 3: "modified_date"}
        sort_by = sort_map.get(self.sort_combo.currentIndex(), "name")
        sort_order = "asc" if self.sort_order_combo.currentIndex() == 0 else "desc"
        
        # Fetch files from server
        files = self.api_client.list_files(
            filter_variant5=filter_variant5,
            sort_by=sort_by,
            sort_order=sort_order
        )
        
        # Populate table
        self.file_table.setRowCount(len(files))
        
        for row, file_info in enumerate(files):
            # Format dates for display
            created = file_info.get("created_date", "")[:19].replace("T", " ")
            modified = file_info.get("modified_date", "")[:19].replace("T", " ")
            
            # Format size
            size = file_info.get("size", 0)
            if size >= 1024 * 1024:
                size_str = f"{size / (1024*1024):.1f} MB"
            elif size >= 1024:
                size_str = f"{size / 1024:.1f} KB"
            else:
                size_str = f"{size} B"
            
            items = [
                QTableWidgetItem(file_info.get("name", "")),
                QTableWidgetItem(created),
                QTableWidgetItem(modified),
                QTableWidgetItem(file_info.get("uploader", "")),
                QTableWidgetItem(file_info.get("editor", "")),
                QTableWidgetItem(file_info.get("extension", "")),
                QTableWidgetItem(size_str)
            ]
            
            for col, item in enumerate(items):
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.file_table.setItem(row, col, item)
        
        self.statusBar().showMessage(f"Loaded {len(files)} files")
        self.preview_panel.clear_preview()
    
    # =========================================================================
    # VARIANT 5: PREVIEW PANEL
    # =========================================================================
    
    def on_file_selected(self):
        """
        VARIANT 5: Handle file selection for preview.
        - .js files: Show source code
        - .png files: Show image
        """
        selected = self.file_table.selectedItems()
        if not selected:
            self.preview_panel.clear_preview()
            return
        
        row = selected[0].row()
        filename = self.file_table.item(row, 0).text()
        extension = Path(filename).suffix.lower()
        
        # Only preview .js and .png (Variant 5)
        if extension not in VARIANT_5_EXTENSIONS:
            self.preview_panel.clear_preview()
            return
        
        # Fetch preview data
        preview_data = self.api_client.preview_file(filename)
        
        if not preview_data:
            self.preview_panel.clear_preview()
            return
        
        if preview_data["type"] == "text":
            self.preview_panel.show_js_preview(filename, preview_data["content"])
        elif preview_data["type"] == "image":
            self.preview_panel.show_png_preview(filename, preview_data["content"])
    
    # =========================================================================
    # FILE OPERATIONS
    # =========================================================================
    
    def upload_file_dialog(self):
        """Open file dialog for upload"""
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Select File to Upload",
            "",
            "All Files (*.*)"
        )
        
        if file_path:
            self.statusBar().showMessage(f"Uploading: {Path(file_path).name}")
            QApplication.processEvents()
            
            if self.api_client.upload_file(file_path):
                self.statusBar().showMessage("Upload successful")
                self.load_files()
            else:
                QMessageBox.warning(self, "Error", "Failed to upload file")
    
    def download_selected(self):
        """Download the selected file"""
        selected = self.file_table.selectedItems()
        if not selected:
            QMessageBox.information(self, "Info", "Please select a file to download")
            return
        
        row = selected[0].row()
        filename = self.file_table.item(row, 0).text()
        
        save_path, _ = QFileDialog.getSaveFileName(
            self,
            "Save File",
            filename,
            "All Files (*.*)"
        )
        
        if save_path:
            if self.api_client.download_file(filename, save_path):
                self.statusBar().showMessage(f"Downloaded: {filename}")
            else:
                QMessageBox.warning(self, "Error", "Failed to download file")
    
    def delete_selected(self):
        """Delete the selected file"""
        selected = self.file_table.selectedItems()
        if not selected:
            QMessageBox.information(self, "Info", "Please select a file to delete")
            return
        
        row = selected[0].row()
        filename = self.file_table.item(row, 0).text()
        
        reply = QMessageBox.question(
            self,
            "Confirm Delete",
            f"Delete '{filename}'?",
            QMessageBox.Yes | QMessageBox.No
        )
        
        if reply == QMessageBox.Yes:
            if self.api_client.delete_file(filename):
                self.statusBar().showMessage(f"Deleted: {filename}")
                self.load_files()
            else:
                QMessageBox.warning(self, "Error", "Failed to delete file")
    
    def closeEvent(self, event):
        """Clean up on close"""
        if self.sync_worker:
            self.sync_worker.stop()
            self.sync_worker.wait()
        self.sync_timer.stop()
        event.accept()

# =============================================================================
# APPLICATION ENTRY POINT
# =============================================================================

def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    
    # Set application stylesheet
    app.setStyleSheet("""
        QMainWindow {
            background-color: #f5f5f5;
        }
        QPushButton {
            padding: 8px 16px;
            border-radius: 4px;
            background-color: #4a90d9;
            color: white;
            border: none;
        }
        QPushButton:hover {
            background-color: #357abd;
        }
        QPushButton:disabled {
            background-color: #cccccc;
        }
        QTableWidget {
            gridline-color: #ddd;
            border: 1px solid #ccc;
        }
        QTableWidget::item:selected {
            background-color: #4a90d9;
            color: white;
        }
        QGroupBox {
            font-weight: bold;
            border: 1px solid #ccc;
            border-radius: 4px;
            margin-top: 10px;
            padding-top: 10px;
        }
        QGroupBox::title {
            subcontrol-origin: margin;
            subcontrol-position: top left;
            padding: 0 5px;
        }
    """)
    
    # Create API client
    api_client = APIClient(SERVER_URL)
    
    # Show login dialog
    login_dialog = LoginDialog(api_client)
    if login_dialog.exec_() != QDialog.Accepted:
        sys.exit(0)
    
    # Show main window
    window = MainWindow(api_client)
    window.show()
    
    sys.exit(app.exec_())

if __name__ == "__main__":
    main()