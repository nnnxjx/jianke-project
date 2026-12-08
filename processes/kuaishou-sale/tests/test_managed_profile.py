import json
from pathlib import Path
import sys


def test_kuaishou_uses_common_profile_instead_of_phone_directory(tmp_path,monkeypatch):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
    import main
    from rpa_sdk import profiles
    from kuaishou_sale.shops import ShopProfile
    spec={'managedProfile':True,'profileId':'01KAAAAAAA0000000000000000','originType':'003',
          'browserType':'sincerely','generation':1,'environmentRevision':1,'serviceScope':'https://center.test'}
    source=tmp_path/'spec.json';source.write_text(json.dumps(spec))
    monkeypatch.setenv('RPA_BROWSER_SPEC_FILE',str(source));monkeypatch.setenv('LOCALAPPDATA',str(tmp_path/'user'))
    paths=[]
    class Driver:
        def quit(self):pass
    monkeypatch.setattr(main,'undriver_detection',lambda path:paths.append(path) or Driver())
    monkeypatch.setattr(main,'Driver',lambda browser:browser)
    legacy=ShopProfile(shop_name='Test',phone='13800138000',role='staff',profile_dir=str(tmp_path/'legacy'))
    bot=main.KuaishouSale(tmp_path/'input.xlsx',60,shop_profile=legacy)
    bot.browser.quit()
    assert paths==[str(profiles.describe(spec).path)]
    assert not (tmp_path/'legacy').exists()
