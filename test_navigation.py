from unittest import TestCase
from unittest.mock import MagicMock
from types import SimpleNamespace as NS
import bot

class Navigation(TestCase):
    def setUp(self):
        bot.view.__dict__.clear()
        self.addCleanup(bot.view.__dict__.clear)
        bot.buttons.clear()
        bot.pending.clear()
        bot.bot=MagicMock()
        bot.owner=8
        bot.bot.send_message.return_value.message_id=47
        self.user=NS(id=8)
        self.msg=NS(chat=NS(type="private",id=8),message_id=47,from_user=self.user)
    def click(self,label):
        api=bot.bot.edit_message_text if bot.bot.edit_message_text.called else bot.bot.send_message
        kb=api.call_args.kwargs["reply_markup"]
        self.msg.reply_markup=kb
        key=next(b for row in kb.keyboard for b in row if b.text==label)
        bot.callback(NS(data=key.callback_data,message=self.msg,id="q",from_user=self.user))
        bot.bot.send_message.assert_called_once()
        self.assertEqual(bot.bot.edit_message_text.call_args.args[1:3],(8,47))
    def test_back_page(self):
        bot.menu("root",[("fleet",lambda:bot.menu("list",[(str(i),lambda:bot.menu("details")) for i in range(12)]))])
        for item in ["fleet","صفحه بعد","11","🔙 بازگشت"]:
            self.click(item)
        self.assertEqual(bot.bot.edit_message_text.call_args.kwargs["reply_markup"].keyboard[0][0].text,"10")
        self.click("🔙 بازگشت")
        self.assertEqual(bot.bot.edit_message_text.call_args.args[0],"root")
    def test_home(self):
        bot.menu("root",[("view",lambda:bot.menu("detail"))])
        self.click("view")
        self.click("🏠 منوی اصلی")
        self.assertIn("Lightsail",bot.bot.edit_message_text.call_args.args[0])
        self.assertFalse(bot.view.trail)
    def test_confirm_not_replayed(self):
        action=MagicMock(side_effect=lambda:bot.menu("done"))
        bot.menu("root",[("launch",lambda:bot.confirm("are you sure",action))])
        for item in ["launch","✅ تأیید","🔙 بازگشت"]:
            self.click(item)
        action.assert_called_once()
        self.assertEqual(bot.bot.edit_message_text.call_args.args[0],"root")
    def test_prompt(self):
        bot.menu("root",[("input",lambda:bot.ask("prompt",bot.menu))])
        self.click("input")
        self.msg.text="value"
        bot.message(self.msg)
        self.assertEqual(bot.bot.edit_message_text.call_args.args,("value",8,47))
        self.click("🔙 بازگشت")
    def test_cancel(self):
        action=MagicMock()
        bot.menu("root",[("launch",lambda:bot.confirm("confirm",action))])
        self.click("launch")
        self.click("لغو")
        action.assert_not_called()
