"""Transactional shop affinity and immutable execution routing snapshots."""
from datetime import datetime, timezone
import hashlib
import secrets
import time
from functools import wraps

from sqlalchemy import select, insert, update, func, or_, and_
from sqlalchemy.exc import IntegrityError, OperationalError

from .schema import process, process_version, agent_device, task_plan, task_execution, shop_agent_binding, shop_browser_profile


def ulid():
    value = (int(time.time() * 1000) << 80) | secrets.randbits(80)
    alphabet = '0123456789ABCDEFGHJKMNPQRSTVWXYZ'
    out = ''
    for _ in range(26):
        out = alphabet[value & 31] + out
        value >>= 5
    return out


def retry_transaction(function):
    """Retry the entire rolled-back transaction on MySQL deadlock/lock timeout."""
    @wraps(function)
    def wrapped(*args, **kwargs):
        for attempt in range(3):
            try:
                return function(*args, **kwargs)
            except OperationalError as error:
                code = error.orig.args[0] if getattr(error.orig, 'args', ()) else None
                if code not in (1205, 1213) or attempt == 2:
                    raise
                time.sleep(0.05 * (attempt + 1))
    return wrapped


def check_capability(manifest, config):
    browser = manifest.get('browser', {})
    context = manifest.get('shopContext', {})
    if (not isinstance(browser,dict) or not isinstance(context,dict)
            or browser.get('managedProfileSupported') is not True
            or config['browserType'] not in browser.get('supportedTypes', [])
            or context.get('platformCode') != config['platform']):
        raise ValueError('SHOP_PROFILE_NOT_SUPPORTED')


def update_policy(repository, process_id, policy, config, revision, actor):
    if policy not in ('LEGACY', 'LOAD_BALANCED', 'FIXED_AGENT', 'SHOP_AFFINITY'):
        raise ValueError('ROUTING_CONFIG_INVALID')
    if policy == 'SHOP_AFFINITY':
        if (set(config) != {'platform', 'browserType'} or not isinstance(config['platform'], str)
                or not config['platform'].strip() or len(config['platform']) > 32
                or config['browserType'] not in ('chrome', 'sincerely')):
            raise ValueError('ROUTING_CONFIG_INVALID')
    elif config:
        raise ValueError('ROUTING_CONFIG_INVALID')
    with repository.engine.begin() as conn:
        row = conn.execute(select(process).where(process.c.id == process_id).with_for_update()).mappings().first()
        if row is None:
            raise ValueError('PROCESS_NOT_FOUND')
        if row['routing_revision'] != revision:
            raise ValueError('ROUTING_REVISION_CHANGED')
        if policy == 'SHOP_AFFINITY':
            version = conn.execute(select(process_version).where(process_version.c.process_id == process_id,
                process_version.c.status == 'PUBLISHED').order_by(process_version.c.published_sequence.desc())).mappings().first()
            if version is None:
                raise ValueError('PUBLISHED_VERSION_NOT_FOUND')
            check_capability(version['manifest_json'], config)
        result = conn.execute(update(process).where(process.c.id == process_id, process.c.routing_revision == revision)
            .values(routing_policy=policy, routing_config_json=config, routing_revision=revision + 1))
        if result.rowcount != 1:
            raise ValueError('ROUTING_REVISION_CHANGED')
        repository._audit(conn, 'PROCESS_ROUTING_UPDATED', 'PROCESS', process_id, actor,
                          {'policy': row['routing_policy'], 'revision': revision}, {'policy': policy, 'config': config, 'revision': revision + 1})
    return {'policy': policy, 'config': config, 'revision': revision + 1}


def _choose_agent(conn, requested):
    available = conn.execute(select(agent_device).where(agent_device.c.status == 'ONLINE',
        agent_device.c.token_hash.is_not(None)).order_by(agent_device.c.id).with_for_update()).mappings().all()
    if requested:
        if not any(a['id'] == requested for a in available):
            raise ValueError('AGENT_NOT_FOUND')
        return requested
    loads = []
    for candidate in available:
        count = conn.execute(select(func.count()).select_from(task_execution.outerjoin(task_plan,task_plan.c.id == task_execution.c.plan_id))
            .where(task_execution.c.status.in_(('QUEUED', 'RUNNING')),
                   or_(task_execution.c.agent_id == candidate['id'],
                       and_(task_execution.c.agent_id.is_(None), task_plan.c.agent_id == candidate['id'])))).scalar()
        loads.append((count, candidate['id']))
    if not loads:
        raise ValueError('NO_AVAILABLE_AGENT')
    return min(loads)[1]


def resolve(repository, conn, process_id, version, origin, requested_agent, browser, actor):
    row = conn.execute(select(process).where(process.c.id == process_id).with_for_update()).mappings().one()
    policy = row['routing_policy']
    if policy == 'LEGACY':
        if requested_agent:
            agent = repository._lock_agent(conn, requested_agent)
            if agent is not None and agent['deleted_at'] is not None:
                raise ValueError('AGENT_NOT_FOUND')
        return {'agent_id': requested_agent, 'browser_json': browser or {}}
    if policy in ('LOAD_BALANCED', 'FIXED_AGENT'):
        if policy == 'FIXED_AGENT' and not requested_agent:
            raise ValueError('AGENT_REQUIRED')
        return {'agent_id': _choose_agent(conn, requested_agent), 'browser_json': browser or {}, 'routing_policy': policy}
    if not isinstance(origin, str) or not origin.strip():
        raise ValueError('SHOP_IDENTITY_REQUIRED')
    origin = origin.strip()
    if len(origin) > 128:
        raise ValueError('SHOP_IDENTITY_INVALID')
    config = row['routing_config_json'] or {}
    check_capability(version['manifest_json'], config)
    shops = repository.shop_directory().list_shops()['items']
    shop = next((s for s in shops if s['originType'] == origin), None)
    if shop is None:
        raise ValueError('SHOP_NOT_FOUND')
    if shop['platform'] != config['platform']:
        raise ValueError('SHOP_PLATFORM_MISMATCH')
    digest = hashlib.sha256(origin.encode()).hexdigest()
    binding = conn.execute(select(shop_agent_binding).where(shop_agent_binding.c.origin_type_hash == digest).with_for_update()).mappings().first()
    if binding is None:
        agent_id = _choose_agent(conn, requested_agent)
        try:
            with conn.begin_nested():
                now = datetime.now(timezone.utc).replace(tzinfo=None)
                conn.execute(insert(shop_agent_binding).values(id=ulid(), origin_type=origin, origin_type_hash=digest,
                    agent_id=agent_id, status='ACTIVE', revision=1, created_by=actor, updated_by=actor, created_at=now, updated_at=now))
                conn.execute(insert(shop_browser_profile).values(id=ulid(), origin_type=origin, origin_type_hash=digest,
                    browser_type=config['browserType'], generation=1, environment_revision=1, status='READY',
                    created_by=actor, updated_by=actor, created_at=now, updated_at=now))
                repository._audit(conn,'SHOP_AGENT_BOUND','SHOP_AGENT_BINDING',None,actor,None,{'originType':origin,'agentId':agent_id})
                repository._audit(conn,'SHOP_PROFILE_CREATED','SHOP_BROWSER_PROFILE',None,actor,None,{'originType':origin,'browserType':config['browserType']})
        except IntegrityError:
            pass  # Concurrent first binding won: select its committed row under a locking read.
        binding = conn.execute(select(shop_agent_binding).where(shop_agent_binding.c.origin_type_hash == digest).with_for_update()).mappings().one()
    if binding['status'] != 'ACTIVE':
        raise ValueError('SHOP_BINDING_MIGRATING')
    if requested_agent and requested_agent != binding['agent_id']:
        raise ValueError('SHOP_AGENT_CONFLICT')
    device = repository._lock_agent(conn, binding['agent_id'])
    if device is None or device['status'] == 'REVOKED' or not device['token_hash']:
        raise ValueError('SHOP_AGENT_UNAVAILABLE')
    # Locking read sees the concurrent winner under MySQL REPEATABLE READ.
    profile = conn.execute(select(shop_browser_profile).where(shop_browser_profile.c.origin_type_hash == digest).with_for_update()).mappings().one()
    if profile['browser_type'] != config['browserType'] or profile['status'] != 'READY':
        raise ValueError('SHOP_PROFILE_NOT_SUPPORTED')
    snapshot = {**shop, 'profileId': profile['id'], 'profileGeneration': profile['generation'],
                'bindingRevision': binding['revision'], 'environmentRevision': profile['environment_revision']}
    spec = {**(browser or {}), 'managedProfile': True, 'type': profile['browser_type'], 'browserType': profile['browser_type'],
            'originType': origin, 'platform':shop['platform'], 'shopName':shop['shopName'], 'profileId': profile['id'], 'generation': profile['generation'],
            'environmentRevision': profile['environment_revision'], 'keepOpen': False}
    for key in ('profileDir', 'profileName', 'serviceScope'):
        spec.pop(key, None)
    return {'agent_id': binding['agent_id'], 'browser_json': spec, 'routing_policy': policy,
            'origin_type': origin, 'profile_id': profile['id'], 'shop_binding_id': binding['id'],
            'binding_revision': binding['revision'], 'routing_snapshot_json': snapshot}


def canonical_parameters(repository, conn, process_id, version, origin, parameters):
    row=conn.execute(select(process.c.routing_policy).where(process.c.id==process_id)).scalar()
    if row!='SHOP_AFFINITY':
        return parameters or {}
    if not isinstance(origin,str) or not origin.strip():
        raise ValueError('SHOP_IDENTITY_REQUIRED')
    current=next((s for s in repository.shop_directory().list_shops()['items'] if s['originType']==origin.strip()),None)
    if current is None:
        raise ValueError('SHOP_NOT_FOUND')
    values=dict(parameters or {})
    if values.get('shopName') and values['shopName']!=current['shopName']:
        raise ValueError('SHOP_IDENTITY_CONFLICT')
    if values.get('originType') and values['originType']!=current['originType']:
        raise ValueError('SHOP_IDENTITY_CONFLICT')
    properties=version['parameter_schema_json'].get('properties',{})
    for key in ('shopName','originType'):
        if key in properties:
            values[key]=current[key]
    return values


def execution_snapshot(conn, plan):
    if plan['routing_policy'] == 'LEGACY':
        return {}
    fields = {k: plan[k] for k in ('agent_id', 'origin_type', 'profile_id', 'routing_policy', 'shop_binding_id', 'binding_revision', 'routing_snapshot_json')}
    fields['browser_snapshot_json'] = plan['browser_json']
    if plan['routing_policy'] == 'SHOP_AFFINITY':
        assert_binding(conn, fields)
        fields['profile_generation'] = plan['browser_json']['generation']
    return fields


def validate_directory_identity(repository, snapshot):
    origin=snapshot['originType']
    current=next((s for s in repository.shop_directory().list_shops()['items'] if s['originType']==origin),None)
    if current is None:
        raise ValueError('SHOP_NOT_FOUND')
    if current['platform']!=snapshot['platform']:
        raise ValueError('SHOP_PLATFORM_MISMATCH')
    if current['shopName']!=snapshot['shopName']:
        # A queued job keeps its original shop snapshot. Recreate it after review
        # rather than silently accepting a new display identity in the browser.
        raise ValueError('SHOP_DIRECTORY_IDENTITY_CHANGED')


def assert_binding(conn, execution):
    binding = conn.execute(select(shop_agent_binding).where(shop_agent_binding.c.id == execution['shop_binding_id']).with_for_update()).mappings().first()
    profile = conn.execute(select(shop_browser_profile).where(shop_browser_profile.c.id == execution['profile_id']).with_for_update()).mappings().first()
    if (binding is None or profile is None or binding['revision'] != execution['binding_revision']
            or binding['agent_id'] != execution['agent_id']
            or binding['origin_type'] != execution['origin_type'] or profile['origin_type'] != execution['origin_type']or profile['status'] != 'READY'
            or (execution.get('profile_generation') is not None and profile['generation'] != execution['profile_generation'])):
        raise ValueError('SHOP_BINDING_REVISION_CHANGED')
    if binding['status'] != 'ACTIVE':
        raise ValueError('SHOP_BINDING_MIGRATING')
    device = conn.execute(select(agent_device.c.status).where(agent_device.c.id == binding['agent_id']).with_for_update()).scalar()
    if device is None or device == 'REVOKED':
        raise ValueError('SHOP_AGENT_UNAVAILABLE')


def register_routes(app, repository):
    from fastapi import Depends
    from fastapi.responses import JSONResponse
    from pydantic import BaseModel, Field
    from .api import _username

    class RoutingUpdate(BaseModel):
        policy: str
        config: dict = Field(default_factory=dict)
        expectedRevision: int = Field(ge=1)

    @app.get('/api/v1/processes/{process_id}/routing')
    def get_policy(process_id: str):
        with repository.engine.connect() as conn:
            row = conn.execute(select(process).where(process.c.id == process_id)).mappings().first()
        if row is None:
            return JSONResponse(status_code=404, content={'code': 'PROCESS_NOT_FOUND'})
        return {'policy': row['routing_policy'], 'config': row['routing_config_json'] or {}, 'revision': row['routing_revision']}

    @app.patch('/api/v1/processes/{process_id}/routing')
    def patch_policy(process_id: str, request: RoutingUpdate, actor: str = Depends(_username)):
        try:
            return update_policy(repository, process_id, request.policy, request.config, request.expectedRevision, actor)
        except ValueError as error:
            code = str(error)
            return JSONResponse(status_code=404 if code == 'PROCESS_NOT_FOUND' else 409 if code == 'ROUTING_REVISION_CHANGED' else 422, content={'code': code})

    @app.get('/api/v1/shop-agent-bindings')
    def list_bindings():
        devices={r['id']:r for r in repository.list_agents()}
        with repository.engine.connect() as conn:
            rows = conn.execute(select(shop_agent_binding, shop_browser_profile.c.id.label('profile_id'),
                shop_browser_profile.c.browser_type).join(shop_browser_profile,
                shop_browser_profile.c.origin_type_hash == shop_agent_binding.c.origin_type_hash)).mappings().all()
        return {'items': [{'id': r['id'], 'originType': r['origin_type'], 'agentId': r['agent_id'], 'status': r['status'],
                           'revision': r['revision'], 'profileId': r['profile_id'], 'browserType': r['browser_type'],
                           'agentName':devices.get(r['agent_id'],{}).get('name'),
                           'agentStatus':devices.get(r['agent_id'],{}).get('status','MISSING'),
                           'receiveEnabled':devices.get(r['agent_id'],{}).get('receive_enabled',False),
                           'migrationId':r['migration_id'] if r['status']=='MIGRATING' else None} for r in rows]}

    @app.get('/api/v1/shop-agent-bindings/{binding_id}/profile-context')
    def profile_context(binding_id:str,migrationTarget:bool=False):
        with repository.engine.connect() as conn:
            binding=conn.execute(select(shop_agent_binding).where(shop_agent_binding.c.id==binding_id)).mappings().first()
            if binding is None:
                return JSONResponse(status_code=404,content={'code':'SHOP_BINDING_NOT_FOUND'})
            profile=conn.execute(select(shop_browser_profile).where(shop_browser_profile.c.origin_type_hash==binding['origin_type_hash'])).mappings().one()
        if migrationTarget and binding['status']!='MIGRATING':
            return JSONResponse(status_code=409,content={'code':'SHOP_BINDING_REVISION_CHANGED'})
        current=next((s for s in repository.shop_directory().list_shops()['items'] if s['originType']==binding['origin_type']),None)
        if current is None:
            return JSONResponse(status_code=404,content={'code':'SHOP_NOT_FOUND'})
        increment=1 if migrationTarget else 0
        return {'agentId':binding['migration_target_agent_id'] if migrationTarget else binding['agent_id'],
                'bindingRevision':binding['revision']+increment,
                'profile':{'managedProfile':True,'profileId':profile['id'],'originType':profile['origin_type'],
                           'platform':current['platform'],'shopName':current['shopName'],'browserType':profile['browser_type'],
                           'generation':profile['generation']+increment,'environmentRevision':profile['environment_revision']+increment}}
