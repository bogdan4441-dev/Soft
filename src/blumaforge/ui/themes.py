"""Theme + density → Qt stylesheet. Dark is the default; status is never encoded by color alone
(widgets prefix a symbol and a text label)."""
from __future__ import annotations

PALETTES = {
    "dark": dict(bg="#090C12", surface="#111722", surface2="#18202E", border="#2A3547", text="#E6EBF2", muted="#9AA7BA",
                 accent="#4EA1FF", ok="#4CD08A", warn="#F2B84B", err="#FF6B6B"),
    "light": dict(bg="#F4F7FA", surface="#FFFFFF", surface2="#EAF0F6", border="#C5D0DD", text="#14202E", muted="#52627A",
                  accent="#0B63CE", ok="#12794A", warn="#8A5A00", err="#B3261E"),
}
HC_DARK = dict(PALETTES["dark"], text="#FFFFFF", muted="#D5DDE8", border="#8FA3BF")
HC_LIGHT = dict(PALETTES["light"], text="#000000", muted="#1B2A3D", border="#33465F")
DENSITY = {"comfortable": (14, 8), "compact": (12, 4), "dense": (11, 2)}  # (font px, row padding px)
SYMBOL = {"PASS": "✓", "WARNING": "⚠", "ERROR": "✖", "INFO": "ⓘ", "NOT_RUN": "—"}


def resolve(theme: str, system_dark: bool = True) -> str:
    return ("dark" if system_dark else "light") if theme == "system" else theme


def palette(theme: str, contrast: str = "standard", system_dark: bool = True) -> dict:
    name = resolve(theme, system_dark)
    if contrast == "high":
        return HC_DARK if name == "dark" else HC_LIGHT
    return PALETTES[name]


def stylesheet(theme: str, density: str = "comfortable", contrast: str = "standard", system_dark: bool = True) -> str:
    p = palette(theme, contrast, system_dark)
    font, pad = DENSITY.get(density, DENSITY["comfortable"])
    return f"""
QWidget {{ background:{p['bg']}; color:{p['text']}; font-size:{font}px; }}
QLabel {{ background:transparent; }}
QFrame#card, QTextBrowser, QPlainTextEdit {{ background:{p['surface']}; border:1px solid {p['border']}; border-radius:6px; }}
QListWidget#nav {{ background:{p['surface']}; border:none; border-right:1px solid {p['border']}; padding:6px; }}
QListWidget#nav::item {{ padding:{pad + 4}px 10px; border-radius:6px; }}
QListWidget#nav::item:selected {{ background:{p['accent']}; color:#FFFFFF; }}
QPushButton {{ background:{p['surface2']}; border:1px solid {p['border']}; border-radius:6px; padding:{pad}px 12px; }}
QPushButton:hover {{ border-color:{p['accent']}; }}
QPushButton:focus, QLineEdit:focus, QComboBox:focus, QTableView:focus {{ border:2px solid {p['accent']}; }}
QLineEdit, QComboBox {{ background:{p['surface']}; border:1px solid {p['border']}; border-radius:6px; padding:{pad}px 8px; }}
QTableWidget {{ background:{p['surface']}; alternate-background-color:{p['surface2']}; gridline-color:{p['border']};
  border:1px solid {p['border']}; selection-background-color:{p['accent']}; selection-color:#FFFFFF; }}
QHeaderView::section {{ background:{p['surface2']}; color:{p['muted']}; border:none; border-bottom:1px solid {p['border']}; padding:{pad + 2}px 8px; }}
QTabWidget::pane {{ border:1px solid {p['border']}; border-radius:6px; }}
QTabBar::tab {{ background:{p['surface']}; padding:{pad + 2}px 12px; border:1px solid {p['border']}; border-bottom:none; }}
QTabBar::tab:selected {{ background:{p['surface2']}; color:{p['accent']}; }}
QLabel#h1 {{ font-size:{font + 8}px; font-weight:600; }}
QLabel#muted {{ color:{p['muted']}; }}
QLabel#planned {{ color:{p['warn']}; font-weight:600; }}
QDialog {{ background:{p['surface']}; }}
"""
