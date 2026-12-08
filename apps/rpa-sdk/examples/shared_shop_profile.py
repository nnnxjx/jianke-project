"""Independent same-user RPA using a trusted Profile context exported by operations.

Usage: python shared_shop_profile.py --spec <authorized-profile.json> --url <read-only-url>
Does not create/modify shop accounts or infer identity from shop display names.
"""
import argparse
import json
import os
from pathlib import Path

from rpa_sdk import browser, profiles


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--spec',required=True)
    parser.add_argument('--url',required=True)
    args=parser.parse_args()
    path=Path(args.spec).resolve()
    spec=json.loads(path.read_text(encoding='utf-8-sig'))
    os.environ['RPA_BROWSER_SPEC_FILE']=str(path)
    with browser.open({'keepOpen':False}) as session:
        session.page.get(args.url)
        # A site's own adapter must verify the actual logged-in shop before
        # any business action. This sample performs only navigation.
        print('Profile opened for originType='+spec['originType'])


if __name__=='__main__':
    main()
