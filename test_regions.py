import unittest,os,tempfile
from unittest.mock import patch,Mock
import bot

class Destination(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.dict(os.environ,DB=tmp.name+'/test.db'))
        self.enterContext(patch.object(bot,'owner',7,create=True))
        self.enterContext(patch.dict(bot.accounts,dev='123'))
        bot.enter(7)
        self.addCleanup(bot.view.__dict__.clear)
        self.enterContext(patch("bot.render"))
        self.menu=self.enterContext(patch('bot.menu'))
        self.factory=self.enterContext(patch('bot.client'))
        self.aws=self.factory.return_value
        self.aws.get_instances.return_value={'instances':[]}
        self.enterContext(patch('bot.region_list',side_effect=AssertionError('global lookup')))
        self.enterContext(patch.object(bot,'limit',2,create=True))
        self.enterContext(patch.object(bot.Server,'show'))
        self.aws.create_instances.return_value={'operations':[]}
        self.aws.get_instance.return_value={'instance':dict(name='test',state={'name':'running'},arn='arn',publicIpAddress='192.0.2.1')}
    def select(self,r):
        with patch('bot.creation_candidate',return_value=''):
            bot.regions('dev','create')
        self.factory.assert_not_called()
        next(cb for label,cb in self.menu.call_args.args[1] if r in label)()
        self.factory.assert_called_once_with('dev',r)
        self.aws.get_regions.assert_called_once_with(includeAvailabilityZones=True)
        return [text for text,_ in self.menu.call_args.args[1]]
    def test_ohio(self):
        self.aws.get_regions.return_value={'regions':[dict(name='us-east-1',availabilityZones=[dict(zoneName='us-east-1a')]),dict(name='us-east-2',availabilityZones=[dict(zoneName='us-east-2b',state='available'),dict(zoneName='us-east-1b')])]}
        rows=self.select('us-east-2')
        self.assertEqual(rows[:-1],['us-east-2b'])
        self.aws.get_instances.assert_not_called()
        self.aws.get_blueprints.return_value={'blueprints':[dict(blueprintId='ubuntu',isActive=True,platform='LINUX_UNIX',type='os')]}
        self.menu.call_args.args[1][0][1]()
        self.aws.get_blueprints.assert_called_once()
    def test_sweden(self):
        self.aws.get_regions.return_value={'regions':[dict(name='eu-north-1',availabilityZones=[])]}
        self.aws.get_instances.side_effect=[{'instances':[],'nextPageToken':'next'},{'instances':[dict(location=dict(availabilityZone='eu-north-1b')),dict(location=dict(availabilityZone='us-east-1a'))]}]
        self.assertEqual(self.select('eu-north-1')[:-1],['eu-north-1b'])
        self.assertIn('موجود',self.menu.call_args.args[0])
    def test_explicitly_blocked(self):
        self.aws.get_regions.return_value={'regions':[dict(name='eu-north-1',availabilityZones=[dict(zoneName='eu-north-1b',state='unavailable')])]}
        self.assertEqual(self.select('eu-north-1')[:-1],[])
        self.aws.get_instances.assert_not_called()
    def test_empty(self):
        self.aws.get_regions.return_value={'regions':[]}
        self.assertEqual(self.select('us-east-2')[:-1],[])
        self.assertIn('برنگرداند',self.menu.call_args.args[0])
    def launch(self,r,z):
        bot.Wizard('dev',r).create(dict(instanceNames=['test'],ipAddressType='dualstack',availabilityZone=z),'key')
    def test_create(self):
        for r in ['eu-north-1','us-east-2']:
            self.factory.reset_mock()
            self.launch(r,r+'a')
            self.aws.get_instances.assert_called_once_with()
            self.aws.create_instances.assert_called_once()
            self.assertEqual(self.aws.create_instances.call_args.kwargs['availabilityZone'],r+'a')
            self.assertTrue(all(call.args==('dev',r) for call in self.factory.call_args_list))
    def test_wrong_region(self):
        with self.assertRaises(bot.Notice):
            self.launch('us-east-2','us-east-1a')
        self.aws.create_instances.assert_not_called()
    def test_limit(self):
        self.aws.get_instances.return_value={'instances':[{},{}]}
        with self.assertRaisesRegex(bot.Notice,'سقف'):
            self.launch('us-east-2','us-east-2a')
        self.aws.create_instances.assert_not_called()

    def test_filter_account(self):
        self.enterContext(patch.dict(bot.accounts,other='456'))
        self.enterContext(patch('bot.region_catalog',return_value=['us-east-2','eu-north-1','ap-east-1']))
        def service(a,r):
            if r=='ap-east-1':
                raise TimeoutError()
            if (r=='us-east-2')!=(a=='dev'):
                raise bot.ClientError({'Error':{'Code':'AccessDeniedException'}},'GetRegions')
            self.aws.get_regions.return_value={'regions':[dict(name=r,availabilityZones=[dict(zoneName=r+'a')])]}
            return self.aws
        self.factory.side_effect=service
        self.aws.get_blueprints.return_value={'blueprints':[dict(isActive=True,platform='LINUX_UNIX',type='os')]}
        self.aws.get_bundles.return_value={'bundles':[dict(isActive=True,power=1,supportedPlatforms=['LINUX_UNIX'])]}
        for a,r in [('dev','us-east-2'),('other','eu-north-1')]:
            bot.regions(a,'create')
            rows=self.menu.call_args.args[1]
            self.assertEqual(len(rows),2)
            self.assertIn(r,rows[0][0])
        self.aws.create_instances.assert_not_called()
        self.aws.create_key_pair.assert_not_called()
    def test_recent_denial(self):
        with patch.dict(bot.creation_denials,clear=True):
            self.aws.create_instances.side_effect=bot.ClientError({'Error':{'Code':'AccessDeniedException'}},'CreateInstances')
            with self.assertRaises(bot.Notice):
                self.launch('us-east-2','us-east-2a')
            self.assertEqual(bot.creation_candidate('dev','us-east-2',True),'رد اخیر ساخت')
    def test_filter_full(self):
        self.aws.get_regions.return_value={'regions':[dict(name='us-east-2',availabilityZones=[dict(zoneName='us-east-2a')])]}
        self.aws.get_instances.return_value={'instances':[{},{}]}
        self.assertEqual(bot.creation_candidate('dev','us-east-2',True),'سقف ربات')
