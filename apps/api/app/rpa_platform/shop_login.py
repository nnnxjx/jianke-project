"""Shop login settings: page-managed encrypted passwords and lease-scoped delivery."""
from datetime import datetime, timezone
import hashlib

from cryptography.fernet import Fernet, InvalidToken
from pydantic import ConfigDict
from sqlalchemy import select, insert, update
from sqlalchemy.exc import IntegrityError

from .schema import shop_login_config, shop_agent_binding
from .shop_routing import ulid


def public(row):
    if row is None:
        return {'revision':0,'loginMethod':'MANUAL','loginAccount':'','loginPhone':'','otpChannelId':None,'hasPassword':False}
    return {'originType':row['origin_type'], 'revision':row['revision'], 'loginMethod':row['login_method'],
            'loginAccount':row['login_account'], 'loginPhone':row['login_phone'], 'otpChannelId':row['otp_channel_id'],
            'hasPassword':bool(row['password_ciphertext'])}


def register_routes(app, repository):
    from fastapi import Depends
    from fastapi.responses import JSONResponse
    from pydantic import BaseModel, Field
    from .api import _username, ExecutionLeaseRequest

    class LoginUpdate(BaseModel):
        model_config = ConfigDict(extra='forbid')
        expectedRevision: int = Field(ge=0)
        loginMethod: str
        loginAccount: str = Field(default='',max_length=256)
        loginPhone: str = Field(default='',max_length=32)
        otpChannelId: str | None = Field(default=None,max_length=64)
        password: str | None = Field(default=None,max_length=4096,repr=False)

    def find_shop(origin):
        if not any(s['originType']==origin for s in app.state.shop_directory.list_shops()['items']):
            raise ValueError('SHOP_NOT_FOUND')

    def error_response(error):
        code=str(error)
        return JSONResponse(status_code=404 if code=='SHOP_NOT_FOUND' else 409 if code in ('LOGIN_CONFIG_REVISION_CHANGED','SHOP_BINDING_ACTIVE_EXECUTIONS','SHOP_BINDING_MIGRATING') else 422,content={'code':code})

    @app.get('/api/v1/shop-login-configs')
    def list_login_summaries():
        # A single query, independent of the upstream directory. Do not select
        # account details or return credential references/ciphertext to the list.
        with repository.engine.connect() as conn:
            rows = conn.execute(select(
                shop_login_config.c.origin_type,
                shop_login_config.c.login_method,
                shop_login_config.c.revision,
                (shop_login_config.c.password_ciphertext.is_not(None) & (shop_login_config.c.password_ciphertext != '')).label('has_password'),
            ).order_by(shop_login_config.c.origin_type)).mappings().all()
        return {'items': [{'originType': row['origin_type'], 'loginMethod': row['login_method'],
                           'revision': row['revision'], 'hasPassword': bool(row['has_password'])}
                          for row in rows]}

    @app.get('/api/v1/shops/{origin}/login-config')
    def get_login(origin:str):
        try:
            find_shop(origin)
            with repository.engine.connect() as conn:
                row=conn.execute(select(shop_login_config).where(shop_login_config.c.origin_type_hash==hashlib.sha256(origin.encode()).hexdigest())).mappings().first()
            return public(row)
        except ValueError as error:
            return error_response(error)

    @app.put('/api/v1/shops/{origin}/login-config')
    def put_login(origin:str, request:LoginUpdate, actor:str=Depends(_username)):
        try:
            find_shop(origin)
            if request.loginMethod not in ('MANUAL','PASSWORD','SMS'):
                raise ValueError('LOGIN_CONFIG_INVALID')
            if request.loginMethod == 'PASSWORD' and not request.loginAccount.strip():
                raise ValueError('LOGIN_CONFIG_INVALID')
            if request.password is not None and (request.loginMethod != 'PASSWORD' or not request.password):
                raise ValueError('LOGIN_CONFIG_INVALID')
            settings=app.state.shop_directory.settings
            ciphertext=None
            if request.password is not None:
                try:
                    ciphertext=Fernet(settings.shop_credential_encryption_key.encode()).encrypt(request.password.encode()).decode()
                except (ValueError,TypeError):
                    raise ValueError('SHOP_CREDENTIAL_KEY_REQUIRED') from None
            digest=hashlib.sha256(origin.encode()).hexdigest()
            with repository.engine.begin() as conn:
                binding=conn.execute(select(shop_agent_binding).where(shop_agent_binding.c.origin_type_hash==digest).with_for_update()).mappings().first()
                if binding:
                    from .schema import task_execution
                    if conn.execute(select(task_execution.c.id).where(task_execution.c.shop_binding_id==binding['id'],task_execution.c.status.in_(('QUEUED','RUNNING'))).limit(1)).first():
                        raise ValueError('SHOP_BINDING_ACTIVE_EXECUTIONS')
                    if binding['status']!='ACTIVE':
                        raise ValueError('SHOP_BINDING_MIGRATING')
                row=conn.execute(select(shop_login_config).where(shop_login_config.c.origin_type_hash==digest).with_for_update()).mappings().first()
                revision=row['revision'] if row else 0
                if revision!=request.expectedRevision:
                    raise ValueError('LOGIN_CONFIG_REVISION_CHANGED')
                if request.loginMethod == 'PASSWORD' and request.password is None and (row is None or not row['password_ciphertext']):
                    raise ValueError('LOGIN_CONFIG_INVALID')
                now=datetime.now(timezone.utc).replace(tzinfo=None)
                values=dict(login_method=request.loginMethod,login_account=request.loginAccount,login_phone=request.loginPhone,
                    otp_channel_id=request.otpChannelId,revision=revision+1,updated_by=actor,updated_at=now)
                if request.password is not None:
                    values.update(password_ciphertext=ciphertext)
                if row:
                    conn.execute(update(shop_login_config).where(shop_login_config.c.id==row['id']).values(**values))
                    resource_id=row['id']
                else:
                    resource_id=ulid()
                    conn.execute(insert(shop_login_config).values(id=resource_id,origin_type=origin,origin_type_hash=digest,
                        created_by=actor,created_at=now,**values))
                saved=conn.execute(select(shop_login_config).where(shop_login_config.c.id==resource_id)).mappings().one()
                repository._audit(conn,'SHOP_LOGIN_CONFIG_UPDATED','SHOP_LOGIN_CONFIG',resource_id,actor,
                    {'revision':revision}, {'originType':origin,'revision':revision+1,'hasPassword':bool(saved['password_ciphertext'])})
            return public(saved)
        except IntegrityError:
            return JSONResponse(status_code=409,content={'code':'LOGIN_CONFIG_REVISION_CHANGED'})
        except ValueError as error:
            return error_response(error)

    @app.post('/api/v1/executions/{execution_id}/shop-login-context')
    def get_runtime_login(execution_id:str,request:ExecutionLeaseRequest):
        try:
            with repository.engine.begin() as conn:
                execution=repository._assert_lease(conn,execution_id,request.agentId,request.leaseToken,request.leaseGeneration)
                if execution['routing_policy']!='SHOP_AFFINITY' or execution['status']!='RUNNING':
                    raise ValueError('LEASE_INVALID')
                from .shop_routing import assert_binding
                assert_binding(conn,execution)
                row=conn.execute(select(shop_login_config).where(shop_login_config.c.origin_type_hash==hashlib.sha256(execution['origin_type'].encode()).hexdigest())).mappings().first()
            if row is None:
                return JSONResponse(content={'configured':False},headers={'Cache-Control':'no-store'})
            password=''
            if row['password_ciphertext']:
                settings=app.state.shop_directory.settings
                password=Fernet(settings.shop_credential_encryption_key.encode()).decrypt(row['password_ciphertext'].encode()).decode()
            return JSONResponse(content={'configured':True,'originType':row['origin_type'],'loginAccount':row['login_account'],
                    'loginPhone':row['login_phone'] if row['login_method'] != 'PASSWORD' else '',
                    'otpChannelId':row['otp_channel_id'] if row['login_method'] != 'PASSWORD' else None,
                    'loginMethod':row['login_method'],'password':password},
                    headers={'Cache-Control':'no-store'})
        except (ValueError,InvalidToken,KeyError,TypeError):
            return JSONResponse(status_code=409,content={'code':'SHOP_LOGIN_CONTEXT_UNAVAILABLE'})
