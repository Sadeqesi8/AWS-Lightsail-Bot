import unittest
from unittest.mock import patch,Mock
import bot
class Summary(unittest.TestCase):
    def show(self,states,running=True):
        bot._fleet_client.cache_clear()
        self.addCleanup(bot._fleet_client.cache_clear)
        def client(a,r):
            if r=='bad': raise RuntimeError('AccessDenied arn:aws')
            c=Mock()
            c.get_instances.return_value={'instances':[dict(name=s,arn='arn',state={'name':s}) for s in states]}
            return c
        regions=['bad']+(['ok'] if states is not None else [])
        with patch('bot.require'),patch('bot.menu') as m,patch('bot.render'),patch('bot.region_list',return_value=[dict(name=r) for r in regions]),patch('bot.client',side_effect=client):
            bot.fleet('aws001',running)
            return m.call_args.args
    def test_partial(self):
        t,r=self.show(['running','stopped'])
        self.assertNotIn('AccessDenied',t)
        self.assertIn('فعال  1',t)
        self.assertIn('خاموش  1',t)
        self.assertEqual(len(r),2)
        self.assertIn('running',r[0][0])
    def test_failed(self):
        self.assertIn('در دسترس نیست',self.show(None)[0])
    def test_other(self):
        t,r=self.show(['stopped','pending','running'],False)
        self.assertIn('سایر وضعیت‌ها  1',t)
        self.assertEqual(len(r),3)
    def test_concurrent_and_manage(self):
        from threading import Barrier
        from types import SimpleNamespace
        self.addCleanup(bot._fleet_client.cache_clear)
        barrier=Barrier(2,timeout=3)
        def service(a,r):
            def get(**kwargs):
                if not kwargs:
                    barrier.wait()
                    return {'instances':[],'nextPageToken':'two'}
                return {'instances':[dict(name=r,arn='arn-'+r,state={'name':'running'})]}
            return SimpleNamespace(get_instances=get)
        with patch('bot.require'),patch('bot.menu') as m,patch('bot.render'),patch('bot.region_list',return_value=[dict(name=r) for r in ['x','y']]),patch('bot.client',side_effect=service),patch('bot.open_server') as manage:
            bot.fleet('demo',True)
            title,rows=m.call_args.args
            self.assertIn('فعال  2',title)
            rows[0][1]()
            manage.assert_called_once_with('demo','x','x','arn-x')
    def test_refresh_live(self):
        self.addCleanup(bot._fleet_client.cache_clear)
        with patch('bot.require'),patch('bot.menu') as m,patch('bot.render'),patch('bot.region_list',return_value=[dict(name='z')]),patch('bot.client') as client:
            client.return_value.get_instances.side_effect=[{'instances':[dict(name='x',arn='a',state={'name':'running'})]},{'instances':[]}]
            bot.fleet('demo',True)
            m.call_args.args[1][-1][1]()
            self.assertIn('فعال  0',m.call_args.args[0])
            self.assertEqual(client.return_value.get_instances.call_count,2)
