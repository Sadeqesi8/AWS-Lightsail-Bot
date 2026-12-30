import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

import full_backup as fb


class Full(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir,os.getcwd())
        os.chdir(tmp.name)
        self.enterContext(patch('pathlib.Path.home',return_value=Path.cwd()))
        self.password = self.enterContext(patch('getpass.getpass',return_value='example-password'))
        self.enterContext(patch('full_backup.time.sleep'))
        self.compose = MagicMock(return_value='bot')
        Path('config').mkdir()
        Path('data').mkdir()
        Path('config/settings').write_text('[bot]\ntoken=123:example\nowner=12\nlimit=5\n[accounts]\na=111111111111')
        Path('config/credentials').write_text('[a]\naws_access_key_id=fake')
        Path('config/cf-token').write_text('private-token')
        db = sqlite3.connect('data/events.db')
        db.execute('create table admins(id int)')
        db.execute('insert into admins values (45)')
        db.commit()
        db.close()
        Path('data/more').mkdir()
        Path('data/more/state').write_bytes(b'abc')
        self.path = Path.home()/'restore.awsbot'

    def save(self):
        fb.snapshot(self.compose).rename(self.path)
        self.compose.assert_any_call('start','bot')
        self.assertNotIn(b'private-token',self.path.read_bytes())
        self.compose.reset_mock()
        self.password.reset_mock()

    def test_fresh(self):
        self.save()
        for name in fb.ROOTS:
            Path(name).rename('old-'+name)
            Path(name).mkdir()
        with patch('builtins.input',side_effect=AssertionError):
            fb.restore(self.compose,True)
        self.password.assert_called_once()
        self.compose.assert_not_called()
        self.assertEqual(Path('config/cf-token').read_text(),'private-token')
        self.assertEqual(Path('data/more/state').read_bytes(),b'abc')
        db = sqlite3.connect('data/events.db')
        self.assertEqual(db.execute('select * from admins').fetchone(),(45,))
        db.close()

    def test_replace(self):
        self.save()
        Path('data/extra').touch()
        fb.restore(self.compose)
        self.assertFalse(Path('data/extra').exists())
        self.assertTrue(next(Path('.').glob('.before-restore-*/data/extra')).exists())

    def test_invalid(self):
        self.save()
        self.password.return_value='wrong'
        with self.assertRaises(fb.BackupError):
            fb.restore(self.compose)
        self.password.return_value='example-password'
        self.path.write_bytes(self.path.read_bytes()[:-1])
        with self.assertRaises(fb.BackupError):
            fb.restore(self.compose)
        self.compose.assert_not_called()

    def test_rollback(self):
        self.save()
        Path('data/extra').touch()
        self.compose.side_effect=['running',None,None,'',None]
        with self.assertRaises(fb.BackupError):
            fb.restore(self.compose)
        self.assertTrue(Path('data/extra').exists())

    def test_symlink(self):
        Path('data/link').symlink_to('../config/settings')
        with self.assertRaises(fb.BackupError):
            fb.snapshot(self.compose)
        self.compose.assert_any_call('start','bot')
