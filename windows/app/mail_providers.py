"""Provider settings used by the desktop UI, IMAP and SMTP. No credentials here."""
from ipaddress import ip_address
import re
import ssl


PROVIDERS = {'mailru': 'Mail.ru', 'yandex': 'Яндекс', 'gmail': 'Gmail', 'custom': 'Другой сервер'}
_HOSTS = {
    'mailru': ('imap.mail.ru', 'smtp.mail.ru'),
    'yandex': ('imap.yandex.ru', 'smtp.yandex.ru'),
    'gmail': ('imap.gmail.com', 'smtp.gmail.com'),
    'custom': ('', ''),
}
_DOMAINS = {
    'mailru': {'mail.ru', 'bk.ru', 'inbox.ru', 'list.ru', 'internet.ru'},
    'yandex': {'ya.ru', 'yandex.ru', 'yandex.com', 'yandex.by', 'yandex.kz', 'yandex.uz', 'yandex.com.tr'},
    'gmail': {'gmail.com', 'googlemail.com'},
}


def detect_provider(account):
    """Suggest a preset to the user. Never route stored credentials by the suffix."""
    _, at, domain = account.strip().lower().rpartition('@')
    return next((name for name, domains in _DOMAINS.items() if at and domain in domains), 'custom')


def defaults(provider):
    if not isinstance(provider, str) or provider not in PROVIDERS:
        raise ValueError('Выберите почтовый сервис.')
    imap, smtp = _HOSTS[provider]
    return dict(provider=provider, login='', imap_host=imap, smtp_host=smtp,
                imap_port=993, smtp_port=465, imap_security='ssl', smtp_security='ssl')


def _host(host, protocol):
    host = host.strip() if isinstance(host, str) else ''
    if not host:
        raise ValueError(f'Введите имя сервера {protocol}.')
    try:
        # Brackets delimit an IPv6 literal in URLs, not in getaddrinfo().
        ip = ip_address(host[1:-1] if host.startswith('[') and host.endswith(']') else host)
        if '%' not in host:
            return str(ip)
    except ValueError:
        pass
    try:
        name = host.encode('idna').decode('ascii').lower().removesuffix('.')
        if len(name) <= 253 and all(
                re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', part)
                for part in name.split('.')):
            return name
    except UnicodeError:
        pass
    raise ValueError(f'Проверьте адрес {protocol}. Укажите только имя сервера без протокола и порта.')


def normalize(config=None):
    """Validate before opening a socket. Old installations always used Mail.ru."""
    if config is None:
        return defaults('mailru')
    if not isinstance(config, dict):
        raise ValueError('Проверьте параметры почтового сервиса.')
    settings = defaults(config.get('provider'))
    if settings['provider'] != 'custom':
        # Presets are fixed. Never accept host or login overrides from stale UI fields.
        return settings
    login = config.get('login', '')
    if not isinstance(login, str) or any(ord(char) < 32 or ord(char) == 127 for char in login):
        raise ValueError('Проверьте логин почтового сервера.')
    settings['login'] = login.strip()
    for service, tls_port in [('imap', 143), ('smtp', 587)]:
        protocol = service.upper()
        settings[service + '_host'] = _host(config.get(service + '_host'), protocol)
        security = config.get(service + '_security', 'ssl')
        if security not in ('ssl', 'starttls'):
            raise ValueError(f'Для {protocol} выберите SSL/TLS или STARTTLS.')
        settings[service + '_security'] = security
        key = service + '_port'
        port = str(config.get(key, tls_port if security == 'starttls' else settings[key])).strip()
        if not re.fullmatch('[0-9]{1,5}', port) or not 1 <= int(port) <= 65535:
            raise ValueError(f'Укажите порт {protocol} от 1 до 65535.')
        settings[key] = int(port)
    return settings


def login_for(config, account):
    """Public Yandex aliases use the mailbox name, custom domains the full address."""
    if config['login']:
        return config['login']
    if config['provider'] == 'yandex' and detect_provider(account) == 'yandex':
        return account.strip().rpartition('@')[0]
    return account


def password_for(config, password):
    """App passwords can be displayed in groups. Ordinary passwords are opaque."""
    if config['provider'] != 'custom':
        password = password.strip()
        if re.fullmatch(r'[a-zA-Z0-9]{4}(?:[\s\u200b]+[a-zA-Z0-9]{4}){3}', password):
            password = re.sub(r'[\s\u200b]+', '', password)
    if not password or any(ch in password for ch in '\0\r\n'):
        raise ValueError('Введите пароль для почтового приложения без переноса строки.')
    return password


def auth_error(config, protocol, error=None):
    """Translate known failure classes without copying any part of a server reply."""
    service = config['provider']
    reason = str(error).casefold()
    if any(text in reason for text in ('too many', 'rate limit', 'temporarily', 'try again later')):
        return f'Сервер {protocol} временно ограничил вход. Закройте лишние подключения и повторите позже.'
    if any(text in reason for text in ('oauth required', 'oauth2 required', 'basic authentication is disabled')):
        return f'Сервер {protocol} не разрешает вход по паролю. Вход через браузер (OAuth) пока не поддерживается.'
    if service == 'mailru':
        if protocol == 'IMAP' and any(text in reason for text in (
                'imap is disabled', 'imap disabled', 'imap access disabled', 'imap access is disabled')):
            return ('Доступ по IMAP отключён. Проверьте доступ внешних приложений в Mail.ru. '
                    'Для корпоративной почты VK WorkSpace обратитесь к администратору.')
        if any(text in reason for text in ('application password', 'app password', 'application-specific password')):
            return (f'Для входа по {protocol} используйте полный адрес ящика и пароль для внешнего '
                    'приложения Mail.ru или VK WorkSpace. Если создать его нельзя, обратитесь к администратору.')
    tips = {
        'mailru': (f'Укажите полный адрес ящика и пароль для внешнего приложения Mail.ru. '
                   f'Для корпоративной почты VK WorkSpace уточните у администратора доступ по {protocol}.'),
        'yandex': 'Проверьте адрес, пароль приложения Яндекса и разрешение доступа по IMAP в настройках Почты.',
        'gmail': 'Проверьте полный адрес Gmail и пароль приложения Google.',
        'custom': 'Уточните у администратора логин, пароль и разрешение на доступ по этому протоколу.',
    }
    hint = tips[service]
    if service in ('custom', 'gmail'):
        hint += ' Если разрешён только вход через браузер (OAuth), этот способ подключения не подходит.'
    return f'Не удалось войти на сервер {protocol}. {hint}'


def connection_error(config, service, exc):
    host, port = config[service + '_host'], config[service + '_port']
    name = f'{service.upper()} ({host}, порт {port})'
    if isinstance(exc, ssl.SSLCertVerificationError):
        return f'Не удалось проверить сертификат {name}. Проверьте имя сервера и доверие к его сертификату.'
    if isinstance(exc, ssl.SSLError):
        return f'Не удалось установить защищённое соединение с {name}. Проверьте порт и тип шифрования.'
    if isinstance(exc, TimeoutError):
        return f'Сервер {name} не ответил вовремя. Проверьте сеть и доступ к серверу.'
    return f'Не удалось подключиться к {name}. Проверьте адрес, порт, тип шифрования и подключение к сети.'


def sent_folder(inventory, preferred='Sent'):
    """Use the IMAP special-use flag even with localized and nested names."""
    choices = []
    for folder in inventory:
        name = folder['name']
        flags = {s.casefold() for s in folder.get('flags', ())}
        if (flags.intersection({r'\noselect', r'\nonexistent'}) or not name
                or name.casefold() in {'inbox', '_mailpilot_sync', '_mailpilot_tasks_v2','_mailpilot_tasks_public_v2'}):
            continue
        choices.append((name, flags))
    if preferred != 'Sent' and any(name == preferred for name, _ in choices):
        return preferred
    for name, flags in choices:
        if r'\sent' in flags:
            return name
    for name, _ in choices:
        if name.casefold() == preferred.casefold():
            return name
    # Some servers omit the flag in LIST. Do not select arbitrary similarly
    # named subfolders belonging to a project, another user, or an archive.
    aliases = {'sent', 'sent items', 'sent messages', 'sent mail', 'отправлено',
               'отправленные', 'отправленные письма', 'отправленные сообщения'}
    matches = [name for name, _ in choices if re.sub(
        r'^(?:\[(?:gmail|google mail)\]|inbox)[./]', '', name.casefold()) in aliases]
    return matches[0] if len(matches) == 1 else preferred
