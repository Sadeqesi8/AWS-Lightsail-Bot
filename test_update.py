import os, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import update

class Upgrade(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.addCleanup(os.chdir,os.getcwd())
        self.src=Path.cwd()
        os.chdir(d.name)
        for name in ['config/settings','data/events.db','.env','bot.py']:
            p=Path(name)
            p.parent.mkdir(exist_ok=True)
            p.write_text('old')
        self.docker=self.enterContext(patch('update.docker'))
        self.enterContext(patch('update.time.sleep'))
    def test_upgrade(self):
        self.docker.side_effect=['oldid','imageid repo:tag',None,None,None,None,'newid','0']
        with patch('update.subprocess.run'):
            update.update(self.src)
        self.assertEqual(Path('bot.py').read_bytes(),(self.src/'bot.py').read_bytes())
        self.assertEqual(next(Path('.').glob('.before-update-*/bot.py')).read_text(),'old')
        for f in ('config/settings','data/events.db','.env'):
            self.assertEqual(Path(f).read_text(),'old')
    def test_restore(self):
        self.docker.side_effect=['oldid','imageid repo:tag',None,None,None,None,'',None,None]
        with patch('update.subprocess.run'),self.assertRaises(RuntimeError):
            update.update(self.src)
        self.assertEqual(Path('bot.py').read_text(),'old')
        self.assertFalse(Path('bootstrap.sh').exists())
        self.docker.assert_any_call('tag','imageid','repo:tag')
    def test_build_failure(self):
        self.docker.side_effect=['oldid','imageid repo:tag',RuntimeError()]
        with self.assertRaises(RuntimeError):
            update.update(self.src)
        self.assertEqual(Path('bot.py').read_text(),'old')
