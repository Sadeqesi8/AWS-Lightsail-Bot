import os,runpy,tempfile,unittest
from pathlib import Path
from unittest.mock import patch,MagicMock

class MenuTests(unittest.TestCase):
    def setUp(self):
        self.m=runpy.run_path("awsbot")["run"].__globals__
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p=Path(tmp.name)
        self.m.update(CONFIG=p,LINK=p/'link',compose=MagicMock(return_value=''))
        (p/'settings').write_text('[bot]\nlimit=20\n[accounts]\na=111111111111\nb=222222222222\n')
        (p/'credentials').write_text('[a]\naws_access_key_id=old\naws_session_token=old\n[b]\naws_access_key_id=other\n')

    def choose(self,action,*values):
        with patch('builtins.input',side_effect=values),patch('builtins.print'):
            return self.m['run'](action)

    def test_remove(self):
        self.choose('4','a','REMOVE a')
        self.assertEqual(list(self.m['read']('settings')['accounts']),['b'])
        self.assertEqual(self.m['read']('credentials').sections(),['b'])

    def test_cancel(self):
        self.choose('4','a','no')
        self.assertIn('a',self.m['read']('credentials'))

    def test_replace(self):
        self.m['resolve']=MagicMock(return_value='111111111111')
        with patch('getpass.getpass',side_effect=['new','newsecret','']):
            self.choose('5','a')
        keys=self.m['read']('credentials')
        self.assertNotIn('aws_session_token',keys['a'])
        self.assertEqual(keys['b']['aws_access_key_id'],'other')
        self.assertEqual(keys['a']['aws_access_key_id'],'new')
        self.assertEqual((self.m['CONFIG']/'credentials').stat().st_mode & 0o777,0o600)

    def test_uninstall(self):
        self.m['LINK'].symlink_to(self.m['ROOT']/'awsbot')
        self.assertTrue(self.choose('14','UNINSTALL'))
        self.m['compose'].assert_called_once_with('down')
        self.assertFalse(self.m['LINK'].is_symlink())
        self.assertIn('a',self.m['read']('credentials'))

    def test_add_running(self):
        self.m['compose'].return_value='running'
        with patch('subprocess.run') as execute:
            self.choose('2','y')
            execute.assert_called_once()
        self.m['compose'].assert_called_with('restart','bot')

    def test_stopped(self):
        self.choose('13','33')
        self.assertEqual(self.m['read']('settings')['bot']['limit'],'33')
        self.assertEqual(self.m['compose'].call_count,1)

    def test_full_paths(self):
        self.assertIn(str(Path.home()/'restore.awsbot'),self.m['MENU'])
        self.assertIn(str(Path.home()/'awsbot-backups'),self.m['MENU'])
        with patch('full_backup.restore') as load:
            self.choose('17')
            load.assert_called_once_with(self.m['compose'])
