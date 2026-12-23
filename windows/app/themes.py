"""MailPilot desktop color tokens shared by Qt styles, delegates and rich text."""
from dataclasses import dataclass

DEFAULT_THEME = 'sage'
DARK_THEME = 'graphite'


@dataclass(frozen=True)
class Theme:
    name: str
    label: str
    bg: str
    card: str
    rail: str
    rail_active: str
    rail_text: str
    brand: str
    fg: str
    muted: str
    line: str
    accent: str
    selected: str
    unread: str
    blue: str
    blue_bg: str
    amber: str
    amber_bg: str
    hover: str
    subtle: str

    @property
    def dark(self):
        return self.name == DARK_THEME

    @property
    def on_accent(self):
        return '#102c27' if self.dark else '#ffffff'

    @property
    def primary_hover(self):
        return {'sage': '#0a594b', 'linen': '#694219', 'fog': '#244b80',
                'graphite': '#a8ebdb', 'classic': '#09665f'}[self.name]


# Background / panels / sidebar, text / lines / selection, status labels, hover.
THEMES = {t.name: t for t in (
    Theme('sage', 'Шалфей',
          '#e9efec', '#f7faf7', '#203936', '#365752', '#dcf0e9', '#57cfb4',
          '#213631', '#4c645d', '#cedbd5', '#136957', '#dceee5', '#eef5f1',
          '#265f8c', '#dfedf6', '#754904', '#f9edcc', '#e3efe9', '#edf3ef'),
    Theme('linen', 'Бумага',
          '#f0ede6', '#fcf9f1', '#403b33', '#5e5547', '#fbefdb', '#e5b47a',
          '#332e26', '#685f4e', '#ddd5c5', '#815421', '#f4e6cd', '#f7f1e4',
          '#2f5c80', '#e1ebef', '#81451d', '#fae3c9', '#f4eddd', '#f5f1e7'),
    Theme('fog', 'Туман',
          '#e6edf5', '#f6f9fd', '#1d3048', '#354e6e', '#e3efff', '#94bdf6',
          '#203048', '#50647c', '#d0dbe8', '#315e97', '#dfeafa', '#eaf1fa',
          '#1c5f8e', '#ddebf7', '#784903', '#f8e9c8', '#e3eef9', '#edf2f9'),
    Theme('graphite', 'Графит',
          '#1e242a', '#282f36', '#171d22', '#314348', '#dee7eb', '#82d8c6',
          '#e7edf0', '#b1bfcb', '#414c55', '#8ddccc', '#304c4d', '#2e3942',
          '#9ccfff', '#31465a', '#ffdb9a', '#58462b', '#36434b', '#303840'),
    Theme('classic', 'Классика',
          '#f2f5f9', '#ffffff', '#13253b', '#25475c', '#d9e5f1', '#22c0ae',
          '#15283e', '#53687e', '#dce4ec', '#08776f', '#ddf3ef', '#edf5ff',
          '#1262b2', '#e2effd', '#774802', '#fff1ce', '#eef4f7', '#f6f8fb'),
)}


def palette(value=None):
    """Allow existing widget callers to pass the old dark flag."""
    if isinstance(value, Theme):
        return value
    if value is True or value == 'dark':
        return THEMES[DARK_THEME]
    if value is False or value == 'light':
        return THEMES['classic']
    if isinstance(value, str) and value in THEMES:
        return THEMES[value]
    return THEMES[DEFAULT_THEME]


def load_theme(settings):
    # The former default was 'light'. Switch it to Sage once on upgrade.
    # An explicit Classic choice uses its own ID and survives later launches.
    current = settings.get('theme')
    name = DEFAULT_THEME if current == 'light' else palette(current).name
    last = palette(settings.get('day_theme'))
    settings['theme'] = name
    settings['day_theme'] = name if name != DARK_THEME else (DEFAULT_THEME if last.dark else last.name)
