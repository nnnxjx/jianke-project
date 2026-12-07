"""Read-only desktop acceptance workflow. Touches only its new test Profile."""
import json
import os
from pathlib import Path
import re
import socket
import time
from urllib.parse import urlsplit

from rpa_sdk import browser, profiles


def main():
    inputs=json.loads(Path(os.environ['RPA_INPUT_FILE']).read_text(encoding='utf-8-sig'))
    run_id=inputs['runId']
    if not re.fullmatch(r'[a-f0-9]{16}',run_id):
        raise ValueError('INVALID_TEST_RUN_ID')
    url=urlsplit(inputs['pageUrl'])
    if url.scheme!='http' or url.hostname!='127.0.0.1' or url.path!='/desktop-profile-test/'+run_id:
        raise ValueError('INVALID_LOCAL_TEST_PAGE')
    if inputs['stage'] not in ('write','read'):
        raise ValueError('INVALID_TEST_STAGE')
    spec={'managedProfile':True,'profileId':inputs['profileId'],
          'originType':'desktop-test-'+run_id,'browserType':'chrome',
          'generation':1,'environmentRevision':1,
          'serviceScope':inputs['centerUrl'].rstrip('/')+'/desktop-validation/'+run_id}
    spec_file=Path.cwd()/'desktop-profile-spec.json'
    spec_file.write_text(json.dumps(spec),encoding='utf-8')
    # This fixture supplies its own isolated context because the deployed center
    # may not yet expose the new shop routing endpoints. No existing shop mapped.
    os.environ['RPA_BROWSER_SPEC_FILE']=str(spec_file)
    expected=run_id
    prior=None
    print('DESKTOP_PROFILE_TEST_STARTED stage='+inputs['stage'],flush=True)
    try:
        with browser.open({'headless':False,'keepOpen':False}) as session:
            session.page.get(inputs['pageUrl'])
            prior=session.page.run_js("return localStorage.getItem('rpa-desktop-test-marker')")
            if inputs['stage']=='write':
                if prior is not None:
                    raise ValueError('EXPECTED_NEW_ISOLATED_PROFILE')
                session.page.run_js("localStorage.setItem('rpa-desktop-test-marker',arguments[0])",expected)
            elif prior!=expected:
                raise ValueError('PROFILE_MARKER_NOT_REUSED')
            if session.page.run_js("return localStorage.getItem('rpa-desktop-test-marker')")!=expected:
                raise ValueError('PROFILE_MARKER_VALIDATION_FAILED')
            # Keep the read-only local test page visible briefly for desktop QA.
            time.sleep(3)
        profile=profiles.describe(spec)
        output={'stage':inputs['stage'],'runId':run_id,'profileId':spec['profileId'],
                'profileDir':str(profile.path),'machine':socket.gethostname(),
                'executionId':os.getenv('RPA_EXECUTION_ID'),'markerReused':prior==expected,
                'passed':True,'pageType':'local-isolated-test-only'}
        Path(os.environ['RPA_OUTPUT_FILE']).write_text(json.dumps(output),encoding='utf-8')
        print('DESKTOP_PROFILE_TEST_PASSED stage='+inputs['stage'],flush=True)
    finally:
        spec_file.unlink(missing_ok=True)


if __name__=='__main__':
    main()
