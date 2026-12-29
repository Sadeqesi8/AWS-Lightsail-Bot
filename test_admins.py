import os,tempfile,unittest
from types import SimpleNamespace as NS
from unittest.mock import patch,MagicMock
import bot

class Grants(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for ctx in (patch.dict(os.environ,DB=tmp.name+'/db'),
                    patch.object(bot,'owner',123,create=True),
                    patch.object(bot,'bot_identity',998),
                    patch.object(bot,'bot',MagicMock(),create=True),
                    patch.object(bot,'client'),
                    patch.object(bot,'accounts',{'dev':'111111111111','prod':'222222222222'})):
            ctx.start()
            self.addCleanup(ctx.stop)
        bot.buttons.clear()
        bot.pending.clear()
        bot.view.__dict__.clear()
        bot.bot.send_message.return_value.message_id=33
        self.addCleanup(bot.view.__dict__.clear)
        bot.enter(123)

    def message(self,uid,txt='/start',kind='private'):
        return NS(chat=NS(id=uid,type=kind),from_user=NS(id=uid),text=txt,message_id=33)

    def test_guest(self):
        bot.message(self.message(456))
        bot.message(self.message(123,kind='group'))
        bot.bot.send_message.assert_not_called()
        bot.message(self.message(456,'/id'))
        self.assertIn('456',bot.bot.send_message.call_args.args[1])

    def test_scope_and_expiry(self):
        bot.set_grant(456,'dev',2)
        bot.enter(456)
        bot.require('dev',2)
        for a,l in [('prod',1),('dev',3)]:
            with self.assertRaises(bot.Notice):
                bot.require(a,l)
        with self.assertRaises(bot.Notice):
            bot.set_grant(456,'dev',3)
        bot.enter(123)
        bot.set_grant(456,None,0)
        self.assertFalse(bot.enter(456))

    def test_privacy(self):
        bot.set_grant(456,'dev',3)
        bot.message(self.message(456))
        call=bot.bot.send_message.call_args
        self.assertEqual(call.args[0],456)
        labels=[b.text for row in call.kwargs['reply_markup'].keyboard for b in row]
        self.assertIn('👤 dev',labels)
        self.assertNotIn('👤 prod',labels)
        self.assertNotIn('👥 مدیریت ادمین‌ها',labels)
        bot.enter(456)
        server=bot.Server('dev','r','test','arn')
        for action in (server.download_key,lambda:server.modify('delete'),bot.admins):
            with self.assertRaises(bot.Notice):
                action()
        bot.bot.send_document.assert_not_called()

    def test_replay(self):
        bot.set_grant(456,'dev',2)
        bot.enter(456)
        fn=MagicMock()
        bot.menu('sample',[('x',fn)])
        kb=bot.bot.send_message.call_args.kwargs['reply_markup']
        token=kb.keyboard[0][0].callback_data
        m=self.message(123)
        m.reply_markup=kb
        bot.callback(NS(message=m,from_user=m.from_user,data=token,id='x'))
        fn.assert_not_called()
        self.assertIn(token,bot.buttons)
        bot.enter(123)
        bot.set_grant(456,'dev',1)
        self.assertNotIn(token,bot.buttons)
        m=self.message(456)
        m.reply_markup=kb
        bot.callback(NS(message=m,from_user=m.from_user,data=token,id='x'))
        fn.assert_not_called()

    def test_viewer(self):
        bot.set_grant(456,'dev',1)
        bot.enter(456)
        s=bot.Server('dev','r','demo','arn')
        with self.assertRaises(bot.Notice):
            s.power('Stop')
        s.c.stop_instance.assert_not_called()
        with self.assertRaises(bot.Notice):
            s.modify('open',{})
        with self.assertRaises(bot.Notice):
            bot.Wizard('dev','r').create({},None)

    def test_account_replaced(self):
        bot.set_grant(456,'dev',2)
        bot.accounts['dev']='333333333333'
        bot.enter(456)
        self.assertEqual(bot.role('dev'),0)

    def test_isolated_prompts(self):
        bot.set_grant(456,'dev',2)
        one,two=MagicMock(),MagicMock()
        bot.ask('a',one)
        bot.enter(456)
        bot.ask('b',two)
        bot.message(self.message(456,'hi'))
        two.assert_called_once_with('hi')
        one.assert_not_called()
        bot.message(self.message(123,'ok'))
        one.assert_called_once_with('ok')

    def test_owner_flow(self):
        def click(label):
            last=bot.bot.edit_message_text.call_args or bot.bot.send_message.call_args
            kb=last.kwargs['reply_markup']
            button=next(b for row in kb.keyboard for b in row if b.text.startswith(label))
            m=self.message(123)
            m.reply_markup=kb
            bot.callback(NS(message=m,from_user=m.from_user,data=button.callback_data,id='cb'))
        bot.message(self.message(123))
        click('👥 مدیریت')
        click('➕ افزودن ادمین')
        bot.message(self.message(123,'456'))
        click('dev')
        click('⚙️ اپراتور')
        self.assertFalse(bot.permissions(456))
        click('✅ تأیید')
        bot.enter(456)
        self.assertEqual(bot.role('dev'),2)
        self.assertEqual(bot.role('prod'),0)

    def test_admin_creation_restrictions(self):
        bot.set_grant(456,'dev',3)
        bot.enter(456)
        wizard=bot.Wizard('dev','r')
        for args,key,auth in [({},None,'both'),({},'other','key'),({'userData':'script'},None,'key')]:
            with self.assertRaises(bot.Notice):
                wizard.create(args,key,auth=auth)
        wizard.c.create_instances.assert_not_called()
