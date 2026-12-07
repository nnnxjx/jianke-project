import json
from pathlib import Path
import sys


def test_douyin_uses_common_profile_not_display_name(tmp_path,monkeypatch):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
    import main
    from rpa_sdk import profiles
    spec={'managedProfile':True,'profileId':'01KAAAAAAA0000000000000000','originType':'003',
          'browserType':'sincerely','generation':1,'environmentRevision':1,'serviceScope':'https://center.test'}
    source=tmp_path/'spec.json';source.write_text(json.dumps(spec))
    monkeypatch.setenv('RPA_BROWSER_SPEC_FILE',str(source));monkeypatch.setenv('LOCALAPPDATA',str(tmp_path/'user'))
    paths=[]
    class Driver:
        def quit(self):pass
    monkeypatch.setattr(main,'undriver_detection',lambda path:paths.append(path) or Driver())
    monkeypatch.setattr(main,'Driver',lambda browser:browser)
    for name in ('old-name','new-name'):
        bot=main.DouyinSale(tmp_path/'input.xlsx',60,shop_name=name)
        bot.browser.quit()
    assert paths[0]==paths[1]==str(profiles.describe(spec).path)


def test_legacy_named_shop_requires_explicit_existing_profile(tmp_path,monkeypatch):
    import pytest
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
    from common.utils.profile import shop_profile_dir
    monkeypatch.delenv('DOUYIN_PROFILE_DIR',raising=False)
    with pytest.raises(RuntimeError,match='PROFILE_LEGACY_MAPPING_REQUIRED'):
        shop_profile_dir('Legacy shop')
    old=tmp_path/'old-login';old.mkdir()
    monkeypatch.setenv('DOUYIN_PROFILE_DIR',str(old))
    assert shop_profile_dir('Legacy shop')==str(old.resolve())
