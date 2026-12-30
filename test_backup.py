import configparser
import os
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch, MagicMock

import backup
import identity


class Transfer(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.password = 'example-password'
        self.settings = configparser.ConfigParser()
        self.settings.read_dict({'bot': {'token': 'source'}, 'accounts': {'first': '111111111111'}})
        self.keys = configparser.ConfigParser()
        self.keys.read_dict({'first': {backup.ACCESS:'ASIAexample', backup.SECRET:'fakeSecret', backup.TOKEN:'temporary'}})
        with patch('getpass.getpass', return_value=self.password), patch('pathlib.Path.home', return_value=self.root):
            self.file = Path(backup.export(self.settings, self.keys))
        self.settings.read_dict({'bot': {'token':'destination'}})
        self.settings['accounts'] = {}
        self.keys.clear()

    def load(self, password=None):
        with patch('getpass.getpass', return_value=password or self.password), patch('builtins.input', side_effect=[str(self.file),'RESTORE']):
            return backup.restore(self.settings, self.keys)

    def test_merge_and_skip(self):
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(b'fakeSecret', self.file.read_bytes())
        self.settings['accounts']['other']='222222222222'
        self.keys['other']={backup.ACCESS:'existing'}
        with patch('identity.resolve', return_value='111111111111') as resolve:
            self.assertEqual(self.load(), 1)
            resolve.assert_called_once_with('ASIAexample','fakeSecret','temporary')
            self.keys['first'][backup.SECRET]='rotated'
            with self.assertRaises(backup.BackupError):
                self.load()
        self.assertEqual(self.keys['first'][backup.SECRET], 'rotated')
        self.assertEqual(self.settings['bot']['token'], 'destination')
        self.assertEqual(self.keys['other'][backup.ACCESS], 'existing')

    def test_invalid(self):
        with self.assertRaises(backup.BackupError):
            self.load('wrong')
        with patch('identity.resolve', side_effect=identity.IdentityError('expired')), self.assertRaises(identity.IdentityError):
            self.load()
        self.file.write_bytes(self.file.read_bytes()[:-1])
        with self.assertRaises(backup.BackupError):
            self.load()
        self.assertFalse(self.keys.sections())

    def test_install(self):
        script = Path('setup.py').resolve()
        self.addCleanup(os.chdir,os.getcwd())
        os.chdir(self.root)
        with patch('identity.resolve',return_value='111111111111'), patch('getpass.getpass',side_effect=['1:new',self.password]), patch('builtins.input',side_effect=['123','','/restore',str(self.file),'RESTORE']):
            runpy.run_path(str(script))
        self.assertIn('token = 1:new',Path('config/settings').read_text())
        self.assertIn('temporary',Path('config/credentials').read_text())

    def test_menu(self):
        menu = runpy.run_path('awsbot')['run'].__globals__
        menu.update(CONFIG=self.root,compose=MagicMock(return_value='running'))
        backup.persist(self.settings,self.keys,self.root)
        with patch('identity.resolve',return_value='111111111111'), patch('getpass.getpass',return_value=self.password), patch('builtins.input',side_effect=['y',str(self.file),'RESTORE']):
            menu['run']('19')
        menu['compose'].assert_called_with('restart','bot')
        self.assertIn('first',menu['read']('credentials'))

    def test_rollback(self):
        (self.root/'credentials').write_text('previous')
        (self.root/'settings').mkdir()
        with self.assertRaises(OSError):
            backup.persist(self.settings,self.keys,self.root)
        self.assertEqual((self.root/'credentials').read_text(),'previous')
