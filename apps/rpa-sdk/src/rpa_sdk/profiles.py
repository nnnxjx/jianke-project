"""Shared shop profile identity, local registration, and lifecycle ownership.

No credentials or cookies are copied. Platform jobs and independent consumers use
the same spec and registry in the same Windows account.
"""
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit
from uuid import uuid4


class ProfileError(RuntimeError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Profile:
    profile_id: str
    origin_type: str
    browser_type: str
    generation: int
    environment_revision: int
    scope: str
    path: Path


def load_platform_spec():
    source = os.getenv('RPA_BROWSER_SPEC_FILE')
    if not source:
        return None
    try:
        value = json.loads(Path(source).read_text(encoding='utf-8-sig'))
        if not isinstance(value, dict):
            raise ValueError()
        return value
    except (OSError, ValueError, UnicodeError):
        raise ProfileError('BROWSER_CONFIG_INVALID') from None


def _identity(spec):
    if not isinstance(spec, dict) or spec.get('managedProfile') is not True:
        raise ProfileError('PROFILE_CONTEXT_INVALID')
    profile_id = spec.get('profileId')
    origin = spec.get('originType')
    browser = spec.get('browserType')
    generation = spec.get('generation')
    environment = spec.get('environmentRevision')
    scope = spec.get('serviceScope')
    try:
        url = urlsplit(scope) if isinstance(scope, str) else None
        valid = (isinstance(profile_id, str) and re.fullmatch(r'[0-9A-HJKMNP-TV-Z]{26}', profile_id)
                 and isinstance(origin, str) and 0 < len(origin.strip()) <= 128
                 and browser in ('chrome', 'sincerely')
                 and type(generation) is int and generation > 0
                 and type(environment) is int and environment > 0
                 and url and url.scheme in ('http', 'https') and url.hostname
                 and not url.username and not url.password and not url.query and not url.fragment)
    except (ValueError, TypeError):
        valid = False
    if not valid:
        raise ProfileError('PROFILE_CONTEXT_INVALID')
    return {'profileId': profile_id, 'originType': origin.strip(), 'browserType': browser,
            'generation': generation, 'environmentRevision': environment, 'serviceScope': scope.rstrip('/')}


def _scope_root(identity, root):
    base = Path(root) if root is not None else Path(os.getenv('LOCALAPPDATA', str(Path.home()))) / 'RpaAgent/profile-scopes'
    digest = hashlib.sha256(identity['serviceScope'].encode()).hexdigest()
    return base.expanduser().resolve() / digest


def _read_registry(path):
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(value, dict):
            raise ValueError()
        return value
    except (OSError, ValueError, UnicodeError):
        raise ProfileError('PROFILE_REGISTRY_INVALID') from None


def _write_registry(path, data):
    temporary = path.with_suffix('.' + uuid4().hex + '.tmp')
    try:
        temporary.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _key(identity):
    return f"{identity['profileId']}:g{identity['generation']}:e{identity['environmentRevision']}"


def _resolve(identity, root, existing=None):
    # Import lazily so browser.open can use this module without a circular import.
    from .browser import _profile_lock
    scope = _scope_root(identity, root)
    with _profile_lock(scope / 'registry-lock'):
        path = scope / 'profiles.json'
        registry = _read_registry(path)
        for entry in registry.values():
            if not isinstance(entry, dict) or not isinstance(entry.get('path'), str):
                raise ProfileError('PROFILE_REGISTRY_INVALID')
            if entry.get('profileId') == identity['profileId']:
                if (entry.get('originType') != identity['originType']
                        or entry.get('browserType') != identity['browserType']):
                    raise ProfileError('PROFILE_IDENTITY_CONFLICT')
        key = _key(identity)
        entry = registry.get(key)
        default = scope / 'browser-profiles' / identity['profileId'] / f"g{identity['generation']}-e{identity['environmentRevision']}"
        target = existing if existing is not None else Path(entry['path']) if entry else default
        target = target.expanduser().resolve()
        if entry and existing is not None and Path(entry['path']).resolve() != target:
            raise ProfileError('PROFILE_ALREADY_REGISTERED')
        normalized = os.path.normcase(str(target))
        for other_key, other in registry.items():
            if other_key != key and os.path.normcase(str(Path(other['path']).resolve())) == normalized:
                raise ProfileError('PROFILE_DIRECTORY_CONFLICT')
        if not entry:
            registry[key] = {**identity, 'path': str(target)}
            _write_registry(path, registry)
        return Profile(identity['profileId'], identity['originType'], identity['browserType'],
                       identity['generation'], identity['environmentRevision'], identity['serviceScope'], target)


@contextmanager
def session(spec, *, root=None):
    """Exclusively own a shop profile until its browser has closed."""
    from .browser import _profile_lock, _in_use, BrowserError
    identity = _identity(spec)
    try:
        profile = _resolve(identity, root)
        with _profile_lock(profile.path):
            if _in_use(profile.path):
                raise ProfileError('BROWSER_PROFILE_BUSY')
            yield profile
    except BrowserError as error:
        raise ProfileError(error.code) from None


def register_existing(spec, path, *, root=None):
    """Explicit maintenance: reuse a verified idle directory without moving data."""
    from .browser import _profile_lock, _in_use, BrowserError
    identity = _identity(spec)
    old = Path(path).expanduser().resolve()
    if not old.is_dir():
        raise ProfileError('PROFILE_DIRECTORY_NOT_FOUND')
    try:
        with _profile_lock(old):
            if _in_use(old):
                raise ProfileError('BROWSER_PROFILE_BUSY')
            return _resolve(identity, root, existing=old)
    except BrowserError as error:
        raise ProfileError(error.code) from None


def describe(spec, *, root=None):
    """Resolve metadata without taking browser ownership; use session before launch."""
    return _resolve(_identity(spec), root)


def managed():
    spec = load_platform_spec()
    return spec if spec and spec.get('managedProfile') is True else None


def start_selenium(factory):
    """Start a Selenium browser in the platform profile and hold its lock until quit."""
    spec = managed()
    if spec is None:
        raise ProfileError('PROFILE_CONTEXT_REQUIRED')
    owner = session(spec)
    profile = owner.__enter__()
    try:
        driver = factory(str(profile.path))
        original_quit = driver.quit
        closed = False

        def quit_owned(*args, **kwargs):
            nonlocal closed
            if closed:
                return
            try:
                original_quit(*args, **kwargs)
            finally:
                closed = True
                owner.__exit__(None, None, None)

        driver.quit = quit_owned
        return driver
    except BaseException:
        owner.__exit__(None, None, None)
        raise


def apply_login_config(inputs):
    """Merge lease-scoped login data, never into the persisted input snapshot."""
    result = dict(inputs)
    spec = managed()
    if spec is None:
        return result
    origin = spec['originType']
    if result.get('originType') not in (None, '', origin):
        raise ProfileError('PROFILE_IDENTITY_CONFLICT')
    result['originType'] = origin
    if spec.get('shopName'):
        if result.get('shopName') and result['shopName'] != spec['shopName']:
            raise ProfileError('SHOP_IDENTITY_CONFLICT')
        result['shopName'] = spec['shopName']
    source = os.getenv('RPA_SHOP_LOGIN_FILE')
    if source:
        path = Path(source)
        try:
            login = json.loads(path.read_text(encoding='utf-8-sig'))
            if not isinstance(login, dict) or login.get('originType') != origin:
                raise ValueError()
            # Never include these values in result writers or logger context.
            mapping = {'loginAccount': 'loginAccount', 'password': 'loginPassword',
                       'loginPhone': 'loginPhone', 'otpChannelId': 'otpChannelId'}
            for source_key, target_key in mapping.items():
                if login.get(source_key):
                    result[target_key] = login[source_key]
            # Existing login adapters read their OTP channel from a per-process
            # namespace. A workflow child owns its environment; passwords stay out.
            namespace = {'tmall':'TMALL', 'jd':'JD', 'ks':'KS', 'douyin':'DOUYIN'}.get(spec.get('platform'))
            if namespace and login.get('otpChannelId'):
                os.environ[namespace + '_OTP_CHANNEL_ID'] = str(login['otpChannelId'])
        except (OSError, ValueError, UnicodeError):
            raise ProfileError('SHOP_LOGIN_CONTEXT_INVALID') from None
        finally:
            path.unlink(missing_ok=True)
    return result
