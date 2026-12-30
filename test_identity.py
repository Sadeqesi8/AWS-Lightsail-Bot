import os,runpy,tempfile,unittest
from pathlib import Path
from unittest.mock import patch,MagicMock
import identity
class Tests(unittest.TestCase):
    def setUp(self):
        self.script=Path('setup.py').resolve()
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir,os.getcwd())
        os.chdir(folder.name)
        self.proc=MagicMock()
        self.proc.return_value.returncode=0
        self.proc.return_value.stdout='012345678901\n'
    def add(self,alias='one',access='AKIAexample',first=True):
        inputs=['7','','a'] if first else []
        secrets=['1:token'] if first else []
        with patch('builtins.input',side_effect=inputs[:2]+[alias]),patch('getpass.getpass',side_effect=secrets+[access,'fake-secret']+(['temporary'] if access.startswith('ASIA') else [])),patch('subprocess.run',self.proc),patch('builtins.print'):
            runpy.run_path(str(self.script))
    def test_auto(self):
        self.add()
        self.assertFalse(Path("config/password").exists())
        self.assertIn('one = 012345678901',Path('config/settings').read_text())
        self.assertNotIn('fake-secret',str(self.proc.call_args.args))
    def test_invalid(self):
        self.proc.return_value.returncode=2
        with self.assertRaises(SystemExit): self.add()
        self.assertFalse(list(Path('config').iterdir()))
    def test_duplicate(self):
        self.add()
        before=Path('config/credentials').read_bytes()
        with self.assertRaises(SystemExit):self.add('two',first=False)
        self.assertEqual(before,Path('config/credentials').read_bytes())
    def test_token(self):
        self.add(access='ASIAexample')
        self.assertIn('aws_session_token = temporary',Path('config/credentials').read_text())
    def test_probe(self):
        import io
        with patch('sys.stdin',io.StringIO('{}')),patch('boto3.client') as client,patch('builtins.print') as output:
            client.return_value.get_caller_identity.return_value={'Account':'012345678901'}
            exec(identity.PROBE,{})
            output.assert_called_once_with('012345678901')

    def test_telegram_only_install(self):
        with patch('sys.argv',['setup.py','--telegram-only']), patch('builtins.input',side_effect=['123']) as ask, patch('getpass.getpass',side_effect=['9:example']) as secret, patch('identity.resolve') as sts:
            runpy.run_path(str(self.script))
        ask.assert_called_once()
        secret.assert_called_once()
        sts.assert_not_called()
        self.assertEqual(Path('config/credentials').read_bytes(),b'')
        settings = Path('config/settings').read_text()
        self.assertIn('owner = 123', settings)
        self.assertIn('limit = 20', settings)
        self.assertIn('[accounts]', settings)
        self.add(first=False)
        self.assertIn('one = 012345678901',Path('config/settings').read_text())
