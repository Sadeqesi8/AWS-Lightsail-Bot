from unittest import TestCase
from unittest.mock import Mock,patch
from pathlib import Path
from tempfile import TemporaryDirectory
from botocore.exceptions import ClientError
import monitoring as m

class MonitorTests(TestCase):
    def test_restart_and_recovery(self):
        with TemporaryDirectory() as d:
            send=Mock()
            def make():
                return m.Watch({'uk':'123'},None,send,Path(d)/'state')
            w=make()
            with patch('monitoring.probe',side_effect=['err']*4+['','']):
                for _ in range(2): w.check('uk')
                send.assert_not_called()
                w.check('uk')
                w=make()
                w.check('uk')
                send.assert_called_once()
                w.check('uk')
                w.check('uk')
                self.assertEqual(send.call_count,2)
                self.assertIn('🟢',send.call_args.args[0])
    def test_denial(self):
        c=Mock()
        c.get_instances.side_effect=ClientError({'Error':{'Code':'AccessDeniedException','Message':'blocked AKIA1234567890123456'},'ResponseMetadata':{'RequestId':'xyz'}},'GetInstances')
        with self.assertRaises(ClientError) as ctx:
            m.Traced(c,'uk','eu-west-2','lightsail').get_instances()
        msg=m.report(ctx.exception)
        for part in ['uk','eu-west-2','GetInstances','blocked','xyz']: self.assertIn(part,msg)
        self.assertNotIn('AKIA',msg)
        self.assertNotIn('blocked',m.report(ctx.exception,False))
    def test_identity(self):
        client=Mock()
        client.return_value.get_caller_identity.return_value={'Account':'123'}
        self.assertIn('Mismatch',m.probe(client,'a','456'))
        client.return_value.get_regions.assert_not_called()
        self.assertEqual(m.probe(client,'a','123'),'')
        client.return_value.get_regions.assert_called_once()
    def test_retry_delivery(self):
        with TemporaryDirectory() as d,patch('monitoring.probe',return_value='error'):
            send=Mock(side_effect=[RuntimeError(),None])
            w=m.Watch({'a':'1'},None,send,Path(d)/'state')
            for _ in range(5): w.check('a')
            self.assertEqual(send.call_count,2)
