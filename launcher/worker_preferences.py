import json
import os

LANGUAGES = ('automatic', 'en-US', 'pt-BR', 'ru', 'zh-Hans')


def _read(path):
    try:
        values = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    if not isinstance(values, dict):
        raise ValueError('invalid Electron preferences')
    return values


def language(layout):
    try:
        value = _read(layout.data / 'electron-preferences.json').get('locale')
    except (OSError, ValueError):
        value = None
    return value if value in LANGUAGES else 'automatic'


def rolled_back_noticed(layout):
    try:
        value = _read(layout.data / 'electron-preferences.json').get('rolled_back_noticed')
    except (OSError, ValueError):
        value = None
    return value if isinstance(value, str) else ''


def set_rolled_back_noticed(layout, version):
    _put(layout, 'rolled_back_noticed', version)


def set_language(layout, value):
    _put(layout, 'locale', value)


def _put(layout, key, value):
    path = layout.data / 'electron-preferences.json'
    values = _read(path)
    if values.get(key) == value:
        return
    values[key] = value
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps(values, ensure_ascii=True, indent=2) + '\n', encoding='utf-8')
    os.replace(temporary, path)
