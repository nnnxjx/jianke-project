import json
from pathlib import Path
import runpy


def test_tmall_selenium_uses_registered_shop_profile_and_releases_lock(tmp_path, monkeypatch):
    from rpa_sdk import profiles
    entry=runpy.run_path(str(Path(__file__).resolve().parents[1]/'src/main.py'))
    spec={'managedProfile':True,'profileId':'01KAAAAAAA0000000000000000','originType':'003',
          'browserType':'sincerely','generation':1,'environmentRevision':1,'serviceScope':'https://center.test'}
    source=tmp_path/'spec.json';source.write_text(json.dumps(spec))
    monkeypatch.setenv('RPA_BROWSER_SPEC_FILE',str(source));monkeypatch.setenv('LOCALAPPDATA',str(tmp_path/'user'))
    paths=[]
    class Driver:
        def quit(self):pass
    bot_type=entry['TmallShelve']
    monkeypatch.setitem(bot_type.__init__.__globals__,'undriver_detection',lambda path,**kw:paths.append(path) or Driver())
    monkeypatch.setitem(bot_type.__init__.__globals__,'Driver',lambda browser:browser)
    for _ in range(2):
        bot=bot_type(str(tmp_path/'excel.xlsx'),str(tmp_path/'work'))
        bot.browser.quit()
    assert paths[0]==paths[1]==str(profiles.describe(spec).path)
    with profiles.session(spec):pass
