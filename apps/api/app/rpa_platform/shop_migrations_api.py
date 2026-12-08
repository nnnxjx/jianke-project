"""Explicit drain-and-confirm shop Agent migration; never rewrites executions."""
from datetime import datetime, timezone
import hashlib

from sqlalchemy import select, update

from .schema import shop_agent_binding, shop_browser_profile, task_plan, task_execution, agent_device


def register_routes(app, repository):
    from fastapi import Depends
    from fastapi.responses import JSONResponse
    from pydantic import BaseModel, Field
    from .api import _username

    class Start(BaseModel):
        targetAgentId: str
        expectedRevision: int=Field(ge=1)
        requestId: str=Field(min_length=1,max_length=128)

    class Complete(BaseModel):
        migrationId: str
        expectedRevision: int=Field(ge=1)
        oldEnvironmentStopped: bool=False
        targetLoginVerified: bool=False

    def run(binding_id, request, actor, action):
        try:
            with repository.engine.begin() as conn:
                row=conn.execute(select(shop_agent_binding).where(shop_agent_binding.c.id==binding_id).with_for_update()).mappings().first()
                if row is None:
                    raise ValueError('SHOP_BINDING_NOT_FOUND')
                now=datetime.now(timezone.utc).replace(tzinfo=None)
                if action=='start':
                    migration_id=hashlib.sha256((binding_id+'\0'+request.requestId).encode()).hexdigest()[:26].upper()
                    if row['migration_id']==migration_id:
                        if row['migration_target_agent_id'] and row['migration_target_agent_id']!=request.targetAgentId:
                            raise ValueError('SHOP_AGENT_CONFLICT')
                        if row['status']=='ACTIVE' and row['revision']>request.expectedRevision and row['agent_id']!=request.targetAgentId:
                            raise ValueError('SHOP_AGENT_CONFLICT')
                        return {'migrationId':migration_id,'revision':row['revision'],'status':row['status']}
                    if row['revision']!=request.expectedRevision or row['status']!='ACTIVE':
                        raise ValueError('SHOP_BINDING_REVISION_CHANGED')
                    target=conn.execute(select(agent_device).where(agent_device.c.id==request.targetAgentId,
                        agent_device.c.status!='REVOKED',agent_device.c.token_hash.is_not(None))).mappings().first()
                    if target is None or target['id']==row['agent_id']:
                        raise ValueError('AGENT_NOT_FOUND')
                    values=dict(status='MIGRATING',migration_id=migration_id,migration_target_agent_id=target['id'],migration_started_at=now)
                else:
                    migration_id=request.migrationId
                    if row['migration_id']!=migration_id:
                        raise ValueError('SHOP_BINDING_REVISION_CHANGED')
                    if row['status']=='ACTIVE':
                        if row['revision'] not in (request.expectedRevision,request.expectedRevision+1):
                            raise ValueError('SHOP_BINDING_REVISION_CHANGED')
                        if action=='complete' and row['revision']==request.expectedRevision:
                            raise ValueError('SHOP_MIGRATION_CANCELLED')
                        if action=='cancel' and row['revision']!=request.expectedRevision:
                            raise ValueError('SHOP_MIGRATION_ALREADY_COMPLETED')
                        return {'migrationId':migration_id,'revision':row['revision'],'status':'ACTIVE'}
                    if row['revision']!=request.expectedRevision:
                        raise ValueError('SHOP_BINDING_REVISION_CHANGED')
                    values=dict(status='ACTIVE',migration_target_agent_id=None,migration_started_at=None)
                    if action=='complete':
                        if not request.oldEnvironmentStopped or not request.targetLoginVerified:
                            raise ValueError('SHOP_MIGRATION_CONFIRMATION_REQUIRED')
                        active=conn.execute(select(task_execution.c.id).where(task_execution.c.shop_binding_id==binding_id,
                            task_execution.c.status.in_(('PENDING_ASSIGNMENT','QUEUED','RUNNING'))).limit(1)).first()
                        if active:
                            raise ValueError('SHOP_BINDING_ACTIVE_EXECUTIONS')
                        target=conn.execute(select(agent_device).where(agent_device.c.id==row['migration_target_agent_id'],agent_device.c.status!='REVOKED')).mappings().first()
                        if target is None:
                            raise ValueError('AGENT_NOT_FOUND')
                        revision=row['revision']+1
                        values.update(agent_id=target['id'],revision=revision)
                        profile=conn.execute(select(shop_browser_profile).where(shop_browser_profile.c.origin_type_hash==row['origin_type_hash']).with_for_update()).mappings().one()
                        generation=profile['generation']+1; environment=profile['environment_revision']+1
                        conn.execute(update(shop_browser_profile).where(shop_browser_profile.c.id==profile['id']).values(
                            generation=generation,environment_revision=environment,updated_by=actor,updated_at=now))
                        plans=conn.execute(select(task_plan).where(task_plan.c.shop_binding_id==binding_id).with_for_update()).mappings().all()
                        for plan in plans:
                            browser={**plan['browser_json'],'generation':generation,'environmentRevision':environment}
                            snapshot={**(plan['routing_snapshot_json'] or {}),'bindingRevision':revision,'profileGeneration':generation,'environmentRevision':environment}
                            conn.execute(update(task_plan).where(task_plan.c.id==plan['id']).values(agent_id=target['id'],binding_revision=revision,
                                browser_json=browser,routing_snapshot_json=snapshot,updated_at=now))
                conn.execute(update(shop_agent_binding).where(shop_agent_binding.c.id==binding_id).values(**values,updated_by=actor,updated_at=now))
                repository._audit(conn,'SHOP_MIGRATION_'+action.upper(),'SHOP_AGENT_BINDING',binding_id,actor,
                    {'agentId':row['agent_id'],'revision':row['revision']},{'migrationId':migration_id,**{k:v for k,v in values.items() if not isinstance(v,datetime)}})
                return {'migrationId':migration_id,'revision':values.get('revision',row['revision']),'status':values['status']}
        except ValueError as error:
            return JSONResponse(status_code=404 if str(error)=='SHOP_BINDING_NOT_FOUND' else 409,content={'code':str(error)})

    @app.post('/api/v1/shop-agent-bindings/{binding_id}/migrations')
    def start(binding_id:str,request:Start,actor:str=Depends(_username)):
        return run(binding_id,request,actor,'start')

    @app.post('/api/v1/shop-agent-bindings/{binding_id}/migration-completions')
    def complete(binding_id:str,request:Complete,actor:str=Depends(_username)):
        return run(binding_id,request,actor,'complete')

    @app.post('/api/v1/shop-agent-bindings/{binding_id}/migration-cancellations')
    def cancel(binding_id:str,request:Complete,actor:str=Depends(_username)):
        return run(binding_id,request,actor,'cancel')
