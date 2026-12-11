"""
Module centralisé des imports PyQt5
Élimine la duplication des imports dans les fichiers du projet
"""

# Widgets principaux
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QDialog,
    QVBoxLayout, QHBoxLayout, QGridLayout, QFormLayout,
    QLabel, QPushButton, QLineEdit, QTextEdit, QPlainTextEdit, QTextBrowser,
    QTableWidget, QTableWidgetItem, QTableWidgetSelectionRange, QHeaderView,
    QAbstractItemView, QListWidget, QListWidgetItem, QTreeWidget, QTreeWidgetItem, QComboBox, QCheckBox,
    QInputDialog, QMessageBox, QFileDialog, QProgressDialog, QDialogButtonBox,
    QToolBar, QToolButton, QAction, QActionGroup, QStatusBar, QSplitter, QTabWidget,
    QMenu, QMenuBar, QCompleter, QFrame, QScrollArea,
    QGroupBox, QButtonGroup, QRadioButton, QSpinBox,
    QProgressBar, QSizePolicy, QStackedWidget, QWidgetAction,
    QStyledItemDelegate, QStyleOptionViewItem, QToolTip
)

# Core Qt
from PyQt5.QtCore import (
    Qt, QTimer, QSettings, QEvent, QSize, QRect, QPoint,
    QMimeData, QUrl, QThread, QRunnable, QThreadPool,
    QObject, pyqtSignal, pyqtSlot, QVariant, QModelIndex,
    QAbstractTableModel, QStringListModel, QItemSelectionModel
)

# GUI et graphiques
from PyQt5.QtGui import (
    QKeySequence, QPainter, QPen, QColor, QBrush, QKeyEvent,
    QFont, QPixmap, QIcon, QImage, QPalette, QCursor, QTextCursor,
    QFontDatabase, QTextOption, QSyntaxHighlighter, QTextCharFormat
)

# Types d'événements Qt couramment utilisés
from PyQt5.QtCore import QEvent as QtEvent

# Alias pour compatibilité avec le code existant
QEventType = QtEvent.Type

__all__ = [
    # Widgets
    'QApplication', 'QMainWindow', 'QWidget', 'QDialog',
    'QVBoxLayout', 'QHBoxLayout', 'QGridLayout', 'QFormLayout',
    'QLabel', 'QPushButton', 'QLineEdit', 'QTextEdit', 'QPlainTextEdit', 'QTextBrowser',
    'QTableWidget', 'QTableWidgetItem', 'QTableWidgetSelectionRange', 'QHeaderView',
    'QAbstractItemView', 'QListWidget', 'QListWidgetItem', 'QTreeWidget', 'QTreeWidgetItem', 'QComboBox', 'QCheckBox',
    'QInputDialog', 'QMessageBox', 'QFileDialog', 'QProgressDialog', 'QDialogButtonBox',
    'QToolBar', 'QToolButton', 'QAction', 'QActionGroup', 'QStatusBar', 'QSplitter', 'QTabWidget',
    'QMenu', 'QMenuBar', 'QCompleter', 'QFrame', 'QScrollArea', 'QSizePolicy', 'QStackedWidget', 'QWidgetAction',
    'QStyledItemDelegate', 'QStyleOptionViewItem', 'QToolTip',
    'QGroupBox', 'QButtonGroup', 'QRadioButton', 'QSpinBox', 'QProgressBar',
    
    # Core
    'Qt', 'QTimer', 'QSettings', 'QEvent', 'QSize', 'QRect', 'QPoint',
    'QMimeData', 'QUrl', 'QThread', 'QRunnable', 'QThreadPool',
    'QObject', 'pyqtSignal', 'pyqtSlot', 'QVariant', 'QItemSelectionModel',
    'QModelIndex', 'QAbstractTableModel', 'QStringListModel',
    
    # GUI
    'QKeySequence', 'QPainter', 'QPen', 'QColor', 'QBrush', 'QKeyEvent',
    'QFont', 'QPixmap', 'QIcon', 'QImage', 'QPalette', 'QCursor', 'QTextCursor',
    'QFontDatabase', 'QTextOption', 'QSyntaxHighlighter', 'QTextCharFormat',
    
    # Aliases
    'QtEvent', 'QEventType'
]