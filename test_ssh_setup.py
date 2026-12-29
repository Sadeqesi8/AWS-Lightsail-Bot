import base64,hashlib,subprocess,unittest
from unittest.mock import patch,MagicMock
from botocore.exceptions import ClientError
import bot,ssh_setup as ssh

class PasswordTests(unittest.TestCase):
    def setUp(self):
        self.x=dict(publicIpAddress="192.0.2.1",username="ubuntu",name="test")
        self.c=MagicMock()
        self.c.get_instance_access_details.return_value={"accessDetails":{"hostKeys":[{"fingerprintSHA256":"SHA256:demo"}]}}
    def test_delivery(self):
        pw,script=ssh.prepare()
        self.assertEqual(len(pw),24)
        self.assertNotIn(pw,script)
        for snippet in (script,ssh.ONLY,ssh.RESTORE):
            subprocess.run(['bash','-n'],input=snippet,text=True,check=True)
    def test_mismatch(self):
        key=MagicMock()
        key.asbytes.return_value=b'host'
        fp=base64.b64encode(hashlib.sha256(b'host').digest()).decode()
        ssh.Pinned(['SHA256:'+fp]).missing_host_key(None,None,key)
        with self.assertRaises(ssh.HostMismatch):
            ssh.Pinned(['other']).missing_host_key(None,None,key)
    def test_unverified(self):
        with patch('ssh_setup.connect',side_effect=ssh.HostMismatch()),patch('ssh_setup.root') as root:
            self.assertIn("⚠",ssh.verify(self.c,self.x,'example','password'))
            root.assert_not_called()
    def test_denied(self):
        self.c.get_instance_access_details.side_effect=ClientError({'Error':{'Code':'AccessDeniedException'}},'GetInstanceAccessDetails')
        with patch('ssh_setup.connect') as c:
            self.assertIn("GetInstanceAccessDetails",ssh.verify(self.c,self.x,'example','password'))
            c.assert_not_called()
    def test_both(self):
        with patch('ssh_setup.connect'),patch('ssh_setup.root') as root:
            self.assertIn("✅",ssh.verify(self.c,self.x,'example','both'))
            root.assert_not_called()
    def test_only(self):
        with patch('ssh_setup.connect') as c,patch('ssh_setup.root') as root:
            self.assertIn("✅",ssh.verify(self.c,self.x,'example','password'))
            self.assertEqual(c.call_count,2)
            root.assert_called_once_with(c.return_value,ssh.ONLY)
    def test_rollback(self):
        session=MagicMock()
        with patch('ssh_setup.connect',side_effect=[session,OSError()]),patch('ssh_setup.root') as root:
            self.assertIn("بازیابی",ssh.verify(self.c,self.x,'example','password'))
            self.assertEqual(root.call_args.args[1],ssh.RESTORE)
    def test_menu(self):
        with patch('bot.client'),patch('bot.menu') as menu:
            w=bot.Wizard('a','r')
            w.review(('r1','ubuntu_24_04',{'price':5,'bundleId':'b'},'dualstack'),None,None,'server')
            self.assertEqual(len(menu.call_args.args[1]),3)
            menu.call_args.args[1][0][1]()
            self.assertIn(ssh.MODES["both"],menu.call_args.args[0])
    def test_abort(self):
        with patch("bot.client"),patch("bot.limit",5,create=True),patch("bot.Path.read_bytes",return_value=b'0'*18),patch("ssh_setup.prepare",side_effect=RuntimeError()):
            w=bot.Wizard("a","r")
            w.c.get_instances.return_value={"instances":[]}
            with self.assertRaises(RuntimeError):
                w.create(dict(instanceNames=['x1'],availabilityZone='ra',blueprintId='ubuntu_24_04'),'key',auth='both')
            w.c.create_instances.assert_not_called()

    def test_spoiler(self):
        msg=bot.ssh_message('a/r','test','a&b',self.x)
        self.assertIn('<tg-spoiler>a&amp;b</tg-spoiler>',msg)
        self.assertIn('192.0.2.1',msg)
        self.assertEqual(msg.count('a&amp;b'),1)

    def test_undelivered(self):
        with patch('bot.client'),patch('bot.bot',create=True) as tg,patch('bot.owner',123,create=True),patch('bot.limit',5,create=True):
            w=bot.Wizard('a','r')
            w.c.get_instances.return_value={'instances':[]}
            tg.send_message.side_effect=RuntimeError()
            with self.assertRaises(bot.Notice):
                w.create(dict(instanceNames=['x1'],availabilityZone='ra',blueprintId='ubuntu_24_04'),'key',auth='both')
            self.assertEqual(tg.send_message.call_args.args[0],123)
            self.assertIn('<tg-spoiler>',tg.send_message.call_args.args[1])
            tg.send_document.assert_not_called()
            w.c.create_instances.assert_not_called()
