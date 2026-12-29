import os,tempfile,unittest
from unittest.mock import patch,MagicMock
import bot

class Accounts(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for ctx in (patch.dict(os.environ,DB=temp.name+'/events.db'),
                    patch.object(bot,'accounts',{'aws01':'111111111111','aws02':'222222222222'}),
                    patch.object(bot,'client'),patch.object(bot,'menu'),
                    patch.object(bot,'bot',MagicMock(),create=True),patch.object(bot,'owner',10,create=True)):
            ctx.start()
            self.addCleanup(ctx.stop)
    def test_root(self):
        bot.home()
        self.assertEqual([x[0] for x in bot.menu.call_args.args[1]],['👤 aws01','👤 aws02','📡 سلامت API','➕ افزودن حساب جدید','👥 مدیریت ادمین‌ها'])
    def test_scope(self):
        c=bot.client.return_value
        c.get_instances.return_value={'instances':[{'name':state,'arn':state,'state':{'name':state}} for state in ['stopped','running','pending']]}
        self.assertEqual(bot.entries_for('aws01','eu-north-1',True)[0][0],'🇸🇪 running • eu-north-1 • running')
        self.assertEqual(len(bot.entries_for('aws01','eu-north-1',False)),2)
        bot.client.assert_called_with('aws01','eu-north-1')
    def test_reference(self):
        bot.key_reference('aws01','eu-west-1','demo','file')
        self.assertIsNone(bot.key_reference('aws02','eu-west-1','demo'))
        self.assertIsNone(bot.key_reference('aws01','eu-west-2','demo'))
        self.assertEqual(bot.key_reference('aws01','eu-west-1','demo'),'file')
    def test_download(self):
        w=bot.Wizard('aws01','eu-west-1')
        w.c.create_key_pair.return_value={'privateKeyBase64':'example'}
        bot.bot.send_document.return_value.document.file_id='encrypted-file'
        with patch('bot.Path.read_bytes',return_value=b'abcdefghijklmnop'),patch('bot.pem',return_value=b'encrypted'):
            name=w.new_key()
        server=bot.Server('aws01','eu-west-1','demo','arn')
        server.c.get_instance.return_value={'instance':{'sshKeyName':name,'arn':'arn','state':{'name':'running'}}}
        server.download_key()
        self.assertEqual(bot.bot.send_document.call_args.args,(10,'encrypted-file'))
    def test_missing(self):
        server=bot.Server('aws01','eu-west-1','demo','arn')
        server.c.get_instance.return_value={'instance':{'sshKeyName':'old','arn':'arn'}}
        with self.assertRaises(bot.Notice):
            server.download_key()
        bot.bot.send_document.assert_not_called()
    def test_start_creation(self):
        bot.client.return_value.get_regions.return_value={'regions':[{'name':'us-east-1','availabilityZones':[{'zoneName':'us-east-1a'}]}]}
        bot.overview('aws01',{'name':'us-east-1','availabilityZones':[{'zoneName':'us-east-1a'}]},'create')
        self.assertEqual(bot.menu.call_args.args[1][0][0],'us-east-1a')
