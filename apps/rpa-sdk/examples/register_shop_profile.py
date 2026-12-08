"""Maintenance: export authorized shop context and register a verified idle directory.

Use the gateway's existing credential mechanism (for example requests .netrc),
never add passwords to command-line arguments. Run as the bound Agent's user.
"""
import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit

import requests
from rpa_sdk import profiles


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--center',required=True)
    parser.add_argument('--binding-id',required=True)
    parser.add_argument('--agent-id',required=True)
    parser.add_argument('--existing-directory',required=True)
    parser.add_argument('--output',required=True)
    parser.add_argument('--migration-target',action='store_true')
    args=parser.parse_args()
    center=args.center.rstrip('/')
    url=urlsplit(center)
    if url.scheme not in ('http','https') or not url.hostname or url.username or url.password or url.query or url.fragment:
        parser.error('center must be a configured HTTP(S) service URL without credentials')
    response=requests.get(center+'/api/v1/shop-agent-bindings/'+args.binding_id+'/profile-context',
                          params={'migrationTarget':str(args.migration_target).lower()},timeout=15,allow_redirects=False)
    if response.status_code!=200:
        raise RuntimeError('PROFILE_CONTEXT_FETCH_FAILED')
    data=response.json()
    if data['agentId']!=args.agent_id:
        raise RuntimeError('PROFILE_AGENT_MISMATCH')
    spec={**data['profile'],'serviceScope':center}
    profiles.register_existing(spec,Path(args.existing_directory))
    output=Path(args.output).resolve()
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(spec,ensure_ascii=False,indent=2),encoding='utf-8')
    print('PROFILE_REGISTERED profileId='+spec['profileId'])


if __name__=='__main__':
    main()
